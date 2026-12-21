"""Missing-tests round: quant/production.py builds the forecast card's track record, its "when it said X it rose Y
times in 100" line and its "3 strongest reasons", and had no test (25% covered, only by import)."""
import json

import numpy as np
import pandas as pd
import pytest

from quant import production as P


# ------------------------------------------------------------------ calibration: "when it said X, it rose Y in 100"
def test_calibration_recovers_a_known_truth():
    """Chances drawn 0.3-0.7 and outcomes drawn with exactly those chances: every group's real rise rate must match
    what was said (within sampling noise), groups must be equal-sized, ordered and not overlap."""
    rng = np.random.default_rng(0)
    p = rng.uniform(0.3, 0.7, 60_000)
    y = (rng.uniform(size=p.size) < p).astype(float) * 2 - 1      # +1 rose, -1 fell
    out = P.calibration(pd.DataFrame({"p": p, "y": y}))
    assert len(out) == 10
    assert {g["n"] for g in out} == {6000}
    for a, b in zip(out, out[1:]):
        assert a["hi"] <= b["lo"] and a["said"] < b["said"]
    for g in out:
        assert g["rose"] == pytest.approx(g["said"], abs=0.025)    # 4 standard errors at n=6000


def test_calibration_shows_a_too_hopeful_model():
    """The real finding: a model that says 55 when the truth is 52 must be reported as too hopeful in every group."""
    rng = np.random.default_rng(1)
    truth = rng.uniform(0.45, 0.6, 50_000)
    y = (rng.uniform(size=truth.size) < truth).astype(float)
    out = P.calibration(pd.DataFrame({"p": truth + 0.03, "y": y}))
    assert all(g["rose"] < g["said"] for g in out)


def test_calibration_refuses_thin_data_and_skips_missing():
    assert P.calibration(pd.DataFrame({"p": [0.5] * 4999, "y": [1.0] * 4999})) == []
    rng = np.random.default_rng(2)
    df = pd.DataFrame({"p": rng.uniform(size=6000), "y": rng.choice([-1.0, 1.0], 6000)})
    df.loc[:1000, "y"] = np.nan                                     # 1,001 outcomes not known yet: 4,999 left
    assert P.calibration(df) == []                                  # below the 500-per-group floor
    df.loc[1000, "y"] = 1.0                                         # 5,000 known: exactly the floor
    out = P.calibration(df)
    assert len(out) == 10 and sum(g["n"] for g in out) == 5000      # unknown outcomes never counted


# ------------------------------------------------------------------ track record: "has not beaten a simple rule"
def _final_test(acc, always_up, last_week):
    h = {"sealed_2020_2026": {
        "direction": {"accuracy": acc, "brier_skill_pct": -0.1, "n": 1000},
        "baselines": {"always_up": always_up, "last_week": last_week},
        "ranges": {"coverage80": 0.7964, "median_miss_pct": 3.7, "no_change_miss_pct": 3.7},
        "by_market": {"AU": {}, "BR": {}}}}
    return {"horizons": {"5": h}}


@pytest.mark.parametrize("acc, up, lw, beats, best", [
    (0.512, 0.511, 0.49, False, 51.1),   # 0.1 point ahead is noise, not a win
    (0.517, 0.511, 0.49, True, 51.1),    # 0.6 point ahead counts
    (0.530, 0.511, 0.528, False, 52.8),  # the best rule is the better of the two, here "last week"
    (0.480, 0.511, 0.49, False, 51.1),
])
def test_track_record_compares_with_the_best_simple_rule(tmp_path, monkeypatch, acc, up, lw, beats, best):
    monkeypatch.setattr(P, "OUT", tmp_path)
    (tmp_path / "final_test.json").write_text(json.dumps(_final_test(acc, up, lw)))
    tr = P._track_record()["5"]
    assert tr["beats_best_rule"] is beats
    assert tr["best_rule_per_100"] == best
    assert tr["right_per_100"] == round(acc * 100, 1)
    assert tr["range80_holds_pct"] == 79.6 and tr["markets"] == 2 and tr["period"] == "2020-2026"
    assert "calibration" not in tr                                   # no per-forecast file, no invented table


def test_track_record_is_empty_without_a_final_test(tmp_path, monkeypatch):
    monkeypatch.setattr(P, "OUT", tmp_path)
    assert P._track_record() == {}


def test_refresh_meta_rewrites_only_the_track_record(tmp_path, monkeypatch):
    monkeypatch.setattr(P, "OUT", tmp_path)
    (tmp_path / "final_test.json").write_text(json.dumps(_final_test(0.51, 0.511, 0.49)))
    (tmp_path / "forecast_meta.json").write_text(json.dumps({"trained": "2026-12-21 10:00", "stocks": 2654,
                                                              "track_record": {"5": {"right_per_100": 99}}}))
    P.refresh_meta()
    meta = json.loads((tmp_path / "forecast_meta.json").read_text())
    assert meta["trained"] == "2026-12-21 10:00" and meta["stocks"] == 2654
    assert meta["track_record"]["5"]["right_per_100"] == 51.0


# ------------------------------------------------------------------ reasons: the 3 strongest, in plain words
@pytest.fixture(scope="module")
def direction_model():
    """A small tree model where last week's move (r5) decides the outcome and the other two features are noise."""
    import lightgbm as lgb
    rng = np.random.default_rng(3)
    n = 6000
    X = pd.DataFrame({"r5": rng.normal(0, 0.05, n), "vol20": rng.uniform(0.1, 0.6, n), "ma200": rng.normal(0, 0.1, n)})
    y = (X["r5"] + rng.normal(0, 0.01, n)) > 0
    m = lgb.LGBMClassifier(n_estimators=60, learning_rate=0.1, num_leaves=8, verbose=-1, random_state=0).fit(X, y)

    class Model:                         # the shape production expects: .m (fitted LightGBM) and .features
        features = list(X.columns)
    model = Model()
    model.m = m
    return model, X


def test_reasons_name_the_feature_that_really_drives_it(direction_model):
    model, X = direction_model
    rows = pd.concat([X.iloc[:40], pd.DataFrame({"r5": [0.15, -0.15], "vol20": [0.3, 0.3], "ma200": [0.0, 0.0]})],
                     ignore_index=True)
    out = P.reasons(model, rows)
    assert len(out) == len(rows) and all(len(r) == 3 for r in out)
    up, down = out[-2][0], out[-1][0]
    assert up["feature"] == down["feature"] == "r5"
    assert up["toward"] == "up" and up["words"] == "rose over the past week"
    assert down["toward"] == "down" and down["words"] == "fell over the past week"
    for r in out:                                         # strongest first
        pushes = [abs(i["push"]) for i in r]
        assert pushes == sorted(pushes, reverse=True)


def test_reasons_add_up_to_the_models_own_answer(direction_model):
    """The pushes are the model's exact decomposition (log-odds), not a story told after the fact."""
    model, X = direction_model
    rows = X.iloc[:25]
    contrib = model.m.booster_.predict(rows, pred_contrib=True)
    raw = model.m.booster_.predict(rows, raw_score=True)
    np.testing.assert_allclose(contrib.sum(axis=1), raw, atol=1e-9)
    full = P.reasons(model, rows, k=3)                    # all 3 features: pushes + bias = raw score
    bias = contrib[:, -1]
    np.testing.assert_allclose([sum(i["push"] for i in r) for r in full] + bias, raw, atol=1e-9)


def test_reasons_are_shrunk_with_the_model_and_empty_without_trees(direction_model):
    model, X = direction_model
    rows = X.iloc[:5]

    class Shrunk:                        # production's shrink-toward-base-rate wrapper: .inner and .k
        inner, k = model, 0.4
    plain, shrunk = P.reasons(model, rows), P.reasons(Shrunk(), rows)
    for a, b in zip(plain, shrunk):
        assert [i["feature"] for i in a] == [i["feature"] for i in b]
        np.testing.assert_allclose([i["push"] * 0.4 for i in a], [i["push"] for i in b])

    class NoTrees:
        pass
    assert P.reasons(NoTrees(), rows) == [[], [], [], [], []]
    assert P.reasons(model, rows.iloc[:0]) == []


def test_every_feature_the_models_use_has_plain_words():
    """A reason must never show a raw code like 'rk_vol60 high' to the user."""
    from quant.models import SETS
    used = {f for s in SETS.values() for f in s}
    assert used <= set(P.WORDS), sorted(used - set(P.WORDS))


def test_direction_words_follow_the_sign_not_the_median_stock(direction_model):
    """A stock up 0.5% last week while the median stock is up 3% must still read 'rose over the past week'.
    Comparing with the median made 134 of 6,433 real reasons contradict their own number (2.1%)."""
    model, X = direction_model
    rows = pd.DataFrame({"r5": np.r_[np.full(40, 0.03), 0.005, -0.004], "vol20": 0.3, "ma200": 0.0})
    out = P.reasons(model, rows)
    by = {i["feature"]: i for i in out[-2]}
    assert by["r5"]["words"] == "rose over the past week"          # 0.5%: above zero, below the median
    by = {i["feature"]: i for i in out[-1]}
    assert by["r5"]["words"] == "fell over the past week"
    for r in out:
        for i in r:
            if i["feature"] in P.SPLIT and i["value"] is not None:
                assert (i["words"] == P.WORDS[i["feature"]][0]) == (i["value"] >= P.SPLIT[i["feature"]])


def test_level_words_still_compare_with_the_market(direction_model):
    """'Swinging a lot' has no natural zero, so it stays relative to the other stocks."""
    model, X = direction_model
    rows = X.iloc[:200].copy()
    out = P.reasons(model, rows, k=3)
    med = float(np.nanmedian(rows["vol20"]))
    for r in out:
        for i in r:
            if i["feature"] == "vol20":
                assert (i["words"] == P.WORDS["vol20"][0]) == (i["value"] >= med)


def test_missing_value_is_said_not_guessed(direction_model):
    model, X = direction_model
    rows = pd.DataFrame({"r5": [np.nan] * 3, "vol20": [0.3] * 3, "ma200": [0.0] * 3})
    words = {i["feature"]: i["words"] for i in P.reasons(model, rows)[0]}
    assert words["r5"] == "no recent data for this measure"


def test_todays_saved_forecasts_have_plain_honest_reasons():
    """On the real saved forecasts (skipped if the model has not been trained on this machine)."""
    f = P.OUT / "forecast_today.parquet"
    if not f.exists():
        pytest.skip("no trained forecasts")
    df = pd.read_parquet(f)
    bad = []
    for h in (1, 5, 20):
        for s in df[f"why{h}"]:
            for i in json.loads(s):
                hi_lo = P.WORDS.get(i["feature"])
                if hi_lo is None or (i["value"] is not None and i["words"] not in hi_lo):
                    bad.append(i)
                elif i["feature"] in P.SPLIT and i["value"] is not None:
                    if (i["words"] == hi_lo[0]) != (i["value"] >= P.SPLIT[i["feature"]]):
                        bad.append(i)
    assert bad == [], bad[:5]
