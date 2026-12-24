"""Banker review, third pass (2026-12-24): client numbers a fresh reviewer proved wrong by hand, now fixed."""
import numpy as np
import pandas as pd
import pytest

import bonrein.ib.api  # noqa: F401  (registers the tools)
from bonrein.ib import core, data, export, forecasting as fc, statements, store, tearsheet, workspace


@pytest.fixture(autouse=True)
def offline():
    was = data.is_offline()
    data.set_offline(True)
    yield
    data.set_offline(was)


def test_backtest_arima_order_is_chosen_before_the_first_test_window(monkeypatch):
    # The order was picked by AIC on the latest 500 days (test windows included) and reused at every backtest date,
    # which raised DEMO-B's hit rate from 58% to 75%.
    seen = []
    real = fc.arima_order
    monkeypatch.setattr(fc, "arima_order", lambda y, *a, **k: (seen.append(np.asarray(y).copy()), real(y, *a, **k))[1])
    x = core.REGISTRY["forecast"].inputs({"ticker": "DEMO", "horizon": 21, "use_holt": False, "use_linear": False,
                                          "use_drift": False, "use_ml": False, "origins": 4})
    fc.run_forecast(x)
    close = data.price_history("DEMO", "max")["Close"].iloc[-int(np.clip(x["fit_years"] * 252, 300, 10**9)):]
    n, h = len(close), 21
    first_start = min(s for s in [n - h - k * h for k in range(4)] if s >= 300)
    assert len(seen) == 2                                     # the live forecast, then one choice for the backtest
    assert seen[1][-1] == pytest.approx(np.log(close.iloc[first_start - 1]))   # ends before every test target


def test_a_no_change_forecast_makes_no_up_down_call():
    close = pd.Series(np.linspace(100, 130, 600) + np.sin(np.arange(600)) * 3,
                      index=pd.bdate_range("2022-01-03", periods=600))
    naive = lambda s: np.full(5, np.log(s.values[-1]))         # noqa: E731
    bt = fc.walk_forward(close, 5, {"Naive (no change)": naive, "Same as naive": naive}, origins=6)
    assert np.isnan(bt.at["Same as naive", "Directional accuracy"])   # it showed 41.7%: the sign of float noise


def test_quarterly_dupont_roe_is_annualised_like_the_ratio_table():
    f = pd.DataFrame({"2026-09-30": {"net_income": 343.6, "revenue": 1100.0, "total_assets": 4850.0, "equity": 4772.0,
                                     "pretax_income": 450.0, "ebit": 480.0}})
    three_q, five_q = statements.dupont(f, 4)
    assert three_q.loc["ROE"].iloc[0] == pytest.approx(343.6 * 4 / 4772)      # 28.8%, not one quarter's 7.2%
    assert five_q.loc["ROE"].iloc[0] == pytest.approx(343.6 * 4 / 4772)
    assert three_q.loc["Asset turnover"].iloc[0] == pytest.approx(1100 * 4 / 4850)
    three_a, _ = statements.dupont(f)                                          # annual: unchanged
    assert three_a.loc["ROE"].iloc[0] == pytest.approx(343.6 / 4772)


def test_eps_growth_keeps_its_cents():
    r = statements.run_ratios(core.REGISTRY["ratios"].inputs({"ticker": "DEMO", "freq": "annual"}))
    t = next(t for t in r.tables if t.name == "Growth (CAGR): earnings per share")
    assert t.fmt["Start"] == "price" and t.fmt["End"] == "price"
    row = export.table_rows(t)[1]
    assert "." in row[1] and "." in row[2]                    # $1.99, not $2
    main = next(t for t in r.tables if t.name == "Growth (CAGR)")
    assert "EPS" not in " ".join(main.df["Item"].astype(str))


def test_scenarios_in_two_currencies_get_two_tables():
    for s in store.list_items("scenario", {"tool": "tearsheet"}):
        store.delete("scenario", s["id"])
    store.save("scenario", {"tool": "tearsheet", "name": "US co", "inputs": {"ticker": "DEMO"}})
    store.save("scenario", {"tool": "tearsheet", "name": "India co", "inputs": {"ticker": "DEMOIN.NS"}})
    try:
        r = workspace.run_scenarios({"tool": "tearsheet"})
    finally:
        for s in store.list_items("scenario", {"tool": "tearsheet"}):
            store.delete("scenario", s["id"])
    tabs = {t.currency: t for t in r.tables if t.name.startswith("Key outputs")}
    assert set(tabs) == {"USD", "INR"}                         # the INR one read "$1,450.00" and "$1.7T"
    assert list(tabs["INR"].df.columns) == ["India co"] and list(tabs["USD"].df.columns) == ["US co"]
    assert "₹" in " ".join(" ".join(r) for r in export.table_rows(tabs["INR"]))


def test_tearsheet_key_data_keeps_percent_and_count_formats_in_exports():
    r = tearsheet.tearsheet("DEMO")
    rows = {r_[0]: r_[1] for r_ in export.table_rows(r.tables[0], max_rows=60)}
    assert rows["Dividend yield"].endswith("%") and rows["Net margin"].endswith("%")     # they read 0.02 / 0.1
    assert "." not in rows["Employees"]                                                  # it read 25,000.00
    import io
    from openpyxl import load_workbook
    ws = load_workbook(io.BytesIO(export.tables_to_excel(r))).worksheets[0]
    cells = {ws.cell(i, 1).value: ws.cell(i, 2) for i in range(1, ws.max_row + 1)}
    assert "%" in cells["Dividend yield"].number_format


def test_price_symbols_cover_other_currencies():
    assert tearsheet._p(100, "EUR") == "€100.00" and tearsheet._p(100, "GBP") == "£100.00"
    assert tearsheet._p(100, "INR") == "₹100.00" and tearsheet._p(100, "USD") == "$100.00"
    assert "€" in export.number_format("money", "EUR")


def test_dashboard_one_year_return_is_not_blank_on_a_monday(monkeypatch):
    from bonrein.ib import dashboard
    asked = []
    real = data.price_history
    monkeypatch.setattr(data, "price_history", lambda t, p="1y", *a, **k: (asked.append(p), real(t, p, *a, **k))[1])
    src = open(dashboard.__file__, encoding="utf-8").read()
    assert 'price_history(t, "1y")' not in src                    # one year of bars has no close 365 days back on Mondays
    idx = pd.bdate_range(end="2026-12-21", periods=253)            # a Monday, one year of business days
    close = pd.Series(np.linspace(100, 120, len(idx)), index=idx)
    from bonrein.ib.competitors import period_returns
    assert period_returns(close)["1Y"] is None                     # why "1y" failed
    idx2 = pd.bdate_range(end="2026-12-21", periods=510)
    assert period_returns(pd.Series(np.linspace(100, 120, len(idx2)), index=idx2))["1Y"] is not None


def test_portfolio_accepts_lowercase_tickers_and_says_when_weights_dont_match():
    from bonrein.ib import risk
    x = core.REGISTRY["portfolio"].inputs({"tickers": ["demo", "demoin.ns"], "weights": "60, 30, 10"})
    r = risk.run_portfolio(x)                                      # raised KeyError
    assert any("Your weights" in w for w in r.warnings)
