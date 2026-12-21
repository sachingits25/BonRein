"""Model-accuracy round: the up-chance says what it really meant on the sealed test (reported, never tuned on)."""
import numpy as np
import pandas as pd

from src import forecast_view as fv
from quant.production import calibration


def test_calibration_groups_and_rates():
    rng = np.random.default_rng(0)
    p = rng.uniform(0.4, 0.6, 20000)
    y = np.where(rng.uniform(size=p.size) < p - 0.03, 0.01, -0.01)     # a model 3 points too hopeful
    cal = calibration(pd.DataFrame({"p": p, "y": y}))
    assert len(cal) == 10 and sum(c["n"] for c in cal) == 20000
    assert all(c["lo"] <= c["said"] <= c["hi"] for c in cal)
    gap = np.mean([c["said"] - c["rose"] for c in cal])
    assert 0.02 < gap < 0.04
    assert calibration(pd.DataFrame({"p": p[:100], "y": y[:100]})) == []      # too few to say anything


def test_calibrated_lookup_and_sentence():
    cal = [{"lo": 0.40, "hi": 0.50, "said": 0.47, "rose": 0.45, "n": 9}, {"lo": 0.50, "hi": 0.60, "said": 0.55, "rose": 0.51, "n": 9}]
    assert fv._calibrated(cal, 0.30) is None and fv._calibrated(cal, 0.9) is None      # no evidence outside the tested range
    assert fv._calibrated(cal, 0.52)["rose"] == 0.51 and fv._calibrated([], 0.5) is None
    rec = {"right_per_100": 51, "best_rule_per_100": 51, "beats_best_rule": False, "range80_holds_pct": 80, "calibration": cal}
    s = fv.sentences("X", 5, "2026-12-28", 0.55, 0.53, 90, 100, 110, 100, "₹", 0.02, [], rec, "IN")
    assert "really rose 51 times in 100" in s["sure"] and "too hopeful" in s["sure"]
    s = fv.sentences("X", 5, "2026-12-28", 0.70, 0.53, 90, 100, 110, 100, "₹", 0.02, [], rec, "IN")
    assert "never gave a chance this high" in s["sure"] and "really rose" not in s["sure"]
    s = fv.sentences("X", 5, "2026-12-28", 0.55, 0.53, 90, 100, 110, 100, "₹", 0.02, [], {**rec, "calibration": []}, "IN")
    assert "really rose" not in s["sure"]
