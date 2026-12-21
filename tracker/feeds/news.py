"""Market news.

* :class:`YahooNews` - headlines from yfinance ``Ticker.news`` (same Yahoo terms as quotes).
* :class:`RssFeed`   - parses RSS 2.0 / Atom with stdlib ``xml.etree``. It refuses any
  document containing a DOCTYPE or ENTITY declaration (blocks billion-laughs / external
  entity attacks). Third-party RSS (Google News, Moneycontrol, ...) is NOT wired in:
  their terms must be checked first, so by default it only reads a recorded file or a
  URL you configure yourself.

``fetch`` returns one Quote per symbol/feed: ``value`` = number of items, ``as_of`` =
newest item time, ``extra["items"]`` = list of NewsItem dicts. kind "delayed".
"""
from __future__ import annotations

import re
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Callable, Iterable

from .base import Feed, FeedError, Quote, utcnow
from .stocks import YAHOO_LICENCE, _default_ticker


@dataclass
class NewsItem:
    title: str
    link: str | None
    published: datetime
    publisher: str | None
    summary: str = ""


class UnsafeXml(FeedError):
    """XML contained a DOCTYPE/ENTITY declaration and was refused."""


def _news_quote(symbol: str, items: list[NewsItem], source: str) -> Quote | None:
    if not items:
        return None
    items.sort(key=lambda n: n.published, reverse=True)
    return Quote(symbol=symbol, value=float(len(items)), currency=None,
                 as_of=items[0].published, fetched_at=utcnow(), source=source,
                 kind="delayed", extra={"items": [asdict(n) for n in items]})


# --------------------------------------------------------------------------- yahoo news
def parse_yahoo_news(raw: list[dict]) -> list[NewsItem]:
    """Handle both yfinance news shapes: new ``{"content": {...}}`` and old flat dicts."""
    out = []
    for r in raw or []:
        c = r.get("content") if isinstance(r.get("content"), dict) else None
        try:
            if c:
                pub = datetime.fromisoformat(c["pubDate"].replace("Z", "+00:00"))
                link = (c.get("canonicalUrl") or {}).get("url") or \
                       (c.get("clickThroughUrl") or {}).get("url")
                out.append(NewsItem(title=c.get("title", ""), link=link, published=pub,
                                    publisher=(c.get("provider") or {}).get("displayName"),
                                    summary=c.get("summary", "") or ""))
            else:
                pub = datetime.fromtimestamp(int(r["providerPublishTime"]), timezone.utc)
                out.append(NewsItem(title=r.get("title", ""), link=r.get("link"),
                                    published=pub, publisher=r.get("publisher")))
        except (KeyError, TypeError, ValueError):
            continue
    return out


class YahooNews(Feed):
    name = "yahoo_news"
    kind = "delayed"
    requires_key = False
    licence_note = YAHOO_LICENCE + " Headlines link to the original publishers."
    cache_ttl = 10 * 60.0

    def __init__(self, ticker_factory: Callable[[str], Any] = _default_ticker):
        self.ticker_factory = ticker_factory

    def news(self, symbol: str) -> list[NewsItem]:
        return parse_yahoo_news(self.ticker_factory(symbol).news)

    def fetch(self, symbols: Iterable[str] | None = None) -> list[Quote]:
        out = []
        for s in symbols or ["^NSEI"]:
            q = _news_quote(s, self.news(s), "Yahoo Finance news")
            if q:
                out.append(q)
        return out


# --------------------------------------------------------------------------- rss
_UNSAFE = re.compile(rb"<!\s*(DOCTYPE|ENTITY)", re.I)
_ATOM = "{http://www.w3.org/2005/Atom}"


def safe_fromstring(data: bytes | str) -> ET.Element:
    raw = data.encode("utf-8") if isinstance(data, str) else data
    if b"\x00" in raw[:4096]:  # UTF-16/32 could hide a DOCTYPE from the byte check
        raise UnsafeXml("refusing non-UTF-8 XML")
    if _UNSAFE.search(raw):
        raise UnsafeXml("refusing XML with DOCTYPE/ENTITY declarations")
    return ET.fromstring(raw)


def _rss_date(s: str | None) -> datetime | None:
    if not s:
        return None
    s = s.strip()
    try:
        d = parsedate_to_datetime(s)  # RFC 822 (RSS)
    except (TypeError, ValueError):
        try:
            d = datetime.fromisoformat(s.replace("Z", "+00:00"))  # RFC 3339 (Atom)
        except ValueError:
            return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def parse_rss(data: bytes | str) -> tuple[str, list[NewsItem]]:
    """Return (channel title, items). Items without a parseable date are dropped
    (we will not invent a timestamp)."""
    root = safe_fromstring(data)
    items: list[NewsItem] = []
    if root.tag == f"{_ATOM}feed":
        title = root.findtext(f"{_ATOM}title", "")
        for e in root.findall(f"{_ATOM}entry"):
            pub = _rss_date(e.findtext(f"{_ATOM}updated") or e.findtext(f"{_ATOM}published"))
            link = e.find(f"{_ATOM}link")
            if pub:
                items.append(NewsItem(title=(e.findtext(f"{_ATOM}title") or "").strip(),
                                      link=link.get("href") if link is not None else None,
                                      published=pub, publisher=title,
                                      summary=(e.findtext(f"{_ATOM}summary") or "").strip()))
        return title, items
    channel = root.find("channel")
    if channel is None:
        raise FeedError("not an RSS 2.0 or Atom document")
    title = (channel.findtext("title") or "").strip()
    for it in channel.findall("item"):
        pub = _rss_date(it.findtext("pubDate"))
        if pub:
            items.append(NewsItem(title=(it.findtext("title") or "").strip(),
                                  link=(it.findtext("link") or "").strip() or None,
                                  published=pub, publisher=title,
                                  summary=(it.findtext("description") or "").strip()))
    return title, items


class RssFeed(Feed):
    """RSS/Atom reader. Give ``path`` (recorded file) or ``url`` (only for feeds whose
    terms you have checked). With neither, it is unconfigured and unhealthy."""

    kind = "delayed"
    requires_key = False
    licence_note = ("Parses RSS/Atom you choose. Third-party feeds (Google News, "
                    "Moneycontrol, etc.) are not enabled: check each publisher's terms "
                    "before adding its URL.")
    cache_ttl = 10 * 60.0

    def __init__(self, *, url: str | None = None, path: str | Path | None = None,
                 name: str = "rss", max_bytes: int = 2_000_000):
        self.url, self.path, self.name, self.max_bytes = url, path, name, max_bytes

    def _read(self) -> bytes:
        if self.path is not None:
            return Path(self.path).read_bytes()
        if self.url:
            req = urllib.request.Request(self.url, headers={"User-Agent": "Bonrein/1.0"})
            with urllib.request.urlopen(req, timeout=20) as r:
                return r.read(self.max_bytes)
        raise FeedError("no RSS source configured")

    def fetch(self, symbols: Iterable[str] | None = None) -> list[Quote]:
        title, items = parse_rss(self._read())
        q = _news_quote(self.name, items, f"RSS: {title or self.url or self.path}")
        return [q] if q else []

    def healthy(self) -> bool:
        return bool(self.url or self.path) and super().healthy()
