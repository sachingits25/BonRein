"""NSE corporate announcements and results (board-meeting) calendar.

NSE's website JSON API (``/api/corporate-announcements``, ``/api/event-calendar``)
blocks scripts that lack browser cookies, and NSE's terms of use restrict automated
access and reuse of its content. So this adapter:

* parses the public NSE JSON *format* (see ``parse_announcements`` / ``parse_event_calendar``),
* defaults to recorded data (``tests/fixtures/feeds/nse_announcements.json``),
* only goes "live" if you pass your own ``fetch_json`` callable (e.g. a licensed data
  vendor that returns the same shape). It never scrapes NSE itself.

Results dates fallback: ``yahoo_results_dates`` reads yfinance ``Ticker.calendar`` /
``Ticker.earnings_dates``.

``fetch(symbols)`` returns one Quote per symbol with ``value`` = number of announcements,
``as_of`` = time of the newest one, ``extra["items"]`` = announcements and
``extra["results"]`` = upcoming results dates. kind "eod" (recorded / periodic data).
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, Callable, Iterable

from .base import Feed, FeedError, IST, Quote, utcnow

#: bundled SYNTHETIC sample (same file as tests/fixtures/feeds/nse_announcements.json)
FIXTURE = Path(__file__).resolve().parent / "samples" / "nse_announcements.json"


@dataclass
class Announcement:
    symbol: str
    company: str
    subject: str
    detail: str
    at: datetime
    attachment_url: str | None
    isin: str | None = None
    source: str = "NSE"


@dataclass
class ResultDate:
    symbol: str
    company: str | None
    date: date
    purpose: str
    source: str = "NSE"


def _nse_dt(s: str) -> datetime:
    for fmt in ("%d-%b-%Y %H:%M:%S", "%Y-%m-%d %H:%M:%S", "%d-%b-%Y"):
        try:
            return datetime.strptime(s.strip(), fmt).replace(tzinfo=IST)
        except ValueError:
            continue
    raise ValueError(f"unrecognised NSE date {s!r}")


def parse_announcements(rows: list[dict]) -> list[Announcement]:
    """Rows in NSE ``corporate-announcements`` shape: symbol, sm_name, desc,
    attchmntText, an_dt ("21-Dec-2026 13:45:12") or sort_date, attchmntFile, sm_isin."""
    out = []
    for r in rows:
        when = r.get("an_dt") or r.get("sort_date")
        if not r.get("symbol") or not when:
            continue
        url = r.get("attchmntFile") or None
        if url and url in ("-", ""):
            url = None
        out.append(Announcement(symbol=r["symbol"], company=r.get("sm_name", ""),
                                subject=r.get("desc", ""), detail=r.get("attchmntText", ""),
                                at=_nse_dt(when), attachment_url=url, isin=r.get("sm_isin")))
    out.sort(key=lambda a: a.at, reverse=True)
    return out


def parse_event_calendar(rows: list[dict]) -> list[ResultDate]:
    """Rows in NSE ``event-calendar`` shape: symbol, company, purpose, bm_desc,
    date ("23-Dec-2026"). Keeps only financial-results meetings."""
    out = []
    for r in rows:
        purpose = r.get("purpose", "")
        text = f"{purpose} {r.get('bm_desc', '')}".lower()
        if "result" not in text:
            continue
        out.append(ResultDate(symbol=r["symbol"], company=r.get("company"),
                              date=datetime.strptime(r["date"], "%d-%b-%Y").date(),
                              purpose=purpose))
    out.sort(key=lambda e: e.date)
    return out


def yahoo_results_dates(symbol: str, ticker_factory: Callable[[str], Any] | None = None
                        ) -> list[ResultDate]:
    """Fallback results dates from yfinance (``RELIANCE.NS``-style symbols)."""
    if ticker_factory is None:
        import yfinance as yf

        ticker_factory = yf.Ticker
    t = ticker_factory(symbol)
    dates: list[date] = []
    try:
        cal = t.calendar or {}
        for d in (cal.get("Earnings Date") or []):
            dates.append(d.date() if isinstance(d, datetime) else d)
    except Exception:  # noqa: BLE001
        pass
    if not dates:
        try:
            ed = t.earnings_dates
            if ed is not None:
                dates = [ts.date() for ts in ed.index]
        except Exception:  # noqa: BLE001
            pass
    return [ResultDate(symbol=symbol, company=None, date=d, purpose="Financial Results",
                       source="Yahoo Finance") for d in sorted(set(dates))]


class NseAnnouncements(Feed):
    name = "nse_announcements"
    kind = "eod"
    requires_key = False
    licence_note = ("NSE's website API blocks scripts and its terms restrict automated use, "
                    "so Bonrein ships recorded sample data. For live data use a licensed "
                    "vendor (NSE data products are paid) and pass it as fetch_json. Results "
                    "dates fall back to Yahoo (yfinance).")
    cache_ttl = 15 * 60.0

    def __init__(self, fixture: str | Path = FIXTURE,
                 fetch_json: Callable[[], dict] | None = None):
        self.fixture = Path(fixture)
        self.fetch_json = fetch_json
        self.mode = "live" if fetch_json else "recorded"

    def _data(self) -> dict:
        if self.fetch_json:
            return self.fetch_json()
        if not self.fixture.exists():
            raise FeedError(f"no recorded announcements at {self.fixture}")
        return json.loads(self.fixture.read_text(encoding="utf-8"))

    def announcements(self, symbols: Iterable[str] | None = None) -> list[Announcement]:
        items = parse_announcements(self._data().get("announcements", []))
        return items if symbols is None else [a for a in items if a.symbol in set(symbols)]

    def results_calendar(self, symbols: Iterable[str] | None = None) -> list[ResultDate]:
        items = parse_event_calendar(self._data().get("event_calendar", []))
        return items if symbols is None else [e for e in items if e.symbol in set(symbols)]

    def fetch(self, symbols: Iterable[str] | None = None) -> list[Quote]:
        data = self._data()
        anns = parse_announcements(data.get("announcements", []))
        cal = parse_event_calendar(data.get("event_calendar", []))
        syms = list(symbols) if symbols is not None else sorted({a.symbol for a in anns})
        now, src = utcnow(), ("NSE (recorded)" if self.mode == "recorded" else "NSE via vendor")
        out = []
        for s in syms:
            mine = [a for a in anns if a.symbol == s]
            if not mine:
                continue
            out.append(Quote(symbol=s, value=float(len(mine)), currency=None,
                             as_of=mine[0].at, fetched_at=now, source=src, kind="eod",
                             extra={"items": [asdict(a) for a in mine],
                                    "results": [asdict(e) for e in cal if e.symbol == s]}))
        return out
