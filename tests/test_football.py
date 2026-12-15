import pytest


def test_football_demo_all_methods():
    from bonrein.ib.core import REGISTRY
    import bonrein.ib.api  # noqa: F401
    t = REGISTRY["football"]
    r = t.run(t.inputs({"ticker": "DEMO", "manual": [{"label": "Sum of the parts", "low": 40, "high": 60}]}))
    labels = [row["label"] for row in r.data["rows"]]
    assert "52-week trading range" in labels and "Analyst price targets" in labels and "Sum of the parts" in labels
    assert any(lab.startswith("DCF") for lab in labels) and any(lab.startswith("LBO") for lab in labels)
    assert any("comps" in lab.lower() for lab in labels) and any("Precedent" in lab for lab in labels)
    for row in r.data["rows"]:
        assert row["low"] <= row["high"] or row["label"].startswith("LBO")
    assert r.charts and r.to_excel()


def test_manual_range_overrides_method():
    from bonrein.ib.core import REGISTRY
    t = REGISTRY["football"]
    r = t.run(t.inputs({"ticker": "DEMO", **{f"use_{k}": False for k in ("comps", "precedents", "dcf", "lbo")},
                        "manual": [{"label": "52-week trading range", "low": 1, "high": 2}]}))
    row = [x for x in r.data["rows"] if x["label"] == "52-week trading range"]
    assert len(row) == 1 and row[0]["high"] == 2


def test_negative_ranges_left_off(monkeypatch):
    from bonrein.ib import football as fb
    from bonrein.ib.core import REGISTRY
    monkeypatch.setattr(fb, "collect_ranges", lambda t, use: ([{"label": "DCF", "low": -40, "high": -20, "mid": -30},
                                                               {"label": "Comps", "low": 90, "high": 120, "mid": 100}], []))
    r = REGISTRY["football"].run(REGISTRY["football"].inputs({"ticker": "DEMO"}))
    assert [x["label"] for x in r.data["rows"]] == ["Comps"] and any("negative" in w for w in r.warnings)
