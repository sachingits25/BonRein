"""Bonrein live-data feeds: one swappable adapter per source, each tagged with honest
freshness (see ``base.freshness``). Keys/licences: see KEYS.md.

    from tracker.feeds import REGISTRY, catalog, freshness, nse_market_open
    q = REGISTRY["fx"].get(["USD/INR"])[0]
    freshness(q, now, nse_market_open(now))  # {"label": "Delayed", "display": "Delayed 15 min", ...}

Building the registry does no network I/O (only a keychain lookup for the broker key).
"""
from __future__ import annotations

import os
from pathlib import Path

from .amfi import AmfiNav, parse_navall
from .announcements import NseAnnouncements, parse_announcements, parse_event_calendar, \
    yahoo_results_dates
from .base import (CircuitBreaker, FallbackFeed, Feed, FeedError, FeedUnavailable, NeedsKey,
                   Quote, Recorded, TTLCache, freshness, get_key, nse_market_open, record)
from .fx import FxRates
from .gold import GoldINR, gold_inr_per_gram
from .indices import Indices
from .news import RssFeed, UnsafeXml, YahooNews, parse_rss
from .rbi import RbiRates, parse_rbi_current_rates
from .stocks import BrokerWebSocket, YahooQuotes, stock_feed

SAMPLES = Path(__file__).resolve().parent / "samples"


def _build_registry() -> dict[str, Feed]:
    reg: dict[str, Feed] = {
        "stocks": stock_feed(),
        "broker_ws": BrokerWebSocket(),
        "yahoo_quotes": YahooQuotes(),
        "amfi_nav": AmfiNav(),
        "fx": FxRates(),
        "gold": GoldINR(),
        "indices": Indices(),
        "nse_announcements": NseAnnouncements(),
        "rbi_rates": RbiRates(),
        "yahoo_news": YahooNews(),
        "rss": RssFeed(url=os.environ.get("BONREIN_RSS_URL") or None),
    }
    demo = SAMPLES / "demo_quotes.json"
    if demo.exists():
        reg["demo"] = Recorded(demo, name="demo")
    return reg


REGISTRY: dict[str, Feed] = _build_registry()


def catalog(registry: dict[str, Feed] | None = None) -> list[dict]:
    """One row per feed for the "Data sources" screen / NEEDS_ME list:
    name, kind, requires_key, licence_note, healthy (cheap, offline check)."""
    rows = []
    for key, feed in (registry or REGISTRY).items():
        try:
            ok = bool(feed.healthy())
        except Exception:  # noqa: BLE001
            ok = False
        rows.append({"name": key, "kind": feed.kind, "requires_key": feed.requires_key,
                     "licence_note": feed.licence_note, "healthy": ok})
    return rows


__all__ = [
    "REGISTRY", "catalog", "Quote", "Feed", "FallbackFeed", "Recorded", "record",
    "freshness", "nse_market_open", "get_key", "TTLCache", "CircuitBreaker", "FeedError",
    "FeedUnavailable", "NeedsKey", "YahooQuotes", "BrokerWebSocket", "stock_feed", "AmfiNav",
    "parse_navall", "FxRates", "GoldINR", "gold_inr_per_gram", "Indices",
    "NseAnnouncements", "parse_announcements", "parse_event_calendar",
    "yahoo_results_dates", "RbiRates", "parse_rbi_current_rates", "YahooNews", "RssFeed",
    "parse_rss", "UnsafeXml", "SAMPLES",
]
