import numpy as np
import pandas as pd
import pytest

from bonrein.ib import fixed_income as fi


def test_bond_textbook():
    assert fi.bond_price(1000, 0.05, 0.05, 10, 2)["clean"] == pytest.approx(1000)  # coupon = yield → par
    b = fi.bond_price(1000, 0.05, 0.06, 5, 1)
    exp = sum(50 / 1.06 ** t for t in range(1, 6)) + 1000 / 1.06 ** 5
    assert b["clean"] == pytest.approx(exp) and round(b["clean"], 2) == 957.88
    mac = sum(t * (50 + (1000 if t == 5 else 0)) / 1.06 ** t for t in range(1, 6)) / exp
    assert b["macaulay"] == pytest.approx(mac) and b["modified"] == pytest.approx(mac / 1.06)
    assert b["accrued"] == 0
    # zero-coupon: Macaulay duration = maturity
    assert fi.bond_price(100, 0.0, 0.07, 4, 1)["macaulay"] == pytest.approx(4)


def test_bond_accrued_and_ytm_roundtrip():
    b = fi.bond_price(1000, 0.08, 0.07, 2.25, 2)  # half of a semi-annual period has passed
    assert b["accrued"] == pytest.approx(40 * 0.5)
    assert b["dirty"] == pytest.approx(b["clean"] + b["accrued"])
    assert fi.bond_ytm(1000, 0.08, b["clean"], 2.25, 2) == pytest.approx(0.07, abs=1e-9)
    with pytest.raises(ValueError):
        fi.bond_price(1000, 0.05, 0.05, 0)


def test_black_scholes_reference_values():
    c = fi.black_scholes(100, 100, 1, 0.05, 0.2, 0, "call")
    p = fi.black_scholes(100, 100, 1, 0.05, 0.2, 0, "put")
    assert c["price"] == pytest.approx(10.4506, abs=1e-4) and p["price"] == pytest.approx(5.5735, abs=1e-4)
    assert c["delta"] == pytest.approx(0.6368, abs=1e-4) and c["gamma"] == pytest.approx(0.018762, abs=1e-5)
    assert c["vega"] == pytest.approx(0.37524, abs=1e-4)
    # put-call parity with dividends
    c2, p2 = fi.black_scholes(120, 100, 0.5, 0.06, 0.3, 0.02, "call"), fi.black_scholes(120, 100, 0.5, 0.06, 0.3, 0.02, "put")
    assert c2["price"] - p2["price"] == pytest.approx(120 * np.exp(-0.01) - 100 * np.exp(-0.03))
    assert fi.implied_vol(c["price"], 100, 100, 1, 0.05) == pytest.approx(0.2, abs=1e-6)
    assert fi.black_scholes(100, 90, 0, 0.05, 0.2)["price"] == 10
    with pytest.raises(ValueError):
        fi.implied_vol(0.01, 100, 50, 1, 0.05)  # below intrinsic


def test_synthetic_rating_and_credit_metrics():
    assert fi.synthetic_rating(10)[0] == "AAA" and fi.synthetic_rating(2.1)[0] == "BB" and fi.synthetic_rating(-3)[0] == "D"
    f = pd.DataFrame({"2024": {"ebit": 100.0, "ebitda": 150.0, "interest_expense": 20.0, "total_debt": 450.0, "cash": 50.0, "equity": 900.0, "cfo": 90.0,
                               "current_assets": 300.0, "current_liabilities": 200.0}})
    cm = fi.credit_metrics(f)
    assert cm.loc["Interest coverage (EBIT/interest)", "2024"] == 5 and cm.loc["Net debt/EBITDA", "2024"] == pytest.approx(400 / 150)
    assert cm.loc["Debt/equity", "2024"] == 0.5 and cm.loc["Cash flow/debt", "2024"] == pytest.approx(0.2)


def test_capital_structure():
    df = fi.optimal_structure(ebit=100, firm_value=1000, beta_u=1.0, rf=0.04, erp=0.05, tax=0.25)
    assert df.loc[0, "WACC"] == pytest.approx(0.09)  # no debt: WACC = cost of equity = 4% + 1 × 5%
    row = df.loc[df["Debt ratio"] == 0.3].iloc[0]
    assert row["Levered beta"] == pytest.approx(1 + 0.75 * 0.3 / 0.7)
    # consistency: rating matches the coverage implied by its own cost of debt
    assert fi.synthetic_rating(100 / (300 * row["Cost of debt"]))[0] == row["Rating"]
    best = df.loc[df["WACC"].idxmin(), "Debt ratio"]
    assert 0 < best < 0.9


def test_tools_demo():
    from bonrein.ib.core import REGISTRY
    import bonrein.ib.api  # noqa: F401
    assert REGISTRY["bond"].run(REGISTRY["bond"].inputs({"solve": "Yield from price", "price": 1010, "years": 5}))
    for tid in ("options", "capstructure"):
        t = REGISTRY[tid]
        x = t.inputs({"ticker": "DEMO"})
        x = t.inputs({**x, **{k: v for k, v in t.prefill(x).items() if not k.startswith("_")}})
        assert t.run(x).to_excel()
    assert REGISTRY["credit"].run(REGISTRY["credit"].inputs({"ticker": "DEMO"})).metrics[0]["value"]
