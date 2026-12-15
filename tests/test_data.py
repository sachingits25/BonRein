import time

import pandas as pd
import pytest

from bonrein.ib import data, fmt, store
from bonrein.ib.core import Field, Tool, Result, safe_div, to_float


def test_to_float_parses_human_numbers():
    assert to_float("1,234.5") == 1234.5
    assert to_float("₹ 2,500") == 2500
    assert to_float("12%") == pytest.approx(0.12)
    assert to_float("(300)") == -300
    assert to_float("N/A", 7) == 7
    assert to_float("", None) is None
    assert to_float(float("nan"), 1.0) == 1.0


def test_safe_div():
    assert safe_div(10, 4) == 2.5
    assert safe_div(1, 0) is None
    assert safe_div(None, 3) is None


def test_currency_and_suffix():
    assert fmt.currency_of("TATASTEEL.NS") == "INR"
    assert fmt.currency_of("500570.BO") == "INR"
    assert fmt.currency_of("^NSEI") == "INR"
    assert fmt.currency_of("AAPL") == "USD"
    assert fmt.add_suffix("reliance", "NSE") == "RELIANCE.NS"
    assert fmt.add_suffix("TCS", "BSE") == "TCS.BO"
    assert fmt.add_suffix("AAPL", "") == "AAPL"
    assert fmt.add_suffix("INFY.NS", "BSE") == "INFY.NS"


def test_indian_formatting():
    assert fmt.indian_digits(12345678) == "1,23,45,678"
    assert fmt.indian_digits(999) == "999"
    assert fmt.money(1e7, "INR") == "₹1.0 Cr"
    assert fmt.money(2.5e12, "INR") == "₹2,50,000 Cr"
    assert fmt.money(350000, "INR") == "₹3.5 L"
    assert fmt.money(1.5e9, "USD") == "$1.5B"
    assert fmt.money(None) == "N/A"
    assert fmt.pct(0.1234) == "12.3%"
    assert fmt.mult(8.25) == "8.2x" or fmt.mult(8.25) == "8.3x"


def test_cache_fresh_stale_and_fallback(monkeypatch):
    data.set_offline(False)
    try:
        calls = []
        assert data.cached("k1", 100, lambda: calls.append(1) or {"a": 1}) == {"a": 1}
        assert data.cached("k1", 100, lambda: calls.append(1) or {"a": 2}) == {"a": 1}  # fresh copy reused
        assert len(calls) == 1
        # expired + fetch fails -> stale copy
        assert data.cached("k1", 0, lambda: (_ for _ in ()).throw(RuntimeError("down"))) == {"a": 1}
        # nothing cached + failure -> None
        assert data.cached("k-missing", 0, lambda: (_ for _ in ()).throw(RuntimeError("down"))) is None
        df = pd.DataFrame({"x": [1.0, 2.0]}, index=pd.to_datetime(["2024-01-01", "2024-01-02"]))
        assert data.cached("k-df", 100, lambda: df).equals(df)
    finally:
        data.set_offline(True)


def test_offline_never_fetches():
    assert data.is_offline()
    assert data.cached("never", 100, lambda: pytest.fail("fetched while offline")) is None


def test_demo_fundamentals_standardised():
    f = data.fundamentals("DEMO")
    assert list(f.columns) == sorted(f.columns)  # oldest first
    assert {"revenue", "ebitda", "net_income", "capex", "total_debt"} <= set(f.index)
    assert (f.loc["capex"] > 0).all()  # made positive
    rev, cogs, gp = f.loc["revenue"].iloc[-1], f.loc["cogs"].iloc[-1], f.loc["gross_profit"].iloc[-1]
    assert gp == pytest.approx(rev - cogs)
    assert data.latest(f, "revenue") == pytest.approx(10e9, rel=0.02)


def test_fundamentals_fill_rules(monkeypatch):
    cols = pd.to_datetime(["2023-12-31", "2024-12-31"])
    inc = pd.DataFrame({cols[0]: [100.0, 60.0, 20.0, 5.0, 10.0], cols[1]: [120.0, 70.0, 25.0, 6.0, 12.0]},
                       index=["Operating Revenue", "Cost Of Revenue", "EBIT", "Reconciled Depreciation", "Net Income"])
    cf = pd.DataFrame({cols[0]: [30.0, -8.0, 1.0], cols[1]: [33.0, -9.0, 1.0]}, index=["Operating Cash Flow", "Capital Expenditure", "x"])
    monkeypatch.setattr(data, "statements", lambda t, freq="annual": {"income": inc, "balance": pd.DataFrame(), "cashflow": cf})
    f = data.fundamentals("XYZ")
    assert f.loc["revenue"].tolist() == [100, 120]           # Operating Revenue used when Total Revenue is missing
    assert f.loc["gross_profit"].tolist() == [40, 50]        # revenue - COGS
    assert f.loc["ebitda"].tolist() == [25, 31]              # EBIT + D&A
    assert f.loc["capex"].tolist() == [8, 9]                 # positive
    assert f.loc["fcf"].tolist() == [22, 24]                 # CFO - capex


def test_snapshot_and_overrides():
    s = data.snapshot("DEMO")
    assert s["market_cap"] == pytest.approx(500e6 * 48)
    assert s["enterprise_value"] == pytest.approx(s["market_cap"] + s["total_debt"] - s["cash"])
    s2 = data.apply_overrides(s, {"price": 60.0})
    assert s2["market_cap"] == pytest.approx(500e6 * 60)
    assert s2["enterprise_value"] == pytest.approx(500e6 * 60 + s["total_debt"] - s["cash"])
    assert s2["pe"] == pytest.approx(60 / s2["eps"])


def test_missing_ticker_is_graceful():
    assert data.price_history("NOPE_NOT_REAL") is None
    assert data.fundamentals("NOPE_NOT_REAL").empty
    s = data.snapshot("NOPE_NOT_REAL")
    assert s["price"] is None and s["market_cap"] is None


def test_search_and_peers():
    assert any(x["ticker"] == "DEMO" for x in data.search("demo"))
    assert "DEMO-A" in data.peers_for("DEMO")
    assert data.currency("DEMOIN.NS") == "INR"


def test_store_crud():
    a = store.save("deal", {"name": "Project Falcon", "stage": "Pitch"})
    assert store.get("deal", a["id"])["name"] == "Project Falcon"
    store.save("deal", {**a, "stage": "Mandate"})
    assert store.get("deal", a["id"])["stage"] == "Mandate"
    rows = store.replace_all("task", [{"deal_id": a["id"], "name": "Kick-off"}, {"name": ""}], where={"deal_id": a["id"]})
    assert len(rows) == 1 and rows[0]["name"] == "Kick-off"
    store.delete("deal", a["id"])
    assert store.get("deal", a["id"]) is None
    with pytest.raises(ValueError):
        store.save("not_a_kind", {})


def test_tool_inputs_fill_defaults():
    t = Tool("x", "X", "G", "", [Field("g", "g", "percent", 0.05), Field("n", "n", "int", 3), Field("tk", "t", "tickers", [])], run=lambda x: Result("x"))
    v = t.inputs({"g": "7%", "tk": "aapl, msft"})
    assert v["g"] == pytest.approx(0.07) and v["n"] == 3 and v["tk"] == ["AAPL", "MSFT"]
