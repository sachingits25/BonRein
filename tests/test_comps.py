import numpy as np
import pandas as pd
import pytest

from bonrein.ib import comps


def test_outlier_mask_tukey():
    s = pd.Series([10, 11, 12, 13, 50.0])
    m = comps.outlier_mask(s)
    assert m.tolist() == [False, False, False, False, True]
    assert not comps.outlier_mask(pd.Series([1, 100, 3.0])).any()  # too few values to judge


def test_summary_stats_and_exclusion():
    df = pd.DataFrame({"EV/EBITDA": [8.0, 10.0, 12.0, 14.0, 60.0]})
    st = comps.summary(df, ["EV/EBITDA"])
    assert st.at["Median", "EV/EBITDA"] == 12 and st.at["Mean", "EV/EBITDA"] == pytest.approx(20.8)
    assert st.at["25th percentile", "EV/EBITDA"] == 10 and st.at["75th percentile", "EV/EBITDA"] == 14
    ex = pd.DataFrame({"EV/EBITDA": comps.outlier_mask(df["EV/EBITDA"])})
    st2 = comps.summary(df, ["EV/EBITDA"], ex)
    assert st2.at["Mean", "EV/EBITDA"] == pytest.approx(11.0) and st2.at["High", "EV/EBITDA"] == 14


def test_implied_values_hand_checked():
    stats = pd.DataFrame({"EV/EBITDA": [9.0, 10.0, 11.0], "P/E": [15.0, 18.0, 20.0]}, index=["25th percentile", "Median", "75th percentile"])
    target = {"ebitda": 200.0, "net_income": 100.0, "net_debt": 300.0, "shares": 50.0}
    imp = comps.implied_values(stats, target).set_index("Multiple")
    # EV/EBITDA median: EV = 10 × 200 = 2,000; equity = 2,000 − 300 = 1,700; per share = 34
    assert imp.at["EV/EBITDA", "Mid EV"] == 2000 and imp.at["EV/EBITDA", "Mid per share"] == pytest.approx(34)
    assert imp.at["EV/EBITDA", "Low per share"] == pytest.approx((9 * 200 - 300) / 50)
    # P/E median: equity = 18 × 100 = 1,800; per share = 36
    assert imp.at["P/E", "Mid per share"] == pytest.approx(36)


def test_negative_multiples_blanked():
    df = pd.DataFrame({"EV": [100.0, 100.0], "Revenue": [50.0, 50.0], "EBITDA": [-10.0, 20.0], "Market cap": [80.0, 80.0], "Net income": [-5.0, 4.0],
                       "EV/Revenue": [np.nan] * 2, "EV/EBITDA": [np.nan] * 2, "P/E": [np.nan] * 2, "P/B": [np.nan] * 2,
                       "EBITDA margin": [np.nan] * 2, "Net margin": [np.nan] * 2})
    out = comps.recompute_multiples(df)
    assert np.isnan(out.at[0, "EV/EBITDA"]) and out.at[1, "EV/EBITDA"] == 5 and np.isnan(out.at[0, "P/E"]) and out.at[1, "P/E"] == 20


def test_comps_tool_demo_and_excel():
    from bonrein.ib.core import REGISTRY
    import bonrein.ib.api  # noqa: F401
    t = REGISTRY["comps"]
    r = t.run(t.inputs({"ticker": "DEMO", "manual": [{"ticker": "PRIV", "name": "Private Co", "market_cap": 5e9, "net_debt": 1e9, "revenue": 4e9, "ebitda": 8e8, "net_income": 3e8}]}))
    assert not [w for w in r.warnings if "No peers" in w]
    assert "PRIV" in r.tables[0].df["Ticker"].tolist()
    assert r.data["football"]["mid"] > 0
    xl = r.to_excel()
    from openpyxl import load_workbook
    import io
    ws = load_workbook(io.BytesIO(xl)).active
    formulas = [c.value for row in ws.iter_rows() for c in row if isinstance(c.value, str) and c.value.startswith("=")]
    assert any("MEDIAN" in f for f in formulas) and any("QUARTILE" in f for f in formulas)
