import pytest

from bonrein.ib import lbo


def test_irr_npv_moic():
    assert lbo.irr([-100, 110]) == pytest.approx(0.10)
    assert lbo.irr([-100, 0, 0, 0, 0, 200]) == pytest.approx(2 ** 0.2 - 1)
    assert lbo.irr([-100, 30, 40, 50]) == pytest.approx(0.0889633947, abs=1e-8)  # known: 8.896%
    assert lbo.npv(0.1, [-100, 110]) == pytest.approx(0)
    assert lbo.irr([100, 50]) is None  # no sign change
    assert lbo.moic(400, 700) == 1.75


def simple(**kw):
    base = dict(ebitda=100, revenue=500, entry_multiple=8, exit_multiple=8, exit_year=5, revenue_growth=0, da_pct=0, capex_pct=0, nwc_pct=0,
                tax_rate=0, fees_pct=0, senior_x=4, senior_rate=0.10, senior_amort=0, sub_x=0, sub_rate=0.1, sweep=0)
    base.update(kw)
    return lbo.LBOInputs(**base)


def test_no_sweep_cash_builds_hand_checked():
    m = lbo.run_model(simple())
    # equity 800 − 400 = 400; FCF 100 − 40 interest = 60 a year; exit equity 800 − (400 − 300) = 700
    assert m["equity0"] == 400
    assert m["schedule"]["Free cash flow"].tolist() == pytest.approx([60] * 5)
    assert m["exit_equity"] == pytest.approx(700)
    assert m["moic"] == pytest.approx(1.75)
    assert m["irr"] == pytest.approx(1.75 ** 0.2 - 1)


def test_full_sweep_hand_checked():
    m = lbo.run_model(simple(sweep=1.0))
    # debt: 400 → 340 → 274 → 201.4 → 121.54 → 33.694
    assert m["schedule"]["Senior debt (end)"].tolist() == pytest.approx([340, 274, 201.4, 121.54, 33.694])
    assert m["exit_equity"] == pytest.approx(800 - 33.694)


def test_amortisation_and_sub_debt():
    m = lbo.run_model(simple(senior_amort=0.10, sub_x=1, sub_rate=0.12, sweep=0))
    s = m["schedule"]
    assert s["Mandatory repayment"].iloc[0] == pytest.approx(40)
    assert s["Senior debt (end)"].iloc[0] == pytest.approx(360)
    assert s["Sub interest"].iloc[0] == pytest.approx(12)
    assert s["Sub debt (end)"].iloc[-1] == pytest.approx(100)  # bullet


def test_attribution_adds_up():
    i = simple(revenue_growth=0.05, exit_multiple=9, fees_pct=0.02, sweep=0.5)
    m = lbo.run_model(i)
    a = lbo.returns_attribution(i, m)
    assert a["Value created"].iloc[:4].sum() == pytest.approx(a.at["Total equity gain", "Value created"])


def test_too_much_debt_raises():
    with pytest.raises(ValueError):
        lbo.sources_uses(simple(senior_x=9))


def test_tool_demo():
    from bonrein.ib.core import REGISTRY
    import bonrein.ib.api  # noqa: F401
    t = REGISTRY["lbo"]
    pre = t.prefill(t.inputs({"ticker": "DEMO"}))
    r = t.run(t.inputs({"ticker": "DEMO", **pre}))
    assert r.metrics[0]["label"] == "IRR" and r.data.get("football")
    r.to_excel()
