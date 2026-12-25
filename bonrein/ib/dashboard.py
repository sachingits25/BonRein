"""Module 16: Bonrein market dashboard: the home page of the IB suite."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd
import plotly.graph_objects as go

from . import charts, data, store
from .competitors import evaluate_alerts, period_returns
from .core import REGISTRY, Field, Result, Table, Tool, register

MARKETS = [("^NSEI", "Nifty 50", "INR"), ("^BSESN", "Sensex", "INR"), ("^NSEBANK", "Bank Nifty", "INR"), ("^GSPC", "S&P 500", "USD"),
           ("^IXIC", "Nasdaq", "USD"), ("^DJI", "Dow Jones", "USD"), ("INR=X", "USD/INR", "INR"), ("GC=F", "Gold (USD/oz)", "USD"),
           ("CL=F", "Crude oil WTI (USD/bbl)", "USD"), ("^TNX", "US 10-year yield (%)", "")]
SECTORS = {
    "US": [("XLK", "Technology"), ("XLF", "Financials"), ("XLV", "Health care"), ("XLE", "Energy"), ("XLI", "Industrials"), ("XLY", "Consumer discretionary"),
           ("XLP", "Consumer staples"), ("XLU", "Utilities"), ("XLB", "Materials"), ("XLRE", "Real estate"), ("XLC", "Communication")],
    "India": [("^CNXIT", "IT"), ("^NSEBANK", "Banks"), ("^CNXAUTO", "Auto"), ("^CNXPHARMA", "Pharma"), ("^CNXFMCG", "FMCG"), ("^CNXMETAL", "Metals"),
              ("^CNXENERGY", "Energy"), ("^CNXREALTY", "Realty"), ("^CNXINFRA", "Infrastructure"), ("^CNXMEDIA", "Media")],
}


def _row(t: str) -> dict:
    q = data.quote(t)
    px = data.price_history(t, "2y")          # "1y" holds no close a full year back on Mondays: 1Y showed blank
    pr = period_returns(px["Close"]) if px is not None and not px.empty else {}
    return {"price": q.get("price"), "change": q.get("change"), **pr, "spark": px["Close"].iloc[-66:] if px is not None and not px.empty else None}


def run_dashboard(x: dict) -> Result:
    r = Result("Bonrein · Market dashboard")
    wl = [t for t in (x.get("watchlist") or []) if t]
    if wl:
        old = store.list_items("watchlist")
        store.save("watchlist", {"id": old[-1]["id"] if old else None, "name": "Default", "tickers": wl})
    syms = [m[0] for m in MARKETS]
    sec = SECTORS.get(x.get("sector_market") or "India", [])
    with ThreadPoolExecutor(12) as ex:
        mk = dict(zip(syms, ex.map(_row, syms)))
        wrows = dict(zip(wl, ex.map(_row, wl)))
        srows = dict(zip([s for s, _ in sec], ex.map(_row, [s for s, _ in sec])))
        snaps = dict(zip(wl, ex.map(data.snapshot, wl)))
    if data.is_offline():
        r.warnings.append("Offline mode: showing the last saved prices. Switch 'Offline' off in the top bar for live data.")
    for sym, name, cur in MARKETS[:6]:
        d = mk[sym]
        if d["price"] is not None:
            r.metric(name, f"{d['price']:,.2f}", "text", sub=f"{d['change'] * 100:+.2f}% today" if d.get("change") is not None else "",
                     tone="up" if (d.get("change") or 0) >= 0 else "down")
    rows = [{"Market": name, "Symbol": sym, "Last": mk[sym]["price"], "Today": mk[sym].get("change"), "1W": mk[sym].get("1W"), "1M": mk[sym].get("1M"),
             "YTD": mk[sym].get("YTD"), "1Y": mk[sym].get("1Y")} for sym, name, _ in MARKETS]
    r.tables.append(Table("Indices, currency, commodities and rates", pd.DataFrame(rows),
                          fmt={"Last": "num", **{k: "pct" for k in ("Today", "1W", "1M", "YTD", "1Y")}},
                          note="Yahoo Finance; NSE/BSE quotes are about 15 minutes delayed. ^TNX is quoted in percent. India's 10-year yield is not available from Yahoo."))
    # sparkline grid of the main markets
    from plotly.subplots import make_subplots
    show = [(s, n) for s, n, _ in MARKETS if mk[s]["spark"] is not None and len(mk[s]["spark"]) > 2]
    if show:
        cols = 5
        nrows = int(np.ceil(len(show) / cols))
        fig = make_subplots(rows=nrows, cols=cols, subplot_titles=[n for _, n in show], vertical_spacing=0.18)
        for i, (s, n) in enumerate(show):
            sp = mk[s]["spark"]
            up = sp.iloc[-1] >= sp.iloc[0]
            fig.add_trace(go.Scatter(x=sp.index, y=sp.values, mode="lines", line={"color": charts.GREEN if up else charts.RED, "width": 1.5}, showlegend=False),
                          row=i // cols + 1, col=i % cols + 1)
        fig.update_xaxes(showticklabels=False)
        fig.update_annotations(font_size=11)
        r.charts.append(("Last 3 months", charts.base(fig, "", 150 * nrows + 60, legend=False)))
    # sectors heatmap
    if sec:
        hm = pd.DataFrame({name: {k: srows[s].get(k) for k in ("Today", "1W", "1M", "3M", "YTD", "1Y")} for s, name in sec}).T
        hm["Today"] = [srows[s].get("change") for s, _ in sec]
        hm = hm.astype(float).dropna(how="all")
        if not hm.empty:
            r.charts.append((f"Sector performance ({x.get('sector_market') or 'India'})", charts.heatmap(hm * 100, f"Sector returns, % ({x.get('sector_market') or 'India'})",
                                                                                                       ".1f", center=0, height=110 + 34 * len(hm))))
    # watchlist
    if wl:
        wdf = pd.DataFrame([{"Ticker": t, "Company": snaps[t]["name"], "Price": wrows[t]["price"], "Today": wrows[t].get("change"), "1M": wrows[t].get("1M"),
                             "YTD": wrows[t].get("YTD"), "1Y": wrows[t].get("1Y"), "P/E": snaps[t].get("pe"), "Market cap": snaps[t].get("market_cap"),
                             "Currency": snaps[t]["currency"]} for t in wl])
        r.tables.insert(0, Table("Watchlist", wdf, fmt={"Price": "num", "Today": "pct", "1M": "pct", "YTD": "pct", "1Y": "pct", "P/E": "x", "Market cap": "num0"}))
        d = wdf.dropna(subset=["Today"]).sort_values("Today")
        if len(d):
            fig = charts.bars(d["Ticker"], {"Today": d["Today"].values}, "Watchlist: today's gainers and losers", horizontal=True, pct_axis=True)
            fig.update_traces(marker_color=[charts.GREEN if v >= 0 else charts.RED for v in d["Today"]])
            r.charts.insert(0, ("Watchlist movers", fig))
            top, bot = d.iloc[-1], d.iloc[0]
            r.notes.append(f"Top gainer: {top['Ticker']} {top['Today'] * 100:+.2f}%. Top loser: {bot['Ticker']} {bot['Today'] * 100:+.2f}%.")
        closes = {t: data.price_history(t, "2y")["Close"] for t in wl if data.price_history(t, "2y") is not None}
        fired = evaluate_alerts(wl, snaps, closes)
        for e in fired:
            r.warnings.append("Alert: " + e["message"])
    # quick links, deals, alerts
    tiles = [{"title": t.name, "desc": t.group, "href": f"#/{t.id}"} for t in sorted(REGISTRY.values(), key=lambda t: t.order) if t.id != "dashboard"]
    r.blocks.append({"type": "tiles", "title": "All tools", "items": tiles})
    deals = sorted(store.list_items("deal"), key=lambda d: d.get("updated") or 0, reverse=True)[:6]
    if deals:
        r.blocks.append({"type": "tiles", "title": "Recent deals", "items": [{"title": d["name"], "desc": f"{d.get('stage')} · {d.get('client') or ''}", "href": "#/pipeline"} for d in deals]})
    ev = sorted(store.list_items("alert_event"), key=lambda e: e.get("date", ""), reverse=True)[:8]
    if ev:
        r.blocks.append({"type": "news", "title": "Recent alerts", "items": [{"title": e["message"], "date": e["date"], "link": ""} for e in ev]})
    return r


def prefill_dashboard(x: dict) -> dict:
    wl = store.list_items("watchlist")
    return {"watchlist": wl[-1]["tickers"]} if wl else {}


register(Tool(
    id="dashboard", name="Market dashboard", group="Markets", icon="⌂", order=1,
    desc="Indices (Nifty, Sensex, Bank Nifty, S&P 500, Nasdaq), USD/INR, gold, crude and the US 10-year yield; your watchlist with gainers and losers; a sector heatmap; quick links, recent deals and alerts.",
    fields=[
        Field("watchlist", "Watchlist", "tickers", ["RELIANCE.NS", "TCS.NS", "HDFCBANK.NS", "INFY.NS", "TATASTEEL.NS", "AAPL", "MSFT", "NVDA"],
              help="Saved for reports and alerts."),
        Field("sector_market", "Sector heatmap", "select", "India", options=["India", "US"]),
    ],
    run=run_dashboard, prefill=prefill_dashboard, exports=("xlsx", "pdf"),
))
