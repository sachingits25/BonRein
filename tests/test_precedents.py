import pandas as pd
import pytest

from bonrein.ib import precedents as pr, store


def deals():
    return pd.DataFrame([
        {"date": "2020-01-01", "target": "A", "sector": "Tech", "deal_type": "Merger", "ev": 1000, "revenue": 200, "ebitda": 100, "premium": 0.3, "sample": False},
        {"date": "2022-01-01", "target": "B", "sector": "Tech", "deal_type": "Merger", "ev": 600, "revenue": 300, "ebitda": 50, "premium": 0.2, "sample": True},
        {"date": "2024-01-01", "target": "C", "sector": "Steel", "deal_type": "Other", "ev": 500, "revenue": 500, "ebitda": -10, "premium": None, "sample": False},
    ])


def test_deal_multiples():
    d = pr.deal_multiples(deals())
    assert d["EV/Revenue"].tolist() == [5.0, 2.0, 1.0]
    assert d["EV/EBITDA"].iloc[0] == 10 and d["EV/EBITDA"].iloc[1] == 12 and pd.isna(d["EV/EBITDA"].iloc[2])  # negative EBITDA -> no multiple


def test_filters():
    d = pr.deal_multiples(deals())
    assert pr.filter_deals(d, sector="tech")["target"].tolist() == ["A", "B"]
    assert pr.filter_deals(d, date_from="2021-01-01")["target"].tolist() == ["B", "C"]
    assert pr.filter_deals(d, min_ev=550)["target"].tolist() == ["A", "B"]
    assert pr.filter_deals(d, include_sample=False)["target"].tolist() == ["A", "C"]
    assert pr.filter_deals(d, deal_type="Other")["target"].tolist() == ["C"]


def test_import_deals(tmp_path):
    p = tmp_path / "d.csv"
    p.write_text("Announced,Target,Buyer,Industry,Deal Value,Sales,EBITDA,Premium\n2023-05-01,Foo,Bar,Tech,\"1,000\",250,80,25\n", encoding="utf-8")
    rows = pr.import_deals(p)
    assert rows == [{"date": "2023-05-01", "target": "Foo", "acquirer": "Bar", "sector": "Tech", "ev": 1000, "revenue": 250, "ebitda": 80,
                     "premium": 0.25, "sample": False}]


def test_tool_runs_with_sample_and_seeds_once():
    from bonrein.ib.core import REGISTRY
    import bonrein.ib.api  # noqa: F401
    t = REGISTRY["precedents"]
    r = t.run(t.inputs({"ticker": "DEMO", "sector": ""}))
    n = len(store.list_items("precedent"))
    assert n >= len(pr.SAMPLE_DEALS)
    t.run(t.inputs({"ticker": "DEMO", "sector": ""}))
    assert len(store.list_items("precedent")) == n  # samples not added twice
    assert any("SAMPLE" in w for w in r.warnings)
    assert r.data["football"]["mid"] > 0 and r.refill["deals"]
    # implied EV/EBITDA per share = (median multiple × EBITDA − net debt) / shares
    imp = r.tables[1].df.set_index("Method")
    from bonrein.ib import data
    s = data.snapshot("DEMO")
    m = imp.at["EV/EBITDA", "Mid multiple"]
    assert imp.at["EV/EBITDA", "Mid per share"] == pytest.approx((m * s["ebitda"] - s["net_debt"]) / s["shares"])
