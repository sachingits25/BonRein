import io

import numpy as np
import pandas as pd
import pytest

from bonrein.ib import upload as up


def messy_excel(tmp_path):
    """A realistic messy workbook: a title row, a blank row, merged header, ₹ text numbers, brackets, %."""
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "Sales"
    ws["A1"] = "Quarterly sales report"  # title row
    ws.append([])
    ws.append(["Region", "Product", "Sales", "Margin", "Date"])
    ws.append(["North", "Rebar", "₹1,200", "12%", "2024-01-31"])
    ws.append([None, None, None, None, None])  # blank row
    ws.append(["South", "Pipes", "(300)", "8%", "2024-02-29"])
    ws.append(["East", "Rebar", "2,500.50", "15%", "2024-03-31"])
    ws.append(["West", "Coils", "Rs. 900", "10%", "2024-04-30"])
    p = tmp_path / "Sales_2024_Q1.xlsx"
    wb.save(p)
    return p


def test_to_number():
    s = up.to_number(pd.Series(["₹1,200", "(300)", "12%", "Rs. 5", "", "abc", "$3.5"]))
    assert s.iloc[0] == 1200 and s.iloc[1] == -300 and s.iloc[2] == pytest.approx(0.12) and s.iloc[3] == 5
    assert np.isnan(s.iloc[4]) and np.isnan(s.iloc[5]) and s.iloc[6] == 3.5


def test_clean_messy_workbook(tmp_path):
    df = up.read_table(messy_excel(tmp_path))
    assert list(df.columns) == ["Region", "Product", "Sales", "Margin", "Date"]
    assert len(df) == 4  # title + blank rows dropped
    assert df["Sales"].tolist() == [1200, -300, 2500.5, 900]
    types = up.column_types(df)
    assert types == {"Region": "categorical", "Product": "categorical", "Sales": "numeric", "Margin": "numeric", "Date": "date"}


def test_merged_two_row_header():
    raw = pd.DataFrame([["Item", "2024", None, "2025", None], [None, "Q1", "Q2", "Q1", "Q2"], ["Sales", 1, 2, 3, 4], ["Cost", 0.5, 1, 1.5, 2]], dtype=object)
    df = up.clean_frame(raw)
    assert "2024 Q2" in df.columns and "2025 Q1" in df.columns
    assert df.loc[df.iloc[:, 0] == "Sales", "2025 Q2"].iloc[0] == 4


def test_auto_chart_rules():
    df = up.sample_frame()
    plan = up.auto_chart_plan(df, up.column_types(df))
    kinds = [p["type"] for p in plan]
    assert kinds[0] == "line"  # date + number
    assert "bar" in kinds and "scatter" in kinds and "heatmap" in kinds


def test_aggregate_top_n_sort():
    df = pd.DataFrame({"c": list("aabbbc"), "v": [1, 2, 3, 4, 5, 10]})
    a = up.aggregate(df, "c", ["v"], "sum", top_n=2, sort="descending")
    assert list(a.index) == ["b", "c"] and a["v"].tolist() == [12, 10]
    assert up.aggregate(df, "c", ["v"], "count")["v"].tolist() == [2, 3, 1]


def test_file_pattern():
    assert up.file_pattern("Sales_2024_Q3.xlsx") == up.file_pattern("sales_2025_q1.XLSX") == "sales_#_q#.xlsx"


def test_presets_and_insights_on_sample():
    df = up.sample_frame()
    types = up.column_types(df)
    figs, tables, notes = up.preset_charts(df, types, "Budget vs actual (variance)", up.THEMES["Bonrein"])
    assert len(figs) == 2 and tables[0].df["Variance"].sum() == pytest.approx(df["Actual (₹ Cr)"].sum() - df["Budget (₹ Cr)"].sum())
    for p in up.PRESETS[1:]:
        up.preset_charts(df, types, p, up.THEMES["Bonrein"])
    ins = up.insights(df, types)
    assert ins[0].startswith(f"{len(df):,} rows")


def test_upload_tool_with_saved_preferences(tmp_path, monkeypatch):
    from bonrein.ib import api
    from bonrein.ib.core import REGISTRY
    p = messy_excel(tmp_path)
    monkeypatch.setattr(api, "UPLOADS", tmp_path)
    fid = "0123456789ab.xlsx"
    (tmp_path / fid).write_bytes(p.read_bytes())
    (tmp_path / (fid + ".name")).write_text("Sales_2024_Q1.xlsx", encoding="utf-8")
    t = REGISTRY["upload"]
    r = t.run(t.inputs({"file": fid, "chart_type": "bar", "x_col": "Region", "y_cols": "Sales", "remember": True}))
    assert r.charts and any("saved" in n for n in r.notes)
    r2 = t.run(t.inputs({"file": fid}))  # untouched form -> saved prefs applied
    assert any("Applied your saved preferences" in n for n in r2.notes)
    assert r2.charts[0][0].startswith("Your chart")
    r3 = t.run(t.inputs({}))  # no file -> sample data
    assert r3.charts and r3.to_excel()
