"""Module 6: precedent transactions.

Value a company by what buyers actually paid for similar companies: EV/Revenue and EV/EBITDA paid in past deals,
plus the control premium over the pre-announcement share price. Free M&A data isn't available, so deals live in a
local database the user fills by hand or by importing Excel/CSV. A small sample of FICTIONAL deals is included for
demonstration and is clearly marked.
"""
from __future__ import annotations

import pandas as pd

from . import charts, data, store
from .comps import outlier_mask
from .core import Field, Result, Table, Tool, register

DEAL_TYPES = ["Strategic acquisition", "Financial sponsor (LBO)", "Merger", "Minority stake", "Asset purchase", "Other"]
COLUMNS = [
    {"name": "date", "label": "Date", "type": "date"}, {"name": "target", "label": "Target"}, {"name": "acquirer", "label": "Acquirer"},
    {"name": "sector", "label": "Sector"}, {"name": "deal_type", "label": "Deal type", "type": "select", "options": DEAL_TYPES},
    {"name": "currency", "label": "Currency", "type": "select", "options": ["USD", "INR"]},
    {"name": "ev", "label": "Deal EV", "type": "number", "help": "Enterprise value paid (equity price + debt assumed − cash)."},
    {"name": "revenue", "label": "Target revenue (LTM)", "type": "number"}, {"name": "ebitda", "label": "Target EBITDA (LTM)", "type": "number"},
    {"name": "premium", "label": "Premium paid", "type": "percent", "help": "Offer price vs undisturbed share price before the announcement."},
    {"name": "sample", "label": "Sample?", "type": "bool"},
]

SAMPLE_DEALS = [  # FICTIONAL companies and numbers, for demonstration only
    ("2019-03-14", "Sample: Northwind Metals", "Sample: Atlas Industries", "Basic Materials", "Strategic acquisition", "USD", 4.2e9, 3.5e9, 6.1e8, 0.28),
    ("2020-08-02", "Sample: Kestrel Steel", "Sample: Orion Capital", "Basic Materials", "Financial sponsor (LBO)", "USD", 2.1e9, 2.4e9, 3.2e8, 0.31),
    ("2021-05-20", "Sample: Ganga Alloys", "Sample: Vardhan Group", "Basic Materials", "Strategic acquisition", "INR", 1.8e11, 1.5e11, 2.4e10, 0.22),
    ("2021-11-09", "Sample: Ridge Software", "Sample: Helix Tech", "Technology", "Strategic acquisition", "USD", 12.5e9, 1.9e9, 4.8e8, 0.41),
    ("2022-02-17", "Sample: Lumen Analytics", "Sample: Granite Partners", "Technology", "Financial sponsor (LBO)", "USD", 6.3e9, 1.1e9, 3.1e8, 0.35),
    ("2022-09-30", "Sample: Deccan Pharma", "Sample: Sahyadri Health", "Healthcare", "Merger", "INR", 9.5e10, 4.2e10, 1.1e10, 0.18),
    ("2023-03-08", "Sample: Polar Foods", "Sample: Meridian Brands", "Consumer Defensive", "Strategic acquisition", "USD", 3.4e9, 2.6e9, 3.9e8, 0.26),
    ("2023-07-21", "Sample: Coastal Cement", "Sample: Bharat Infra", "Basic Materials", "Strategic acquisition", "INR", 6.6e10, 3.8e10, 7.9e9, 0.24),
    ("2024-01-11", "Sample: Vertex Payments", "Sample: Summit Financial", "Financial Services", "Strategic acquisition", "USD", 8.8e9, 1.6e9, 5.5e8, 0.37),
    ("2024-06-03", "Sample: Ironclad Fabrication", "Sample: Beacon Equity", "Industrials", "Financial sponsor (LBO)", "USD", 1.5e9, 1.3e9, 1.9e8, 0.29),
    ("2024-10-15", "Sample: Konkan Logistics", "Sample: Narmada Ports", "Industrials", "Strategic acquisition", "INR", 4.1e10, 2.2e10, 4.6e9, 0.21),
    ("2025-04-28", "Sample: Cobalt Cloud", "Sample: Helix Tech", "Technology", "Strategic acquisition", "USD", 21e9, 2.8e9, 7.4e8, 0.45),
]


def seed_sample() -> None:
    """Add the fictional sample deals once (never twice)."""
    if any(d.get("sample") for d in store.list_items("precedent")):
        return
    for d, t, a, s, ty, c, ev, rev, eb, pr in SAMPLE_DEALS:
        store.save("precedent", {"date": d, "target": t, "acquirer": a, "sector": s, "deal_type": ty, "currency": c, "ev": ev,
                                 "revenue": rev, "ebitda": eb, "premium": pr, "sample": True})


def deal_multiples(deals: pd.DataFrame) -> pd.DataFrame:
    """EV/Revenue = deal EV ÷ target revenue; EV/EBITDA = deal EV ÷ target EBITDA (positive EBITDA only)."""
    d = deals.copy()
    for c in ("ev", "revenue", "ebitda", "premium"):
        d[c] = pd.to_numeric(d.get(c), errors="coerce")
    d["EV/Revenue"] = d["ev"] / d["revenue"].where(d["revenue"] > 0)
    d["EV/EBITDA"] = d["ev"] / d["ebitda"].where(d["ebitda"] > 0)
    return d


def filter_deals(d: pd.DataFrame, sector: str = "", date_from: str = "", date_to: str = "", min_ev: float | None = None,
                 max_ev: float | None = None, deal_type: str = "All", include_sample: bool = True) -> pd.DataFrame:
    out = d.copy()
    dt = pd.to_datetime(out["date"], errors="coerce")
    if sector:
        out = out[out["sector"].fillna("").str.contains(sector, case=False, regex=False)]
    if date_from:
        out = out[dt.reindex(out.index) >= pd.Timestamp(date_from)]
    if date_to:
        out = out[dt.reindex(out.index) <= pd.Timestamp(date_to)]
    if min_ev is not None:
        out = out[out["ev"] >= min_ev]
    if max_ev is not None:
        out = out[out["ev"] <= max_ev]
    if deal_type and deal_type != "All":
        out = out[out["deal_type"] == deal_type]
    if not include_sample:
        out = out[~out["sample"].fillna(False).astype(bool)]
    return out


def import_deals(path) -> list[dict]:
    """Read deals from Excel/CSV. Column names are matched loosely (Date, Target, Acquirer, Sector, EV / Deal value, Revenue, EBITDA, Premium)."""
    from .upload import read_table
    df = read_table(path)
    key = {c: "".join(ch for ch in str(c).lower() if ch.isalnum()) for c in df.columns}
    want = {"date": ["date", "announced", "announcementdate"], "target": ["target", "company"], "acquirer": ["acquirer", "buyer", "bidder"],
            "sector": ["sector", "industry"], "deal_type": ["dealtype", "type"], "currency": ["currency", "ccy"],
            "ev": ["ev", "dealev", "dealvalue", "enterprisevalue", "value", "transactionvalue"], "revenue": ["revenue", "sales", "ltmrevenue"],
            "ebitda": ["ebitda", "ltmebitda"], "premium": ["premium", "premiumpaid", "controlpremium"]}
    found = {}
    for k, names in want.items():
        for c, n in key.items():
            if n in names and c not in found.values():
                found[k] = c
                break
    rows = []
    for _, r in df.iterrows():
        d = {k: r[c] for k, c in found.items()}
        if not d.get("target"):
            continue
        if "date" in d and pd.notna(d["date"]):
            d["date"] = pd.Timestamp(d["date"]).strftime("%Y-%m-%d")
        if d.get("premium") is not None and pd.notna(d["premium"]) and d["premium"] > 1.5:  # 25 meaning 25%
            d["premium"] = d["premium"] / 100
        d = {k: (None if (isinstance(v, float) and pd.isna(v)) else v) for k, v in d.items()}
        d["sample"] = False
        rows.append(d)
    return rows


def run_precedents(x: dict) -> Result:
    seed_sample()
    if x.get("deals") is not None:
        store.replace_all("precedent", [{**d, "sample": bool(d.get("sample"))} for d in x["deals"]])
    added = 0
    if x.get("file"):
        from .api import upload_path
        have = {(str(d.get("date")), str(d.get("target")).lower(), str(d.get("acquirer")).lower()) for d in store.list_items("precedent")}
        for d in import_deals(upload_path(x["file"])):
            k = (str(d.get("date")), str(d.get("target")).lower(), str(d.get("acquirer")).lower())
            if k not in have:  # re-running with the same file must not duplicate deals
                store.save("precedent", d)
                have.add(k)
                added += 1
    rows = store.list_items("precedent")
    t = x["ticker"]
    s = data.apply_overrides(data.snapshot(t), {k: x.get(k) for k in ("revenue", "ebitda", "price", "shares") if x.get(k) is not None})
    cur = s["currency"]
    r = Result(f"{s['name']} ({t}) · Precedent transactions", currency=cur, disclaimer=True, refill={"deals": rows})
    if added:
        r.notes.append(f"Imported {added} deals from the uploaded file.")
    if not rows:
        r.warnings.append("The deal database is empty. Add deals in the table or import an Excel/CSV file.")
        return r
    d = deal_multiples(pd.DataFrame(rows))
    sector = x.get("sector") if x.get("sector") is not None else (s.get("sector") or "")
    f = filter_deals(d, sector, x.get("date_from") or "", x.get("date_to") or "", x.get("min_ev"), x.get("max_ev"), x.get("deal_type") or "All",
                     x.get("include_sample", True))
    if f.empty and sector:
        r.warnings.append(f"No deals match sector '{sector}'. Showing all deals instead; clear or change the sector filter.")
        f = filter_deals(d, "", x.get("date_from") or "", x.get("date_to") or "", x.get("min_ev"), x.get("max_ev"), x.get("deal_type") or "All",
                         x.get("include_sample", True))
    if f["sample"].fillna(False).astype(bool).any():
        r.warnings.append("Includes SAMPLE deals: fictional companies and numbers for demonstration. Untick 'Include sample deals' for real analysis.")
    flags = pd.DataFrame({m: outlier_mask(f[m]) for m in ("EV/Revenue", "EV/EBITDA", "premium")})
    use = f[["EV/Revenue", "EV/EBITDA", "premium"]].mask(flags) if x.get("exclude_outliers") else f[["EV/Revenue", "EV/EBITDA", "premium"]]
    st = pd.DataFrame({"Mean": use.mean(), "Median": use.median(), "25th percentile": use.quantile(0.25), "75th percentile": use.quantile(0.75),
                       "High": use.max(), "Low": use.min(), "Count": use.count()}).T
    show = f[["date", "target", "acquirer", "sector", "deal_type", "currency", "ev", "revenue", "ebitda", "EV/Revenue", "EV/EBITDA", "premium"]].rename(
        columns={"date": "Date", "target": "Target", "acquirer": "Acquirer", "sector": "Sector", "deal_type": "Type", "currency": "Ccy",
                 "ev": "Deal EV", "revenue": "Revenue", "ebitda": "EBITDA", "premium": "Premium"}).sort_values("Date", ascending=False)
    stat_rows = st.rename(columns={"premium": "Premium"})[["EV/Revenue", "EV/EBITDA", "Premium"]].drop(index="Count").reset_index().rename(columns={"index": "Date"})
    tbl = pd.concat([show, stat_rows], ignore_index=True)
    r.tables.append(Table("Precedent transactions", tbl, currency=cur,
                          fmt={"Deal EV": "num0", "Revenue": "num0", "EBITDA": "num0", "EV/Revenue": "x", "EV/EBITDA": "x", "Premium": "pct"},
                          note="Deal values are in each deal's own currency. Multiples and premiums are currency-free."))
    # implied valuation
    nd, sh = s.get("net_debt") or 0, s.get("shares")
    imp = []
    for m, metric in (("EV/Revenue", "revenue"), ("EV/EBITDA", "ebitda")):
        base = s.get(metric)
        if not base or base <= 0 or pd.isna(st.at["Median", m]):
            continue
        rec = {"Method": m, "Target metric": base}
        for lab, row in (("Low", "25th percentile"), ("Mid", "Median"), ("High", "75th percentile")):
            ev = st.at[row, m] * base
            rec[f"{lab} multiple"] = st.at[row, m]
            rec[f"{lab} per share"] = (ev - nd) / sh if sh else None
        imp.append(rec)
    if s.get("price") and pd.notna(st.at["Median", "premium"]):
        imp.append({"Method": "Premium paid", "Target metric": s["price"],
                    **{f"{lab} multiple": st.at[row, "premium"] for lab, row in (("Low", "25th percentile"), ("Mid", "Median"), ("High", "75th percentile"))},
                    **{f"{lab} per share": s["price"] * (1 + st.at[row, "premium"]) for lab, row in (("Low", "25th percentile"), ("Mid", "Median"), ("High", "75th percentile"))}})
    if imp:
        # The premium is a percentage, not a multiple: in the multiples table its 25% showed as "0.3x" (app and Excel),
        # and a table's format is per column, so it gets its own table.
        mult_rows = [row for row in imp if row["Method"] != "Premium paid"]
        prem_rows = [row for row in imp if row["Method"] == "Premium paid"]
        if mult_rows:
            r.tables.append(Table("Implied value of the target", pd.DataFrame(mult_rows), currency=cur,
                                  fmt={"Target metric": "money", "Low multiple": "x", "Mid multiple": "x", "High multiple": "x",
                                       "Low per share": "price", "Mid per share": "price", "High per share": "price"},
                                  note="(multiple × target metric − net debt) ÷ shares."))
        if prem_rows:
            p_ = prem_rows[0]
            pdf = pd.DataFrame([{"Current price": p_["Target metric"],
                                 **{f"{lab} premium": p_[f"{lab} multiple"] for lab in ("Low", "Mid", "High")},
                                 **{f"{lab} per share": p_[f"{lab} per share"] for lab in ("Low", "Mid", "High")}}])
            r.tables.append(Table("Implied value from the premium paid", pdf, currency=cur,
                                  fmt={"Current price": "price", "Low premium": "pct", "Mid premium": "pct", "High premium": "pct",
                                       "Low per share": "price", "Mid per share": "price", "High per share": "price"},
                                  note="Current price × (1 + premium); low, mid and high are the 25th percentile, median and 75th percentile premium."))
        ff = [{"label": f"Precedents {row['Method']}", "low": row["Low per share"], "high": row["High per share"], "mid": row["Mid per share"]}
              for row in imp if row.get("Low per share") is not None]
        r.charts.append(("Implied value per share", charts.ranges(ff, "Implied value per share from precedent transactions", s.get("price"))))
        mids = [row["Mid per share"] for row in imp if row.get("Mid per share") is not None]
        lows = [row["Low per share"] for row in imp if row.get("Low per share") is not None]
        highs = [row["High per share"] for row in imp if row.get("High per share") is not None]
        if mids:
            mid = float(pd.Series(mids).median())
            r.metric("Implied value (median)", mid, "price", tone="gold")
            if s.get("price"):
                r.metric("Upside vs current price", mid / s["price"] - 1, "pct", tone="up" if mid >= s["price"] else "down")
            r.data["football"] = {"label": "Precedent transactions", "low": float(pd.Series(lows).median()), "high": float(pd.Series(highs).median()), "mid": mid}
    r.metric("Deals in the set", len(f), "int")
    r.metric("Median EV/EBITDA paid", st.at["Median", "EV/EBITDA"], "x")
    r.metric("Median EV/Revenue paid", st.at["Median", "EV/Revenue"], "x")
    r.metric("Median premium", st.at["Median", "premium"], "pct")
    plot = f.dropna(subset=["EV/EBITDA"]).sort_values("date")
    if len(plot):
        import plotly.graph_objects as go
        fig = go.Figure(go.Scatter(x=pd.to_datetime(plot["date"]), y=plot["EV/EBITDA"], mode="markers", text=plot["target"],
                                   marker={"size": (plot["ev"] / plot["ev"].max() * 30 + 8).fillna(10), "color": charts.BLUE, "opacity": 0.7},
                                   hovertemplate="%{text}<br>%{x|%b %Y}: %{y:.1f}x<extra></extra>", name="Deals"))
        med = st.at["Median", "EV/EBITDA"]
        fig.add_shape(type="line", xref="paper", x0=0, x1=1, y0=med, y1=med, line={"color": charts.GOLD, "dash": "dash"})
        charts.base(fig, "EV/EBITDA paid over time (bubble size = deal value)", ytitle="EV/EBITDA", legend=False)
        r.charts.append(("Multiples over time", fig))
    return r


def prefill_precedents(x: dict) -> dict:
    seed_sample()
    rows = store.list_items("precedent")
    s = data.info(x.get("ticker") or "")
    return {"deals": rows, "sector": s.get("sector") or "", "_note": f"{len(rows)} deals in the database. Sector filter set to the target's sector."}


register(Tool(
    id="precedents", name="Precedent transactions", group="Valuation", icon="⚖", order=31,
    desc="What acquirers paid for similar companies: EV/Revenue, EV/EBITDA and premiums from your deal database, filtered by sector, date and size, with the implied value of the target.",
    fields=[
        Field("ticker", "Target company", "ticker", "AAPL"),
        Field("sector", "Sector filter", "text", "", help="Only deals whose sector contains this text. Blank = all sectors."),
        Field("date_from", "Deals from", "date", "", help="Only deals announced on or after this date."),
        Field("date_to", "Deals to", "date", ""),
        Field("min_ev", "Minimum deal EV", "number", None, help="In the deals' own currency."),
        Field("max_ev", "Maximum deal EV", "number", None),
        Field("deal_type", "Deal type", "select", "All", options=["All"] + DEAL_TYPES),
        Field("include_sample", "Include sample deals", "bool", True, help="The sample deals are FICTIONAL, for demonstration only."),
        Field("exclude_outliers", "Exclude outliers", "bool", True, help="Leave out multiples outside 1.5× the interquartile range."),
        Field("deals", "Deal database (edit, add or delete rows; saved when you run)", "grid", None, group="Deal database", columns=COLUMNS, persist=False),
        Field("file", "Import deals from Excel/CSV", "file", None, group="Deal database",
              help="Columns: Date, Target, Acquirer, Sector, Deal type, Currency, EV (deal value), Revenue, EBITDA, Premium. Rows are added to the database."),
        Field("revenue", "Target revenue override", "number", None, group="Manual overrides"),
        Field("ebitda", "Target EBITDA override", "number", None, group="Manual overrides"),
        Field("price", "Target price override", "number", None, group="Manual overrides"),
        Field("shares", "Target shares override", "number", None, group="Manual overrides"),
    ],
    run=run_precedents, prefill=prefill_precedents,
))
