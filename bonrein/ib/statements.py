"""Module 3: financial statements, ratio analysis, DuPont analysis, trends and a CAGR calculator.

The maths functions take a standardised fundamentals table (rows = items such as revenue, columns = periods,
oldest first; see data.fundamentals) and return DataFrames, so they work the same on live or uploaded data.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import charts, data
from .core import Field, Result, Table, Tool, register

LABELS = {
    "revenue": "Revenue", "cogs": "Cost of revenue", "gross_profit": "Gross profit", "sga": "SG&A", "rnd": "R&D", "ebitda": "EBITDA",
    "da": "Depreciation & amortisation", "ebit": "EBIT", "interest_expense": "Interest expense", "pretax_income": "Pre-tax income",
    "tax": "Tax", "net_income": "Net income", "eps": "EPS (diluted)", "total_assets": "Total assets", "current_assets": "Current assets",
    "cash": "Cash & equivalents", "receivables": "Receivables", "inventory": "Inventory", "ppe": "Net PP&E", "goodwill": "Goodwill & intangibles",
    "current_liabilities": "Current liabilities", "payables": "Payables", "total_debt": "Total debt", "long_term_debt": "Long-term debt",
    "total_liabilities": "Total liabilities", "equity": "Shareholders' equity", "retained_earnings": "Retained earnings", "shares": "Shares outstanding",
    "cfo": "Cash from operations", "capex": "Capital expenditure", "fcf": "Free cash flow", "change_nwc": "Change in working capital",
    "dividends_paid": "Dividends paid", "buybacks": "Share buybacks",
}
INCOME = ["revenue", "cogs", "gross_profit", "sga", "rnd", "ebitda", "da", "ebit", "interest_expense", "pretax_income", "tax", "net_income", "eps"]
BALANCE = ["cash", "receivables", "inventory", "current_assets", "ppe", "goodwill", "total_assets", "payables", "current_liabilities",
           "long_term_debt", "total_debt", "total_liabilities", "retained_earnings", "equity", "shares"]
CASHFLOW = ["cfo", "change_nwc", "capex", "fcf", "dividends_paid", "buybacks"]


# ------------------------------------------------------------------ pure maths
def cagr(start: float | None, end: float | None, years: float) -> float | None:
    """Compound annual growth rate: the constant yearly growth that turns `start` into `end` over `years`.
    CAGR = (end / start) ^ (1 / years) - 1. Undefined (None) when start <= 0, end < 0 or years <= 0."""
    if start is None or end is None or years is None or years <= 0 or start <= 0 or end < 0:
        return None
    return (end / start) ** (1 / years) - 1


def yoy(df: pd.DataFrame) -> pd.DataFrame:
    """Period-on-period % change: value / previous value - 1. Uses |previous| so a loss shrinking shows as positive."""
    prev = df.shift(1, axis=1)
    out = (df - prev) / prev.abs()
    return out.where(prev.abs() > 0)


def common_size(f: pd.DataFrame, items: list[str], base: str) -> pd.DataFrame:
    """Each item as a share of a base line: income statement / revenue, balance sheet / total assets."""
    sub = f.reindex(items)
    return sub.div(f.loc[base].where(f.loc[base] != 0), axis=1)


def _avg(s: pd.Series) -> pd.Series:
    """Average of opening and closing balance; the first period uses its closing balance."""
    return ((s + s.shift(1)) / 2).fillna(s)


def ratios(f: pd.DataFrame, market_cap: pd.Series | None = None, days: float = 365) -> pd.DataFrame:
    """Ratio table, one column per period. `market_cap` (aligned to the periods) adds valuation ratios.
    `days` is 365 for annual data and ~91 for quarterly (for inventory/receivable/payable days).

    Returns rows grouped by category with a MultiIndex (category, ratio)."""
    g = lambda k: f.loc[k] if k in f.index else pd.Series(np.nan, index=f.columns)  # noqa: E731
    div = lambda a, b: a / b.where(b.abs() > 0)  # noqa: E731
    rev, cogs, ni = g("revenue"), g("cogs"), g("net_income")
    ebit, ebitda = g("ebit"), g("ebitda")
    ta, eq, ca, cl = g("total_assets"), g("equity"), g("current_assets"), g("current_liabilities")
    debt, cash, inv, ar, ap = g("total_debt"), g("cash"), g("inventory"), g("receivables"), g("payables")
    annualise = 365 / days
    rows = {
        ("Liquidity", "Current ratio"): div(ca, cl),
        ("Liquidity", "Quick ratio"): div(ca - inv.fillna(0), cl),
        ("Liquidity", "Cash ratio"): div(cash, cl),
        ("Profitability", "Gross margin"): div(g("gross_profit"), rev),
        ("Profitability", "EBITDA margin"): div(ebitda, rev),
        ("Profitability", "EBIT margin"): div(ebit, rev),
        ("Profitability", "Net margin"): div(ni, rev),
        ("Profitability", "ROE"): div(ni * annualise, _avg(eq)),
        ("Profitability", "ROA"): div(ni * annualise, _avg(ta)),
        ("Profitability", "ROCE"): div(ebit * annualise, ta - cl),
        ("Leverage", "Debt / equity"): div(debt, eq),
        ("Leverage", "Net debt / EBITDA"): div(debt - cash.fillna(0), ebitda * annualise),
        ("Leverage", "Interest coverage"): div(ebit, g("interest_expense")),
        ("Leverage", "Debt / assets"): div(debt, ta),
        ("Efficiency", "Asset turnover"): div(rev * annualise, _avg(ta)),
        ("Efficiency", "Inventory days"): div(inv, cogs) * days,
        ("Efficiency", "Receivable days"): div(ar, rev) * days,
        ("Efficiency", "Payable days"): div(ap, cogs) * days,
    }
    rows[("Efficiency", "Cash conversion cycle (days)")] = rows[("Efficiency", "Inventory days")].fillna(0) + rows[("Efficiency", "Receivable days")] - rows[("Efficiency", "Payable days")]
    if market_cap is not None:
        mc = market_cap.reindex(f.columns)
        ev = mc + debt.fillna(0) - cash.fillna(0)
        rows.update({
            ("Valuation", "P/E"): div(mc, ni * annualise).where(ni > 0),
            ("Valuation", "P/B"): div(mc, eq).where(eq > 0),
            ("Valuation", "EV/EBITDA"): div(ev, ebitda * annualise).where(ebitda > 0),
            ("Valuation", "EV/Sales"): div(ev, rev * annualise),
            ("Valuation", "FCF yield"): div(g("fcf") * annualise, mc),
        })
    out = pd.DataFrame(rows).T
    out.index = pd.MultiIndex.from_tuples(out.index, names=["Category", "Ratio"])
    return out.astype(float)


RATIO_FMT = {"Current ratio": "x", "Quick ratio": "x", "Cash ratio": "x", "Debt / equity": "x", "Net debt / EBITDA": "x", "Interest coverage": "x",
             "Asset turnover": "x", "P/E": "x", "P/B": "x", "EV/EBITDA": "x", "EV/Sales": "x", "Inventory days": "num0",
             "Receivable days": "num0", "Payable days": "num0", "Cash conversion cycle (days)": "num0"}


def dupont(f: pd.DataFrame, annualise: float = 1.0) -> tuple[pd.DataFrame, pd.DataFrame]:
    """DuPont analysis using closing balances, so the parts multiply exactly to ROE.

    `annualise` (4 for quarters) scales asset turnover, so a quarter's ROE is a yearly rate like the ratio table's.

    3-step: ROE = net margin (NI/revenue) × asset turnover (revenue/assets) × equity multiplier (assets/equity)
    5-step: ROE = tax burden (NI/EBT) × interest burden (EBT/EBIT) × EBIT margin (EBIT/revenue) × asset turnover × equity multiplier
    """
    g = lambda k: f.loc[k] if k in f.index else pd.Series(np.nan, index=f.columns)  # noqa: E731
    div = lambda a, b: a / b.where(b.abs() > 0)  # noqa: E731
    ni, rev, ta, eq, ebt, ebit = g("net_income"), g("revenue"), g("total_assets"), g("equity"), g("pretax_income"), g("ebit")
    three = pd.DataFrame({"Net margin": div(ni, rev), "Asset turnover": div(rev * annualise, ta), "Equity multiplier": div(ta, eq)}).T
    three.loc["ROE"] = three.prod(skipna=False)
    five = pd.DataFrame({"Tax burden (NI/EBT)": div(ni, ebt), "Interest burden (EBT/EBIT)": div(ebt, ebit), "EBIT margin": div(ebit, rev),
                         "Asset turnover": div(rev * annualise, ta), "Equity multiplier": div(ta, eq)}).T
    five.loc["ROE"] = five.prod(skipna=False)
    return three.astype(float), five.astype(float)


def period_market_caps(ticker: str, f: pd.DataFrame) -> pd.Series | None:
    """Market value at each period end = closing price on that date × shares outstanding."""
    px = data.price_history(ticker, "max")
    if px is None or px.empty or "shares" not in f.index:
        return None
    close = px["Close"]
    vals = {}
    for d in f.columns:
        sub = close[close.index <= pd.Timestamp(d)]
        sh = f.loc["shares", d]
        vals[d] = float(sub.iloc[-1] * sh) if len(sub) and pd.notna(sh) else np.nan
    return pd.Series(vals)


def _period_label(c) -> str:
    try:
        return pd.Timestamp(c).strftime("%Y-%m-%d")
    except Exception:
        return str(c)


def load_fundamentals(x: dict) -> tuple[pd.DataFrame, str, str]:
    """Fundamentals from an uploaded file when given, else live data. Returns (table, label, currency)."""
    freq = x.get("freq", "annual")
    if x.get("file"):
        from .upload import read_table
        from .api import upload_path
        raw = read_table(upload_path(x["file"]), x.get("sheet") or None)
        return data.fundamentals_from_table(raw), "uploaded file", x.get("currency") or "USD"
    t = x["ticker"]
    return data.fundamentals(t, freq), t, data.currency(t)


# ------------------------------------------------------------------ tools
def run_statements(x: dict) -> Result:
    f, label, cur = load_fundamentals(x)
    view = x.get("view", "As reported")
    r = Result(f"{label} · Financial statements ({x.get('freq', 'annual')}, {view.lower()})", currency=cur)
    if f.empty or f.shape[1] == 0:
        r.warnings.append("No financial statements available. Upload your own (first column = line items, other columns = years).")
        return r
    cols = [_period_label(c) for c in f.columns]
    for name, items, base in (("Income statement", INCOME, "revenue"), ("Balance sheet", BALANCE, "total_assets"), ("Cash flow statement", CASHFLOW, "revenue")):
        sub = f.reindex(items).dropna(how="all")
        if view == "YoY % change":
            sub, fm = yoy(sub), {"*": "pct"}
        elif view == "Common-size":
            sub, fm = common_size(f, list(sub.index), base), {"*": "pct"}
        else:
            fm = {"*": "money"}
        sub = sub.copy()
        sub.columns = cols
        sub.index = [LABELS.get(i, i) for i in sub.index]
        rf = {LABELS["eps"]: "price", LABELS["shares"]: "int"} if view == "As reported" else {}
        r.tables.append(Table(name + ("" if view == "As reported" else f" ({view})"), sub.rename_axis("Item"), fmt=fm, currency=cur, row_fmt=rf,
                              note="Common-size: income and cash-flow items as % of revenue, balance-sheet items as % of total assets." if view == "Common-size" else ""))
    rev, ni = f.loc["revenue"], f.loc["net_income"]
    r.charts.append(("Revenue and net income", charts.bars(cols, {"Revenue": rev.values, "Net income": ni.values}, "Revenue and net income")))
    m = pd.DataFrame({"Gross margin": f.loc["gross_profit"] / rev, "EBITDA margin": f.loc["ebitda"] / rev, "Net margin": ni / rev})
    m.index = cols
    r.charts.append(("Margins", charts.line(m, "Margins", pct_axis=True)))
    r.charts.append(("Cash flow", charts.bars(cols, {"Cash from operations": f.loc["cfo"].values, "Capex": (-f.loc["capex"]).values, "Free cash flow": f.loc["fcf"].values}, "Cash flow")))
    lr, fr = rev.dropna(), ni.dropna()
    yrs = len(lr) - 1 if x.get("freq", "annual") == "annual" else (len(lr) - 1) / 4
    r.metric("Latest revenue", lr.iloc[-1] if len(lr) else None, "money")
    r.metric("Revenue CAGR", cagr(lr.iloc[0], lr.iloc[-1], yrs) if len(lr) > 1 else None, "pct", sub=f"over {yrs:g} years" if len(lr) > 1 else "")
    r.metric("Latest net income", fr.iloc[-1] if len(fr) else None, "money")
    r.metric("Latest FCF", data.latest(f, "fcf"), "money")
    return r


def run_ratios(x: dict) -> Result:
    f, label, cur = load_fundamentals(x)
    freq = x.get("freq", "annual")
    r = Result(f"{label} · Ratio analysis ({freq})", currency=cur)
    if f.empty or f.shape[1] == 0:
        r.warnings.append("No financial statements available for ratios. Upload your own statements to calculate them.")
        return r
    mc = None if x.get("file") else period_market_caps(x["ticker"], f)
    rt = ratios(f, mc, 365 if freq == "annual" else 91.25)
    cols = [_period_label(c) for c in f.columns]
    rt.columns = cols
    if freq == "quarterly":
        r.notes.append("Quarterly flow items (ROE, ROA, turnover, multiples) are annualised (× 4).")
    for cat in rt.index.get_level_values(0).unique():
        sub = rt.loc[cat]
        r.tables.append(Table(f"{cat} ratios", sub.rename_axis("Ratio"), fmt={"*": "pct"}, currency=cur,
                              row_fmt={k: RATIO_FMT.get(k, "pct") for k in sub.index}))
        chart_df = sub.drop(index=[k for k in sub.index if RATIO_FMT.get(k, "pct") == "pct"] if cat == "Valuation" else [], errors="ignore").T
        r.charts.append((f"{cat} trend", charts.line(chart_df, f"{cat} ratios over time", pct_axis=cat == "Profitability")))
    three, five = dupont(f, 1 if freq == "annual" else 4)
    three.columns = five.columns = cols
    r.tables.append(Table("DuPont analysis (3-step)", three.rename_axis("Component"), fmt={"*": "num"}, currency=cur,
                          note="ROE = net margin × asset turnover × equity multiplier (closing balances, so the parts multiply exactly)."))
    r.tables.append(Table("DuPont analysis (5-step)", five.rename_axis("Component"), fmt={"*": "num"}, currency=cur,
                          note="ROE = tax burden × interest burden × EBIT margin × asset turnover × equity multiplier."))
    r.charts.append(("DuPont: what drives ROE", charts.line(three.drop(index="ROE").T, "DuPont components (3-step)")))
    # CAGR of key lines
    yrs_per = 1 if freq == "annual" else 0.25
    rows = []
    for k in ("revenue", "ebitda", "net_income", "eps", "total_assets", "equity", "fcf"):
        s = f.loc[k].dropna() if k in f.index else pd.Series(dtype=float)
        if len(s) >= 2:
            n = (len(s) - 1) * yrs_per
            rows.append({"Item": LABELS[k], "Start": s.iloc[0], "End": s.iloc[-1], "Years": n, "CAGR": cagr(s.iloc[0], s.iloc[-1], n)})
    if rows:
        # EPS is a per-share price (2 decimals): in the money format "$1.99 -> $2.70" read "$2 -> $3"
        eps = [x for x in rows if x["Item"] == LABELS["eps"]]
        main = [x for x in rows if x["Item"] != LABELS["eps"]]
        note = "N/A where the start value is zero or negative (CAGR is undefined)."
        if main:
            r.tables.append(Table("Growth (CAGR)", pd.DataFrame(main), fmt={"Start": "money", "End": "money", "Years": "num", "CAGR": "pct"},
                                  currency=cur, note=note))
        if eps:
            r.tables.append(Table("Growth (CAGR): earnings per share", pd.DataFrame(eps),
                                  fmt={"Start": "price", "End": "price", "Years": "num", "CAGR": "pct"}, currency=cur, note=note))
    last = rt.iloc[:, -1]
    r.metric("ROE", last.get(("Profitability", "ROE")), "pct")
    r.metric("Net margin", last.get(("Profitability", "Net margin")), "pct")
    r.metric("Current ratio", last.get(("Liquidity", "Current ratio")), "x")
    r.metric("Debt / equity", last.get(("Leverage", "Debt / equity")), "x")
    r.metric("Interest coverage", last.get(("Leverage", "Interest coverage")), "x")
    r.metric("Cash conversion cycle", last.get(("Efficiency", "Cash conversion cycle (days)")), "num", sub="days")
    return r


def run_cagr(x: dict) -> Result:
    c = cagr(x["start"], x["end"], x["years"])
    r = Result("CAGR calculator")
    r.metric("CAGR", c, "pct", tone="gold", help="(End ÷ Start)^(1 ÷ years) − 1")
    if c is None:
        r.warnings.append("CAGR is undefined when the start value is zero or negative, the end value is negative, or years ≤ 0.")
        return r
    yrs = int(np.ceil(x["years"]))
    path = pd.DataFrame({"Year": range(yrs + 1), "Value": [x["start"] * (1 + c) ** i for i in range(yrs + 1)]})
    r.tables.append(Table("Growth path", path, fmt={"Value": "num", "Year": "int"}))
    r.charts.append(("Growth path", charts.line(path.set_index("Year")["Value"], f"Constant {c * 100:.2f}% a year")))
    r.notes.append(f"Growing at {c * 100:.2f}% a year turns {x['start']:,.2f} into {x['end']:,.2f} in {x['years']:g} years. "
                   f"Total growth: {(x['end'] / x['start'] - 1) * 100:,.1f}%.")
    return r


SRC_FIELDS = [
    Field("ticker", "Company", "ticker", "AAPL", help="Yahoo ticker (.NS for NSE, .BO for BSE). DEMO works offline."),
    Field("freq", "Period", "select", "annual", options=["annual", "quarterly"], help="Annual (about 4-5 years) or quarterly (about 5-8 quarters) statements."),
    Field("file", "Or upload your own statements", "file", None, group="Manual data",
          help="Excel/CSV: first column = line items (Revenue, EBITDA, Net income, Total assets, Total debt...), other columns = years. Overrides live data."),
    Field("sheet", "Sheet", "select", "", options=[""], group="Manual data", help="Which sheet of the workbook to read."),
    Field("currency", "Currency of uploaded data", "select", "USD", options=["USD", "INR"], group="Manual data"),
]

register(Tool(id="statements", name="Financial statements", group="Company", icon="≣", order=20,
              desc="Income statement, balance sheet and cash flow, annual or quarterly, as reported, year-on-year % change or common-size.",
              fields=SRC_FIELDS[:2] + [Field("view", "View", "select", "As reported", options=["As reported", "YoY % change", "Common-size"],
                                             help="Common-size shows each line as % of revenue (income, cash flow) or % of total assets (balance sheet).")] + SRC_FIELDS[2:],
              run=run_statements))
register(Tool(id="ratios", name="Ratios & DuPont", group="Company", icon="%", order=21,
              desc="Liquidity, profitability, leverage, efficiency and valuation ratios over time, 3- and 5-step DuPont, and growth rates (CAGR).",
              fields=SRC_FIELDS, run=run_ratios))
register(Tool(id="cagr", name="CAGR calculator", group="Tools", icon="↗", order=90,
              desc="Compound annual growth rate between two values, and the growth path it implies.",
              fields=[Field("start", "Start value", "number", 100, help="Value at the beginning."),
                      Field("end", "End value", "number", 180, help="Value at the end."),
                      Field("years", "Years", "number", 5, help="Number of years between start and end (can be fractional).")],
              run=run_cagr))
