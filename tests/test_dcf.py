import io

import numpy as np
import pytest

from bonrein.ib import dcf


def toy(**kw):
    base = dict(base_revenue=100, growth=[0.10] * 3, ebit_margin=[0.20] * 3, tax_rate=0.25, da_pct=0.05, capex_pct=0.05, nwc_pct=0.10,
                wacc=0.10, terminal_growth=0.02, exit_multiple=8, net_debt=50, shares=10)
    base.update(kw)
    return dcf.DCFInputs(**base)


def test_capm_and_wacc():
    assert dcf.capm(0.04, 1.2, 0.05) == pytest.approx(0.10)
    assert dcf.wacc(600, 400, 0.10, 0.05, 0.25) == pytest.approx(0.075)  # 0.6×10% + 0.4×5%×0.75
    with pytest.raises(ValueError):
        dcf.wacc(0, 0, 0.1, 0.05, 0.25)


def test_paths():
    assert dcf.path("constant", 0.1, 0.0, 3) == [0.1, 0.1, 0.1]
    assert dcf.path("step-down", 0.10, 0.04, 4) == pytest.approx([0.10, 0.08, 0.06, 0.04])
    assert dcf.path("manual", 0, 0, 4, [0.12, 0.1]) == [0.12, 0.1, 0.1, 0.1]


def test_projection_hand_checked():
    p = dcf.project(toy())
    # year 1: revenue 110, EBIT 22, NOPAT 16.5, D&A 5.5, capex 5.5, ΔNWC 1.0 -> FCFF 15.5
    assert p["Revenue"].tolist() == pytest.approx([110, 121, 133.1])
    assert p["FCFF"].tolist() == pytest.approx([15.5, 17.05, 18.755])
    assert p["PV of FCFF"].tolist() == pytest.approx([15.5 / 1.1] * 3)  # growth = WACC, so each PV is equal


def test_gordon_valuation_hand_checked():
    v = dcf.value(toy())
    pv_fcf = 3 * 15.5 / 1.1
    tv = 18.755 * 1.02 / 0.08                     # 239.12625
    assert v["gordon"] == pytest.approx(tv)
    assert v["pv_tv"] == pytest.approx(tv / 1.1 ** 3)
    assert v["ev"] == pytest.approx(pv_fcf + tv / 1.331)        # 221.93
    assert v["per_share"] == pytest.approx((pv_fcf + tv / 1.331 - 50) / 10)  # 17.19


def test_exit_multiple_and_average():
    v = dcf.value(toy(tv_method="exit"))
    ebitda3 = 133.1 * 0.25                        # EBIT 20% + D&A 5%
    assert v["exit"] == pytest.approx(ebitda3 * 8)
    assert v["pv_tv"] == pytest.approx(ebitda3 * 8 / 1.331)
    va = dcf.value(toy(tv_method="average"))
    assert va["tv"] == pytest.approx((v["exit"] + v["gordon"]) / 2)


def test_mid_year_raises_value():
    a, b = dcf.value(toy()), dcf.value(toy(mid_year=True))
    assert b["proj"]["Discount period"].tolist() == [0.5, 1.5, 2.5]
    assert b["pv_fcf"] == pytest.approx(a["pv_fcf"] * 1.1 ** 0.5)
    # Gordon continues the mid-year stream, so it is discounted N - 0.5 years (banker review, session 3)
    assert b["pv_tv"] == pytest.approx(a["pv_tv"] * 1.1 ** 0.5)
    # an exit multiple is a year-end price: still N years
    ae, be = dcf.value(toy(tv_method="exit")), dcf.value(toy(tv_method="exit", mid_year=True))
    assert be["pv_tv"] == pytest.approx(ae["pv_tv"])


def test_wacc_below_growth_gives_nan_not_crash():
    v = dcf.value(toy(wacc=0.02, terminal_growth=0.03))
    assert np.isnan(v["gordon"])


def test_sensitivity_centre_matches_base():
    inp = toy()
    s = dcf.sensitivity(inp, [0.09, 0.10, 0.11], [0.01, 0.02, 0.03], "growth")
    assert s.loc["10.0%", "2.0%"] == pytest.approx(dcf.value(inp)["per_share"])
    assert s.loc["9.0%", "2.0%"] > s.loc["11.0%", "2.0%"]  # lower WACC -> higher value
    assert s.loc["10.0%", "3.0%"] > s.loc["10.0%", "1.0%"]


def test_dcf_tool_demo_and_excel_formulas():
    from bonrein.ib.core import REGISTRY
    import bonrein.ib.api  # noqa: F401
    t = REGISTRY["dcf"]
    pre = t.prefill(t.inputs({"ticker": "DEMO"}))
    assert pre["base_revenue"] > 0 and pre["shares"] > 0
    r = t.run(t.inputs({"ticker": "DEMO", **pre}))
    assert r.metrics[0]["label"] == "Value per share" and r.metrics[0]["value"] > 0
    assert len([tb for tb in r.tables if tb.heat]) == 2
    from openpyxl import load_workbook
    ws = load_workbook(io.BytesIO(r.to_excel()))["DCF"]
    f = [c.value for row in ws.iter_rows() for c in row if isinstance(c.value, str) and c.value.startswith("=")]
    assert any("SUMPRODUCT" in x for x in f) and any("CHOOSE" in x for x in f) and len(f) > 80


def test_dcf_tool_needs_revenue():
    from bonrein.ib.core import REGISTRY
    t = REGISTRY["dcf"]
    with pytest.raises(ValueError):
        t.run(t.inputs({"ticker": "", "shares": 10}))
