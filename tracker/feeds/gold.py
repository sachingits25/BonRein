"""Gold price per gram in INR, derived from COMEX gold futures and USD/INR.

    INR per gram = GC=F (USD per troy ounce) x USD/INR / 31.1034768

This is an *international* reference price. Indian retail / jeweller gold differs: it
adds customs (import) duty, AIDC, 3% GST, making charges and dealer premium/discount,
and is quoted for 24K/22K per 10 g. The benchmark Indian rates are published by IBJA
(India Bullion and Jewellers Association); reusing IBJA rates in an app needs IBJA's
permission/licence - not implemented here. GC=F is the front-month futures contract,
not spot, so it can differ from spot by a small carry.
"""
from __future__ import annotations

from typing import Any, Callable, Iterable

from .base import Feed, FeedError, Quote, utcnow
from .stocks import YAHOO_LICENCE, _default_ticker, yahoo_quote

GRAMS_PER_TROY_OUNCE = 31.1034768
GOLD_SYMBOL = "GOLD/INR per g"


def gold_inr_per_gram(usd_per_oz: float, usd_inr: float) -> float:
    return float(usd_per_oz) * float(usd_inr) / GRAMS_PER_TROY_OUNCE


class GoldINR(Feed):
    name = "gold"
    kind = "delayed"
    requires_key = False
    licence_note = (YAHOO_LICENCE + " Derived from COMEX GC=F x USD/INR; excludes Indian "
                    "import duty and GST. IBJA retail benchmark rates need IBJA's licence.")
    cache_ttl = 60.0

    def __init__(self, ticker_factory: Callable[[str], Any] = _default_ticker):
        self.ticker_factory = ticker_factory

    def fetch(self, symbols: Iterable[str] | None = None) -> list[Quote]:
        if symbols is not None and GOLD_SYMBOL not in symbols:
            return []
        gc = yahoo_quote(self.ticker_factory("GC=F"), "GC=F")
        fx = yahoo_quote(self.ticker_factory("INR=X"), "INR=X")
        if not gc.value or not fx.value:
            raise FeedError("gold: missing input price")
        value = gold_inr_per_gram(gc.value, fx.value)
        change = change_pct = None
        prev_gc, prev_fx = gc.extra.get("previous_close"), fx.extra.get("previous_close")
        if prev_gc and prev_fx:
            prev = gold_inr_per_gram(prev_gc, prev_fx)
            change, change_pct = value - prev, (value - prev) / prev * 100
        return [Quote(
            symbol=GOLD_SYMBOL, value=value, currency="INR",
            as_of=min(gc.as_of, fx.as_of),  # only as fresh as the older input
            fetched_at=utcnow(), source="Yahoo Finance (derived)", kind="delayed",
            change=change, change_pct=change_pct,
            extra={"usd_per_oz": gc.value, "usd_inr": fx.value,
                   "formula": "GC=F * USDINR / 31.1034768", "market": "COMEX",
                   "note": "International reference; Indian retail adds duty + GST."},
        )]
