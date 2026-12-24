"""Module 5: comparable company analysis (trading comps).

Value a company by how the market prices similar companies: take peers' multiples (EV/EBITDA, EV/Revenue, P/E...),
summarise them (median, quartiles), and apply them to the target's own revenue, EBITDA or earnings.
"""
from __future__ import annotations

import io
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd

from . import charts, data
from .core import DISCLAIMER, Field, Result, Table, Tool, register

MULTIPLES = ["EV/Revenue", "EV/EBITDA", "P/E", "P/B", "PEG"]
COLS = ["Ticker", "Company", "Market cap", "EV", "Revenue", "EBITDA", "Net income", "Revenue growth", "EBITDA margin", "Net margin"] + MULTIPLES
FMT = {"Market cap": "money", "EV": "money", "Revenue": "money", "EBITDA": "money", "Net income": "money", "Revenue growth": "pct",
       "EBITDA margin": "pct", "Net margin": "pct", **{m: "x" for m in MULTIPLES}}
METRIC_FOR = {"EV/Revenue": ("revenue", "ev"), "EV/EBITDA": ("ebitda", "ev"), "P/E": ("net_income", "equity"), "P/B": ("book_value", "equity")}


def row_from_snapshot(s: dict) -> dict:
    return {"Ticker": s["ticker"], "Company": s["name"], "Market cap": s["market_cap"], "EV": s["enterprise_value"], "Revenue": s["revenue"],
            "EBITDA": s["ebitda"], "Net income": s["net_income"], "Revenue growth": s["revenue_growth"], "EBITDA margin": s["ebitda_margin"],
            "Net margin": s["net_margin"], "EV/Revenue": s["ev_revenue"], "EV/EBITDA": s["ev_ebitda"], "P/E": s["pe"], "P/B": s["pb"], "PEG": s["peg"],
            "_currency": s["currency"]}


def recompute_multiples(df: pd.DataFrame) -> pd.DataFrame:
    """Fill multiples from the raw numbers where missing: EV/Revenue = EV ÷ revenue, EV/EBITDA = EV ÷ EBITDA (positive EBITDA only),
    P/E = market cap ÷ net income (profitable only)."""
    df = df.copy()
    pos = lambda s: s.where(s > 0)  # noqa: E731
    df["EV/Revenue"] = df["EV/Revenue"].fillna(df["EV"] / pos(df["Revenue"]))
    df["EV/EBITDA"] = df["EV/EBITDA"].fillna(df["EV"] / pos(df["EBITDA"]))
    df["P/E"] = df["P/E"].fillna(df["Market cap"] / pos(df["Net income"]))
    df["EBITDA margin"] = df["EBITDA margin"].fillna(df["EBITDA"] / pos(df["Revenue"]))
    df["Net margin"] = df["Net margin"].fillna(df["Net income"] / pos(df["Revenue"]))
    for m in ("EV/EBITDA", "P/E", "EV/Revenue", "P/B"):
        df.loc[df[m] <= 0, m] = np.nan  # negative multiples are meaningless for valuation
    return df


def outlier_mask(s: pd.Series, k: float = 1.5) -> pd.Series:
    """Tukey's rule: outside [Q1 − k·IQR, Q3 + k·IQR]. Needs at least 4 values; otherwise nothing is flagged."""
    v = s.dropna()
    if len(v) < 4:
        return pd.Series(False, index=s.index)
    q1, q3 = v.quantile(0.25), v.quantile(0.75)
    iqr = q3 - q1
    return ((s < q1 - k * iqr) | (s > q3 + k * iqr)).fillna(False)


def summary(df: pd.DataFrame, cols: list[str], exclude: pd.DataFrame | None = None) -> pd.DataFrame:
    """Mean, median, 25th/75th percentile, high and low of each column (excluded cells left out)."""
    d = df[cols].astype(float)
    if exclude is not None:
        d = d.mask(exclude.reindex(columns=cols, fill_value=False).astype(bool))
    return pd.DataFrame({"Mean": d.mean(), "Median": d.median(), "25th percentile": d.quantile(0.25), "75th percentile": d.quantile(0.75),
                         "High": d.max(), "Low": d.min(), "Count": d.count()}).T


def implied_values(stats: pd.DataFrame, target: dict) -> pd.DataFrame:
    """Apply peer multiples (25th percentile, median, 75th percentile) to the target.
    EV multiples: implied EV = multiple × target metric, equity value = EV − net debt.
    Equity multiples (P/E, P/B): equity value = multiple × net income (or book value).
    Per-share value = equity value ÷ shares outstanding."""
    rows = []
    nd = target.get("net_debt") or 0
    sh = target.get("shares")
    for m, (metric, kind) in METRIC_FOR.items():
        base = target.get(metric)
        if m not in stats.columns or base is None or base <= 0:
            continue
        rec = {"Multiple": m, "Target metric": base}
        for lab, col in (("Low", "25th percentile"), ("Mid", "Median"), ("High", "75th percentile")):
            mult = stats.at[col, m]
            if pd.isna(mult):
                rec[f"{lab} per share"] = np.nan
                continue
            ev = mult * base if kind == "ev" else mult * base + nd
            eq = ev - nd
            rec[f"{lab} multiple"] = mult
            rec[f"{lab} EV"] = ev
            rec[f"{lab} equity"] = eq
            rec[f"{lab} per share"] = eq / sh if sh else np.nan
        rows.append(rec)
    return pd.DataFrame(rows)


def gather(tickers: list[str]) -> list[dict]:
    with ThreadPoolExecutor(8) as ex:
        return list(ex.map(lambda t: data.snapshot(t), tickers))


def _manual_rows(rows: list[dict]) -> list[dict]:
    out = []
    for r in rows or []:
        if not (r.get("ticker") or r.get("name")):
            continue
        mc, debt, cash = r.get("market_cap"), r.get("net_debt"), None
        out.append({"Ticker": (r.get("ticker") or r.get("name")).upper(), "Company": r.get("name") or r.get("ticker"), "Market cap": mc,
                    "EV": (mc + (debt or 0)) if mc is not None else None, "Revenue": r.get("revenue"), "EBITDA": r.get("ebitda"),
                    "Net income": r.get("net_income"), "Revenue growth": r.get("growth"), "EBITDA margin": None, "Net margin": None,
                    "EV/Revenue": None, "EV/EBITDA": None, "P/E": None, "P/B": None, "PEG": None, "_currency": None})
    return out


def run_comps(x: dict) -> Result:
    target_t = x["ticker"]
    peers = [p for p in (x.get("peers") or []) if p and p != target_t] or data.peers_for(target_t, int(x.get("n_peers") or 8))
    snaps = gather([target_t] + peers)
    target = data.apply_overrides(snaps[0], {k: x.get(k) for k in ("price", "shares", "revenue", "ebitda", "net_income") if x.get(k) is not None})
    cur = target["currency"]
    r = Result(f"{target['name']} ({target_t}) · Comparable companies", currency=cur, disclaimer=True)
    rows = [row_from_snapshot(s) for s in snaps[1:] if s.get("market_cap") or s.get("revenue")]
    rows += _manual_rows(x.get("manual"))
    missing = [s["ticker"] for s in snaps[1:] if not (s.get("market_cap") or s.get("revenue"))]
    if missing:
        r.warnings.append(f"No data for {', '.join(missing)}; left out. Add them by hand in 'Manual peers' if needed.")
    if not rows:
        r.warnings.append("No peers with data. Enter peer tickers or add peers manually.")
        return r
    peers_df = recompute_multiples(pd.DataFrame(rows))
    curs = {c for c in peers_df["_currency"].dropna()}
    if len(curs | {cur}) > 1:
        r.warnings.append(f"Peers report in different currencies ({', '.join(sorted(curs | {cur}))}). Multiples are comparable; sizes are not.")
    flags = pd.DataFrame({m: outlier_mask(peers_df[m]) for m in MULTIPLES})
    excl = flags if x.get("exclude_outliers") else None
    stats = summary(peers_df, MULTIPLES + ["Revenue growth", "EBITDA margin", "Net margin"], excl)
    tdf = recompute_multiples(pd.DataFrame([row_from_snapshot(target)]))

    show = peers_df[COLS].copy()
    show["Outliers"] = [", ".join(m for m in MULTIPLES if flags.at[i, m]) for i in peers_df.index]
    st = stats.reindex(columns=COLS).drop(index="Count")
    st["Ticker"] = st.index
    st["Company"] = ""
    st["Outliers"] = ""
    target_row = tdf[COLS].assign(Outliers="", Company=tdf["Company"] + " (target)")
    table = pd.concat([target_row, show, st], ignore_index=True)
    r.tables.append(Table("Comparable companies", table, fmt=FMT, currency=cur,
                          note=("Statistics exclude flagged outliers (Tukey 1.5×IQR rule). " if excl is not None else "Outliers are flagged but included. ")
                          + "Negative multiples are blanked. TTM figures from Yahoo Finance."))
    imp = implied_values(stats, target)
    if not imp.empty:
        cols_show = ["Multiple", "Target metric", "Low multiple", "Mid multiple", "High multiple", "Low per share", "Mid per share", "High per share"]
        r.tables.append(Table("Implied valuation of the target", imp.reindex(columns=cols_show),
                              fmt={"Target metric": "money", "Low multiple": "x", "Mid multiple": "x", "High multiple": "x",
                                   "Low per share": "price", "Mid per share": "price", "High per share": "price"}, currency=cur,
                              note="Low = peers' 25th percentile multiple, mid = median, high = 75th percentile. EV → equity: minus net debt."))
        ff = [{"label": f"Comps {row['Multiple']}", "low": row.get("Low per share"), "high": row.get("High per share"), "mid": row.get("Mid per share")}
              for _, row in imp.iterrows() if pd.notna(row.get("Low per share")) and pd.notna(row.get("High per share"))]
        if ff:
            r.charts.append(("Implied value per share", charts.ranges(ff, "Implied value per share from peer multiples", target.get("price"))))
        lows, highs = imp["Low per share"].dropna(), imp["High per share"].dropna()
        mids = imp["Mid per share"].dropna()
        if len(mids):
            r.metric("Implied value (median of methods)", float(mids.median()), "price", tone="gold")
            r.metric("Range (25th–75th pct)", f"{_p(lows.min(), cur)} – {_p(highs.max(), cur)}", "text")
            if target.get("price"):
                r.metric("Upside vs current price", float(mids.median()) / target["price"] - 1, "pct",
                         tone="up" if mids.median() >= target["price"] else "down")
        r.data["football"] = {"label": "Trading comps", "low": float(lows.quantile(0.25)) if len(lows) else None,
                              "high": float(highs.quantile(0.75)) if len(highs) else None, "mid": float(mids.median()) if len(mids) else None}
    r.metric("Current price", target.get("price"), "price")
    r.metric("Peers", len(peers_df), "int")
    r.metric("Median EV/EBITDA", stats.at["Median", "EV/EBITDA"], "x")
    r.metric("Median P/E", stats.at["Median", "P/E"], "x")
    plot = peers_df.set_index("Ticker")[["EV/EBITDA", "P/E"]].dropna(how="all")
    if not plot.empty:
        fig = charts.bars(list(plot.index), {"EV/EBITDA": plot["EV/EBITDA"].values, "P/E": plot["P/E"].values}, "Peer multiples")
        if pd.notna(tdf.at[0, "EV/EBITDA"]):
            fig.add_shape(type="line", xref="paper", x0=0, x1=1, y0=tdf.at[0, "EV/EBITDA"], y1=tdf.at[0, "EV/EBITDA"], line={"color": charts.RED, "dash": "dash"})
            fig.add_annotation(xref="paper", x=1, y=tdf.at[0, "EV/EBITDA"], text=f"{target_t} EV/EBITDA", showarrow=False, font={"color": charts.RED}, xanchor="right")
        r.charts.append(("Peer multiples", fig))
    sc = peers_df.dropna(subset=["Revenue growth", "EV/Revenue"])
    if len(sc) >= 3:
        import plotly.graph_objects as go
        fig = go.Figure(go.Scatter(x=sc["Revenue growth"], y=sc["EV/Revenue"], mode="markers+text", text=sc["Ticker"], textposition="top center", name="Peers"))
        if pd.notna(tdf.at[0, "Revenue growth"]) and pd.notna(tdf.at[0, "EV/Revenue"]):
            fig.add_trace(go.Scatter(x=[tdf.at[0, "Revenue growth"]], y=[tdf.at[0, "EV/Revenue"]], mode="markers+text", text=[target_t],
                                     marker={"size": 14, "color": charts.GOLD, "symbol": "star"}, name="Target", textposition="top center"))
        charts.base(fig, "Growth vs valuation (EV/Revenue)", xtitle="Revenue growth", ytitle="EV/Revenue", legend=False)
        fig.update_xaxes(tickformat=".0%")
        r.charts.append(("Growth vs valuation", fig))
    r.excel = lambda: comps_excel(table, imp, target, cur, len(peers_df), excl)
    return r


def _p(v, cur):
    return "N/A" if v is None or pd.isna(v) else ("₹" if cur == "INR" else "$") + f"{v:,.2f}"


def comps_excel(table: pd.DataFrame, imp: pd.DataFrame, target: dict, cur: str, n_peers: int, excl: pd.DataFrame | None = None) -> bytes:
    """A banking-style comps sheet: target row, peer rows, statistics rows as live Excel formulas
    (=MEDIAN, =QUARTILE...), and an implied valuation block that recalculates if a peer multiple is edited."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter
    from .export import GOLD, NAVY, number_format, style_header, xl_text
    wb = Workbook()
    ws = wb.active
    ws.title = "Comps"
    ws["A1"] = xl_text(f"{target['name']} – Comparable companies analysis")
    ws["A1"].font = Font(bold=True, size=14, color=NAVY)
    ws["A2"] = f"Currency: {cur} · Source: Yahoo Finance (TTM) · {DISCLAIMER}"
    ws["A2"].font = Font(italic=True, color="8A93A3")
    cols = COLS
    hr = 4
    for j, c in enumerate(cols, 1):
        ws.cell(row=hr, column=j, value=c)
    style_header(ws, hr, len(cols))
    body = table.iloc[: 1 + n_peers]
    thin = Side(style="thin", color="D0D5DD")
    for i, (_, row) in enumerate(body.iterrows()):
        rr = hr + 1 + i
        for j, c in enumerate(cols, 1):
            v = row[c]
            v = None if (isinstance(v, float) and np.isnan(v)) else v
            if (excl is not None and i >= 1 and c in excl.columns and isinstance(v, (int, float))
                    and bool(excl.iloc[i - 1][c])):
                v = f"{v:.1f}x (outlier, excluded)"     # text: Excel's statistics skip it, as the app's do
            cell = ws.cell(row=rr, column=j, value=xl_text(v))
            if c in FMT and isinstance(v, (int, float)):
                cell.number_format = number_format(FMT[c], cur)
            if i == 0:
                cell.fill = PatternFill("solid", fgColor="FFF4D6")
                cell.font = Font(bold=True)
        if i == 0:
            for j in range(1, len(cols) + 1):
                ws.cell(row=rr, column=j).border = Border(bottom=Side(style="medium", color=GOLD))
    first, last = hr + 2, hr + n_peers + 1  # peer rows (target excluded from statistics)
    sr = last + 2
    stats = [("Mean", "AVERAGE({r})"), ("Median", "MEDIAN({r})"), ("25th percentile", "QUARTILE({r},1)"), ("75th percentile", "QUARTILE({r},3)"),
             ("High", "MAX({r})"), ("Low", "MIN({r})")]
    stat_row = {}
    for k, (lab, f) in enumerate(stats):
        rr = sr + k
        stat_row[lab] = rr
        ws.cell(row=rr, column=1, value=lab).font = Font(bold=True)
        for j, c in enumerate(cols, 1):
            if c in FMT and c not in ("Market cap", "EV", "Revenue", "EBITDA", "Net income"):
                L = get_column_letter(j)
                cell = ws.cell(row=rr, column=j, value=f"=IFERROR({f.format(r=f'{L}{first}:{L}{last}')},\"\")")
                cell.number_format = number_format(FMT[c], cur)
                cell.font = Font(bold=True)
                cell.fill = PatternFill("solid", fgColor="EEF1F6")
    # implied valuation with formulas
    ir = sr + len(stats) + 2
    ws.cell(row=ir, column=1, value="Implied valuation").font = Font(bold=True, size=12, color=NAVY)
    ws.cell(row=ir + 1, column=1, value="Net debt")
    ws.cell(row=ir + 1, column=2, value=target.get("net_debt") or 0).number_format = number_format("money", cur)
    ws.cell(row=ir + 2, column=1, value="Shares outstanding")
    ws.cell(row=ir + 2, column=2, value=target.get("shares")).number_format = "#,##0"
    ws.cell(row=ir + 3, column=1, value="Current price")
    ws.cell(row=ir + 3, column=2, value=target.get("price")).number_format = number_format("price", cur)
    head = ["Multiple", "Target metric", "25th pct multiple", "Median multiple", "75th pct multiple", "Low per share", "Mid per share", "High per share", "Mid upside"]
    hr2 = ir + 5
    for j, c in enumerate(head, 1):
        ws.cell(row=hr2, column=j, value=c)
    style_header(ws, hr2, len(head))
    nd, sh, px = f"$B${ir + 1}", f"$B${ir + 2}", f"$B${ir + 3}"
    for k, (_, row) in enumerate(imp.iterrows()):
        rr = hr2 + 1 + k
        m = row["Multiple"]
        L = get_column_letter(cols.index(m) + 1)
        ws.cell(row=rr, column=1, value=m)
        ws.cell(row=rr, column=2, value=row["Target metric"]).number_format = number_format("money", cur)
        for j, lab in ((3, "25th percentile"), (4, "Median"), (5, "75th percentile")):
            ws.cell(row=rr, column=j, value=f"={L}{stat_row[lab]}").number_format = '0.0"x"'
        ev_kind = METRIC_FOR[m][1] == "ev"
        for j, src in ((6, 3), (7, 4), (8, 5)):
            S = get_column_letter(src)
            fml = f"=IFERROR(({S}{rr}*B{rr}-{nd})/{sh},\"\")" if ev_kind else f"=IFERROR(({S}{rr}*B{rr})/{sh},\"\")"
            ws.cell(row=rr, column=j, value=fml).number_format = number_format("price", cur)
        ws.cell(row=rr, column=9, value=f"=IFERROR(G{rr}/{px}-1,\"\")").number_format = "0.0%"
    for j in range(1, len(cols) + 1):
        ws.column_dimensions[get_column_letter(j)].width = 16 if j > 2 else (12 if j == 1 else 30)
    ws.freeze_panes = ws.cell(row=hr + 1, column=3)
    for row in ws.iter_rows(min_row=hr, max_row=last):
        for c in row:
            c.alignment = Alignment(horizontal="right" if c.column > 2 else "left")
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def prefill_comps(x: dict) -> dict:
    t = x.get("ticker")
    return {"peers": data.peers_for(t, int(x.get("n_peers") or 8)), "_note": "Suggested peers: same industry, closest in market value. Edit the list as you like."}


register(Tool(
    id="comps", name="Comparable companies", group="Valuation", icon="⇄", order=30,
    desc="Trading comps: peers' multiples with mean/median/quartiles, outlier flags, and the implied value of the target. Excel export with live formulas.",
    fields=[
        Field("ticker", "Target company", "ticker", "AAPL", help="The company you are valuing."),
        Field("peers", "Peer companies", "tickers", [], help="Comma-separated tickers. Blank = auto-suggest same-industry peers (click 'Load company data')."),
        Field("n_peers", "Number of suggested peers", "int", 8, help="How many peers to suggest automatically."),
        Field("exclude_outliers", "Exclude outliers from statistics", "bool", True,
              help="Leave out multiples outside 1.5× the interquartile range (Tukey's rule)."),
        Field("price", "Target price override", "number", None, group="Manual overrides", help="Blank = live price."),
        Field("shares", "Target shares override", "number", None, group="Manual overrides"),
        Field("revenue", "Target revenue override", "number", None, group="Manual overrides"),
        Field("ebitda", "Target EBITDA override", "number", None, group="Manual overrides"),
        Field("net_income", "Target net income override", "number", None, group="Manual overrides"),
        Field("manual", "Manual peers (private or missing companies)", "grid", [], group="Manual overrides",
              columns=[{"name": "ticker", "label": "Ticker / ID"}, {"name": "name", "label": "Name"}, {"name": "market_cap", "label": "Market cap", "type": "number"},
                       {"name": "net_debt", "label": "Net debt", "type": "number"}, {"name": "revenue", "label": "Revenue", "type": "number"},
                       {"name": "ebitda", "label": "EBITDA", "type": "number"}, {"name": "net_income", "label": "Net income", "type": "number"},
                       {"name": "growth", "label": "Revenue growth", "type": "percent"}],
              help="Add peers that have no ticker. EV = market cap + net debt."),
    ],
    run=run_comps, prefill=prefill_comps,
))
