import numpy as np
import pandas as pd
import pytest

from bonrein.ib import forecasting as fc


def s(vals):
    return pd.Series(vals, index=pd.bdate_range("2024-01-01", periods=len(vals)), dtype=float)


def test_sma_ema_bollinger():
    x = s([1, 2, 3, 4, 5])
    assert fc.sma(x, 3).iloc[-1] == 4 and np.isnan(fc.sma(x, 3).iloc[1])
    assert fc.ema(s([1, 2, 3]), 3).tolist() == pytest.approx([1, 1.5, 2.25])  # alpha = 2/(3+1) = 0.5
    b = fc.bollinger(s([1, 2, 3]), 3, 2).iloc[-1]
    assert b["Middle"] == 2 and b["Upper"] == pytest.approx(2 + 2 * np.sqrt(2 / 3))


def test_rsi_extremes_and_known_value():
    assert fc.rsi(s(range(1, 40))).iloc[-1] == 100
    assert fc.rsi(s(range(40, 1, -1))).iloc[-1] == pytest.approx(0)
    # equal ups and downs of the same size -> RSI 50
    alt = s([10 + (i % 2) for i in range(60)])
    assert fc.rsi(alt).iloc[-1] == pytest.approx(50, abs=3)


def test_macd_constant_is_zero_and_atr():
    m = fc.macd(s([5.0] * 60)).iloc[-1]
    assert m.abs().max() == pytest.approx(0)
    df = pd.DataFrame({"High": [12.0] * 30, "Low": [10.0] * 30, "Close": [11.0] * 30})
    assert fc.atr(df).iloc[-1] == pytest.approx(2.0)


def test_support_resistance():
    t = np.arange(300)
    close = 100 + 10 * np.sin(t / 15)
    df = pd.DataFrame({"High": close + 1, "Low": close - 1, "Close": close}, index=pd.bdate_range("2023-01-01", periods=300))
    sr = fc.support_resistance(df, window=5)
    assert sr["resistance"] and sr["support"]
    assert all(v > close[-1] for v in sr["resistance"]) and all(v < close[-1] for v in sr["support"])
    assert sr["resistance"][0] == pytest.approx(111, abs=1.5) or sr["support"][0] == pytest.approx(89, abs=1.5)


def test_simple_models():
    y = np.log(np.exp(0.01 * np.arange(200)) * 100)
    assert fc.f_naive(y, 3).tolist() == [y[-1]] * 3
    assert fc.f_drift(y, 2) == pytest.approx([y[-1] + 0.01, y[-1] + 0.02])
    assert fc.f_linear(y, 2) == pytest.approx([y[-1] + 0.01, y[-1] + 0.02])
    rw = np.log(100) + np.cumsum(np.random.default_rng(1).normal(0, 0.01, 400))
    assert np.isfinite(fc.f_arima(rw, 5)).all() and np.isfinite(fc.f_holt(rw, 5)).all()


def test_monte_carlo_deterministic_growth():
    close = s(100 * np.exp(0.001 * np.arange(300)))
    mc = fc.monte_carlo(close, 10, n=200)
    assert mc["sigma"] == pytest.approx(0, abs=1e-12)
    assert mc["p50"][-1] == pytest.approx(close.iloc[-1] * np.exp(0.01))
    assert fc.prob_above(mc["final"], close.iloc[-1]) == 1.0


def test_monte_carlo_statistics():
    close = s(100 * np.exp(np.cumsum(np.random.default_rng(3).normal(0.0005, 0.02, 1000))))
    mc = fc.monte_carlo(close, 21, n=20000, drift=False)
    # with zero drift the median of a lognormal walk is the start price
    assert mc["p50"][-1] == pytest.approx(close.iloc[-1], rel=0.01)
    assert mc["p5"][-1] < close.iloc[-1] < mc["p95"][-1]


def test_walk_forward_rewards_the_right_model():
    close = s(100 * np.exp(0.002 * np.arange(600)))  # a perfect trend
    h = 5
    bt = fc.walk_forward(close, h, {"Naive (no change)": lambda c: fc.f_naive(np.log(c.values), h),
                                    "drift": lambda c: fc.f_drift(np.log(c.values[-100:]), h)}, origins=6)
    assert bt.at["drift", "RMSE"] == pytest.approx(0, abs=1e-8)
    assert bt.at["drift", "Directional accuracy"] == 1.0 and bt.at["drift", "Beats naive?"] == "Yes"
    assert bt.at["Naive (no change)", "Tests"] == 6


def test_forecast_tool_demo():
    from bonrein.ib.core import REGISTRY
    import bonrein.ib.api  # noqa: F401
    t = REGISTRY["forecast"]
    r = t.run(t.inputs({"ticker": "DEMO", "horizon": 10, "origins": 4, "sims": 500}))
    names = r.tables[0].df["Model"].tolist()
    assert "Ensemble" in names and "Naive (no change)" in names
    assert r.disclaimer and r.data["forecast"]["mc_p5"] < r.data["forecast"]["mc_p95"]
    r.to_json()
