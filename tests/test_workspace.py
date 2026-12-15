from datetime import datetime

import pytest

from bonrein.ib import store, workspace as ws


def _tools():
    from bonrein.ib.core import REGISTRY
    import bonrein.ib.api  # noqa: F401
    return REGISTRY


def test_latest_slot_and_due():
    now = datetime(2025, 6, 18, 9, 0)  # a Wednesday
    assert ws.latest_slot("Daily", "08:30", now) == datetime(2025, 6, 18, 8, 30)
    assert ws.latest_slot("Daily", "10:00", now) == datetime(2025, 6, 17, 10, 0)
    assert ws.latest_slot("Weekly (Monday)", "08:00", now) == datetime(2025, 6, 16, 8, 0)
    assert ws.latest_slot("Monthly (1st)", "08:00", now) == datetime(2025, 6, 1, 8, 0)
    assert ws.latest_slot("Weekdays", "08:00", datetime(2025, 6, 22, 9, 0)) == datetime(2025, 6, 20, 8, 0)  # Sunday → Friday
    sch = {"tool": "tearsheet", "frequency": "Daily", "time": "08:30", "created_at": "2025-06-10T00:00:00"}
    assert ws.is_due(sch, now)
    assert not ws.is_due({**sch, "last_run": "2025-06-18T08:31:00"}, now)
    assert ws.is_due({**sch, "last_run": "2025-06-17T08:31:00"}, now)
    assert not ws.is_due({**sch, "active": False}, now)
    assert not ws.is_due({**sch, "created_at": "2025-06-18T08:45:00"}, now)  # created after today's slot


def test_recommendation_rules():
    assert ws.recommendation(0.2) == "Buy" and ws.recommendation(0.05) == "Hold" and ws.recommendation(-0.2) == "Sell"
    assert ws.recommendation(None) == "Not rated"


def test_scheduler_produces_file(tmp_path):
    _tools()
    for it in store.list_items("schedule"):
        store.delete("schedule", it["id"])
    store.save("schedule", {"name": "Demo sheet", "tool": "tearsheet", "ticker": "DEMO", "format": "pdf", "frequency": "Daily", "time": "00:00"})
    made = ws.run_due(folder=tmp_path, force=True)
    assert len(made) == 1 and (tmp_path / made[0]).read_bytes()[:4] == b"%PDF"
    assert store.list_items("schedule")[0]["last_file"] == made[0]
    assert ws.run_due(now=datetime.now(), folder=tmp_path) == []  # just ran → not due again


def test_scenarios_compare():
    R = _tools()
    for it in store.list_items("scenario"):
        store.delete("scenario", it["id"])
    store.save("scenario", {"tool": "bond", "name": "Low yield", "inputs": {"ytm": 0.05, "years": 5}})
    store.save("scenario", {"tool": "bond", "name": "High yield", "inputs": {"ytm": 0.09, "years": 5}})
    r = R["scenarios"].run(R["scenarios"].inputs({"tool": "bond"}))
    comp = r.tables[0].df
    assert list(comp.columns) == ["Low yield", "High yield"] and comp.loc["Clean price", "Low yield"] > comp.loc["Clean price", "High yield"]
    assert "ytm" in r.tables[1].df.index
    keep = [s for s in r.refill["scenarios"] if s["name"] == "Low yield"]
    R["scenarios"].run(R["scenarios"].inputs({"tool": "bond", "scenarios": keep}))
    assert [s["name"] for s in store.list_items("scenario", {"tool": "bond"})] == ["Low yield"]


def test_profiles_single_active():
    R = _tools()
    t = R["profiles"]
    t.run(t.inputs({"profiles": [{"name": "A", "active": True}, {"name": "B", "banker": "Priya", "active": True}]}))
    assert ws.active_profile()["name"] == "B"
    assert store.list_items("profile") == [] or all("key" in p for p in store.list_items("profile"))  # settings untouched


def test_calendar_holders_note_demo():
    R = _tools()
    c = R["calendar"].run(R["calendar"].inputs({"tickers": "DEMO, DEMO-A", "days": 90}))
    assert c.tables[0].df["Next earnings"].notna().all()
    h = R["holders"].run(R["holders"].inputs({"ticker": "DEMO", "pattern": [{"category": "Promoters", "percent": 0.5}, {"category": "Public", "percent": 0.5}]}))
    assert h.charts and h.metrics
    n = R["note"].run(R["note"].inputs({"ticker": "DEMO", "author": "Test"}))
    assert n.metrics[0]["value"] in ("Buy", "Hold", "Sell", "Not rated") and n.data["pdf"][:4] == b"%PDF"
