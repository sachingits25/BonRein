"""Module 2: one-page company tearsheet."""
from __future__ import annotations

import pandas as pd

from . import charts, data, fmt
from .core import Field, Result, Table, Tool, register

PERIODS = ["1mo", "3mo", "6mo", "ytd", "1y", "2y", "5y", "10y", "max"]


def tearsheet(ticker: str, period: str = "1y", ma_short: int = 50, ma_long: int = 200, manual: dict | None = None) -> Result:
    """Build the snapshot. `manual` overrides any field (e.g. {'price': 101.5}) when live data is missing or wrong."""
    s = data.apply_overrides(data.snapshot(ticker), manual)
    cur = s["currency"]
    r = Result(f"{s['name']} ({s['ticker']}) · Tearsheet", currency=cur, data={"snapshot": s})
    if s["price"] is None and s["market_cap"] is None:
        r.warnings.append("No market data found for this ticker. Check the symbol (Indian stocks end in .NS or .BO) or enter values manually.")
    r.metric("Price", s["price"], "price", sub=(f"{s['change'] * 100:+.2f}% today" if s.get("change") is not None else ""),
             tone="up" if (s.get("change") or 0) >= 0 else "down")
    r.metric("Market cap", s["market_cap"], "money", help="Share price × shares outstanding.")
    r.metric("Enterprise value", s["enterprise_value"], "money", help="Market cap + total debt − cash: the value of the whole business, owed to lenders and shareholders.")
    r.metric("52-week range", f"{_p(s['low_52w'], cur)} – {_p(s['high_52w'], cur)}", "text")
    r.metric("P/E", s["pe"], "x", help="Price ÷ earnings per share (trailing 12 months).")
    r.metric("EV/EBITDA", s["ev_ebitda"], "x", help="Enterprise value ÷ EBITDA, the most common banking multiple.")
    r.metric("Net margin", s["net_margin"], "pct")
    r.metric("Revenue growth", s["revenue_growth"], "pct", help="Latest year-on-year revenue growth.")
    r.metric("Dividend yield", s["dividend_yield"], "pct")
    r.metric("Beta", s["beta"], "num", help="How much the stock tends to move with the market (1 = same as the market).")

    rows = [
        ("Ticker", s["ticker"], "text"), ("Name", s["name"], "text"), ("Sector", s["sector"], "text"), ("Industry", s["industry"], "text"),
        ("Country", s["country"], "text"), ("Exchange", s["exchange"], "text"), ("Employees", s["employees"], "int"),
        ("Price", s["price"], "price"), ("Shares outstanding", s["shares"], "int"), ("Market cap", s["market_cap"], "money"),
        ("Total debt", s["total_debt"], "money"), ("Cash", s["cash"], "money"), ("Enterprise value", s["enterprise_value"], "money"),
        ("52-week high", s["high_52w"], "price"), ("52-week low", s["low_52w"], "price"),
        ("Volume", s["volume"], "int"), ("Average volume", s["avg_volume"], "int"),
        ("Revenue (TTM)", s["revenue"], "money"), ("EBITDA (TTM)", s["ebitda"], "money"), ("Net income (TTM)", s["net_income"], "money"),
        ("EPS", s["eps"], "price"), ("Revenue growth", s["revenue_growth"], "pct"), ("Earnings growth", s["earnings_growth"], "pct"),
        ("Gross margin", s["gross_margin"], "pct"), ("EBITDA margin", s["ebitda_margin"], "pct"), ("Operating margin", s["operating_margin"], "pct"),
        ("Net margin", s["net_margin"], "pct"), ("ROE", s["roe"], "pct"), ("ROA", s["roa"], "pct"),
        ("P/E", s["pe"], "x"), ("Forward P/E", s["forward_pe"], "x"), ("P/B", s["pb"], "x"), ("EV/Revenue", s["ev_revenue"], "x"),
        ("EV/EBITDA", s["ev_ebitda"], "x"), ("PEG", s["peg"], "x"), ("Dividend yield", s["dividend_yield"], "pct"), ("Beta", s["beta"], "num"),
        ("Analyst target (mean)", s["target_mean"], "price"), ("Analyst target (low)", s["target_low"], "price"),
        ("Analyst target (high)", s["target_high"], "price"), ("Analyst view", s["recommendation"], "text"),
    ]
    df = pd.DataFrame([{"Item": a, "Value": b, "Format": c} for a, b, c in rows])
    # each row keeps its own format in Excel and PDF too (they showed a 1.8% yield as 0.018)
    r.tables.append(Table("Key data", df[["Item", "Value"]].set_index("Item"), fmt={}, currency=cur,
                          row_fmt={a: c for a, b, c in rows if c != "text"}))
    r.blocks.append({"type": "kv", "title": "Key data", "rows": [[a, b, c] for a, b, c in rows]})
    if s.get("description"):
        r.blocks.append({"type": "text", "title": "Business description", "text": s["description"]})

    px = data.price_history(ticker, period)
    if px is not None and not px.empty:
        mas = [m for m in (ma_short, ma_long) if m and m > 1]
        r.charts.append((f"Share price · {period}", charts.candles(px, f"{s['ticker']} share price ({period})", mas)))
        ret = px["Close"].iloc[-1] / px["Close"].iloc[0] - 1
        r.notes.append(f"Price change over the period: {ret * 100:+.1f}%.")
        r.tables.append(Table("Price history", px.round(4).rename_axis("Date"), fmt={"Open": "price", "High": "price", "Low": "price", "Close": "price", "Volume": "int"}, currency=cur))
    else:
        r.warnings.append("No price history available.")
    return r


def _p(v, cur):
    if v is None:
        return "N/A"
    return fmt.symbol(cur) + f"{v:,.2f}"


register(Tool(
    id="tearsheet", name="Company tearsheet", group="Company", icon="▤", order=10,
    desc="One-page snapshot: price, value, multiples, margins, growth and a price chart. Export to PDF or Excel.",
    fields=[
        Field("ticker", "Company", "ticker", "AAPL", help="Yahoo ticker. Indian stocks: add .NS (NSE) or .BO (BSE), e.g. RELIANCE.NS. Use DEMO for offline sample data."),
        Field("period", "Chart period", "select", "1y", options=PERIODS, help="How much price history to chart."),
        Field("ma_short", "Short moving average (days)", "int", 50, help="Average of the last N closing prices; smooths daily noise."),
        Field("ma_long", "Long moving average (days)", "int", 200, help="The 200-day average is the classic long-term trend line."),
        Field("price", "Manual price (optional)", "number", None, group="Manual overrides", help="Leave blank to use live data. Fill in when data is missing."),
        Field("shares", "Manual shares outstanding (optional)", "number", None, group="Manual overrides", help="Leave blank to use live data."),
    ],
    run=lambda x: tearsheet(x["ticker"], x["period"], x["ma_short"], x["ma_long"],
                            manual={k: x.get(k) for k in ("price", "shares")}),
))
