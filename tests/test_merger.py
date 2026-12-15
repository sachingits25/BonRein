import pytest

from bonrein.ib import merger


def base(**kw):
    d = dict(acq_price=50, acq_shares=100, acq_net_income=500, tgt_price=20, tgt_shares=50, tgt_net_income=80, premium=0.25,
             pct_cash=0, pct_stock=1, pct_debt=0, synergies=0, debt_rate=0.08, cash_yield=0.04, tax_rate=0.25, fees=0)
    d.update(kw)
    return merger.MergerInputs(**d)


def test_all_stock_hand_checked():
    p = merger.pro_forma(base())
    # offer 25 × 50 = 1,250 → 25 new shares at 50; NI 580 / 125 shares = 4.64 vs 5.00 → −7.2%
    assert p["purchase_price"] == 1250 and p["new_shares"] == 25
    assert p["pf_eps"] == pytest.approx(4.64) and p["accretion"] == pytest.approx(-0.072)
    assert p["breakeven_synergies"] == pytest.approx(60)  # (5 × 125 − 580) / 0.75
    assert merger.pro_forma(base(synergies=60))["accretion"] == pytest.approx(0, abs=1e-12)
    assert p["acq_ownership"] == pytest.approx(0.8)


def test_all_cash_and_debt_hand_checked():
    p = merger.pro_forma(base(pct_cash=1, pct_stock=0))
    assert p["pf_net_income"] == pytest.approx(500 + 80 - 1250 * 0.04 * 0.75)  # 542.5
    assert p["accretion"] == pytest.approx(0.085)
    d = merger.pro_forma(base(pct_debt=1, pct_stock=0))
    assert d["pf_net_income"] == pytest.approx(580 - 1250 * 0.08 * 0.75)  # 505
    assert d["accretion"] == pytest.approx(0.01)


def test_fees_reduce_cash_income():
    p = merger.pro_forma(base(pct_cash=1, pct_stock=0, fees=100))
    assert p["after_tax_cash_cost"] == pytest.approx(1350 * 0.04 * 0.75)


def test_mix_must_sum_to_one():
    with pytest.raises(ValueError):
        merger.pro_forma(base(pct_cash=0.5, pct_stock=0.6))


def test_sensitivity_and_tool():
    s = merger.sensitivity(base(), [0.25], [0.0, 1.0])
    assert s.iloc[0, 0] == pytest.approx(0.085) and s.iloc[0, 1] == pytest.approx(-0.072)
    from bonrein.ib.core import REGISTRY
    import bonrein.ib.api  # noqa: F401
    t = REGISTRY["merger"]
    pre = t.prefill(t.inputs({"acquirer": "DEMO-C", "ticker": "DEMO-D"}))
    r = t.run(t.inputs({"acquirer": "DEMO-C", "ticker": "DEMO-D", **pre}))
    assert r.metrics[0]["label"].startswith("EPS accretion")
    r.to_excel()
