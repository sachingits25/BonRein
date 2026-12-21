"""Banker review (session 3): each wrong client number a fresh reviewer proved by hand, now fixed."""
import io

import numpy as np
import pytest
from openpyxl import load_workbook

import bonrein.ib.api  # noqa: F401  (registers the tools)
from bonrein.ib import data
from bonrein.ib.core import REGISTRY


def run(tool, prefill=True, **x):
    t = REGISTRY[tool]
    pre = t.prefill(t.inputs(dict(x))) if (prefill and t.prefill) else {}
    pre = {k: v for k, v in pre.items() if not k.startswith("_")}
    return t.run(t.inputs({**pre, **x}))


def metric(r, start):
    return next(m for m in r.metrics if m["label"].startswith(start))


def test_merger_across_currencies_converts_or_refuses():
    was = data.is_offline()
    data.set_offline(True)
    try:
        with pytest.raises(ValueError, match="exchange rate"):
            run("merger", acquirer="DEMO", ticker="DEMOIN.NS")
    finally:
        data.set_offline(was)
    good = run("merger", acquirer="DEMO", ticker="DEMOIN.NS", fx_rate=85)
    assert metric(good, "EPS accretion")["value"] == pytest.approx(-0.391, abs=0.002)   # reviewer's hand number
    mixed = run("merger", acquirer="DEMO", ticker="DEMOIN.NS", fx_rate=1)             # what the old code effectively did
    assert metric(mixed, "EPS accretion")["value"] < -1                                 # -107%: nonsense
    assert any("converted" in n for n in good.notes)


def test_lbo_max_price_assumes_no_multiple_expansion():
    m = metric(run("lbo", ticker="DEMO"), "Max price")
    assert m["value"] == pytest.approx(40.02, abs=0.05)      # reviewer: 9.30x in and out; was 52.26 with a 13.7x exit
    assert "entry and exit" in m["sub"]


@pytest.mark.parametrize("method", ["Gordon growth", "Exit multiple"])
def test_dcf_football_range_comes_from_the_method_used(method):
    f = run("dcf", ticker="DEMO", tv_method=method).data["football"]
    assert f["low"] <= f["mid"] <= f["high"], f            # exit method: was mid 52.35 above a 38.25-52.17 range
    assert ("exit multiple" in f["label"]) == (method == "Exit multiple")


def test_dcf_mid_year_gordon_in_python_and_excel():
    r = run("dcf", ticker="DEMO", mid_year=True)
    assert metric(r, "Value per share")["value"] == pytest.approx(46.15, abs=0.02)      # reviewer's hand number (was 44.59)
    ws = load_workbook(io.BytesIO(r.to_excel()))["DCF"]
    fs = [c.value for row in ws.iter_rows() for c in row if isinstance(c.value, str) and c.value.startswith("=")]
    assert any(f.startswith("=CHOOSE(") and "AVERAGE(" in f and "-0.5*" in f for f in fs)  # PV of TV row
    assert sum("-0.5*" in f and "IFERROR" in f for f in fs) >= 25                        # Gordon sensitivity cells too


def test_comps_excel_statistics_skip_the_outliers_the_app_skips():
    hot = {"ticker": "HOT", "name": "Hot Co", "market_cap": 7e10, "net_debt": 2e9, "revenue": 5e9, "ebitda": 2.4e9, "net_income": 1e9}
    r = run("comps", prefill=False, ticker="DEMO", exclude_outliers=True, manual=[hot])
    ws = load_workbook(io.BytesIO(r.to_excel())).active
    hdr = [c.value for c in ws[4]]
    j = hdr.index("EV/EBITDA") + 1
    col, k = [], 6                                  # row 5 is the target; peers follow until the blank row
    while ws.cell(row=k, column=1).value:
        col.append(ws.cell(row=k, column=j).value)
        k += 1
    assert any(isinstance(v, str) and v.endswith("(outlier, excluded)") for v in col)
    app_median = r.tables[0].df.set_index("Ticker").loc["Median", "EV/EBITDA"]
    assert np.median([v for v in col if isinstance(v, (int, float))]) == pytest.approx(app_median)  # what Excel's MEDIAN sees
