import numpy as np
import pandas as pd
import pytest

from bonrein.ib import competitors as cp, store


def test_news_tags():
    assert cp.tag_headline("Tata Steel Q2 results beat estimates") == ["Results"]
    assert "Acquisition" in cp.tag_headline("Tata Steel to acquire 26% stake in APL Apollo")
    assert "Rating" in cp.tag_headline("Analyst upgrades Infosys, raises price target")
    assert "Management change" in cp.tag_headline("JSW names new CFO as chief steps down")
    assert "Expansion" in cp.tag_headline("SAIL to expand capacity with new plant")
    assert cp.tag_headline("Markets are calm") == []


def test_period_returns():
    idx = pd.bdate_range("2024-01-01", "2025-06-30")
    close = pd.Series(np.linspace(100, 200, len(idx)), index=idx)
    r = cp.period_returns(close)
    assert r["1Y"] == pytest.approx(close.iloc[-1] / close[close.index <= idx[-1] - pd.Timedelta(days=365)].iloc[-1] - 1)
    assert r["YTD"] == pytest.approx(close.iloc[-1] / close[close.index < "2025-01-01"].iloc[-1] - 1)


def test_alert_rules():
    snap = {"price": 105.0, "change": -0.06, "pe": 30.0, "ev_ebitda": 8.0}
    assert cp.check_alert({"type": "Daily move above %", "threshold": 5}, snap, None)
    assert cp.check_alert({"type": "Daily move above %", "threshold": 7}, snap, None) is None
    assert cp.check_alert({"type": "Price above", "threshold": 100}, snap, None)
    assert cp.check_alert({"type": "Price below", "threshold": 100}, snap, None) is None
    assert cp.check_alert({"type": "P/E above", "threshold": 25}, snap, None)
    assert cp.check_alert({"type": "EV/EBITDA below", "threshold": 10}, snap, None)
    up = pd.Series(np.arange(1, 301, dtype=float))
    assert cp.check_alert({"type": "New 52-week high"}, {}, up)
    assert cp.check_alert({"type": "New 52-week low"}, {}, up) is None


def test_tool_saves_group_alerts_snapshots_once_per_day():
    from bonrein.ib.core import REGISTRY
    import bonrein.ib.api  # noqa: F401
    t = REGISTRY["competitors"]
    rules = [{"ticker": "*", "type": "Price above", "threshold": 1}]
    r = t.run(t.inputs({"tickers": "DEMO, DEMO-A, DEMO-B", "save_as": "My demo group", "alerts": rules}))
    assert "My demo group" in cp.group_names()
    assert any(w.startswith("Alert: ") for w in r.warnings)
    n_ev, n_snap = len(store.list_items("alert_event")), len(store.list_items("snapshot"))
    t.run(t.inputs({"group": "My demo group"}))  # alerts not sent -> rules kept; same day -> no duplicates
    assert len(store.list_items("alert")) == 1
    assert len(store.list_items("alert_event")) == n_ev and len(store.list_items("snapshot")) == n_snap
    t.run(t.inputs({"group": "My demo group", "alerts": []}))  # an empty grid that was sent deletes the rules
    assert store.list_items("alert") == []
