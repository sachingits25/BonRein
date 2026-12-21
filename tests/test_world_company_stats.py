"""Missing-tests round: World View's company page (/api/company) shows total return, CAGR, worst fall, best and
worst year and a trend-rule comparison to every visitor, and none of it had a test (app.py was 25% covered).
The price path below is built so each answer is known by hand: +50% in 2021, -50% in 2022, +20% in 2023."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))


def _path():
    parts, start = [], 100.0
    for year, end in ((2021, 150.0), (2022, 75.0), (2023, 90.0)):
        days = pd.bdate_range(f"{year}-01-01", f"{year}-12-31")
        # geometric steps from the previous year-end close, so each calendar year's return is exact
        steps = np.geomspace(start, end, len(days) + 1)[1:] if parts else np.geomspace(start, end, len(days))
        parts.append(pd.Series(steps, index=days))
        start = end
    c = pd.concat(parts)
    return pd.DataFrame({"Open": c, "High": c * 1.01, "Low": c * 0.99, "Close": c, "Volume": 1000.0})


@pytest.fixture(scope="module")
def company():
    import app
    df = _path()
    comp = pd.DataFrame([{"t": "TESTCO", "sym": "TESTCO", "n": "Test Co", "s": "Tech", "mc": 1e9}])
    others = pd.Series(np.linspace(-0.2, 0.6, 9), index=[f"X{i}" for i in range(9)])
    M = {"companies": comp, "mom": pd.concat([others, pd.Series({"TESTCO": 0.25})]),
         "vol": pd.concat([others.abs() + 0.1, pd.Series({"TESTCO": 0.3})]), "picks": {}}
    saved = dict(app.STATE["markets"])
    old_lt, old_meta, old_mk = app.load_ticker, app.load_meta, app.market_of
    app.STATE["markets"]["US"] = M
    app.load_ticker, app.load_meta, app.market_of = (lambda t: df), (lambda: {}), (lambda t: "US")
    try:
        yield app.api_company("TESTCO"), df
    finally:
        app.load_ticker, app.load_meta, app.market_of = old_lt, old_meta, old_mk
        app.STATE["markets"].clear()
        app.STATE["markets"].update(saved)


def test_best_and_worst_year_match_the_hand_numbers(company):
    d, _ = company
    assert d["stats"]["best_year"] == [2021, pytest.approx(0.5, abs=1e-6)]
    assert d["stats"]["worst_year"] == [2022, pytest.approx(-0.5, abs=1e-6)]
    assert dict((y, round(v, 6)) for y, v in d["yearly"]) == {2021: 0.5, 2022: -0.5, 2023: 0.2}


def test_total_return_cagr_and_drawdowns(company):
    d, df = company
    st = d["stats"]
    assert st["total_return"] == pytest.approx(90 / 100 - 1, abs=1e-6)            # -10%
    years = len(df) / 252
    assert st["years"] == round(years, 1)
    assert st["cagr"] == pytest.approx(0.9 ** (1 / years) - 1, abs=1e-6)
    assert st["max_dd"] == pytest.approx(-0.5, abs=1e-6)                          # 150 -> 75
    assert st["cur_dd"] == pytest.approx(90 / 150 - 1, abs=1e-6)                  # still 40% below the peak
    assert st["first_date"].startswith("2021-01-01")


def test_one_year_and_52_week_numbers(company):
    d, df = company
    c = df["Close"]
    st = d["stats"]
    assert st["ret_1y"] == pytest.approx(c.iloc[-1] / c.iloc[-253] - 1, abs=1e-6)
    assert st["hi_52"] == pytest.approx(c.iloc[-252:].max(), abs=1e-4)
    n23 = len(pd.bdate_range("2023-01-01", "2023-12-31"))             # 260 steps from 75 to 90 in 2023
    assert st["lo_52"] == pytest.approx(75 * 1.2 ** ((n23 - 251) / n23), rel=1e-6)  # window opens on its 9th day
    assert st["ret_5y"] is None                                                   # 3 years of data: no 5-year figure


def test_trend_rule_sits_out_the_fall(company):
    """The 200-day rule is out of the market for most of 2022's halving, so it must lose less than buy-and-hold,
    and both curves must end where their own stats say."""
    d, _ = company
    assert d["trend_stats"]["max_dd"] > d["stats"]["max_dd"] + 0.2
    cv = d["curves"]
    assert len(cv["dates"]) == len(cv["buy_hold"]) == len(cv["trend"])
    assert cv["buy_hold"][-1] == pytest.approx(1 + d["stats"]["total_return"], abs=1e-6)
    assert cv["dates"] == sorted(cv["dates"])


def test_history_is_the_full_series_and_lenses_rank_correctly(company):
    d, df = company
    h = d["history"]
    assert len(h["d"]) == len(df) and h["d"][0] == "2021-01-01" and h["c"][-1] == pytest.approx(90.0)
    lens = {x["idea"]: x for x in d["lenses"]}
    # momentum 0.25 beats 5 of the 9 other stocks (-0.2, -0.1, 0, 0.1, 0.2) and not itself: 5 of 10
    assert lens["Momentum (12-1 month)"]["pct"] == pytest.approx(0.5)
    assert lens["Trend following"]["verdict"] == "HOLD"                        # above its 200-day average, positive year
    assert lens["Quality at a fair price"]["verdict"] == "0/4 checks"                # no fundamentals known: no check passes


def test_unknown_ticker_is_a_404():
    import app
    from fastapi import HTTPException
    saved = dict(app.STATE["markets"])
    app.STATE["markets"]["US"] = {"companies": pd.DataFrame({"t": ["AAA"]})}
    try:
        with pytest.raises(HTTPException) as e:
            app.api_company("NOPE")
        assert e.value.status_code == 404
    finally:
        app.STATE["markets"].clear()
        app.STATE["markets"].update(saved)
