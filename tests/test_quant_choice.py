"""Missing-tests pass 2: the rule that picks the forecast models (quant/report.py choose) had no test.
It must choose on validation scores only: best Brier skill for direction; for ranges, lowest pinball loss among
models whose 80% range held 75-85% in every validation fold."""
import json
from pathlib import Path

import pandas as pd

from quant.report import choose

ROOT = Path(__file__).resolve().parents[1]


def _rows():
    fold = lambda a, b, c: json.dumps({"2014": a, "2016": b, "2018": c})   # noqa: E731
    return pd.DataFrame([
        {"experiment": "D1", "kind": "dir", "horizon": 5, "brier_skill_pct": 0.10},
        {"experiment": "D2", "kind": "dir", "horizon": 5, "brier_skill_pct": 0.30},
        {"experiment": "D2", "kind": "dir", "horizon": 5, "brier_skill_pct": -0.05},   # a rerun: the last row counts
        {"experiment": "D3", "kind": "dir", "horizon": 5, "brier_skill_pct": 0.20},
        # lowest pinball, but one fold covers only 72%: not allowed
        {"experiment": "Q1", "kind": "q", "horizon": 5, "pinball_pct": 0.90, "coverage80": 0.79, "cov_by_fold": fold(.72, .80, .85)},
        {"experiment": "Q2", "kind": "q", "horizon": 5, "pinball_pct": 1.00, "coverage80": 0.80, "cov_by_fold": fold(.78, .80, .82)},
        {"experiment": "Q3", "kind": "q", "horizon": 5, "pinball_pct": 1.10, "coverage80": 0.80, "cov_by_fold": fold(.79, .80, .81)},
    ])


def test_direction_by_brier_skill_using_the_latest_run():
    ch = choose(_rows())["5"]
    assert ch["direction"] == "D3"                     # D2's 0.30 was superseded by its rerun (-0.05)
    assert ch["direction_beats_baseline"] is True


def test_ranges_must_hold_in_every_fold_before_pinball_counts():
    ch = choose(_rows())["5"]
    assert ch["ranges"] == "Q2" and ch["range_coverage"] == 0.80


def test_no_qualifying_range_falls_back_to_best_pinball_and_losing_direction_is_admitted():
    df = _rows()
    df = df[df.experiment.isin(["D1", "Q1"])].assign(brier_skill_pct=lambda d: d.brier_skill_pct.where(d.kind != "dir", -0.2))
    ch = choose(df)["5"]
    assert ch["ranges"] == "Q1" and ch["direction_beats_baseline"] is False


def test_committed_choice_is_what_the_rule_gives_on_the_logged_experiments():
    df = pd.read_csv(ROOT / "data" / "quant" / "experiments.csv")
    chosen = json.loads((ROOT / "data" / "quant" / "chosen.json").read_text())
    got = choose(df)
    for h, c in chosen.items():
        assert (got[h]["direction"], got[h]["ranges"]) == (c["direction"], c["ranges"]), h
