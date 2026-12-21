"""Prices for the user's holdings, with honest freshness. Builds a ledger.Pricer from the feed adapters.

Order of trust: the configured feed (broker WebSocket when keyed, else Yahoo, ~15 min delayed) -> the local
end-of-day cache in data/prices (labelled End of day with its date, which turns Stale after 4 days) -> no price
(the ledger then shows the holding at cost and says "No price"). Network calls are fetched once per screen, in
parallel, with a time limit so a hung feed never freezes the page.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, wait
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from .feeds.base import Quote, freshness, quote_market_open
from .ledger import PRICES, Price

GOLD_SYMBOL = "GOLD/INR per g"
_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="prices")


def _label(q: Quote, now: datetime) -> Price:
    f = freshness(q, now, quote_market_open(q, now))
    return Price(Decimal(str(q.value)), f["label"], f["display"], f["as_of"], q.source)


def _cache_close(symbol: str) -> Quote | None:
    """Last close from the local cache (End of day). Used when the network feed is off or down."""
    p = PRICES / f"{symbol.replace('^', 'IDX_')}.parquet"
    if not p.resolve().is_relative_to(PRICES.resolve()) or not p.exists():   # a symbol can never reach outside the cache
        return None
    try:
        import pandas as pd
        d = pd.read_parquet(p)
        c = (d["Close"] if "Close" in d.columns else d.iloc[:, 0]).dropna()
        if c.empty:
            return None
        ts = pd.Timestamp(c.index[-1])
        as_of = (ts.tz_localize("Asia/Kolkata") if ts.tzinfo is None else ts).replace(hour=15, minute=30).to_pydatetime()
        return Quote(symbol=symbol, value=float(c.iloc[-1]), currency=None, as_of=as_of,
                     fetched_at=datetime.now(timezone.utc), source="local price cache", kind="eod")
    except Exception:
        return None


def build_pricer(holdings: list[dict], offline: bool = False, timeout: float = 8.0, registry=None):
    """Fetch every price the holdings need, once, and return pricer(kind, symbol) -> Price | None."""
    now = datetime.now(timezone.utc)
    stocks = sorted({h["symbol"] for h in holdings if h["kind"] == "demat" and h.get("symbol")})
    funds = sorted({h["symbol"] for h in holdings if h["kind"] == "mf" and h.get("symbol")})
    need_gold = any(h["kind"] == "gold" for h in holdings)
    got: dict[tuple[str, str], Quote] = {}

    if not offline:
        if registry is None:
            from .feeds import REGISTRY as registry  # noqa: N811  (import builds adapters lazily, no network)
        jobs = {}
        if stocks:
            jobs[_pool.submit(registry["stocks"].get, stocks)] = "demat"
        if funds:
            jobs[_pool.submit(registry["amfi_nav"].get, funds)] = "mf"
        if need_gold:
            jobs[_pool.submit(registry["gold"].get, [GOLD_SYMBOL])] = "gold"
        done, _ = wait(jobs, timeout=timeout)
        for fut in done:
            kind = jobs[fut]
            try:
                for q in fut.result():
                    if q.value is None:
                        continue
                    if kind == "mf":
                        for key in {q.symbol, q.extra.get("isin_growth"), q.extra.get("isin_reinvest")} - {None}:
                            got[("mf", key)] = q
                    elif kind == "gold":
                        got[("gold", "*")] = q
                    else:
                        got[(kind, q.symbol)] = q
            except Exception:
                pass                                   # the feed failed: fall through to the cache, then "No price"
    for s in stocks:
        if ("demat", s) not in got:
            q = _cache_close(s)
            if q:
                got[("demat", s)] = q

    def pricer(kind: str, symbol: str) -> Price | None:
        q = got.get((kind, "*" if kind == "gold" else symbol))
        if q is None:
            return None
        p = _label(q, now)
        if kind == "gold":
            p.display += " · intl. price, excl. duty & GST"
        return p
    return pricer
