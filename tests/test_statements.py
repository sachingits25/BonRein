import numpy as np
import pandas as pd
import pytest

from bonrein.ib import data
from bonrein.ib.statements import cagr, common_size, dupont, ratios, yoy


def toy() -> pd.DataFrame:
    """One period of hand-made financials (every ratio below is worked out by hand)."""
    v = dict(revenue=1000, cogs=600, gross_profit=400, ebitda=250, ebit=200, interest_expense=20, pretax_income=180, net_income=135,
             total_assets=2000, equity=800, current_assets=500, current_liabilities=250, inventory=100, cash=50, total_debt=600,
             receivables=120, payables=90, fcf=100)
    return pd.DataFrame({pd.Timestamp("2024-12-31"): v}).astype(float)


def test_cagr_known_values():
    assert cagr(100, 200, 5) == pytest.approx(2 ** 0.2 - 1)  # 14.87%
    assert cagr(100, 100, 3) == 0
    assert cagr(50, 25, 1) == pytest.approx(-0.5)
    assert cagr(0, 10, 2) is None and cagr(-5, 10, 2) is None and cagr(10, 20, 0) is None


def test_ratios_hand_checked():
    r = ratios(toy(), market_cap=pd.Series({pd.Timestamp("2024-12-31"): 2700.0})).iloc[:, 0]
    exp = {
        ("Liquidity", "Current ratio"): 2.0, ("Liquidity", "Quick ratio"): 1.6, ("Liquidity", "Cash ratio"): 0.2,
        ("Profitability", "Gross margin"): 0.4, ("Profitability", "EBITDA margin"): 0.25, ("Profitability", "EBIT margin"): 0.2,
        ("Profitability", "Net margin"): 0.135, ("Profitability", "ROE"): 0.16875, ("Profitability", "ROA"): 0.0675,
        ("Profitability", "ROCE"): 200 / 1750, ("Leverage", "Debt / equity"): 0.75, ("Leverage", "Net debt / EBITDA"): 2.2,
        ("Leverage", "Interest coverage"): 10.0, ("Efficiency", "Asset turnover"): 0.5,
        ("Efficiency", "Inventory days"): 100 / 600 * 365, ("Efficiency", "Receivable days"): 43.8, ("Efficiency", "Payable days"): 54.75,
        ("Efficiency", "Cash conversion cycle (days)"): 100 / 600 * 365 + 43.8 - 54.75,
        ("Valuation", "P/E"): 20.0, ("Valuation", "P/B"): 3.375, ("Valuation", "EV/EBITDA"): (2700 + 550) / 250,
        ("Valuation", "EV/Sales"): 3.25, ("Valuation", "FCF yield"): 100 / 2700,
    }
    for k, v in exp.items():
        assert r[k] == pytest.approx(v), k


def test_roe_uses_average_equity():
    f = pd.concat([toy(), toy().rename(columns={pd.Timestamp("2024-12-31"): pd.Timestamp("2025-12-31")})], axis=1)
    f.loc["equity", pd.Timestamp("2025-12-31")] = 1000
    r = ratios(f)
    assert r.loc[("Profitability", "ROE"), pd.Timestamp("2025-12-31")] == pytest.approx(135 / 900)


def test_negative_equity_and_zero_division_are_nan_not_errors():
    f = toy()
    f.loc["current_liabilities"] = 0
    f.loc["interest_expense"] = 0
    r = ratios(f).iloc[:, 0]
    assert np.isnan(r[("Liquidity", "Current ratio")]) and np.isnan(r[("Leverage", "Interest coverage")])
    f.loc["net_income"] = -50
    r = ratios(f, market_cap=pd.Series({pd.Timestamp("2024-12-31"): 1000.0})).iloc[:, 0]
    assert np.isnan(r[("Valuation", "P/E")])  # no P/E on a loss


def test_dupont_multiplies_to_roe():
    three, five = dupont(toy())
    assert three.loc["ROE"].iloc[0] == pytest.approx(0.16875)
    assert five.loc["ROE"].iloc[0] == pytest.approx(0.16875)
    assert five.loc["Tax burden (NI/EBT)"].iloc[0] == pytest.approx(0.75)
    assert five.loc["Interest burden (EBT/EBIT)"].iloc[0] == pytest.approx(0.9)


def test_yoy_and_common_size():
    df = pd.DataFrame([[100.0, 120.0, 90.0], [-10.0, -5.0, 5.0]], index=["a", "b"], columns=[1, 2, 3])
    y = yoy(df)
    assert np.isnan(y.iloc[0, 0]) and y.iloc[0, 1] == pytest.approx(0.2) and y.iloc[0, 2] == pytest.approx(-0.25)
    assert y.iloc[1, 1] == pytest.approx(0.5)  # a loss shrinking from -10 to -5 is an improvement
    cs = common_size(toy(), ["cogs", "net_income"], "revenue")
    assert cs.iloc[:, 0].tolist() == pytest.approx([0.6, 0.135])


def test_fundamentals_from_user_table():
    df = pd.DataFrame({"Item": ["Net Sales", "PAT", "Borrowings", "Total Assets", "EBIT", "Depreciation"],
                       "FY2023": ["1,000", "100", "400", "2,000", "150", "50"], "FY2024": ["1,200", "(20)", "450", "2,100", "160", "55"]})
    f = data.fundamentals_from_table(df)
    assert f.loc["revenue"].tolist() == [1000, 1200]
    assert f.loc["net_income"].tolist() == [100, -20]
    assert f.loc["total_debt"].tolist() == [400, 450]
    assert f.loc["ebitda"].tolist() == [200, 215]


def test_statement_tools_run_on_demo():
    from bonrein.ib.core import REGISTRY
    import bonrein.ib.api  # noqa: F401  registers tools
    for tid in ("statements", "ratios"):
        t = REGISTRY[tid]
        for view in ("As reported", "YoY % change", "Common-size"):
            res = t.run(t.inputs({"ticker": "DEMO", "view": view}))
            assert res.tables and not res.warnings
            res.to_json()
    q = REGISTRY["ratios"].run(REGISTRY["ratios"].inputs({"ticker": "DEMO", "freq": "quarterly"}))
    assert q.tables
    c = REGISTRY["cagr"].run(REGISTRY["cagr"].inputs({"start": 100, "end": 200, "years": 5}))
    assert c.metrics[0]["value"] == pytest.approx(2 ** 0.2 - 1)
