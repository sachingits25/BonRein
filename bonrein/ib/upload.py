"""Module 4: upload any Excel/CSV, clean it, detect column types and chart it automatically.

Cleaning handles what real finance spreadsheets do: title rows above the header, merged header cells, blank rows
and columns, numbers stored as text with ₹ / $ / commas / % / (brackets for negatives).
"""
from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import pandas as pd

from . import charts, store
from .core import Field, Result, Table, Tool, register

THEMES = {
    "Bonrein": charts.PALETTE,
    "Navy & gold": ["#0B1F3A", "#C9A227", "#3D5A80", "#E0C068", "#98C1D9", "#7A6C2E"],
    "Greens": ["#0B6E4F", "#08A045", "#6BBF59", "#A7D676", "#D8F3C4", "#3F7D20"],
    "Greyscale": ["#111111", "#444444", "#777777", "#999999", "#BBBBBB", "#DDDDDD"],
    "Vivid": ["#E63946", "#457B9D", "#F4A261", "#2A9D8F", "#8338EC", "#FFB703"],
}
CHART_TYPES = ["auto", "line", "bar", "horizontal bar", "stacked bar", "scatter", "pie", "donut", "heatmap", "area"]
PRESETS = ["none", "Sales report", "Expense breakdown", "P&L trend", "Budget vs actual (variance)"]


# ------------------------------------------------------------------ reading and cleaning
def sheet_names(path: Path) -> list[str]:
    p = Path(path)
    if p.suffix.lower() in (".csv", ".txt"):
        return []
    try:
        return pd.ExcelFile(p).sheet_names
    except Exception:
        return []


def to_number(s: pd.Series) -> pd.Series:
    """Text to numbers: strips ₹ $ € £ , spaces, 'Rs', turns (123) into -123 and 12% into 0.12. Non-numbers -> NaN."""
    if pd.api.types.is_numeric_dtype(s):
        return s.astype(float)
    t = s.astype(str).str.strip()
    pct = t.str.endswith("%")
    t = (t.str.replace(r"(?i)^rs\.?\s*", "", regex=True).str.replace(r"[₹$€£,\s]", "", regex=True)
         .str.replace(r"^\((.*)\)$", r"-\1", regex=True).str.rstrip("%"))
    t = t.replace({"": np.nan, "-": np.nan, "–": np.nan, "nan": np.nan, "None": np.nan, "NaN": np.nan})
    x = pd.to_numeric(t, errors="coerce")
    return x.where(~pct, x / 100)


def _header_row(raw: pd.DataFrame) -> int:
    """The first row that looks like a header: at least half its non-blank cells are text and it has 2+ cells."""
    for i in range(min(len(raw), 15)):
        row = raw.iloc[i].dropna()
        if len(row) >= max(2, 0.5 * raw.shape[1]) and (row.map(lambda v: isinstance(v, str)).mean() >= 0.5):
            return i
    return 0


def clean_frame(raw: pd.DataFrame) -> pd.DataFrame:
    """Find the header, merge two-row headers, drop blank rows/columns, convert numeric text and dates."""
    raw = raw.dropna(how="all").dropna(axis=1, how="all").reset_index(drop=True)
    if raw.empty:
        return raw
    h = _header_row(raw)
    header = raw.iloc[h].copy()
    # merged header cells arrive as blanks after the first cell: carry the label right
    # (a single-cell row above is a title, not a group header)
    above = raw.iloc[h - 1].ffill() if h > 0 and raw.iloc[h - 1].notna().sum() >= 2 else None
    names = []
    for j, v in enumerate(header):
        name = "" if pd.isna(v) else str(v).strip()
        if above is not None and pd.notna(above.iloc[j]) and str(above.iloc[j]).strip() and str(above.iloc[j]).strip() != name:
            name = f"{str(above.iloc[j]).strip()} {name}".strip()
        names.append(name or f"Column {j + 1}")
    seen = {}
    for j, n in enumerate(names):  # unique names
        if n in seen:
            seen[n] += 1
            names[j] = f"{n} ({seen[n]})"
        else:
            seen[n] = 1
    df = raw.iloc[h + 1:].copy()
    df.columns = names
    # a second header row of mostly text under a merged header (e.g. "Q1 | Q2" under "2024")
    first = df.iloc[0].dropna() if len(df) else pd.Series(dtype=object)
    if len(df) > 2 and len(first) >= 2 and first.map(lambda v: isinstance(v, str)).mean() >= 0.75             and df.iloc[1:].map(lambda v: isinstance(v, (int, float)) and not pd.isna(v)).mean().mean() > 0.3:
        top = pd.Series(names).where(~pd.Series(names).str.startswith("Column "))
        top = top.ffill().fillna("")
        df.columns = [f"{a} {b}".strip() if isinstance(b, str) else a for a, b in zip(top, df.iloc[0])]
        df = df.iloc[1:]
    df = df.dropna(how="all").reset_index(drop=True)
    df = df[~df.apply(lambda r: r.astype(str).str.strip().isin(["", "nan", "None"]).all(), axis=1)]
    for c in df.columns:
        col = df[c]
        num = to_number(col)
        nonblank = col.notna() & (col.astype(str).str.strip() != "")
        if nonblank.sum() and num[nonblank].notna().mean() >= 0.8:
            df[c] = num
            continue
        if col.dtype == object:
            dt = pd.to_datetime(col, errors="coerce", format="mixed")
            if nonblank.sum() and dt[nonblank].notna().mean() >= 0.8 and not col.astype(str).str.fullmatch(r"\d{1,3}").all():
                df[c] = dt
                continue
            df[c] = col.map(lambda v: v.strip() if isinstance(v, str) else v)
    return df.reset_index(drop=True)


def read_table(path: Path, sheet: str | None = None) -> pd.DataFrame:
    """Read and clean one sheet (the first by default) of an Excel or CSV file."""
    p = Path(path)
    if p.suffix.lower() in (".csv", ".txt"):
        for enc in ("utf-8-sig", "latin-1"):
            try:
                raw = pd.read_csv(p, header=None, dtype=object, sep=None, engine="python", encoding=enc)
                break
            except UnicodeDecodeError:
                continue
    else:
        raw = pd.read_excel(p, sheet_name=sheet or 0, header=None, dtype=object)
    return clean_frame(raw)


def column_types(df: pd.DataFrame) -> dict[str, str]:
    """date | numeric | categorical for every column. Year-like integers (1990-2100) in a column named like
    'year' count as dates."""
    out = {}
    for c in df.columns:
        s = df[c]
        if pd.api.types.is_datetime64_any_dtype(s):
            out[c] = "date"
        elif pd.api.types.is_numeric_dtype(s):
            vals = s.dropna()
            yearish = len(vals) and re.search(r"year|fy|yr", str(c), re.I) and vals.between(1900, 2100).all() and (vals % 1 == 0).all()
            out[c] = "date" if yearish else "numeric"
        else:
            out[c] = "categorical"
    return out


# ------------------------------------------------------------------ chart engine
def auto_chart_plan(df: pd.DataFrame, types: dict[str, str]) -> list[dict]:
    """Choose charts from the column types:
    date + number -> line; category + number -> bar; one category + one number with few categories -> donut too;
    two numbers -> scatter with trend line; 3+ numbers -> correlation heatmap."""
    dates = [c for c, t in types.items() if t == "date"]
    nums = [c for c, t in types.items() if t == "numeric"]
    cats = [c for c, t in types.items() if t == "categorical" and 1 < df[c].nunique() <= max(50, len(df) // 2)]
    plan = []
    if dates and nums:
        plan.append({"type": "line", "x": dates[0], "y": nums[:6]})
    if cats and nums:
        plan.append({"type": "bar", "x": cats[0], "y": nums[:3]})
        if df[cats[0]].nunique() <= 12 and (df[nums[0]].dropna() >= 0).all():
            plan.append({"type": "donut", "x": cats[0], "y": [nums[0]]})
    if len(nums) >= 2:
        plan.append({"type": "scatter", "x": nums[0], "y": [nums[1]]})
    if len(nums) >= 3:
        plan.append({"type": "heatmap", "x": None, "y": nums[:15]})
    if not plan and nums:
        plan.append({"type": "bar", "x": None, "y": nums[:3]})
    return plan


def aggregate(df: pd.DataFrame, x: str | None, ys: list[str], how: str = "sum", top_n: int = 0, sort: str = "none") -> pd.DataFrame:
    """Group by x (sum/mean/count/max/min), then sort and keep the top N rows."""
    if x is None:
        out = df[ys].copy()
        out.index = range(1, len(out) + 1)
    else:
        g = df.groupby(x, dropna=True)[ys]
        out = getattr(g, how)() if how in ("sum", "mean", "max", "min", "median") else g.count()
    if sort == "descending":
        out = out.sort_values(ys[0], ascending=False)
    elif sort == "ascending":
        out = out.sort_values(ys[0], ascending=True)
    if top_n and top_n > 0 and len(out) > top_n:
        if sort == "none":
            out = out.sort_values(ys[0], ascending=False)
        out = out.head(top_n)
    return out


def make_chart(df: pd.DataFrame, spec: dict, how: str = "sum", top_n: int = 0, sort: str = "none", palette: list[str] | None = None):
    import plotly.graph_objects as go
    typ, x, ys = spec["type"], spec.get("x"), [y for y in spec.get("y", []) if y in df.columns]
    if not ys:
        return None, ""
    title = spec.get("title") or (f"{', '.join(ys[:3])} by {x}" if x else ", ".join(ys[:3]))
    if typ == "heatmap":
        corr = df[ys].corr()
        fig = charts.heatmap(corr, "Correlation between numeric columns", ".2f", center=0)
        return fig, "Correlation matrix"
    if typ == "scatter":
        d = df[[x, ys[0]]].dropna()
        fig = go.Figure(go.Scatter(x=d[x], y=d[ys[0]], mode="markers", name=ys[0], marker={"color": (palette or charts.PALETTE)[0]}))
        if len(d) >= 3:
            b, a = np.polyfit(d[x].astype(float), d[ys[0]].astype(float), 1)
            xs = np.linspace(d[x].min(), d[x].max(), 50)
            r2 = np.corrcoef(d[x], d[ys[0]])[0, 1] ** 2
            fig.add_trace(go.Scatter(x=xs, y=a + b * xs, mode="lines", name=f"Trend (R² = {r2:.2f})", line={"color": (palette or charts.PALETTE)[1], "dash": "dash"}))
        charts.base(fig, f"{ys[0]} vs {x}", xtitle=x, ytitle=ys[0])
        return fig, f"{ys[0]} vs {x}"
    if typ == "line" or typ == "area":
        d = df[[x] + ys].dropna(subset=[x]).sort_values(x)
        if d[x].duplicated().any():
            d = d.groupby(x)[ys].agg(how if how != "count" else "count").reset_index()
        fig = go.Figure()
        for i, y in enumerate(ys):
            fig.add_trace(go.Scatter(x=d[x], y=d[y], name=y, mode="lines", fill="tozeroy" if typ == "area" else None,
                                     line={"color": (palette or charts.PALETTE)[i % len(palette or charts.PALETTE)]}))
        return charts.base(fig, title), title
    agg = aggregate(df, x, ys, how, top_n, sort)
    labels = list(agg.index)
    if typ in ("pie", "donut"):
        fig = charts.pie(labels, agg[ys[0]].values, f"Share of {ys[0]}" + (f" by {x}" if x else ""), hole=0.45 if typ == "donut" else 0)
        fig.update_traces(marker={"colors": palette or charts.PALETTE})
        return fig, f"Share of {ys[0]}"
    fig = charts.bars(labels, {y: agg[y].values for y in ys}, title, horizontal=typ == "horizontal bar", stacked=typ == "stacked bar")
    if palette:
        for i, tr in enumerate(fig.data):
            tr.marker.color = palette[i % len(palette)]
    return fig, title


# ------------------------------------------------------------------ insights
def summary_stats(df: pd.DataFrame) -> pd.DataFrame:
    nums = df.select_dtypes("number")
    if nums.empty:
        return pd.DataFrame()
    d = nums.describe().T
    d["sum"] = nums.sum()
    d["missing"] = nums.isna().sum()
    return d[["count", "sum", "mean", "std", "min", "25%", "50%", "75%", "max", "missing"]].rename(columns={"50%": "median"})


def insights(df: pd.DataFrame, types: dict[str, str]) -> list[str]:
    """Plain-English observations: totals, largest values, growth first-to-last, outliers (> 3 standard deviations)."""
    out = []
    nums = [c for c, t in types.items() if t == "numeric"]
    dates = [c for c, t in types.items() if t == "date"]
    cats = [c for c, t in types.items() if t == "categorical"]
    out.append(f"{len(df):,} rows and {len(df.columns)} columns: {len(nums)} numeric, {len(dates)} date, {len(cats)} text.")
    for c in nums[:4]:
        s = df[c].dropna()
        if s.empty:
            continue
        line = f"{c}: total {s.sum():,.2f}, average {s.mean():,.2f}, range {s.min():,.2f} to {s.max():,.2f}."
        if cats:
            g = df.groupby(cats[0])[c].sum().sort_values(ascending=False)
            if len(g) > 1:
                line += f" Largest {cats[0]}: {g.index[0]} ({g.iloc[0]:,.2f}, {g.iloc[0] / g.sum() * 100:.0f}% of total)." if g.sum() else ""
        if dates:
            d = df[[dates[0], c]].dropna().sort_values(dates[0])
            if len(d) >= 2 and d[c].iloc[0] > 0:
                line += f" Change from first to last {dates[0]}: {(d[c].iloc[-1] / d[c].iloc[0] - 1) * 100:+.1f}%."
        z = (s - s.mean()) / s.std() if s.std() > 0 else s * 0
        n_out = int((z.abs() > 3).sum())
        if n_out:
            line += f" {n_out} outlier{'s' if n_out > 1 else ''} more than 3 standard deviations from the mean."
        out.append(line)
    if df.isna().sum().sum():
        worst = df.isna().sum().sort_values(ascending=False)
        out.append(f"Missing values: {int(worst.sum()):,} in total; most in '{worst.index[0]}' ({int(worst.iloc[0])}).")
    return out


# ------------------------------------------------------------------ presets
def _find(df: pd.DataFrame, types: dict, kind: str, words: list[str]) -> str | None:
    cols = [c for c, t in types.items() if t == kind]
    for w in words:
        for c in cols:
            if re.search(w, str(c), re.I):
                return c
    return cols[0] if cols else None


def preset_charts(df: pd.DataFrame, types: dict, preset: str, palette: list[str]) -> tuple[list, list[Table], list[str]]:
    figs, tables, notes = [], [], []
    date = _find(df, types, "date", ["date", "month", "period", "year"])
    cat = _find(df, types, "categorical", ["product", "region", "category", "customer", "item", "segment", "department", "account", "head", "line"])
    if preset == "Sales report":
        amt = _find(df, types, "numeric", ["sales", "revenue", "amount", "value", "total"])
        if date and amt:
            d = df[[date, amt]].dropna().set_index(date)[amt]
            if pd.api.types.is_datetime64_any_dtype(df[date]):
                d = d.resample("ME").sum()
                d.index = d.index.strftime("%Y-%m")
            else:
                d = d.groupby(level=0).sum()
            figs.append((f"{amt} by month", charts.bars(list(d.index), {amt: d.values}, f"{amt} by period")))
            if len(d) >= 2:
                notes.append(f"Latest period {amt}: {d.iloc[-1]:,.2f} ({(d.iloc[-1] / d.iloc[-2] - 1) * 100:+.1f}% vs previous)." if d.iloc[-2] else "")
        if cat and amt:
            a = aggregate(df, cat, [amt], "sum", 10, "descending")
            figs.append((f"Top {cat} by {amt}", charts.bars(list(a.index), {amt: a[amt].values}, f"Top 10 {cat} by {amt}", horizontal=True)))
            tables.append(Table(f"{amt} by {cat}", a.assign(Share=a[amt] / df[amt].sum()).rename_axis(cat), fmt={amt: "num", "Share": "pct"}))
    elif preset == "Expense breakdown":
        amt = _find(df, types, "numeric", ["expense", "cost", "amount", "spend", "value"])
        if cat and amt:
            a = aggregate(df, cat, [amt], "sum", 0, "descending")
            if len(a) > 8:
                other = a.iloc[8:].sum()
                a = pd.concat([a.iloc[:8], pd.DataFrame({amt: [other[amt]]}, index=["Other"])])
            figs.append(("Expense share", charts.pie(list(a.index), a[amt].values, f"{amt} by {cat}")))
            figs.append(("Expenses ranked", charts.bars(list(a.index), {amt: a[amt].values}, f"{amt} by {cat}", horizontal=True)))
            tables.append(Table("Expense breakdown", a.assign(Share=a[amt] / a[amt].sum()).rename_axis(cat), fmt={amt: "num", "Share": "pct"}))
            notes.append(f"The biggest expense line is {a.index[0]} at {a[amt].iloc[0] / a[amt].sum() * 100:.0f}% of the total.")
    elif preset == "P&L trend":
        x = date or (cat if cat else None)
        lines = [c for c, t in types.items() if t == "numeric" and re.search(r"revenue|sales|income|profit|expense|cost|ebitda|margin", str(c), re.I)] or \
                [c for c, t in types.items() if t == "numeric"][:4]
        if x and lines:
            d = df[[x] + lines].dropna(subset=[x])
            fig, _ = make_chart(d, {"type": "line" if date else "bar", "x": x, "y": lines}, palette=palette)
            figs.append(("P&L trend", fig))
            rev = next((c for c in lines if re.search("revenue|sales", c, re.I)), None)
            prof = next((c for c in lines if re.search("profit|net income|ebitda", c, re.I)), None)
            if rev and prof:
                m = d.set_index(x)[prof] / d.set_index(x)[rev]
                figs.append(("Margin", charts.line(m.rename(f"{prof} / {rev}"), f"{prof} margin", pct_axis=True)))
    elif preset == "Budget vs actual (variance)":
        bud = _find(df, types, "numeric", ["budget", "plan", "target", "forecast"])
        act = _find(df, types, "numeric", ["actual", "real", "achieved"])
        if bud and act and bud != act:
            key = cat or date
            d = df.groupby(key)[[bud, act]].sum() if key else df[[bud, act]]
            d["Variance"] = d[act] - d[bud]
            d["Variance %"] = d["Variance"] / d[bud].where(d[bud] != 0)
            figs.append(("Budget vs actual", charts.bars(list(d.index), {bud: d[bud].values, act: d[act].values}, "Budget vs actual")))
            fig = charts.bars(list(d.index), {"Variance %": d["Variance %"].values}, "Variance vs budget (%)", pct_axis=True)
            fig.update_traces(marker_color=[charts.GREEN if (v or 0) >= 0 else charts.RED for v in d["Variance %"].fillna(0)])
            figs.append(("Variance", fig))
            tables.append(Table("Budget vs actual", d.rename_axis(key or "Row"), fmt={bud: "num", act: "num", "Variance": "num", "Variance %": "pct"}))
            tot_b, tot_a = d[bud].sum(), d[act].sum()
            notes.append(f"Total actual {tot_a:,.2f} vs budget {tot_b:,.2f}: {(tot_a / tot_b - 1) * 100:+.1f}%." if tot_b else "")
            worst = d["Variance"].idxmin()
            notes.append(f"Largest shortfall: {worst} ({d.loc[worst, 'Variance']:,.2f}).")
        else:
            notes.append("Budget vs actual needs two number columns named like 'Budget' and 'Actual'.")
    if not figs and preset != "none":
        notes.append(f"The '{preset}' preset could not find the columns it needs; showing automatic charts instead.")
    return figs, tables, [n for n in notes if n]


def file_pattern(name: str) -> str:
    """Files that differ only by dates/numbers share preferences: 'Sales_2024_Q3.xlsx' -> 'sales_#_q#.xlsx'."""
    return re.sub(r"\d+", "#", (name or "").lower().strip())


# ------------------------------------------------------------------ sample data
def sample_frame() -> pd.DataFrame:
    rng = np.random.default_rng(7)
    months = pd.date_range("2024-01-31", periods=18, freq="ME")
    rows = []
    for m in months:
        for region in ("North", "South", "East", "West"):
            for prod in ("Steel coils", "Rebar", "Pipes"):
                budget = 100 + 30 * ("Steel" in prod) + rng.normal(0, 5)
                rows.append({"Month": m, "Region": region, "Product": prod, "Budget (₹ Cr)": round(budget, 2),
                             "Actual (₹ Cr)": round(budget * (1 + rng.normal(0.02, 0.08)), 2), "Units": int(rng.integers(800, 1600))})
    return pd.DataFrame(rows)


# ------------------------------------------------------------------ tool
def run_upload(x: dict) -> Result:
    from .api import upload_path
    name = "Sample data (demo)"
    if x.get("file"):
        p = upload_path(x["file"])
        side = p.with_suffix(p.suffix + ".name")
        name = side.read_text(encoding="utf-8") if side.exists() else p.name
        df = read_table(p, x.get("sheet") or None)
    else:
        df = sample_frame()
    pattern = file_pattern(name)
    r = Result(f"{name} · Auto charts")
    if df.empty:
        r.warnings.append("The sheet is empty after cleaning.")
        return r
    prefs = {k: x.get(k) for k in ("chart_type", "x_col", "y_cols", "theme", "agg", "top_n", "sort", "preset")}
    if x.get("use_saved", True):
        saved = [p for p in store.list_items("chart_pref") if p.get("pattern") == pattern]
        if saved:
            sp = saved[-1]["prefs"]
            if all(prefs.get(k) in (None, "", "auto", "none", 0, "sum", "Bonrein") for k in prefs):  # untouched form -> apply saved
                prefs.update({k: v for k, v in sp.items() if v not in (None, "")})
                r.notes.append(f"Applied your saved preferences for files like '{pattern}'.")
    if x.get("remember"):
        old = [p for p in store.list_items("chart_pref") if p.get("pattern") == pattern]
        store.save("chart_pref", {"id": old[-1]["id"] if old else None, "pattern": pattern, "prefs": prefs})
        r.notes.append(f"Preferences saved for files like '{pattern}'. They will be applied next time.")
    types = column_types(df)
    palette = THEMES.get(prefs.get("theme") or "Bonrein", charts.PALETTE)
    r.metric("Rows", len(df), "int")
    r.metric("Columns", len(df.columns), "int")
    r.metric("Numeric columns", sum(t == "numeric" for t in types.values()), "int")
    r.metric("Date columns", sum(t == "date" for t in types.values()), "int")
    r.blocks.append({"type": "text", "title": "Insights", "text": "\n".join("• " + s for s in insights(df, types))})
    r.tables.append(Table("Detected column types", pd.DataFrame({"Column": list(types), "Type": list(types.values()),
                                                                 "Missing": [int(df[c].isna().sum()) for c in types],
                                                                 "Example": [str(df[c].dropna().iloc[0])[:40] if df[c].notna().any() else "" for c in types]}),
                          fmt={"Missing": "int"}))
    preset = prefs.get("preset") or "none"
    if preset != "none":
        figs, tables, notes = preset_charts(df, types, preset, palette)
        r.charts += figs
        r.tables += tables
        r.notes += notes
    ct = prefs.get("chart_type") or "auto"
    ycols = prefs.get("y_cols")
    ycols = [c.strip() for c in ycols.split(",")] if isinstance(ycols, str) and ycols.strip() else (ycols or [])
    if ct != "auto" or prefs.get("x_col") or ycols:
        nums = [c for c, t in types.items() if t == "numeric"]
        xcol = prefs.get("x_col") or next((c for c, t in types.items() if t in ("date", "categorical")), None)
        spec = {"type": "line" if ct == "auto" else ct, "x": xcol if xcol in df.columns else None,
                "y": [c for c in ycols if c in df.columns] or nums[:3]}
        if ct in ("heatmap",):
            spec["y"] = nums[:15]
        fig, title = make_chart(df, spec, prefs.get("agg") or "sum", int(prefs.get("top_n") or 0), prefs.get("sort") or "none", palette)
        if fig is not None:
            r.charts.insert(0, (f"Your chart: {title}", fig))
        missing = [c for c in ycols if c not in df.columns]
        if missing:
            r.warnings.append(f"Columns not found: {', '.join(missing)}. Available: {', '.join(map(str, df.columns))}.")
    if preset == "none" or not r.charts:
        for spec in auto_chart_plan(df, types):
            fig, title = make_chart(df, spec, prefs.get("agg") or "sum", int(prefs.get("top_n") or 0), prefs.get("sort") or "none", palette)
            if fig is not None:
                r.charts.append((title, fig))
    st = summary_stats(df)
    if not st.empty:
        r.tables.append(Table("Summary statistics", st.rename_axis("Column"), fmt={"*": "num", "count": "int", "missing": "int"}))
    r.tables.append(Table("Cleaned data", df.head(5000), fmt={c: "num" for c, t in types.items() if t == "numeric"},
                          note=f"First {min(len(df), 5000):,} of {len(df):,} rows after cleaning." if len(df) > 5000 else "After cleaning."))
    return r


register(Tool(
    id="upload", name="Excel upload & auto charts", group="Tools", icon="⇪", order=80,
    desc="Upload any Excel or CSV. Bonrein cleans it, detects column types, draws the right charts, writes key insights, and remembers your chart preferences for similar files.",
    fields=[
        Field("file", "Excel / CSV file", "file", None, help="Any .xlsx, .xls or .csv. Without a file, a sample sales dataset is used."),
        Field("sheet", "Sheet", "select", "", options=[""], help="Which sheet to read (first by default)."),
        Field("preset", "Finance preset", "select", "none", options=PRESETS,
              help="Ready-made analyses: Sales report, Expense breakdown, P&L trend, Budget vs actual. Columns are found by name."),
        Field("chart_type", "Chart type", "select", "auto", options=CHART_TYPES, group="Preferences", help="'auto' picks charts from the column types."),
        Field("x_col", "X / category column", "text", "", group="Preferences", help="Column for the x-axis or the categories. Blank = automatic."),
        Field("y_cols", "Value columns", "text", "", group="Preferences", help="Comma-separated numeric columns to plot. Blank = automatic."),
        Field("agg", "Aggregation", "select", "sum", options=["sum", "mean", "count", "median", "max", "min"], group="Preferences",
              help="How rows with the same category are combined."),
        Field("top_n", "Top N", "int", 0, group="Preferences", help="Keep only the N largest categories (0 = all)."),
        Field("sort", "Sort", "select", "none", options=["none", "descending", "ascending"], group="Preferences"),
        Field("theme", "Colour theme", "select", "Bonrein", options=list(THEMES), group="Preferences"),
        Field("remember", "Remember these preferences for similar files", "bool", False, group="Preferences",
              help="Saved per file-name pattern (numbers ignored), so 'Sales_2025_Q1' and 'Sales_2025_Q2' share settings."),
    ],
    run=run_upload,
))
