import pytest

from bonrein.ib import stretch as st


def test_gordon_and_stages():
    assert st.gordon(2.0, 0.05, 0.10) == pytest.approx(2.1 / 0.05)  # 42
    with pytest.raises(ValueError):
        st.gordon(1, 0.1, 0.1)
    ts = st.two_stage(1.0, 0.10, 2, 0.05, 0.10)
    # D1 = 1.10, D2 = 1.21; TV2 = 1.21 × 1.05 / 0.05 = 25.41
    exp = 1.10 / 1.1 + 1.21 / 1.21 + 25.41 / 1.21
    assert ts["value"] == pytest.approx(exp)
    # two-stage with g1 = g2 collapses to Gordon
    assert st.two_stage(1.0, 0.05, 7, 0.05, 0.10)["value"] == pytest.approx(st.gordon(1.0, 0.05, 0.10))
    th = st.three_stage(1.0, 0.10, 1, 1, 0.04, 0.10)
    assert th["growth"] == pytest.approx([0.10, 0.07])  # fade halfway from 10% to 4%
    d1, d2 = 1.1, 1.1 * 1.07
    assert th["value"] == pytest.approx(d1 / 1.1 + d2 / 1.21 + d2 * 1.04 / 0.06 / 1.21)


def test_sotp():
    res = st.sotp([{"name": "A", "metric": 100, "mult_low": 8, "mult_high": 10}, {"name": "B", "metric": 50, "mult_low": 20}], net_debt=300, other=100,
                  shares=10, discount=0.1)
    # mid EV = 100 × 9 + 50 × 20 = 1900; equity = (1900 − 300 + 100) × 0.9 = 1530
    assert res["mid"]["ev"] == 1900 and res["mid"]["per_share"] == pytest.approx(153)
    assert res["low"]["per_share"] == pytest.approx((1800 - 200) * 0.9 / 10)
    with pytest.raises(ValueError):
        st.sotp([], 0, 0, 1, 0)


def test_residual_income_hand_checked():
    ri = st.residual_income(b0=100, roe0=0.15, ke=0.10, payout=0.5, years=2, roe_end=0.15, g=0.0)
    # Y1: NI 15, RI 5, PV 4.545; book → 107.5. Y2: NI 16.125, RI 5.375, PV 4.442; TV = 5.375 / 0.10 = 53.75, PV 44.42
    exp = 100 + 5 / 1.1 + 5.375 / 1.21 + 53.75 / 1.21
    assert ri["value"] == pytest.approx(exp)
    # ROE equal to ke: value equals book
    assert st.residual_income(100, 0.10, 0.10, 0.4, 5, 0.10)["value"] == pytest.approx(100)


def test_eva():
    e = st.eva(ebit=200, tax=0.25, invested_capital=1000, wacc_=0.10)
    assert e["nopat"] == 150 and e["eva"] == 50 and e["roic"] == pytest.approx(0.15)


def test_ipo_pricing_and_lot():
    res = st.ipo_pricing(metric=100, multiple=20, net_debt=0, ev_basis=False, pre_shares=100, discount_low=0.10, discount_high=0.20, fresh_issue=360, ofs_shares=10)
    assert res["fair"] == 20
    hi = res["band"]["high"]  # price 18 → 20 new shares, 120 post
    assert hi["price"] == pytest.approx(18) and hi["new_shares"] == pytest.approx(20) and hi["market_cap"] == pytest.approx(2160)
    assert hi["float"] == pytest.approx(30 / 120) and hi["issue_size"] == pytest.approx(360 + 180)
    ev = st.ipo_pricing(100, 10, 200, True, 100, 0, 0, 0, 0)
    assert ev["fair"] == pytest.approx(8)
    assert st.india_lot(500) == 28 and st.india_lot(20000) == 1


def test_tools_demo():
    from bonrein.ib.core import REGISTRY
    import bonrein.ib.api  # noqa: F401
    for tid in ("ddm", "sotp", "residual"):
        t = REGISTRY[tid]
        x = t.inputs({"ticker": "DEMO"})
        x = t.inputs({**x, **{k: v for k, v in t.prefill(x).items() if not k.startswith("_")}})
        r = t.run(x)
        assert r.data["football"]["low"] <= r.data["football"]["high"], tid
        assert r.to_excel()
    r = REGISTRY["ipo"].run(REGISTRY["ipo"].inputs({"peers": "", "multiple": 25}))
    assert any(tb.name.startswith("SEBI") for tb in r.tables)


def test_beta_floor():
    assert st.usable_beta(-0.2)[0] == st.BETA_FLOOR and st.usable_beta(1.3) == (1.3, None) and st.usable_beta(None)[0] == 1.0
