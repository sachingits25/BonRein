"""Leak checks for the forecast model: features never use the future, training never sees test outcomes,
scalers and calibrators learn from training rows only, and validation experiments never load 2020+ data."""
import numpy as np
import pandas as pd
import pytest

from quant import evaluate as ev
from quant import models as M
from quant import panel as P


def synthetic(n_days=900, n_stocks=40, seed=0):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2010-01-01", periods=n_days)
    r = rng.normal(0.0003, 0.02, (n_days, n_stocks))
    px = pd.DataFrame(100 * np.exp(r.cumsum(0)), index=idx, columns=[f"S{i}" for i in range(n_stocks)])
    px.iloc[:200, :5] = np.nan                      # some stocks list later
    vol = pd.DataFrame(rng.integers(1e5, 1e6, (n_days, n_stocks)).astype(float), index=idx, columns=px.columns)
    return px, vol


def test_features_do_not_change_when_the_future_is_removed():
    px, vol = synthetic()
    T = px.index[700]
    F_full, M_full, _, _ = P.features(px, vol)
    F_cut, M_cut, _, _ = P.features(px.loc[:T], vol.loc[:T])
    for k in F_cut:
        a, b = F_full[k].loc[:T], F_cut[k]
        assert np.allclose(a.to_numpy(float), b.to_numpy(float), equal_nan=True, rtol=1e-9, atol=1e-12), k
    for k in M_cut:
        assert np.allclose(M_full[k].loc[:T].to_numpy(float), M_cut[k].to_numpy(float), equal_nan=True), k


def test_ranks_and_rows_at_a_date_ignore_later_prices():
    px, vol = synthetic()
    T = px.index[700]
    full = P.assemble(px, vol, "US", every=1, start=str(T.date()))
    cut = P.assemble(px.loc[:T], vol.loc[:T], "US", every=1, start=str(T.date()))
    a = full[full["date"] == T].set_index("t").sort_index()
    b = cut[cut["date"] == T].set_index("t").sort_index()
    feats = [c for c in b.columns if not c.startswith(("y", "end")) and c not in ("date", "mk")]
    pd.testing.assert_frame_equal(a[feats], b[feats], check_dtype=False)


def test_targets_are_the_future_log_return():
    px, vol = synthetic()
    d = P.assemble(px, vol, "US", every=1, start="2012-01-01")
    row = d.dropna(subset=["y20"]).iloc[123]
    i = px.index.get_loc(row["date"])
    expect = np.log(px[row["t"]].iloc[i + 20] / px[row["t"]].iloc[i])
    assert row["y20"] == pytest.approx(expect, rel=1e-5)
    assert row["end20"] == px.index[i + 20]


def small_panel():
    px, vol = synthetic(n_days=2400, n_stocks=30)
    return P.assemble(px, vol, "US", every=2, start="2011-01-01")


@pytest.mark.parametrize("h", P.HORIZONS)
def test_walk_forward_has_a_gap_and_no_overlap(h):
    df = small_panel()
    for f in ev.folds([(2015, 2015), (2016, 2017)]):
        tr, te = ev.split(df, df, f, h)
        assert len(tr) and len(te)
        assert tr[f"end{h}"].max() < f.test_start - pd.Timedelta(days=ev.GAP_DAYS)
        assert te["date"].min() >= f.test_start and te["date"].max() <= f.test_end
        assert tr["date"].max() < te["date"].min()


class Spy:
    seen: list = []

    def fit(self, df, h):
        Spy.seen.append((df["date"].max(), df[f"end{h}"].max()))
        return self

    def proba(self, df):
        return np.full(len(df), 0.5)


def test_models_only_ever_fit_on_training_rows():
    df = small_panel()
    Spy.seen = []
    ev.run(df, df, [(2015, 2015), (2016, 2016)], 5, direction=Spy)
    starts = [pd.Timestamp("2015-01-01"), pd.Timestamp("2016-01-01")]
    for (dmax, emax), s in zip(Spy.seen, starts):
        assert emax < s - pd.Timedelta(days=ev.GAP_DAYS)


def test_scaler_and_calibration_learn_from_training_only():
    df = small_panel()
    tr = df[df["end5"] < "2015-01-01"].dropna(subset=["y5"])
    te = df[df["date"] >= "2016-01-01"].copy()
    m1 = M.Logistic("small").fit(tr, 5)
    p1 = m1.proba(te)
    te2 = te.copy()
    te2["y5"] = -te2["y5"]                           # flip every test outcome: predictions must not move
    p2 = M.Logistic("small").fit(tr, 5).proba(te2)
    assert np.allclose(p1, p2)
    sc = m1.m.named_steps["standardscaler"]
    X = tr.loc[M.holdout_split(tr, 5)[0].index, M.SETS["small"]].clip(-50, 150).astype("float64")
    assert np.allclose(sc.mean_, X.fillna(X.median()).mean().to_numpy(), atol=1e-6)


def test_holdout_split_is_in_time_order_with_a_gap():
    df = small_panel().dropna(subset=["y20"])
    fit, hold = M.holdout_split(df, 20)
    assert fit["end20"].max() < hold["date"].min()


def test_experiments_never_load_2020_or_later(monkeypatch):
    import quant.__main__ as Q
    df = small_panel()
    df["date"] = df["date"] + pd.DateOffset(years=4)   # move the synthetic panel to 2015-2024
    for h in P.HORIZONS:
        df[f"end{h}"] = df[f"end{h}"] + pd.DateOffset(years=4)
    monkeypatch.setattr(Q, "dev_panel", lambda: df)
    monkeypatch.setattr(Q.ev, "log_experiment", lambda row: None)
    Spy.seen = []
    monkeypatch.setitem(Q.EXPERIMENTS, "SPY", ("dir", Spy, "spy"))
    Q.cmd_experiments(["SPY"])
    assert Spy.seen and max(d for d, _ in Spy.seen) < pd.Timestamp("2020-01-01")
