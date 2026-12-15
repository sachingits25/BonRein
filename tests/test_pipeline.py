from datetime import date

import pytest

from bonrein.ib import pipeline as pl, store

TODAY = date(2025, 6, 30)


def deal(name, stage, hist, team="A", **kw):
    return {"name": name, "stage": stage, "history": [{"stage": s, "date": d} for s, d in hist], "team": team, **kw}


def test_stage_durations_and_bottlenecks():
    deals = [
        deal("D1", "Valuation", [("Pitch", "2025-01-01"), ("Mandate", "2025-01-11"), ("Valuation", "2025-02-10")]),
        deal("D2", "Mandate", [("Pitch", "2025-03-01"), ("Mandate", "2025-03-21")]),
    ]
    dur = pl.stage_durations(deals, TODAY)
    done = dur[~dur["current"]].groupby("stage")["days"].mean()
    assert done["Pitch"] == 15 and done["Mandate"] == 30  # (10 + 20)/2 and 30
    st = pl.bottlenecks(deals, 1.25, today=TODAY)
    # D2 has been in Mandate 101 days vs typical 30 -> stuck; D1 in Valuation 140 days with no history -> stuck (> 21 days)
    assert set(st["deal"]) == {"D1", "D2"}


def test_expected_fees():
    f = pl.expected_fees([{"name": "X", "stage": "Negotiation", "size": 1000, "fee_pct": 0.02}, {"name": "Y", "stage": "Lost", "size": 500, "fee_pct": 0.1}])
    assert f["Expected fee"].tolist() == [15.0, 0.0]  # 1000 × 2% × 75%


def test_workload_and_suggestions():
    deals = [deal(f"D{i}", "Pitch", [("Pitch", "2025-06-25")], team="Asha") for i in range(4)] + [deal("Late", "Mandate", [("Mandate", "2025-06-20")], team="Ben", deadline="2025-06-01")]
    tasks = [{"deal": "D0", "name": "t", "owner": "Ben", "due": "2025-06-01", "status": "To do"}]
    wl = pl.workload(deals, tasks, TODAY)
    assert wl.at["Asha", "Active deals"] == 4 and wl.at["Ben", "Overdue tasks"] == 1
    tips = " ".join(pl.suggestions(deals, tasks, today=TODAY))
    assert "Asha is overloaded" in tips and "overdue" in tips and "past its deadline" in tips


def test_stage_hook_records_history():
    d = store.save("deal", {"name": "Hooked", "stage": "Pitch"})
    assert [h["stage"] for h in d["history"]] == ["Pitch"]
    d2 = store.save("deal", {**d, "stage": "Mandate"})
    assert [h["stage"] for h in d2["history"]] == ["Pitch", "Mandate"]
    d3 = store.save("deal", {**d2, "client": "x"})  # no stage change -> no new entry
    assert len(d3["history"]) == 2
    store.delete("deal", d["id"])


def test_templates_and_tool():
    from bonrein.ib.core import REGISTRY
    import bonrein.ib.api  # noqa: F401
    for kind in ("deal", "task"):  # start empty so the sample pipeline is seeded
        for it in store.list_items(kind):
            store.delete(kind, it["id"])
    t = REGISTRY["pipeline"]
    r = t.run(t.inputs({}))
    assert any(b["type"] == "kanban" for b in r.blocks)
    deals = store.list_items("deal")
    assert len(deals) >= len(pl.SAMPLE)
    assert any(tk.get("deal") == pl.SAMPLE[0]["name"] for tk in store.list_items("task"))
    new = {"name": "Project Test", "type": "IPO", "stage": "Pitch", "team": "Zed", "start": "2025-01-01", "deadline": "2025-12-31"}
    r2 = t.run(t.inputs({"deals": deals + [new], "apply_templates": True}))
    assert len([x for x in store.list_items("task") if x.get("deal") == "Project Test"]) == len(pl.TEMPLATES["IPO"])
    assert r2.refill["deals"] and r2.to_excel()
