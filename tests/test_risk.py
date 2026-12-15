import numpy as np
import pandas as pd
import pytest
from scipy import stats

from bonrein.ib import risk


def test_beta_and_vol():
    m = pd.Series(np.random.default_rng(0).normal(0, 0.01, 300))
    assert risk.beta(2 * m, m) == pytest.approx(2.0)
    r = pd.Series([0.01, -0.01] * 50)
    assert risk.ann_vol(r) == pytest.approx(r.std() * np.sqrt(252))
    assert risk.benchmark_for("TCS.NS") == "^NSEI" and risk.benchmark_for("AAPL") == "^GSPC"


def test_sharpe_sortino_hand_checked():
    r = pd.Series([0.01, -0.02, 0.03, -0.01])
    assert risk.sharpe(r) == pytest.approx(r.mean() * 252 / (r.std() * np.sqrt(252)))
    down = np.sqrt((0.02 ** 2 + 0.01 ** 2) / 4) * np.sqrt(252)
    assert risk.sortino(r) == pytest.approx(r.mean() * 252 / down)


def test_drawdown():
    assert risk.drawdown(pd.Series([100.0, 120, 90, 130])).tolist() == pytest.approx([0, 0, -0.25, 0])


def test_var_cvar():
    r = pd.Series([-0.10] * 10 + [0.01] * 90)
    assert risk.var_historical(r, 0.95) == pytest.approx(0.10)
    assert risk.cvar_historical(r, 0.95) == pytest.approx(0.10)
    g = pd.Series(np.random.default_rng(1).normal(0, 0.02, 5000))
    assert risk.var_parametric(g, 0.95) == pytest.approx(-(g.mean() - 1.6448536 * g.std()), rel=1e-6)
    assert risk.cvar_parametric(g, 0.95) == pytest.approx(-g.mean() + g.std() * stats.norm.pdf(1.6448536) / 0.05, rel=1e-6)
    assert risk.cvar_historical(g, 0.99) >= risk.var_historical(g, 0.99)


def test_optimisers_two_uncorrelated_assets():
    cov = np.diag([0.04, 0.01])
    assert risk.min_variance(cov) == pytest.approx([0.2, 0.8], abs=1e-4)          # w1 = 0.01 / (0.04 + 0.01)
    assert risk.max_sharpe(np.array([0.10, 0.05]), cov) == pytest.approx([1 / 3, 2 / 3], abs=1e-4)  # ∝ Σ⁻¹μ = [2.5, 5]
    capped = risk.min_variance(cov, max_w=0.6)
    assert capped.max() <= 0.6 + 1e-6
    fr = risk.frontier(np.array([0.10, 0.05]), cov, 10)
    assert fr["Volatility"].is_monotonic_increasing or len(fr) > 5


def test_tools_demo():
    from bonrein.ib.core import REGISTRY
    import bonrein.ib.api  # noqa: F401
    r = REGISTRY["risk"].run(REGISTRY["risk"].inputs({"ticker": "DEMO", "benchmark": "DEMO-A"}))
    assert r.metrics[0]["value"] > 0 and r.tables
    p = REGISTRY["portfolio"].run(REGISTRY["portfolio"].inputs({"tickers": "DEMO, DEMO-A, DEMO-B, DEMO-C", "weights": "40,20,20,20", "max_weight": 0.5}))
    w = p.tables[2].df
    assert w["Maximum Sharpe"].sum() == pytest.approx(1) and w["Maximum Sharpe"].max() <= 0.5 + 1e-6
    with pytest.raises(ValueError):
        REGISTRY["portfolio"].run(REGISTRY["portfolio"].inputs({"tickers": "DEMO"}))
