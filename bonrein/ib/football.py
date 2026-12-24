"""Module 10: football field: every valuation method's per-share range on one chart, with the current price."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pandas as pd

from . import charts, data
from .core import REGISTRY, Field, Result, Table, Tool, register, run_with_prefill

METHODS = {"52w": "52-week trading range", "analyst": "Analyst price targets", "comps": "Trading comps", "precedents": "Precedent transactions",
           "dcf": "DCF", "lbo": "LBO", "ddm": "Dividend discount model", "residual": "Residual income"}
OFF_BY_DEFAULT = {"ddm", "residual"}  # only fit some companies (dividend payers, banks)


def run_tool_range(tool_id: str, ticker: str, extra: dict | None = None) -> dict | None:
    """Run another tool with its defaults plus data prefill and return its football-field range."""
    if tool_id not in REGISTRY:
        return None
    return run_with_prefill(tool_id, ticker, extra).data.get("football")


def collect_ranges(ticker: str, use: dict[str, bool]) -> tuple[list[dict], list[str]]:
    s = data.snapshot(ticker)
    rows, errors = [], []
    if use.get("52w") and s.get("low_52w") and s.get("high_52w"):
        rows.append({"key": "52w", "label": METHODS["52w"], "low": s["low_52w"], "high": s["high_52w"], "mid": None})
    if use.get("analyst"):
        if s.get("target_low") and s.get("target_high"):
            rows.append({"key": "analyst", "label": METHODS["analyst"], "low": s["target_low"], "high": s["target_high"], "mid": s.get("target_mean")})
        else:
            errors.append("No analyst targets available.")
    jobs = {k: k for k in ("comps", "precedents", "dcf", "lbo", "ddm", "residual") if use.get(k)}
    with ThreadPoolExecutor(6) as ex:
        futs = {k: ex.submit(run_tool_range, k, ticker) for k in jobs}
        for k, f in futs.items():
            try:
                rng = f.result()
                if rng and rng.get("low") is not None and rng.get("high") is not None:
                    rows.append({**rng, "key": k, "label": rng.get("label") or METHODS[k]})
                else:
                    errors.append(f"{METHODS[k]}: no range (missing data).")
            except Exception as e:
                errors.append(f"{METHODS[k]}: {e}")
    return rows, errors


def _same_method(typed: str, row: dict) -> bool:
    """A manual range replaces a method when its name matches the method as the Methods list shows it ("DCF") or as
    the chart labels it ("DCF (WACC × growth)"), ignoring case. Matching only the chart label had added a second
    DCF bar instead of replacing the first, and moved the median."""
    t = " ".join(str(typed).split()).casefold()
    names = {str(row.get("label", "")).casefold()}
    if row.get("key") in METHODS:
        names |= {METHODS[row["key"]].casefold(), row["key"].casefold()}
    return t in names


def run_football(x: dict) -> Result:
    t = x["ticker"]
    s = data.snapshot(t)
    cur = s["currency"]
    use = {k: x.get(f"use_{k}", k not in OFF_BY_DEFAULT) for k in METHODS}
    rows, errors = collect_ranges(t, use)
    for m in x.get("manual") or []:
        lo, hi = m.get("low"), m.get("high")
        if m.get("label") and lo is not None and hi is not None:
            rows = [r_ for r_ in rows if not _same_method(m["label"], r_)]
            rows.append({"label": m["label"], "low": float(lo), "high": float(hi), "mid": m.get("mid")})
    negative = [r_["label"] for r_ in rows if r_["high"] is not None and r_["high"] <= 0]
    rows = [r_ for r_ in rows if r_["label"] not in negative]
    r = Result(f"{s['name']} ({t}) · Football field", currency=cur, disclaimer=True, data={"rows": rows, "price": s.get("price")})
    for e in errors:
        r.warnings.append(e)
    for lab in negative:
        r.warnings.append(f"{lab} gives a negative value per share with default assumptions, so it is left off the chart. "
                          "Open that tool to review the assumptions, then add your range under 'Manual ranges'.")
    if not rows:
        r.warnings.append("No valuation ranges available. Add ranges by hand in the table below.")
        return r
    price = x.get("price") or s.get("price")
    r.charts.append(("Football field", charts.ranges(rows, f"{s['name']}: valuation summary (per share, {cur})", price, xtitle=f"Value per share ({cur})")))
    df = pd.DataFrame(rows).reindex(columns=["label", "low", "mid", "high"]).rename(columns={"label": "Method", "low": "Low", "mid": "Mid", "high": "High"})
    if price:
        df["Mid vs price"] = (df["Mid"].fillna((df["Low"] + df["High"]) / 2)) / price - 1
    r.tables.append(Table("Valuation ranges", df, fmt={"Low": "price", "Mid": "price", "High": "price", "Mid vs price": "pct"}, currency=cur))
    mids = df["Mid"].fillna((df["Low"] + df["High"]) / 2)
    r.metric("Current price", price, "price")
    r.metric("Median of method mid-points", float(mids.median()), "price", tone="gold")
    r.metric("Overall range", f"{df['Low'].min():,.2f} – {df['High'].max():,.2f}", "text")
    if price:
        above = int((df["Low"] > price).sum())
        below = int((df["High"] < price).sum())
        r.notes.append(f"{above} of {len(df)} methods value the shares entirely above today's price and {below} entirely below.")
    r.notes.append("Each method runs with default assumptions plus live data. To use your own assumptions, type the ranges from your DCF/LBO runs in 'Manual ranges'.")
    return r


register(Tool(
    id="football", name="Football field", group="Valuation", icon="▭", order=35,
    desc="All valuation methods on one chart: 52-week range, analyst targets, comps, precedents, DCF and LBO, against the current share price.",
    fields=[Field("ticker", "Company", "ticker", "AAPL")] +
           [Field(f"use_{k}", v, "bool", k not in OFF_BY_DEFAULT, group="Methods") for k, v in METHODS.items()] +
           [Field("price", "Price override", "number", None, group="Manual ranges"),
            Field("manual", "Manual ranges (add or override a method)", "grid", [], group="Manual ranges",
                  columns=[{"name": "label", "label": "Method"}, {"name": "low", "label": "Low", "type": "number"},
                           {"name": "mid", "label": "Mid", "type": "number"}, {"name": "high", "label": "High", "type": "number"}],
                  help="Use a method's name from the list above (for example DCF or LBO) to replace its range.")],
    run=run_football,
))
