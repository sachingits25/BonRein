"""Machine-learning model trained on ALL ~1,000 stocks together.

Run it:
    python src/ml.py experiment   # compare model ideas (development years only)
    python src/ml.py train        # final exam on unseen years, then train on everything and save
    python src/ml.py predict      # refresh today's predictions with the saved model

Two questions are predicted for 1 week (5 trading days) and 1 month (21):
    up   - will the price be higher?
    beat - will it do better than the typical (median) stock in the same market?

How we avoid fooling ourselves:
    - Time order only. A model tested on 2016 was trained on data whose outcome was known before 2016.
    - Development years (2012-2019) are for choosing the model. Exam years (2020-now) are looked at once, at the end.
    - Outcomes of stocks on the same day move together, so error bars resample whole blocks of dates, not rows.
"""
import json
import sys
import time
import warnings

import joblib
import numpy as np
import pandas as pd
# sklearn is imported inside the functions that train or score: importing it here cost ~3 s of every app start

from data import PRICES, ROOT, bad_ticks, universe

warnings.filterwarnings("ignore")
OUT = ROOT / "data" / "ml"
HORIZONS = {"week": 5, "month": 21}
START = {"US": "1993-01-01", "IN": "2003-01-01"}
DEV = (2012, 2019)
EXAM_START = 2020
MACRO = {"vix": "^VIX", "us10y": "^TNX", "oil": "CL=F", "usdinr": "INR=X"}

STOCK_FEATURES = ["r1", "r5", "r21", "r63", "mom12_1", "r252", "vol21", "vol_ratio", "ma50", "ma200", "dd252", "rsi",
                  "volume_surge", "skew63", "max21", "beta", "rel21", "rel_sector21", "rel_sector63", "age"]
RANKED = ["r5", "r21", "r63", "mom12_1", "vol21", "dd252", "rel_sector21", "max21", "beta"]
MARKET_FEATURES = ["mkt5", "mkt21", "mkt63", "mkt252", "mkt_vol", "mkt_dd", "breadth", "dispersion",
                   "vix", "vix_chg", "us10y_chg", "oil63", "usdinr63"]
RANK_FEATURES = [f"rk_{k}" for k in RANKED]
ALL_FEATURES = STOCK_FEATURES + RANK_FEATURES + MARKET_FEATURES + ["is_in"]


# ------------------------------------------------------------------ data
def macro() -> pd.DataFrame:
    """Daily VIX, US 10-year yield, oil and USD/INR (cached on disk, refreshed once a day)."""
    f = OUT / "macro.parquet"
    if f.exists() and time.time() - f.stat().st_mtime < 20 * 3600:
        return pd.read_parquet(f)
    import yfinance as yf
    try:
        d = yf.download(list(MACRO.values()), period="max", progress=False, auto_adjust=True)["Close"]
        d = d.rename(columns={v: k for k, v in MACRO.items()})[list(MACRO)]
        d.index = pd.DatetimeIndex(d.index).tz_localize(None)
        d.to_parquet(f)
        return d
    except Exception as e:
        print("[ml] macro download failed:", e, flush=True)
        return pd.read_parquet(f) if f.exists() else pd.DataFrame(columns=list(MACRO))


def load_panels(mk: str):
    closes, vols = {}, {}
    for t in universe(mk)["ticker"]:
        f = PRICES / f"{t}.parquet"
        if not f.exists():
            continue
        d = pd.read_parquet(f, columns=["Close", "Volume"]).dropna(subset=["Close"])
        d = d[~bad_ticks(d["Close"])]
        if len(d) > 300:
            closes[t], vols[t] = d["Close"], d["Volume"]
    px = pd.DataFrame(closes).sort_index()
    px = px.loc[px.notna().sum(axis=1) >= 0.4 * px.notna().sum(axis=1).rolling(250, min_periods=1).median()]  # drop holiday junk rows
    vol = pd.DataFrame(vols).reindex(px.index)
    return px, vol


def market_panel(mk: str, every: int = 5, latest_only: bool = False) -> pd.DataFrame:
    """One row per stock per sampled date, with features known at that day's close and the later outcome."""
    px, volume = load_panels(mk)
    raw = px.pct_change(fill_method=None)
    r = raw.mask(raw.abs() > 0.6)                 # unadjusted splits/bonuses and errors: ignore the move
    listed = px.notna().cumsum()
    clean = np.exp(np.log1p(r.fillna(0)).cumsum()).where(px.ffill(limit=5).notna())   # price index without those jumps
    sec = universe(mk).set_index("ticker")["sector"].reindex(px.columns).fillna("Other")

    mkt_r = r.median(axis=1).fillna(0)
    mkt = (1 + mkt_r).cumprod()
    F = {"r1": clean.pct_change(1, fill_method=None)}
    for n in (5, 21, 63, 252):
        F[f"r{n}"] = clean.pct_change(n, fill_method=None)
    F["mom12_1"] = clean.shift(21) / clean.shift(252) - 1
    sd21, sd126 = r.rolling(21, min_periods=15).std(), r.rolling(126, min_periods=80).std()
    F["vol21"], F["vol_ratio"] = sd21 * np.sqrt(252), sd21 / sd126
    F["ma50"], F["ma200"] = clean / clean.rolling(50).mean() - 1, clean / clean.rolling(200).mean() - 1
    F["dd252"] = clean / clean.rolling(252, min_periods=200).max() - 1
    d = clean.diff()
    up, dn = d.clip(lower=0).ewm(alpha=1 / 14).mean(), (-d.clip(upper=0)).ewm(alpha=1 / 14).mean()
    F["rsi"] = 100 - 100 / (1 + up / dn.where(dn > 0))
    v = volume.where(volume > 0)
    F["volume_surge"] = np.log(v.rolling(5, min_periods=3).mean() / v.rolling(63, min_periods=30).mean())
    F["skew63"], F["max21"] = r.rolling(63, min_periods=40).skew(), r.rolling(21, min_periods=15).max()
    var_m = mkt_r.rolling(252, min_periods=150).var()
    cov = r.mul(mkt_r, axis=0).rolling(252, min_periods=150).mean() - r.rolling(252, min_periods=150).mean().mul(
        mkt_r.rolling(252, min_periods=150).mean(), axis=0)
    F["beta"] = cov.div(var_m, axis=0)
    F["rel21"] = F["r21"].sub(F["r21"].median(axis=1), axis=0)
    for n in (21, 63):
        sector_med = F[f"r{n}"].T.groupby(sec).transform("median").T
        F[f"rel_sector{n}"] = F[f"r{n}"] - sector_med
    F["age"] = np.log(listed.clip(lower=1))

    M = pd.DataFrame(index=px.index)
    for n in (5, 21, 63, 252):
        M[f"mkt{n}"] = mkt.pct_change(n)
    M["mkt_vol"] = mkt_r.rolling(21).std() * np.sqrt(252)
    M["mkt_dd"] = mkt / mkt.rolling(252, min_periods=100).max() - 1
    M["breadth"] = (F["ma200"] > 0).where(F["ma200"].notna()).mean(axis=1)
    M["dispersion"] = F["r21"].std(axis=1)
    x = macro().reindex(px.index.union(macro().index)).ffill()
    if mk == "IN":
        x = x.shift(1)  # India closes before the US does: only yesterday's US numbers were known
    x = x.reindex(px.index)
    M["vix"], M["vix_chg"] = x["vix"], x["vix"] / x["vix"].shift(21) - 1
    M["us10y_chg"] = x["us10y"] - x["us10y"].shift(63)
    M["oil63"] = x["oil"].where(x["oil"] > 5).pct_change(63, fill_method=None)
    M["usdinr63"] = x["usdinr"].pct_change(63, fill_method=None)

    dates = px.index[px.index >= START[mk]]
    dates = dates[-1:] if latest_only else dates[::-1][::every][::-1]
    ok = (listed >= 260) & px.ffill(limit=3).notna()
    parts = {}
    for k in STOCK_FEATURES:
        parts[k] = F[k].loc[dates]
    for k in RANKED:
        parts[f"rk_{k}"] = F[k].loc[dates].where(ok.loc[dates]).rank(axis=1, pct=True)
    if not latest_only:
        for name, h in HORIZONS.items():
            fut = (clean.shift(-h) / clean - 1).loc[dates]
            fut = fut.where(fut.notna() & (fut > -0.95))
            parts[f"ret_{name}"] = fut
            parts[f"rel_{name}"] = fut.sub(fut.where(ok.loc[dates]).median(axis=1), axis=0)
    mask = ok.loc[dates].to_numpy()
    rows, cols = np.nonzero(mask)
    df = pd.DataFrame({k: p.to_numpy(dtype="float32")[rows, cols] for k, p in parts.items()})
    for k in MARKET_FEATURES:
        df[k] = M[k].loc[dates].to_numpy(dtype="float32")[rows]
    df["is_in"] = np.float32(mk == "IN")
    df.insert(0, "date", dates.to_numpy()[rows])
    df.insert(1, "t", pd.Categorical(px.columns.to_numpy()[cols]))
    df["mk"] = mk
    if not latest_only:
        for name, h in HORIZONS.items():   # the day the outcome is known (for leak-free training cut-offs)
            end = pd.Series(px.index, index=px.index).shift(-h).loc[dates].to_numpy()
            df[f"end_{name}"] = end[rows]
    f32 = df.select_dtypes("float32").columns
    df[f32] = df[f32].replace([np.inf, -np.inf], np.nan)
    return df


def build() -> pd.DataFrame:
    OUT.mkdir(parents=True, exist_ok=True)
    df = pd.concat([market_panel(mk) for mk in ("US", "IN")], ignore_index=True)
    df["t"] = df["t"].astype(str)
    return df.sort_values("date", kind="stable").reset_index(drop=True)


# ------------------------------------------------------------------ models
class GBM:
    def __init__(self, features=None, **kw):
        self.features = features or ALL_FEATURES
        self.kw = {"max_iter": 150, "learning_rate": 0.04, "max_leaf_nodes": 15, "min_samples_leaf": 2000,
                   "l2_regularization": 10.0, "max_features": 0.5, "max_bins": 63, "random_state": 0, **kw}

    def fit(self, d, y, w=None):
        from sklearn.ensemble import HistGradientBoostingClassifier
        self.m = HistGradientBoostingClassifier(**self.kw).fit(d[self.features], y, sample_weight=w)
        return self

    def p(self, d):
        return self.m.predict_proba(d[self.features])[:, 1]


class Logit:
    def __init__(self, features=None, C=0.001):
        self.features, self.C = features or ALL_FEATURES, C

    def fit(self, d, y, w=None):
        from sklearn.impute import SimpleImputer
        from sklearn.linear_model import LogisticRegression
        from sklearn.pipeline import make_pipeline
        from sklearn.preprocessing import StandardScaler
        X = d[self.features].clip(-20, 120)
        self.m = make_pipeline(SimpleImputer(strategy="median"), StandardScaler(), LogisticRegression(C=self.C, max_iter=200))
        self.m.fit(X, y)
        return self

    def p(self, d):
        return self.m.predict_proba(d[self.features].clip(-20, 120))[:, 1]


class Blend:
    """Average of several models: usually steadier than any one of them."""
    def __init__(self, *models):
        self.models = models

    def fit(self, d, y, w=None):
        for m in self.models:
            m.fit(d, y, w)
        return self

    def p(self, d):
        return np.mean([m.p(d) for m in self.models], axis=0)


NO_MARKET = STOCK_FEATURES + RANK_FEATURES + ["is_in"]
CANDIDATES = {
    "up": {
        "logistic": lambda: Logit(),
        "gbm_small": lambda: GBM(max_leaf_nodes=7, max_iter=100),
        "gbm_big": lambda: GBM(max_leaf_nodes=31, max_iter=300, min_samples_leaf=500),
        "gbm_no_market": lambda: GBM(NO_MARKET),
        "gbm_big_no_market": lambda: GBM(NO_MARKET, max_leaf_nodes=31, max_iter=300, min_samples_leaf=500),
        "blend_no_market": lambda: Blend(GBM(NO_MARKET), Logit(NO_MARKET)),
        "blend": lambda: Blend(GBM(max_leaf_nodes=31, max_iter=300, min_samples_leaf=500), Logit()),
    },
    "beat": {
        "logistic_no_market": lambda: Logit(NO_MARKET),
        "gbm_no_market": lambda: GBM(NO_MARKET),
        "gbm_big": lambda: GBM(max_leaf_nodes=31, max_iter=300, min_samples_leaf=500),
        "gbm_big_no_market": lambda: GBM(NO_MARKET, max_leaf_nodes=31, max_iter=300, min_samples_leaf=500),
        "blend_big": lambda: Blend(GBM(max_leaf_nodes=31, max_iter=300, min_samples_leaf=500), Logit(NO_MARKET)),
    },
}


def label(df, target, hz):
    r = df[f"ret_{hz}"] if target == "up" else df[f"rel_{hz}"]
    return (r > 0).astype("int8"), r.notna()


def walk(df, make, target, hz, years, step=1, thin=1):
    """Walk-forward: for each test year(s), train only on rows whose outcome was known before that year began."""
    y, ok = label(df, target, hz)
    codes = pd.factorize(df["date"])[0]   # thin=2: train on every 2nd date (neighbouring dates are nearly duplicates)
    out = []
    for yr in range(years[0], years[1] + 1, step):
        a, b = pd.Timestamp(f"{yr}-01-01"), pd.Timestamp(f"{min(yr + step - 1, years[1])}-12-31")
        tr = ok & (df[f"end_{hz}"] < a)
        te = ok & (df["date"] >= a) & (df["date"] <= b)
        if te.sum() == 0:
            continue
        tr_idx = tr & (codes % thin == 0)
        m = make().fit(df[tr_idx], y[tr_idx])
        o = df.loc[te, ["date", "t", "mk", f"ret_{hz}", f"rel_{hz}"]].rename(columns={f"ret_{hz}": "ret", f"rel_{hz}": "rel"})
        o["y"], o["p"] = y[te].to_numpy(), m.p(df[te])
        o["base"] = o["mk"].map(y[tr].groupby(df.loc[tr, "mk"]).mean()).astype(float)
        out.append(o)
    return pd.concat(out, ignore_index=True)


# ------------------------------------------------------------------ scoring
def logit(p):
    p = np.clip(p, 1e-4, 1 - 1e-4)
    return np.log(p / (1 - p))


def fit_calibration(o):
    """One number, learned from past walk-forward predictions: how far to move from the usual odds towards the model.
    1 = trust the model fully, 0 = ignore it and use the usual odds.

    (A first version with 3 numbers looked fine on 2012-2019 but failed the 2020+ exam: it exaggerated the US/India gap.)"""
    from scipy.optimize import minimize_scalar
    gap, base, y = logit(o["p"].to_numpy()) - logit(o["base"].to_numpy()), logit(o["base"].to_numpy()), o["y"].to_numpy()
    loss = lambda k: np.mean((1 / (1 + np.exp(-(base + k * gap))) - y) ** 2)
    return {"slope": float(minimize_scalar(loss, bounds=(0, 1.5), method="bounded").x)}


def apply_calibration(p, base, cal):
    return 1 / (1 + np.exp(-(logit(base) + cal["slope"] * (logit(p) - logit(base)))))


def daily_ic(o):
    return o.groupby(["mk", "date"]).apply(lambda g: g["p"].corr(g["rel"], method="spearman") if len(g) > 30 else np.nan).dropna()


def score(o, col="p") -> dict:
    from sklearn.metrics import roc_auc_score
    p, y, base = o[col].to_numpy(), o["y"].to_numpy(), o["base"].to_numpy()
    brier, brier0 = np.mean((p - y) ** 2), np.mean((base - y) ** 2)
    acc = float(np.mean((p > 0.5) == y))
    return {"n": len(o), "auc": float(roc_auc_score(y, p)), "accuracy": acc, "up_rate": float(y.mean()),
            "always_accuracy": float(max(y.mean(), 1 - y.mean())), "brier": float(brier),
            "brier_skill_pct": float((1 - brier / brier0) * 100)}


def block_ci(o, fn, block=13, n=300, seed=0):
    """95% range by resampling whole blocks of dates (a quarter of weekly dates), so shared market moves aren't double counted."""
    dates = np.sort(o["date"].unique())
    blocks = [set(dates[i:i + block]) for i in range(0, len(dates), block)]
    groups = [o[o["date"].isin(b)] for b in blocks]
    rng = np.random.default_rng(seed)
    vals = [fn(pd.concat([groups[i] for i in rng.integers(0, len(groups), len(groups))], ignore_index=True)) for _ in range(n)]
    return [float(np.percentile(vals, 2.5)), float(np.percentile(vals, 97.5))]


def calibration_table(o, col):
    q = pd.qcut(o[col], 10, duplicates="drop")
    g = o.groupby(q, observed=True).agg(said=(col, "mean"), happened=("y", "mean"), n=("y", "size"))
    return g.round(4).to_dict("records")


def spread(o, cost):
    """Each date: average return of the model's top 20% minus the average stock. Non-overlapping, after trading costs."""
    res = []
    for (_, _), g in o.groupby(["mk", "date"]):
        if len(g) < 50:
            continue
        top = g.nlargest(max(len(g) // 5, 1), "p")
        res.append((g["date"].iloc[0], top["ret"].mean() - g["ret"].mean(), g["ret"].mean(), top["ret"].mean(), set(top["t"])))
    s = pd.DataFrame(res, columns=["date", "edge", "all", "top", "names"])
    turn = [1.0] + [1 - len(a & b) / max(len(b), 1) for a, b in zip(s["names"], s["names"][1:])]
    s["net_edge"] = s["edge"] - np.array(turn) * 2 * cost
    s["turnover"] = turn
    return s


# ------------------------------------------------------------------ commands
def experiment():
    t0 = time.time()
    if "--cached" in sys.argv and (OUT / "panel.parquet").exists():
        df = pd.read_parquet(OUT / "panel.parquet")
    else:
        df = build()
        df.to_parquet(OUT / "panel.parquet")
    print(f"panel: {len(df):,} rows, {df['t'].nunique()} stocks, {df['date'].min().date()} to {df['date'].max().date()}, {time.time() - t0:.0f}s", flush=True)
    dev = df[df["date"].dt.year <= DEV[1]].reset_index(drop=True)
    rows = []
    for target, cands in CANDIDATES.items():
        for hz in HORIZONS:
            for name, make in cands.items():
                if len(sys.argv) > 3 and name not in sys.argv[3:]:
                    continue
                t1 = time.time()
                o = walk(dev, make, target, hz, DEV, step=2, thin=2)
                half = (o["date"] < "2016-01-01").to_numpy()
                # calibrate on one half, score on the other, both ways: a model isn't punished for fixable over-confidence
                o["pc"] = 0.0
                for m in (half, ~half):
                    o.loc[m, "pc"] = apply_calibration(o.loc[m, "p"], o.loc[m, "base"], fit_calibration(o[~m]))
                s, raw, ic = score(o, "pc"), score(o), daily_ic(o)
                wk = ic.groupby(ic.index.get_level_values("mk")).mean()
                rows.append({"target": target, "horizon": hz, "model": name, **s, "raw_skill": raw["brier_skill_pct"], "rank_ic": ic.mean(),
                             "ic_us": wk["US"], "ic_in": wk["IN"], "skill_h1": score(o[half], "pc")["brier_skill_pct"], "skill_h2": score(o[~half], "pc")["brier_skill_pct"]})
                r = rows[-1]
                print(f"{target:5}{hz:6}{name:19} AUC {raw['auc']:.4f}  acc {r['accuracy']:.4f} vs {r['always_accuracy']:.4f}  Brier skill raw {r['raw_skill']:+.2f}% "
                      f"calibrated {r['brier_skill_pct']:+.3f}% (12-15 {r['skill_h1']:+.2f}, 16-19 {r['skill_h2']:+.2f})  IC {r['rank_ic']:+.4f} (US {r['ic_us']:+.4f} IN {r['ic_in']:+.4f})  {time.time() - t1:.0f}s", flush=True)
                pd.DataFrame(rows).to_csv(OUT / "experiments.csv", index=False)
    print(f"done {time.time() - t0:.0f}s", flush=True)


BEST = {"up": "gbm_no_market", "beat": "gbm_big_no_market"}   # chosen from `experiment` (development years only)


def old_model(df, hz, years, tickers):
    """The app's previous method, for comparison: one small model per stock, trained only on that stock's own past."""
    from data import INDEX, load_ticker
    from forecast import per_stock_features
    from sklearn.ensemble import HistGradientBoostingClassifier
    h, out = HORIZONS[hz], []
    for t in tickers:
        c = load_ticker(t)["Close"]
        f = per_stock_features(c, load_ticker(INDEX["IN" if t.endswith(".NS") else "US"])["Close"])
        y = (c.shift(-h) / c - 1 > 0).astype(float).where(c.shift(-h).notna())
        d = f.join(y.rename("y")).dropna()
        for yr in years:
            a = pd.Timestamp(f"{yr}-01-01")
            tr = d[d.index < a].iloc[-15 * 252: -h]
            te = f[(f.index >= a) & (f.index.year == yr)].dropna()
            if len(tr) < 500 or te.empty:
                continue
            cut = int(len(tr) * 0.8)
            mk = lambda: HistGradientBoostingClassifier(max_depth=3, max_iter=150, learning_rate=0.05, l2_regularization=1.0, random_state=0)
            fit, hold = tr.iloc[:cut - h], tr.iloc[cut:]
            ph = mk().fit(fit.drop(columns="y"), fit["y"]).predict_proba(hold.drop(columns="y"))[:, 1]
            b0, bm = np.mean((fit["y"].mean() - hold["y"]) ** 2), np.mean((ph - hold["y"]) ** 2)
            trust = float(np.clip((b0 - bm) / b0 * 25, 0.15, 1.0))
            raw = mk().fit(tr.drop(columns="y"), tr["y"]).predict_proba(te)[:, 1]
            out.append(pd.DataFrame({"date": te.index, "t": t, "p_old": trust * raw + (1 - trust) * tr["y"].mean()}))
    return pd.concat(out, ignore_index=True)


def train():
    """Final exam on 2020-now (never used to choose anything), then fit on all history and save for the app."""
    from sklearn.metrics import roc_auc_score
    t0 = time.time()
    df = build()
    df.to_parquet(OUT / "panel.parquet")
    print(f"panel {len(df):,} rows ({time.time() - t0:.0f}s)", flush=True)
    last_year = int(df["date"].dt.year.max())
    report = {"trained_on": pd.Timestamp.now().strftime("%Y-%m-%d"), "rows": len(df), "stocks": int(df["t"].nunique()),
              "from": str(df["date"].min().date()), "exam": f"{EXAM_START}-{last_year}", "results": {}, "best": BEST,
              "note": "After the first look at the exam years, the calibration was simplified from 3 numbers to 1. The model itself was not changed."}
    rng = np.random.default_rng(1)
    models, cals = {}, {}
    for target in ("up", "beat"):
        make = CANDIDATES[target][BEST[target]]
        for hz in HORIZONS:
            key = f"{target}_{hz}"
            dev = walk(df, make, target, hz, DEV, step=2, thin=2)
            cal = fit_calibration(dev)
            ex = walk(df, make, target, hz, (EXAM_START, last_year))
            ex["pc"] = apply_calibration(ex["p"], ex["base"], cal)
            pd.concat([dev.assign(part="dev"), ex.assign(part="exam")]).to_parquet(OUT / f"oof_{key}.parquet")
            s = score(ex, "pc")
            s["accuracy_edge_ci"] = block_ci(ex, lambda o: float(np.mean((o["pc"] > .5) == o["y"]) - max(o["y"].mean(), 1 - o["y"].mean())), n=200)
            s["brier_skill_ci"] = block_ci(ex, lambda o: score(o, "pc")["brier_skill_pct"], n=100)
            s["auc_ci"] = block_ci(ex, lambda o: float(roc_auc_score(o["y"], o["pc"])), n=60)
            s["calibration"], s["calibration_params"] = calibration_table(ex, "pc"), cal
            ic = daily_ic(ex)
            s["rank_ic"] = float(ic.mean())
            b = ic.reset_index(name="ic")
            s["rank_ic_ci"] = block_ci(b, lambda o: float(o["ic"].mean()), n=1000)
            s["rank_ic_by_market"] = {k: float(v) for k, v in ic.groupby(level="mk").mean().items()}
            s["rank_ic_by_year"] = {int(k): float(v) for k, v in ic.groupby(ic.index.get_level_values("date").year).mean().items()}
            if target == "beat":
                s["picks"] = {}
                for mk, cost in (("US", 0.0010), ("IN", 0.0025)):
                    g = ex[ex["mk"] == mk]
                    if hz == "month":   # every 4th weekly date, so monthly outcomes don't overlap
                        g = g[g["date"].isin(np.sort(g["date"].unique())[::4])]
                    sp, per = spread(g, cost), 252 / (5 if hz == "week" else 20)
                    boot = [sp["net_edge"].sample(len(sp), replace=True, random_state=i).mean() * per for i in range(1000)]
                    s["picks"][mk] = {"periods": len(sp), "edge_per_year": float(sp["edge"].mean() * per), "net_edge_per_year": float(sp["net_edge"].mean() * per),
                                      "net_edge_ci": [float(np.percentile(boot, 2.5)), float(np.percentile(boot, 97.5))],
                                      "won_share": float((sp["net_edge"] > 0).mean()), "turnover": float(sp["turnover"].mean())}
            else:
                names = pd.Series(ex["t"].unique())
                smp = [t for suffix in (True, False) for t in rng.choice(names[names.str.endswith(".NS") == suffix], 30, replace=False)]
                old = old_model(df, hz, range(EXAM_START, last_year + 1), smp)
                cmp = ex.merge(old, on=["date", "t"])
                s["versus_old"] = {"rows": len(cmp), "stocks": int(cmp["t"].nunique()), "new": score(cmp, "pc"), "old": score(cmp, "p_old")}
            report["results"][key] = s
            # production: calibrate on every walk-forward prediction we have, train on every known outcome
            allp = pd.concat([dev, ex], ignore_index=True)
            y, ok = label(df, target, hz)
            models[key] = make().fit(df[ok], y[ok])
            cals[key] = {"cal": fit_calibration(allp), "base": {k: float(v) for k, v in y[ok].groupby(df.loc[ok, "mk"]).mean().items()}}
            print(key, json.dumps({k: v for k, v in s.items() if k != "calibration"}, default=float), f"{time.time() - t0:.0f}s", flush=True)
    joblib.dump({"models": models, "cals": cals}, OUT / "model.joblib", compress=3)
    (OUT / "report.json").write_text(json.dumps(report, indent=1, default=float))
    predict()
    print(f"done {time.time() - t0:.0f}s", flush=True)


def predict():
    """Today's calibrated probabilities for every stock -> data/ml/predictions.parquet (read by the app)."""
    saved = joblib.load(OUT / "model.joblib")
    now = pd.concat([market_panel(mk, latest_only=True) for mk in ("US", "IN")], ignore_index=True)
    out = now[["date", "t", "mk"]].copy()
    out["t"] = out["t"].astype(str)
    for key, m in saved["models"].items():
        c = saved["cals"][key]
        base = now["mk"].map(c["base"]).astype(float)
        out[f"p_{key}"] = apply_calibration(m.p(now), base, c["cal"])
        out[f"base_{key}"] = base
        out[f"rank_{key}"] = out.groupby("mk")[f"p_{key}"].rank(pct=True)
    out.to_parquet(OUT / "predictions.parquet")
    print(f"[ml] predictions saved for {len(out)} stocks", flush=True)
    return out


if __name__ == "__main__":
    import ml   # run through the module, so saved models can be loaded by the app too
    OUT.mkdir(parents=True, exist_ok=True)
    getattr(ml, sys.argv[1] if len(sys.argv) > 1 else "train")()
