"""Missing-tests round: src/backtest.py turns every strategy into the track record shown on World View
(CAGR, Sharpe, worst fall, "Rs 1 became"). It had no test of its two promises: no look-ahead, and costs on every
change of holdings. Each case here has an answer worked out by hand."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from backtest import month_ends, run, stats  # noqa: E402


def test_month_ends_are_the_last_trading_day_not_the_calendar_day():
    idx = pd.bdate_range("2024-03-01", "2024-06-30")        # 31 Mar 2024 and 30 Jun 2024 are Sundays
    px = pd.DataFrame({"A": 1.0}, index=idx)
    assert [d.strftime("%Y-%m-%d") for d in month_ends(px)] == ["2024-03-29", "2024-04-30", "2024-05-31", "2024-06-28"]


def _one_stock(jump_day, jump=0.5):
    idx = pd.bdate_range("2024-01-01", "2024-03-29")
    r = pd.DataFrame({"A": 0.0}, index=idx)
    r.loc[pd.Timestamp(jump_day), "A"] = jump
    return r


def test_a_month_end_decision_never_earns_that_days_return():
    """Weights set at the 31 Jan close (using that close) cannot earn 31 Jan's own +50%."""
    r = _one_stock("2024-01-31")
    w = pd.DataFrame({"A": [0.0, 1.0, 1.0]}, index=pd.to_datetime(["2023-12-29", "2024-01-31", "2024-02-29"]))
    out = run(w, r, cost_bps=0)
    assert out.loc["2024-01-31"] == 0.0
    assert (1 + out).prod() == pytest.approx(1.0)


def test_it_earns_the_next_days_return_after_buying():
    r = _one_stock("2024-02-01")
    w = pd.DataFrame({"A": [0.0, 1.0, 1.0]}, index=pd.to_datetime(["2023-12-29", "2024-01-31", "2024-02-29"]))
    out = run(w, r, cost_bps=0)
    assert out.loc["2024-02-01"] == pytest.approx(0.5)


def test_selling_at_a_month_end_still_holds_through_that_day():
    """Sold at the 29 Feb close: the 29 Feb move is still earned, 1 Mar's is not."""
    r = _one_stock("2024-02-29")
    r.loc["2024-03-01", "A"] = -0.3
    w = pd.DataFrame({"A": [1.0, 1.0, 0.0]}, index=pd.to_datetime(["2023-12-29", "2024-01-31", "2024-02-29"]))
    out = run(w, r, cost_bps=0)
    assert out.loc["2024-02-29"] == pytest.approx(0.5)
    assert out.loc["2024-03-01"] == 0.0


def test_costs_are_charged_on_each_change_the_next_day():
    """Cash -> 100% A -> 50% A / 50% B: turnover 1.0 then 1.0 (0.5 sold, 0.5 bought), 25 bps each."""
    idx = pd.bdate_range("2024-01-01", "2024-03-29")
    r = pd.DataFrame({"A": 0.0, "B": 0.0}, index=idx)
    w = pd.DataFrame({"A": [0.0, 1.0, 0.5], "B": [0.0, 0.0, 0.5]},
                     index=pd.to_datetime(["2023-12-29", "2024-01-31", "2024-02-29"]))
    out = run(w, r, cost_bps=25)
    assert out.loc["2024-02-01"] == pytest.approx(-0.0025)
    assert out.loc["2024-03-01"] == pytest.approx(-0.0025)
    assert out.drop(pd.to_datetime(["2024-02-01", "2024-03-01"])).abs().sum() == 0.0


def test_missing_returns_count_as_flat_not_as_holes():
    r = _one_stock("2024-02-05", jump=0.1)
    r.loc["2024-02-06", "A"] = np.nan                      # a day the stock didn't trade
    w = pd.DataFrame({"A": [1.0, 1.0]}, index=pd.to_datetime(["2023-12-29", "2024-01-31"]))
    out = run(w, r, cost_bps=0)
    assert out.notna().all() and (1 + out).prod() == pytest.approx(1.1)


def test_stats_on_a_known_path():
    """0.1% a day up for 252 days, then a 20% fall and back: every figure computed by hand."""
    idx = pd.bdate_range("2021-01-01", periods=504)
    a = np.full(252, 0.001)                                  # year 1
    down = (0.8) ** (1 / 126) - 1
    up = (1 / 0.8) ** (1 / 126) - 1
    b = np.r_[np.full(126, down), np.full(126, up)]           # year 2: -20% then back to where it started
    ret = pd.Series(np.r_[a, b], index=idx)
    s = stats(ret)
    total = 1.001 ** 252
    assert s["Rs/$1 became"] == round(total, 1)
    assert s["CAGR %"] == round((total ** (1 / 2) - 1) * 100, 1)
    assert s["Max drawdown %"] == -20.0
    assert s["Volatility %"] == round(ret.std() * np.sqrt(252) * 100, 1)


def test_stats_worst_year_and_positive_years_by_calendar_year():
    idx = pd.bdate_range("2020-01-01", "2022-12-30")
    ret = pd.Series(0.0, index=idx)
    ret[idx.year == 2020] = 0.0005
    ret[idx.year == 2021] = -0.0008
    ret[idx.year == 2022] = 0.0002
    s = stats(ret)
    n21 = (idx.year == 2021).sum()
    assert s["Worst year %"] == round(((1 - 0.0008) ** n21 - 1) * 100, 1)
    assert s["Positive years %"] == round(2 / 3 * 100)
