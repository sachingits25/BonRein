"""Banker review, second pass (2026-12-24): six client numbers a fresh reviewer proved wrong by hand, now fixed."""
import numpy as np
import pandas as pd
import pytest

import bonrein.ib.api  # noqa: F401  (registers the tools)
from bonrein.ib import data, fixed_income as fi, football, precedents as P, risk, stretch


def test_dividend_yield_is_not_100x_below_one_percent():
    # Yahoo's dividendYield is in percent: AVGO 0.83 means 0.83% (it showed 83%)
    assert data.dividend_yield({"dividendYield": 0.83, "dividendRate": 2.88}, 349.95) == pytest.approx(0.00823, abs=1e-5)
    assert data.dividend_yield({"dividendYield": 0.83}, None) == pytest.approx(0.0083)
    assert data.dividend_yield({"dividendYield": 5.32}, None) == pytest.approx(0.0532)
    assert data.dividend_yield({"trailingAnnualDividendYield": 0.0266}, 299.1) == pytest.approx(0.0266)
    assert data.dividend_yield({}, 100) is None


def test_snapshot_and_residual_income_prefill_use_the_real_yield():
    was = data.is_offline()
    data.set_offline(True)
    try:
        s = data.snapshot("DEMO")                              # sample data: dividendYield 1.8 (percent, as Yahoo sends it)
        pre = stretch.prefill_ri({"ticker": "DEMO"})
    finally:
        data.set_offline(was)
    assert s["dividend_yield"] == pytest.approx(0.018)
    assert pre["payout"] == pytest.approx(min(0.018 * s["price"] / s["eps"], 0.9), abs=0.001)
    assert pre["payout"] < 0.9                                 # a 100x yield always hit the 90% cap


def test_max_drawdown_counts_a_fall_on_day_one():
    assert risk.max_dd_from_returns(pd.Series([-0.10, 95 / 90 - 1])) == pytest.approx(-0.10)   # 100 -> 90 -> 95; was -3.2%
    rng = np.random.default_rng(3)
    close = pd.Series(100 * np.cumprod(1 + rng.normal(0, 0.02, 600)))
    close = pd.concat([pd.Series([close.iloc[0] * 1.3]), close], ignore_index=True)   # a peak on the very first day
    ret = close.pct_change().dropna()
    assert risk.max_dd_from_returns(ret) == pytest.approx(float(risk.drawdown(close).min()))   # table = headline metric


def test_typing_dcf_replaces_the_dcf_row():
    assert football._same_method("DCF", {"key": "dcf", "label": "DCF (WACC × growth)"})
    assert football._same_method(" lbo ", {"key": "lbo", "label": "LBO (20% IRR)"})
    assert football._same_method("DCF (WACC × growth)", {"key": "dcf", "label": "DCF (WACC × growth)"})
    assert not football._same_method("DCF", {"key": "lbo", "label": "LBO (20% IRR)"})
    assert football._same_method("My method", {"label": "My method"})


def test_football_manual_dcf_and_lbo_replace_not_add(monkeypatch):
    rows = [{"key": "52w", "label": "52-week trading range", "low": 40, "high": 60, "mid": None},
            {"key": "dcf", "label": "DCF (WACC × growth)", "low": 30, "high": 90, "mid": 55},
            {"key": "lbo", "label": "LBO (20% IRR)", "low": 20, "high": 30, "mid": 25}]
    monkeypatch.setattr(football, "collect_ranges", lambda t, use: ([dict(r) for r in rows], []))
    monkeypatch.setattr(football.data, "snapshot", lambda t: {"name": "Demo", "currency": "USD", "price": 50})
    r = football.run_football({"ticker": "DEMO", "manual": [{"label": "DCF", "low": 60, "mid": 70, "high": 80},
                                                            {"label": "LBO", "low": 50, "high": 55}]})
    df = r.tables[0].df
    assert len(df) == 3 and sorted(df["Method"]) == ["52-week trading range", "DCF", "LBO"]
    med = next(m for m in r.metrics if m["label"].startswith("Median"))["value"]
    assert med == pytest.approx(52.5)                          # mids 50, 70, 52.5


def test_precedent_premium_is_a_percentage_not_a_multiple():
    deals = [dict(date=f"2023-0{i + 1}-01", target=f"T{i}", acquirer="A", sector="Industrials", deal_type="Strategic acquisition",
                  currency="USD", ev=ev, revenue=rev, ebitda=eb, premium=pr, sample=False)
             for i, (ev, rev, eb, pr) in enumerate([(1000, 500, 100, 0.2), (1200, 400, 100, 0.25), (900, 300, 90, 0.3),
                                                    (2000, 500, 200, 0.35), (5000, 500, 100, 0.30)])]
    was = data.is_offline()
    data.set_offline(True)
    try:
        r = P.run_precedents({"ticker": "DEMO", "deals": deals, "sector": "Industrials", "include_sample": False,
                              "exclude_outliers": True})
    finally:
        data.set_offline(was)
    mult = next(t for t in r.tables if t.name == "Implied value of the target")
    assert "Premium paid" not in set(mult.df["Method"])
    prem = next(t for t in r.tables if t.name == "Implied value from the premium paid")
    assert prem.fmt["Mid premium"] == "pct" and prem.df["Mid premium"].iloc[0] == pytest.approx(0.30)
    assert prem.df["Mid per share"].iloc[0] == pytest.approx(prem.df["Current price"].iloc[0] * 1.30)


def test_ipo_band_keeps_the_cents():
    r = stretch.run_ipo({"metric": 10e6, "multiple": 15.5, "basis": "P/E", "net_debt": 0, "pre_shares": 10e6,
                         "discount_low": 0.10, "discount_high": 0.20, "fresh_issue": 0, "ofs_shares": 0, "currency": "USD"})
    band = next(m for m in r.metrics if m["label"] == "Price band")["value"]
    assert band == "12.40 – 13.95"                             # was "12 – 14"


def test_credit_rating_uses_the_latest_year_even_when_debt_free():
    cols = pd.to_datetime(["2023-03-31", "2024-03-31", "2025-03-31"])
    f = pd.DataFrame({cols[0]: {"ebit": 100.0, "interest_expense": -50.0},
                      cols[1]: {"ebit": 120.0, "interest_expense": -60.0},          # 2.0x -> BB
                      cols[2]: {"ebit": 150.0, "interest_expense": 0.0}})           # debt-free now
    cm = fi.credit_metrics(f)
    cov, note = fi.latest_coverage(f, cm)
    assert cov == float("inf") and fi.synthetic_rating(cov)[0] == "AAA" and note.startswith("2025")
    f.loc["interest_expense", cols[2]] = np.nan                                     # no data at all for the latest year
    cov, note = fi.latest_coverage(f, fi.credit_metrics(f))
    assert cov == pytest.approx(2.0) and "2024" in note and "2025 has none" in note
