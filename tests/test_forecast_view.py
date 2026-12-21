"""Forecast screen data: explanation order, numbers that match the model output, honesty, no buy/sell advice."""
import json
import math
import re

import pandas as pd
import pytest

from src import forecast_view as FV


@pytest.fixture
def fake(tmp_path, monkeypatch):
    sigma = 0.02
    row = {"t": "ABC.NS", "mk": "IN", "date": pd.Timestamp("2026-12-18"), "close": 1000.0, "sigma": sigma}
    for h in (1, 5, 20):
        s = sigma * math.sqrt(h)
        row.update({f"p{h}": 0.53, f"base{h}": 0.52, f"q10_{h}": -1.28 * s, f"q50_{h}": 0.001 * h, f"q90_{h}": 1.30 * s,
                    f"why{h}": json.dumps([{"feature": "r5", "value": 0.03, "push": 0.02, "toward": "up", "words": "rose over the past week"},
                                           {"feature": "vol20", "value": 0.4, "push": -0.01, "toward": "down", "words": "swinging a lot this month"},
                                           {"feature": "dd250", "value": -0.1, "push": 0.005, "toward": "up", "words": "near its 1-year high"}])})
    pd.DataFrame([row]).to_parquet(tmp_path / "forecast_today.parquet")
    rec = {str(h): {"right_per_100": 51.0, "always_up_per_100": 51.0, "last_week_per_100": 49.7, "best_rule_per_100": 51.0,
                    "beats_best_rule": False, "range80_holds_pct": 79.1, "markets": 21, "period": "2020-2026"} for h in (1, 5, 20)}
    (tmp_path / "forecast_meta.json").write_text(json.dumps({"trained": "x", "chosen": {}, "track_record": rec}))
    monkeypatch.setattr(FV, "Q", tmp_path)
    FV._load.cache_clear()
    return tmp_path


def test_numbers_come_from_the_model(fake):
    f = FV.build("ABC.NS", "ABC Ltd")
    h5 = f["horizons"]["5"]
    assert h5["low"] == pytest.approx(1000 * math.exp(-1.28 * 0.02 * math.sqrt(5)))
    assert h5["high"] == pytest.approx(1000 * math.exp(1.30 * 0.02 * math.sqrt(5)))
    # the daily path passes exactly through the model horizons
    for h in (1, 5, 20):
        d = f["days"][h - 1]
        assert d["model_horizon"] and d["low"] == pytest.approx(f["horizons"][str(h)]["low"]) and d["high"] == pytest.approx(f["horizons"][str(h)]["high"])
    # the range widens day by day
    widths = [d["high"] - d["low"] for d in f["days"]]
    assert all(b > a for a, b in zip(widths, widths[1:]))
    assert len(f["days"]) == 20 and f["days"][0]["date"] == "2026-12-21"     # next business day after a Friday
    dates = [d["date"] for d in f["days"]]
    assert "2026-12-25" not in dates                                         # Christmas: Indian exchanges shut


def test_explanation_order_and_words(fake):
    s = FV.build("ABC.NS", "ABC Ltd")["horizons"]["5"]["sentences"]
    assert list(s)[:6] == ["range", "sure", "money", "reasons", "wrong", "record"]
    assert "53 in 100" in s["sure"] and "coin toss" in s["sure"]
    assert "₹10,000" in s["money"] and "Rs " not in s["money"]
    assert "rose over the past week" in s["reasons"]
    assert "does not beat" in s["record"] and "Trust the range" in s["honest"]


def test_never_says_buy_or_sell(fake):
    f = FV.build("ABC.NS")
    text = json.dumps(f).lower()
    assert not re.search(r"\b(buy|sell|invest now|recommend)\b", text)


def test_unknown_ticker_and_missing_files(fake, tmp_path, monkeypatch):
    with pytest.raises(KeyError):
        FV.build("../../secrets")
    monkeypatch.setattr(FV, "Q", tmp_path / "nothing")
    with pytest.raises(FileNotFoundError):
        FV.build("ABC.NS")


@pytest.mark.parametrize("p,word", [(0.51, "coin toss"), (0.45, "slight lean"), (0.62, "a lean"), (0.80, "strong lean")])
def test_sureness_words(p, word):
    assert word in FV.sureness(p)


def test_rounding_matches_the_browser():
    # half up, like JavaScript's toLocaleString: 1178.5 -> 1,179 (Python's default would give 1,178)
    assert FV._money(1178.5, "₹") == "₹1,179" and FV._money(2.345, "$") == "$2.35"
