"""Core types for Bonrein live-data feeds.

Every adapter returns :class:`Quote` objects tagged with *honest* freshness:

* ``as_of``      - when the data itself was produced (trade time, NAV date, page date),
                   never the time we fetched it.
* ``fetched_at`` - when this process received it.
* ``kind``       - what the *source* promises: "live", "delayed" or "eod".

:func:`freshness` turns a quote into a UI label ("Live", "Delayed", "End of day",
"Stale", "No data") using the thresholds below. The core rule: a quote can only be
labelled "Live" if it comes from a live source, the market is open and the data is
at most ``LIVE_MAX_AGE_S`` old. A dead feed therefore never looks live.

``Quote.value`` type rule: values parsed from published *text* (AMFI NAVs, RBI rates)
are ``decimal.Decimal`` so the exact published digits survive; values from numeric
APIs (Yahoo, broker ticks) are ``float``. Use ``float(q.value)`` if you need one type.
Event-style feeds (announcements, news) put a count in ``value`` and the items in
``extra["items"]``.
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, time as dtime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable, Iterable

log = logging.getLogger(__name__)

IST = timezone(timedelta(hours=5, minutes=30), "IST")  # India has no DST

# --------------------------------------------------------------------------- thresholds
#: A "live" source is shown as Live only if its data is at most this old (market open).
LIVE_MAX_AGE_S = 60
#: A "delayed" source (e.g. Yahoo NSE quotes, ~15 min behind) is shown as
#: "Delayed N min" up to this age while the market is open; older becomes Stale.
DELAYED_MAX_AGE_S = 30 * 60
#: An "eod" source (AMFI NAV, RBI rates) may be up to this old: covers Friday's
#: value read on Monday plus one market holiday.
EOD_MAX_AGE_S = 4 * 24 * 3600
#: While the market is closed, the last price of a live/delayed source is shown as
#: "Market closed · last <time>" up to this age (weekend + holiday); older is Stale.
CLOSED_MAX_AGE_S = 4 * 24 * 3600

#: NSE / BSE regular session (IST). Holidays are not built in: pass ``holidays``.
MARKET_OPEN_IST = dtime(9, 15)
MARKET_CLOSE_IST = dtime(15, 30)

#: Circuit breaker: after this many consecutive failures skip the feed ...
BREAKER_THRESHOLD = 3
#: ... for this many seconds.
BREAKER_COOLDOWN_S = 5 * 60

KINDS = ("live", "delayed", "eod")
LABELS = ("Live", "Delayed", "End of day", "Stale", "No data")
KEYRING_SERVICE = "Bonrein feeds"


# --------------------------------------------------------------------------- errors
class FeedError(RuntimeError):
    """A feed could not produce data."""


class FeedUnavailable(FeedError):
    """The circuit breaker is open: the feed is being skipped for a while."""


class NeedsKey(FeedError):
    """The feed needs an API key / licence that is not configured. See KEYS.md."""


# --------------------------------------------------------------------------- keys
def _keyring_get(service: str, name: str) -> str | None:
    try:
        import keyring  # optional dependency

        return keyring.get_password(service, name)
    except Exception:  # no backend, locked keychain, not installed ...
        return None


def get_key(name: str) -> str | None:
    """Return a secret: OS keychain first (``keyring`` service "Bonrein feeds",
    username = ``name``), then the environment variable ``name``. Never a plain file.

    Store one with::

        py -m keyring set "Bonrein feeds" BONREIN_KITE_API_KEY
    """
    value = _keyring_get(KEYRING_SERVICE, name)
    if not value:
        value = os.environ.get(name)
    return value.strip() if value and value.strip() else None


# --------------------------------------------------------------------------- quote
def _aware(dt: datetime, what: str) -> datetime:
    if not isinstance(dt, datetime) or dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError(f"{what} must be a timezone-aware datetime, got {dt!r}")
    return dt


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class Quote:
    symbol: str
    value: Decimal | float | None
    currency: str | None
    as_of: datetime          # time of the data itself (aware)
    fetched_at: datetime     # time we received it (aware)
    source: str
    kind: str                # "live" | "delayed" | "eod"
    change: Decimal | float | None = None
    change_pct: Decimal | float | None = None
    extra: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        _aware(self.as_of, "as_of")
        _aware(self.fetched_at, "fetched_at")
        if self.kind not in KINDS:
            raise ValueError(f"kind must be one of {KINDS}, got {self.kind!r}")

    def to_dict(self) -> dict:
        def num(v):
            return str(v) if isinstance(v, Decimal) else v

        return {
            "symbol": self.symbol, "value": num(self.value), "currency": self.currency,
            "as_of": self.as_of.isoformat(), "fetched_at": self.fetched_at.isoformat(),
            "source": self.source, "kind": self.kind, "change": num(self.change),
            "change_pct": num(self.change_pct), "extra": _jsonable(self.extra),
        }


def _jsonable(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {str(k): _jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_jsonable(v) for v in obj]
    if isinstance(obj, Decimal):
        return str(obj)
    if isinstance(obj, datetime):
        return obj.isoformat()
    return obj


# --------------------------------------------------------------------------- freshness
def nse_market_open(now: datetime | None = None, holidays: Iterable = ()) -> bool:
    """True during the NSE regular session (Mon-Fri 09:15-15:30 IST, minus ``holidays``)."""
    now = (now or utcnow()).astimezone(IST)
    if now.weekday() >= 5 or now.date() in set(holidays):
        return False
    return MARKET_OPEN_IST <= now.time() < MARKET_CLOSE_IST


def market_open_for(market: str, now: datetime | None = None) -> bool:
    """Is ``market`` trading at ``now``? Markets: "NSE" (also BSE), "US" (NYSE/Nasdaq
    09:30-16:00 New York), "FX" / "COMEX" (about 24x5: Sunday 22:00 to Friday 22:00 UTC).
    Holidays are not modelled."""
    now = now or utcnow()
    if market == "US":
        try:
            from zoneinfo import ZoneInfo

            ny = now.astimezone(ZoneInfo("America/New_York"))
        except Exception:  # no tz database: assume EST
            ny = now.astimezone(timezone(timedelta(hours=-5)))
        return ny.weekday() < 5 and dtime(9, 30) <= ny.time() < dtime(16, 0)
    if market in ("FX", "COMEX"):
        u = now.astimezone(timezone.utc)
        wd, h = u.weekday(), u.hour
        return not (wd == 5 or (wd == 4 and h >= 22) or (wd == 6 and h < 22))
    return nse_market_open(now)


def quote_market_open(quote: "Quote", now: datetime | None = None) -> bool:
    """Market-open test for a quote's own market (``extra["market"]``, default NSE)."""
    return market_open_for(quote.extra.get("market", "NSE"), now)


def _fmt_time(dt: datetime) -> str:
    return dt.astimezone(IST).strftime("%d %b %Y %H:%M IST")


def _fmt_date(dt: datetime) -> str:
    return dt.astimezone(IST).strftime("%d %b %Y")


def _human_age(s: int) -> str:
    if s < 120:
        return f"{s} seconds"
    if s < 7200:
        return f"{s // 60} minutes"
    if s < 2 * 86400:
        return f"{s // 3600} hours"
    return f"{s // 86400} days"


def freshness(quote: Quote | None, now: datetime, market_open: bool) -> dict:
    """Classify how fresh a quote is, for display.

    Returns ``{"label", "display", "as_of", "age_seconds", "detail"}`` where ``label`` is
    one of LABELS and ``display`` is the short UI text ("Delayed 15 min",
    "End of day 18 Dec 2026", "Market closed · last 19 Dec 2026 15:29 IST").

    Rules (market open):
      * live    -> "Live" if age <= LIVE_MAX_AGE_S, else "Stale"
      * delayed -> "Delayed" ("Delayed N min") if age <= DELAYED_MAX_AGE_S, else "Stale"
      * eod     -> "End of day <date>" if age <= EOD_MAX_AGE_S, else "Stale"
    Market closed:
      * eod     -> as above
      * live/delayed -> "End of day" shown as "Market closed · last <time>" if age <=
        CLOSED_MAX_AGE_S, else "Stale". Never "Live" while closed.
    Missing quote or value -> "No data".
    """
    _aware(now, "now")
    if quote is None or quote.value is None:
        return {"label": "No data", "display": "No data", "as_of": None, "age_seconds": None,
                "detail": "This source returned no value."}
    raw_age = (now - quote.as_of).total_seconds()
    age = max(0, int(raw_age))
    out = {"as_of": quote.as_of.isoformat(), "age_seconds": age}
    src = quote.source
    last = _fmt_time(quote.as_of)

    def stale(limit: int) -> dict:
        return {**out, "label": "Stale", "display": f"Stale · last {last}",
                "detail": f"{src} last updated {_human_age(age)} ago ({last}), older than "
                          f"the {_human_age(limit)} allowed for this kind of data. "
                          f"The feed may be down; do not treat this as current."}

    if quote.kind == "eod":
        if age > EOD_MAX_AGE_S:
            return stale(EOD_MAX_AGE_S)
        return {**out, "label": "End of day", "display": f"End of day {_fmt_date(quote.as_of)}",
                "detail": f"End-of-day value from {src} for {_fmt_date(quote.as_of)}."}

    if not market_open:
        if age > CLOSED_MAX_AGE_S:
            return stale(CLOSED_MAX_AGE_S)
        return {**out, "label": "End of day", "display": f"Market closed · last {last}",
                "detail": f"Market is closed. Last value from {src} at {last}."}

    if quote.kind == "live":
        if age > LIVE_MAX_AGE_S:
            return stale(LIVE_MAX_AGE_S)
        return {**out, "label": "Live", "display": "Live",
                "detail": f"Live from {src}, {age} seconds old."}

    # delayed
    if age > DELAYED_MAX_AGE_S:
        return stale(DELAYED_MAX_AGE_S)
    mins = max(1, round(age / 60))
    return {**out, "label": "Delayed", "display": f"Delayed {mins} min",
            "detail": f"Delayed data from {src}: about {mins} minutes behind the exchange "
                      f"(as of {last})."}


# --------------------------------------------------------------------------- cache / breaker
class TTLCache:
    """Tiny thread-safe in-process cache with per-entry time-to-live (seconds)."""

    def __init__(self, ttl: float = 30.0, clock: Callable[[], float] = time.monotonic):
        self.ttl, self.clock = ttl, clock
        self._data: dict = {}
        self._lock = threading.Lock()

    def get(self, key, default=None):
        with self._lock:
            hit = self._data.get(key)
            if hit and hit[0] > self.clock():
                return hit[1]
            self._data.pop(key, None)
            return default

    def set(self, key, value, ttl: float | None = None) -> None:
        with self._lock:
            self._data[key] = (self.clock() + (self.ttl if ttl is None else ttl), value)

    def get_or_set(self, key, fn: Callable[[], Any], ttl: float | None = None):
        sentinel = object()
        val = self.get(key, sentinel)
        if val is sentinel:
            val = fn()
            self.set(key, val, ttl)
        return val

    def clear(self) -> None:
        with self._lock:
            self._data.clear()


class CircuitBreaker:
    """After ``threshold`` consecutive failures the breaker opens and the feed is skipped
    for ``cooldown`` seconds; then one trial call is allowed (half-open)."""

    def __init__(self, threshold: int = BREAKER_THRESHOLD, cooldown: float = BREAKER_COOLDOWN_S,
                 clock: Callable[[], float] = time.monotonic):
        self.threshold, self.cooldown, self.clock = threshold, cooldown, clock
        self.failures = 0
        self.opened_at: float | None = None

    @property
    def state(self) -> str:
        if self.opened_at is None:
            return "closed"
        return "half-open" if self.clock() - self.opened_at >= self.cooldown else "open"

    def allow(self) -> bool:
        return self.state != "open"

    def record_success(self) -> None:
        self.failures, self.opened_at = 0, None

    def record_failure(self) -> None:
        self.failures += 1
        if self.failures >= self.threshold:
            self.opened_at = self.clock()


# --------------------------------------------------------------------------- feeds
class Feed(ABC):
    """One live-data source. Subclasses implement :meth:`fetch`; callers normally use
    :meth:`get`, which adds the TTL cache and circuit breaker."""

    name: str = "feed"
    kind: str = "delayed"
    requires_key: bool = False
    licence_note: str = ""
    cache_ttl: float = 30.0

    @abstractmethod
    def fetch(self, symbols: Iterable[str] | None = None) -> list[Quote]:
        """Fetch quotes from the source (no caching/breaker). May raise."""

    # lazily created so subclasses need not call super().__init__()
    @property
    def breaker(self) -> CircuitBreaker:
        if "_breaker" not in self.__dict__:
            self.__dict__["_breaker"] = CircuitBreaker()
        return self.__dict__["_breaker"]

    @breaker.setter
    def breaker(self, value: CircuitBreaker) -> None:
        self.__dict__["_breaker"] = value

    @property
    def cache(self) -> TTLCache:
        if "_cache" not in self.__dict__:
            self.__dict__["_cache"] = TTLCache(self.cache_ttl)
        return self.__dict__["_cache"]

    def get(self, symbols: Iterable[str] | None = None) -> list[Quote]:
        """Cached, breaker-protected fetch. Raises FeedUnavailable while the breaker is
        open; an exception or an empty result counts as a failure."""
        key = tuple(sorted(symbols)) if symbols is not None else None
        cached = self.cache.get(key)
        if cached is not None:
            return cached
        if not self.breaker.allow():
            raise FeedUnavailable(f"{self.name}: skipped after repeated failures (circuit open)")
        try:
            quotes = self.fetch(list(symbols) if symbols is not None else None)
        except NeedsKey:
            raise
        except Exception:
            self.breaker.record_failure()
            raise
        if not quotes:
            self.breaker.record_failure()
            return []
        self.breaker.record_success()
        if self.cache_ttl > 0:
            self.cache.set(key, quotes)
        return quotes

    def healthy(self) -> bool:
        """Cheap, offline check: False while the circuit breaker is open."""
        return self.breaker.allow()

    def info(self) -> dict:
        return {"name": self.name, "kind": self.kind, "requires_key": self.requires_key,
                "licence_note": self.licence_note, "healthy": self.healthy()}

    def __repr__(self) -> str:
        return f"<{type(self).__name__} {self.name}>"


class FallbackFeed(Feed):
    """Try ``primary``; for every symbol it fails on (exception, nothing returned, or a
    Stale quote) ask ``backup``. Staleness is judged with ``market_open(quote, now)``,
    by default each quote's own market (see ``quote_market_open``). ``primary`` may be None (e.g. no broker key).
    Each returned quote has ``extra["answered_by"]``; ``last_answered_by`` maps symbol
    -> feed name for the most recent call."""

    cache_ttl = 0  # inner feeds cache

    def __init__(self, primary: Feed | None, backup: Feed, *,
                 market_open: Callable[[Quote, datetime], bool] = quote_market_open,
                 now: Callable[[], datetime] = utcnow, name: str | None = None):
        self.primary, self.backup = primary, backup
        self.market_open, self.now = market_open, now
        self.name = name or f"{primary.name if primary else 'none'}>{backup.name}"
        self.kind = primary.kind if primary else backup.kind
        self.requires_key = False  # the backup always works without a key
        self.licence_note = "Primary: " + (primary.licence_note if primary else "not configured") \
            + " | Backup: " + backup.licence_note
        self.last_answered_by: dict[str, str] = {}
        self.last_errors: dict[str, str] = {}

    def _usable(self, q: Quote) -> bool:
        now = self.now()
        return freshness(q, now, self.market_open(q, now))["label"] not in ("Stale", "No data")

    def fetch(self, symbols: Iterable[str] | None = None) -> list[Quote]:
        wanted = list(symbols) if symbols is not None else None
        self.last_answered_by, self.last_errors = {}, {}
        got: dict[str, Quote] = {}
        if self.primary is not None:
            try:
                for q in self.primary.get(wanted):
                    if self._usable(q):
                        got[q.symbol] = q
                if not got:
                    self.last_errors[self.primary.name] = "no fresh data"
            except Exception as e:  # noqa: BLE001 - any failure means "use backup"
                self.last_errors[self.primary.name] = f"{type(e).__name__}: {e}"
                log.info("feed %s failed, falling back: %s", self.primary.name, e)
        for q in got.values():
            q.extra["answered_by"] = self.primary.name
        missing = None if wanted is None and not got else (
            [s for s in (wanted or []) if s not in got])
        if missing is None or missing:
            try:
                for q in self.backup.get(missing):
                    q.extra["answered_by"] = self.backup.name
                    got.setdefault(q.symbol, q)
            except Exception as e:  # noqa: BLE001
                self.last_errors[self.backup.name] = f"{type(e).__name__}: {e}"
                if not got:
                    raise FeedError(f"{self.name}: all sources failed {self.last_errors}") from e
        self.last_answered_by = {s: q.extra["answered_by"] for s, q in got.items()}
        return list(got.values())

    def healthy(self) -> bool:
        return (self.primary is not None and self.primary.healthy()) or self.backup.healthy()


# --------------------------------------------------------------------------- recorded
def _parse_num(v):
    if v is None or isinstance(v, (int, float)):
        return float(v) if isinstance(v, int) else v
    return Decimal(str(v))


def quote_from_dict(d: dict, *, fetched_at: datetime, source: str | None = None,
                    kind: str | None = None) -> Quote:
    return Quote(
        symbol=d["symbol"], value=_parse_num(d.get("value")), currency=d.get("currency"),
        as_of=datetime.fromisoformat(d["as_of"]), fetched_at=fetched_at,
        source=source or d.get("source", "recorded"), kind=kind or d.get("kind", "eod"),
        change=_parse_num(d.get("change")), change_pct=_parse_num(d.get("change_pct")),
        extra=dict(d.get("extra") or {}),
    )


def record(quotes: Iterable[Quote], path: str | Path, note: str = "") -> Path:
    """Write quotes to a JSON fixture readable by :class:`Recorded`."""
    path = Path(path)
    data = {"recorded_at": utcnow().isoformat(), "note": note,
            "quotes": [q.to_dict() for q in quotes]}
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    return path


class Recorded(Feed):
    """Replay a recorded JSON fixture (tests, offline and demo mode).

    Original ``as_of`` times are preserved, so replayed data honestly shows as
    End of day / Stale rather than Live. ``source`` becomes ``"recorded:<orig>"``.
    Fixture format: ``{"recorded_at": iso, "quotes": [Quote.to_dict(), ...]}``.
    """

    requires_key = False
    licence_note = "Recorded sample data bundled with Bonrein for offline/demo use."
    cache_ttl = 0

    def __init__(self, path: str | Path, *, name: str | None = None, kind: str | None = None,
                 now: Callable[[], datetime] = utcnow):
        self.path = Path(path)
        self.name = name or f"recorded:{self.path.stem}"
        self._kind_override = kind
        self.now = now
        self.kind = kind or "eod"
        if self.path.exists():
            kinds = {q.get("kind") for q in self._load().get("quotes", [])}
            if not kind and len(kinds) == 1:
                self.kind = kinds.pop()

    def _load(self) -> dict:
        return json.loads(self.path.read_text(encoding="utf-8"))

    def fetch(self, symbols: Iterable[str] | None = None) -> list[Quote]:
        wanted = set(symbols) if symbols is not None else None
        now = self.now()
        out = []
        for d in self._load().get("quotes", []):
            if wanted is not None and d["symbol"] not in wanted:
                continue
            out.append(quote_from_dict(d, fetched_at=now,
                                       source=f"recorded:{d.get('source', 'unknown')}",
                                       kind=self._kind_override))
        return out

    def healthy(self) -> bool:
        return self.path.exists() and super().healthy()
