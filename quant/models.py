"""Direction models (chance of a rise) and range models (10th / 50th / 90th percentile) with simple baselines.

Every model only ever sees the rows passed to fit(). Anything learned from data (scalers, calibration, empirical
quantiles) is learned inside fit(), from the training rows, so nothing from the test period can leak in.
Probability calibration and range calibration use the last 15% of the training dates, after a gap, as a hold-out.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .panel import CALENDAR, MARKET, RANKS, SCALE, STOCK, ZSCORED

Z80 = 1.2815515655446004  # normal 90th percentile: ±Z80 holds 80%
CORE = STOCK + ZSCORED
SETS = {
    "core": CORE,
    "core+ranks": CORE + RANKS,
    "core+ranks+market": CORE + RANKS + MARKET,
    "core+ranks+market+cal": CORE + RANKS + MARKET + CALENDAR,
    "zonly": ZSCORED + ["vol20", "vol_ratio", "rsi14", "dd250", "ma200", "beta", "age", "updays20"] + RANKS,
    "small": ["z5", "z20", "zmom", "vol20", "vol_ratio", "ma200", "dd250", "rsi14"],
}


def holdout_split(df: pd.DataFrame, h: int, frac: float = 0.15):
    """Fit rows = earliest dates; hold-out = last `frac` of dates, with a gap so no fit row's outcome overlaps it."""
    dates = np.sort(df["date"].unique())
    cut = dates[int(len(dates) * (1 - frac))]
    fit = df[df[f"end{h}"] < cut - np.timedelta64(7, "D")]
    hold = df[df["date"] >= cut]
    return fit, hold


def _logit(p):
    p = np.clip(p, 1e-5, 1 - 1e-5)
    return np.log(p / (1 - p))


class Platt:
    """p_cal = sigmoid(a + b * logit(p)) fitted on hold-out rows."""
    def fit(self, p, y):
        from scipy.optimize import minimize
        x, y = _logit(np.asarray(p)), np.asarray(y, float)
        def loss(w):
            q = 1 / (1 + np.exp(-(w[0] + w[1] * x)))
            return np.mean((q - y) ** 2)
        self.w = minimize(loss, [0.0, 1.0], method="Nelder-Mead").x
        return self

    def __call__(self, p):
        return 1 / (1 + np.exp(-(self.w[0] + self.w[1] * _logit(np.asarray(p)))))


# ------------------------------------------------------------------ direction
class AlwaysUp:
    """Baseline: the usual share of rises in the training data, per market (says "up" when that is above 50%)."""
    name = "always_up"
    def fit(self, df, h):
        y = df[f"y{h}"] > 0
        self.rate = y.groupby(df["mk"]).mean().to_dict()
        self.overall = float(y.mean())
        return self

    def proba(self, df):
        return df["mk"].map(self.rate).fillna(self.overall).to_numpy(float)


class LastWeek:
    """Baseline: last week's direction continues. Probability = how often that happened in training."""
    name = "last_week"
    def fit(self, df, h):
        y, up = df[f"y{h}"] > 0, df["r5"] > 0
        self.p_up, self.p_dn = float(y[up].mean()), float(y[~up].mean())
        return self

    def proba(self, df):
        return np.where(df["r5"] > 0, self.p_up, self.p_dn)

    def call(self, df):  # the rule's own call: up if last week was up
        return (df["r5"] > 0).to_numpy()


class Coin:
    name = "no_change"
    def fit(self, df, h):
        return self

    def proba(self, df):
        return np.full(len(df), 0.5)


class Logistic:
    def __init__(self, features="core", C=0.01):
        self.features, self.C = SETS[features] if isinstance(features, str) else features, C

    def fit(self, df, h):
        from sklearn.impute import SimpleImputer
        from sklearn.linear_model import LogisticRegression
        from sklearn.pipeline import make_pipeline
        from sklearn.preprocessing import StandardScaler
        fit, hold = holdout_split(df, h)
        mk = lambda: make_pipeline(SimpleImputer(strategy="median"), StandardScaler(), LogisticRegression(C=self.C, max_iter=300))  # noqa: E731
        X = lambda d: d[self.features].clip(-50, 150).astype("float64")  # noqa: E731
        self.m = mk().fit(X(fit), fit[f"y{h}"] > 0)       # scaler and imputer learn from fit rows only
        self.cal = Platt().fit(self.m.predict_proba(X(hold))[:, 1], hold[f"y{h}"] > 0)
        self._X = X
        return self

    def proba(self, df):
        return self.cal(self.m.predict_proba(self._X(df))[:, 1])


class LGB:
    def __init__(self, features="core+ranks", **kw):
        self.features = SETS[features] if isinstance(features, str) else features
        self.kw = dict(n_estimators=400, learning_rate=0.03, num_leaves=31, min_child_samples=3000, subsample=0.7, subsample_freq=1,
                       colsample_bytree=0.7, reg_lambda=10.0, max_bin=63, verbose=-1, n_jobs=12, random_state=0)
        self.kw.update(kw)

    def fit(self, df, h):
        import lightgbm as lgb
        fit, hold = holdout_split(df, h)
        self.m = lgb.LGBMClassifier(**self.kw)
        self.m.fit(fit[self.features], fit[f"y{h}"] > 0, eval_set=[(hold[self.features], hold[f"y{h}"] > 0)],
                   callbacks=[lgb.early_stopping(40, verbose=False)])
        self.cal = Platt().fit(self.m.predict_proba(hold[self.features])[:, 1], hold[f"y{h}"] > 0)
        return self

    def proba(self, df):
        return self.cal(self.m.predict_proba(df[self.features])[:, 1])

    def importance(self):
        g = self.m.booster_.feature_importance("gain")
        return pd.Series(g / g.sum(), index=self.features).sort_values(ascending=False)


class Blend:
    def __init__(self, *models):
        self.models = models

    def fit(self, df, h):
        for m in self.models:
            m.fit(df, h)
        return self

    def proba(self, df):
        return np.mean([m.proba(df) for m in self.models], axis=0)


# ------------------------------------------------------------------ ranges (log-return quantiles)
def _scale(df, h):
    return df[SCALE].to_numpy(float) * np.sqrt(h)


class Gauss:
    """Baseline: no change in the middle, ± 1.28 × volatility × √days (a normal 80% range)."""
    name = "gauss"
    def fit(self, df, h):
        return self

    def quantiles(self, df, h):
        s = _scale(df, h)
        return np.c_[-Z80 * s, np.zeros_like(s), Z80 * s]


class EmpiricalZ:
    """Quantiles of (return ÷ volatility) seen in training, times today's volatility. Optionally only recent years."""
    def __init__(self, years: float | None = None):
        self.years = years
        self.name = "empz" if years is None else f"empz_{years:g}y"

    def fit(self, df, h):
        d = df
        if self.years:
            d = df[df["date"] >= df["date"].max() - pd.Timedelta(days=int(365 * self.years))]
        z = (d[f"y{h}"] / _scale(d, h)).replace([np.inf, -np.inf], np.nan).dropna()
        self.zq = np.quantile(z, [0.1, 0.5, 0.9])
        return self

    def quantiles(self, df, h):
        s = _scale(df, h)
        return np.outer(s, self.zq)


class LGBQuantile:
    """LightGBM quantile regression on return ÷ volatility, then conformal widening (CQR) on the hold-out so the
    10-90 range really holds 80% there. Optionally shrinks the middle towards zero."""
    def __init__(self, features="zonly", conformal=True, **kw):
        self.features = SETS[features] if isinstance(features, str) else features
        self.conformal = conformal
        self.kw = dict(n_estimators=300, learning_rate=0.05, num_leaves=31, min_child_samples=3000, subsample=0.7, subsample_freq=1,
                       colsample_bytree=0.7, reg_lambda=10.0, max_bin=63, verbose=-1, n_jobs=12, random_state=0)
        self.kw.update(kw)

    def fit(self, df, h):
        import lightgbm as lgb
        fit, hold = holdout_split(df, h)
        zf = (fit[f"y{h}"] / _scale(fit, h)).clip(-15, 15)
        okf = zf.notna()
        self.m = {}
        for a in (0.1, 0.5, 0.9):
            self.m[a] = lgb.LGBMRegressor(objective="quantile", alpha=a, **self.kw).fit(fit.loc[okf, self.features], zf[okf])
        self.adj = 0.0
        if self.conformal:
            zh = (hold[f"y{h}"] / _scale(hold, h)).to_numpy()
            q = self._raw(hold)
            e = np.maximum(q[:, 0] - zh, zh - q[:, 2])
            e = e[np.isfinite(e)]
            self.adj = float(np.quantile(e, min(1.0, 0.8 * (1 + 1 / len(e)))))
        return self

    def _raw(self, df):
        q = np.c_[[self.m[a].predict(df[self.features]) for a in (0.1, 0.5, 0.9)]].T
        return np.sort(q, axis=1)

    def quantiles(self, df, h):
        q = self._raw(df)
        q[:, 0] -= self.adj
        q[:, 2] += self.adj
        return q * _scale(df, h)[:, None]


# ------------------------------------------------------------------ approaches that separate the market from the stock
def _rel_target(df, h):
    y = df[f"y{h}"]
    return y - y.groupby([df["date"], df["mk"]]).transform("median")


class Relative:
    """Learn whether a stock beats the same-day market median (where stock signals actually carry information),
    then P(up) = usual share of rises for that market + b × (P(beat) − 0.5). b ≥ 0 is fitted on the hold-out,
    so if the relative signal doesn't move real rises, the forecast falls back to the base rate."""
    def __init__(self, features="core+ranks", **kw):
        self.features = SETS[features] if isinstance(features, str) else features
        self.kw = dict(n_estimators=400, learning_rate=0.03, num_leaves=31, min_child_samples=3000, subsample=0.7, subsample_freq=1,
                       colsample_bytree=0.7, reg_lambda=10.0, max_bin=63, verbose=-1, n_jobs=12, random_state=0)
        self.kw.update(kw)

    def fit(self, df, h):
        import lightgbm as lgb
        fit, hold = holdout_split(df, h)
        self.base = AlwaysUp().fit(df, h)
        yf, yh = _rel_target(fit, h) > 0, _rel_target(hold, h) > 0
        self.m = lgb.LGBMClassifier(**self.kw).fit(fit[self.features], yf, eval_set=[(hold[self.features], yh)],
                                                   callbacks=[lgb.early_stopping(40, verbose=False)])
        x = self.m.predict_proba(hold[self.features])[:, 1] - 0.5
        r = (hold[f"y{h}"] > 0).to_numpy(float) - self.base.proba(hold)
        self.b = float(max(0.0, (x * r).sum() / max((x * x).sum(), 1e-12)))
        return self

    def proba(self, df):
        return np.clip(self.base.proba(df) + self.b * (self.m.predict_proba(df[self.features])[:, 1] - 0.5), 0.01, 0.99)

    def p_beat(self, df):
        return self.m.predict_proba(df[self.features])[:, 1]


class Shrunk:
    """Any direction model, pulled toward the base rate: p = base + k × (p_model − base), k in [0, 1] fitted on the hold-out."""
    def __init__(self, inner):
        self.inner = inner

    def fit(self, df, h):
        fit, hold = holdout_split(df, h)
        self.inner.fit(fit, h)
        self.base = AlwaysUp().fit(df, h)
        d = self.inner.proba(hold) - self.base.proba(hold)
        r = (hold[f"y{h}"] > 0).to_numpy(float) - self.base.proba(hold)
        self.k = float(np.clip((d * r).sum() / max((d * d).sum(), 1e-12), 0, 1))
        return self

    def proba(self, df):
        return self.base.proba(df) + self.k * (self.inner.proba(df) - self.base.proba(df))
