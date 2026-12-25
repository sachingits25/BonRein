"""Module 13: competitor tracker: saved peer groups, a side-by-side dashboard, tagged news, alerts and daily snapshots."""
from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date

import numpy as np
import pandas as pd

from . import charts, data, store
from .core import Field, Result, Table, Tool, register

DEFAULT_GROUPS = {
    "Indian Steel": ["TATASTEEL.NS", "JSWSTEEL.NS", "SAIL.NS", "JINDALSTEL.NS"],
    "Indian IT services": ["TCS.NS", "INFY.NS", "HCLTECH.NS", "WIPRO.NS", "TECHM.NS"],
    "US mega-cap tech": ["AAPL", "MSFT", "GOOGL", "AMZN", "META", "NVDA"],
    "Demo peers (offline)": ["DEMO", "DEMO-A", "DEMO-B", "DEMO-C", "DEMO-D", "DEMO-E"],
}
NEWS_TAGS = {
    "Results": r"\b(results?|earnings|quarter|q[1-4]|profit|revenue|net income|eps|guidance)\b",
    "Acquisition": r"\b(acquir\w*|acquisition|merger|buyout|takeover|stake|deal)\b",
    "Rating": r"\b(upgrade\w*|downgrade\w*|rating|target price|price target|outperform|underperform|overweight|underweight|buy rating|sell rating)\b",
    "Expansion": r"\b(expan\w*|capacity|new plant|launch\w*|invest\w*|capex|facility|enters?)\b",
    "Management change": r"\b(ceo|cfo|chairman|appoint\w*|resign\w*|steps? down|names? new|chief executive|managing director)\b",
}
ALERT_TYPES = ["Daily move above %", "Price above", "Price below", "P/E above", "P/E below", "EV/EBITDA above", "EV/EBITDA below",
               "New 52-week high", "New 52-week low"]


def seed_groups() -> None:
    if store.list_items("peer_group"):
        return
    for name, tks in DEFAULT_GROUPS.items():
        store.save("peer_group", {"name": name, "tickers": tks})


def group_names() -> list[str]:
    seed_groups()
    return [g["name"] for g in store.list_items("peer_group")]


def tag_headline(title: str) -> list[str]:
    """Keyword tags for a headline: Results, Acquisition, Rating, Expansion, Management change."""
    t = (title or "").lower()
    return [k for k, pat in NEWS_TAGS.items() if re.search(pat, t)]


def period_returns(close: pd.Series) -> dict[str, float | None]:
    """1 week, 1 month, 3 months, year-to-date and 1 year price returns."""
    if close is None or close.empty:
        return {k: None for k in ("1W", "1M", "3M", "YTD", "1Y")}
    last, end = close.iloc[-1], close.index[-1]

    def back(days):
        s = close[close.index <= end - pd.Timedelta(days=days)]
        return float(last / s.iloc[-1] - 1) if len(s) else None
    ytd = close[close.index < pd.Timestamp(end.year, 1, 1)]
    return {"1W": back(7), "1M": back(30), "3M": back(91), "YTD": float(last / ytd.iloc[-1] - 1) if len(ytd) else None, "1Y": back(365)}


def check_alert(rule: dict, snap: dict, close: pd.Series | None) -> str | None:
    """Return a message if the rule fires for this company's latest data, else None."""
    typ, thr = rule.get("type"), rule.get("threshold")
    price = snap.get("price")
    try:
        thr = float(thr) if thr not in (None, "") else None
    except (TypeError, ValueError):
        thr = None
    if typ == "Daily move above %" and thr is not None and snap.get("change") is not None:
        if abs(snap["change"]) * 100 > thr:
            return f"moved {snap['change'] * 100:+.2f}% today (rule: > {thr:g}%)"
    elif typ == "Price above" and thr is not None and price and price > thr:
        return f"price {price:,.2f} is above {thr:,.2f}"
    elif typ == "Price below" and thr is not None and price and price < thr:
        return f"price {price:,.2f} is below {thr:,.2f}"
    elif typ in ("P/E above", "P/E below", "EV/EBITDA above", "EV/EBITDA below") and thr is not None:
        key = "pe" if typ.startswith("P/E") else "ev_ebitda"
        v = snap.get(key)
        if v is not None and ((typ.endswith("above") and v > thr) or (typ.endswith("below") and v < thr)):
            return f"{typ.split()[0]} is {v:.1f}x ({'above' if typ.endswith('above') else 'below'} {thr:g}x)"
    elif typ in ("New 52-week high", "New 52-week low") and close is not None and len(close) > 200:
        yr = close.iloc[-252:]
        if typ.endswith("high") and close.iloc[-1] >= yr.max():
            return f"new 52-week high at {close.iloc[-1]:,.2f}"
        if typ.endswith("low") and close.iloc[-1] <= yr.min():
            return f"new 52-week low at {close.iloc[-1]:,.2f}"
    return None


def evaluate_alerts(tickers: list[str], snaps: dict[str, dict], closes: dict[str, pd.Series]) -> list[dict]:
    """Check every saved rule that applies to these tickers; record new events (at most one per rule per day)."""
    today = date.today().isoformat()
    events = store.list_items("alert_event")
    seen = {(e.get("rule_id"), e.get("ticker"), e.get("date")) for e in events}
    fired = []
    for rule in store.list_items("alert"):
        if rule.get("active") is False:
            continue
        targets = tickers if (rule.get("ticker") or "*").strip() in ("*", "") else [rule["ticker"].upper()]
        for t in targets:
            if t not in snaps:
                continue
            msg = check_alert(rule, snaps[t], closes.get(t))
            if msg:
                ev = {"rule_id": rule["id"], "ticker": t, "date": today, "message": f"{t}: {msg}"}
                fired.append(ev)
                if (rule["id"], t, today) not in seen:
                    store.save("alert_event", ev)
    return fired


def save_snapshots(snaps: dict[str, dict]) -> None:
    """One snapshot per company per day, so multiples and prices can be charted over time."""
    today = date.today().isoformat()
    have = {(s.get("ticker"), s.get("date")) for s in store.list_items("snapshot")}
    for t, s in snaps.items():
        if (t, today) in have or s.get("price") is None:
            continue
        store.save("snapshot", {"ticker": t, "date": today, **{k: s.get(k) for k in ("price", "market_cap", "pe", "ev_ebitda", "ev_revenue", "pb",
                                                                                      "net_margin", "revenue_growth", "dividend_yield")}})


def _closes(t: str) -> pd.Series | None:
    px = data.price_history(t, "2y")
    return px["Close"] if px is not None and not px.empty else None


def run_competitors(x: dict) -> Result:
    seed_groups()
    groups = {g["name"]: g for g in store.list_items("peer_group")}
    tickers = [t for t in (x.get("tickers") or []) if t]
    gname = x.get("group") or next(iter(groups), "")
    if not tickers and gname in groups:
        tickers = list(groups[gname]["tickers"])
    if x.get("save_as") and tickers:
        old = groups.get(x["save_as"])
        store.save("peer_group", {"id": old["id"] if old else None, "name": x["save_as"], "tickers": tickers})
        gname = x["save_as"]
    if x.get("alerts") is not None:  # None = the grid wasn't sent: leave saved rules alone
        store.replace_all("alert", x["alerts"])
    if not tickers:
        raise ValueError("Choose a peer group or type some tickers.")
    with ThreadPoolExecutor(8) as ex:
        snaps = dict(zip(tickers, ex.map(data.snapshot, tickers)))
        closes = dict(zip(tickers, ex.map(_closes, tickers)))
    r = Result(f"{x.get('save_as') or gname or 'Custom group'} · Competitor tracker", refill={"alerts": store.list_items("alert")})
    curs = {s["currency"] for s in snaps.values()}
    r.currency = next(iter(curs)) if len(curs) == 1 else "USD"
    if len(curs) > 1:
        r.warnings.append("The group mixes currencies; sizes are in each company's own currency.")
    rows = []
    for t in tickers:
        s = snaps[t]
        pr = period_returns(closes.get(t))
        rows.append({"Ticker": t, "Company": s["name"], "Price": s["price"], "Today": s.get("change"), **pr, "Market cap": s["market_cap"],
                     "P/E": s["pe"], "EV/EBITDA": s["ev_ebitda"], "EV/Revenue": s["ev_revenue"], "P/B": s["pb"], "EBITDA margin": s["ebitda_margin"],
                     "Net margin": s["net_margin"], "ROE": s["roe"], "Revenue growth": s["revenue_growth"], "Dividend yield": s["dividend_yield"]})
    df = pd.DataFrame(rows)
    fmt = {"Price": "price", "Market cap": "money", **{k: "pct" for k in ("Today", "1W", "1M", "3M", "YTD", "1Y", "EBITDA margin", "Net margin", "ROE",
                                                                         "Revenue growth", "Dividend yield")}, **{k: "x" for k in ("P/E", "EV/EBITDA", "EV/Revenue", "P/B")}}
    r.tables.append(Table("Side-by-side comparison", df, fmt=fmt, currency=r.currency))
    # rankings: 1 = best (higher is better except valuation multiples, where cheaper ranks first)
    rank_cols = {"1Y": False, "YTD": False, "EBITDA margin": False, "Net margin": False, "ROE": False, "Revenue growth": False, "P/E": True, "EV/EBITDA": True}
    rk = pd.DataFrame({"Ticker": df["Ticker"]})
    for c, asc in rank_cols.items():
        vals = df[c].where(df[c] > 0) if asc else df[c]
        rk[c] = vals.rank(ascending=asc, method="min")
    rk["Average rank"] = rk[list(rank_cols)].mean(axis=1)
    rk = rk.sort_values("Average rank")
    r.tables.append(Table("Rankings (1 = best; cheapest multiple ranks first)", rk, fmt={"*": "num0", "Average rank": "num"}, heat=False))
    r.metric("Companies", len(tickers), "int")
    best = df.loc[df["1Y"].idxmax()] if df["1Y"].notna().any() else None
    if best is not None:
        r.metric("Best 1-year performer", f"{best['Ticker']} ({best['1Y'] * 100:+.0f}%)", "text", tone="up")
    if df["EV/EBITDA"].notna().any():
        r.metric("Cheapest on EV/EBITDA", f"{df.loc[df['EV/EBITDA'].idxmin(), 'Ticker']} ({df['EV/EBITDA'].min():.1f}x)", "text")
        r.metric("Median EV/EBITDA", float(df["EV/EBITDA"].median()), "x")
    # charts
    px = data.close_prices(tickers, x.get("period") or "1y").dropna(how="all")
    if not px.empty:
        reb = px.apply(lambda c: c / c.dropna().iloc[0] * 100)
        r.charts.append(("Price performance (rebased to 100)", charts.line(reb, f"Price performance rebased to 100 ({x.get('period') or '1y'})")))
    for metric, f in (("EV/EBITDA", "x"), ("Net margin", "pct"), ("Revenue growth", "pct")):
        d = df.dropna(subset=[metric]).sort_values(metric)
        if len(d):
            r.charts.append((metric, charts.bars(d["Ticker"], {metric: d[metric].values}, f"{metric} by company", horizontal=True, pct_axis=f == "pct")))
    # alerts + snapshots
    fired = evaluate_alerts(tickers, snaps, {t: c for t, c in closes.items() if c is not None})
    save_snapshots(snaps)
    if fired:
        for e in fired:
            r.warnings.append("Alert: " + e["message"])
    recent = sorted(store.list_items("alert_event"), key=lambda e: e.get("date", ""), reverse=True)[:30]
    r.tables.append(Table("Alert history", pd.DataFrame([{"Date": e["date"], "Alert": e["message"]} for e in recent]) if recent
                          else pd.DataFrame({"Date": [], "Alert": []}), note="Rules are checked every time this page or the dashboard runs."))
    snap_df = pd.DataFrame([s for s in store.list_items("snapshot") if s.get("ticker") in tickers])
    m = x.get("history_metric") or "ev_ebitda"
    if not snap_df.empty and snap_df["date"].nunique() >= 2 and m in snap_df:
        piv = snap_df.pivot_table(index="date", columns="ticker", values=m)
        r.charts.append(("Snapshot history", charts.line(piv, f"Saved daily snapshots: {m}")))
    elif not snap_df.empty:
        r.notes.append("Today's snapshot is saved. Come back on other days to chart how multiples change over time.")
    # news
    items = []
    if x.get("news", True):
        with ThreadPoolExecutor(8) as ex:
            for t, news in zip(tickers, ex.map(lambda t: data.news(t, 6), tickers)):
                for n in news:
                    items.append({**n, "ticker": t, "tags": tag_headline(n["title"])})
        items.sort(key=lambda n: n.get("date") or "", reverse=True)
        tag = x.get("tag_filter") or "All"
        if tag != "All":
            items = [n for n in items if tag in n["tags"]]
        r.blocks.append({"type": "news", "title": f"Latest headlines ({len(items)})", "items": items[:60]})
    return r


def prefill_competitors(x: dict) -> dict:
    seed_groups()
    groups = {g["name"]: g for g in store.list_items("peer_group")}
    g = groups.get(x.get("group")) or next(iter(groups.values()), None)
    return {"group": g["name"] if g else "", "alerts": store.list_items("alert"),
            "_note": "Choose a saved group, or type tickers and give the group a name to save it."}


register(Tool(
    id="competitors", name="Competitor tracker", group="Markets", icon="⚑", order=43,
    desc="Saved peer groups side by side: performance rebased to 100, multiples, margins and growth with rankings, tagged news, alert rules and daily snapshots.",
    fields=[
        Field("group", "Peer group", "select", "Indian Steel", options=group_names, help="Saved groups. Add your own with 'Save as'."),
        Field("tickers", "Or these tickers", "tickers", [], help="Overrides the group. Comma-separated."),
        Field("save_as", "Save as group named", "text", "", help="Saves the tickers above as a peer group (same name = update)."),
        Field("period", "Performance period", "select", "1y", options=["1mo", "3mo", "6mo", "ytd", "1y", "2y", "5y"]),
        Field("news", "Show news", "bool", True),
        Field("tag_filter", "News filter", "select", "All", options=["All"] + list(NEWS_TAGS)),
        Field("history_metric", "Snapshot chart metric", "select", "ev_ebitda", options=["ev_ebitda", "pe", "price", "market_cap", "ev_revenue", "pb"]),
        Field("alerts", "Alert rules (saved when you run)", "grid", None, group="Alerts", persist=False,
              columns=[{"name": "ticker", "label": "Ticker (* = whole group)"}, {"name": "type", "label": "Rule", "type": "select", "options": ALERT_TYPES},
                       {"name": "threshold", "label": "Threshold", "type": "number"}, {"name": "active", "label": "Active", "type": "bool", "default": True}],
              help="e.g. * | Daily move above % | 5  → alert when any company moves more than 5% in a day."),
    ],
    run=run_competitors, prefill=prefill_competitors,
))
