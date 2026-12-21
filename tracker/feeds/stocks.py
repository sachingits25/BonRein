"""Stock quotes: Yahoo (delayed, free) and a broker WebSocket skeleton (live, needs key).

``stock_feed()`` returns ``FallbackFeed(BrokerWebSocket or None, YahooQuotes)``.
"""
from __future__ import annotations

import json
import logging
import random
import struct
import threading
import time
from datetime import datetime, timezone
from typing import Any, Callable, Iterable

from .base import (Feed, FallbackFeed, FeedError, IST, NeedsKey, Quote, get_key, utcnow)

log = logging.getLogger(__name__)

YAHOO_LICENCE = ("Yahoo Finance via the unofficial yfinance library: free, no key, for "
                 "personal/non-commercial use under Yahoo's terms; no redistribution. "
                 "NSE/BSE quotes are about 15 minutes delayed.")


# --------------------------------------------------------------------------- yahoo helper
def _default_ticker(symbol: str):
    import yfinance as yf  # lazy: tests inject a fake

    return yf.Ticker(symbol)


def _to_aware(ts: Any) -> datetime | None:
    """Yahoo regularMarketTime may be an epoch int or a pandas Timestamp."""
    if ts is None:
        return None
    if isinstance(ts, (int, float)):
        return datetime.fromtimestamp(ts, timezone.utc)
    if hasattr(ts, "to_pydatetime"):
        ts = ts.to_pydatetime()
    if isinstance(ts, datetime):
        return ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)
    return None


_NSE_INDEX = {"^NSEI", "^BSESN", "^NSEBANK", "^INDIAVIX", "^CNXIT", "^NSMIDCP"}


def market_of(yahoo_symbol: str) -> str:
    """Which trading calendar a Yahoo symbol follows (for freshness)."""
    s = yahoo_symbol.upper()
    if s.endswith((".NS", ".BO")) or s in _NSE_INDEX:
        return "NSE"
    if s.endswith("=X"):
        return "FX"
    if s.endswith("=F"):
        return "COMEX"
    return "US"


def yahoo_quote(ticker: Any, symbol: str, *, source: str = "Yahoo Finance",
                kind: str = "delayed", now: datetime | None = None,
                label: str | None = None, market: str | None = None) -> Quote:
    """Build a Quote from a ``yfinance.Ticker``-like object.

    Price/currency come from ``fast_info``; the data time comes from
    ``history_metadata["regularMarketTime"]``. If Yahoo gives no data time we refuse to
    invent one and raise FeedError.
    """
    fi = ticker.fast_info
    price = fi["lastPrice"]
    if price is None or price != price:  # NaN
        raise FeedError(f"{symbol}: no price from Yahoo")
    try:
        prev = fi["previousClose"]
    except (KeyError, TypeError):
        prev = None
    md = getattr(ticker, "history_metadata", None) or {}
    as_of = _to_aware(md.get("regularMarketTime"))
    if as_of is None:
        raise FeedError(f"{symbol}: Yahoo gave no market time; refusing to guess freshness")
    change = change_pct = None
    if prev:
        change = float(price) - float(prev)
        change_pct = change / float(prev) * 100
    return Quote(symbol=label or symbol, value=float(price),
                 currency=fi["currency"] or md.get("currency"), as_of=as_of,
                 fetched_at=now or utcnow(), source=source, kind=kind, change=change,
                 change_pct=change_pct,
                 extra={"yahoo_symbol": symbol, "previous_close": prev,
                        "exchange": md.get("exchangeName"),
                        "market": market or market_of(symbol)})


class YahooBase(Feed):
    """Shared Yahoo plumbing: per-symbol fetch, skip failures, fail if all fail."""

    kind = "delayed"
    requires_key = False
    licence_note = YAHOO_LICENCE
    cache_ttl = 60.0
    symbol_map: dict[str, str] = {}  # display label -> yahoo symbol

    def __init__(self, ticker_factory: Callable[[str], Any] = _default_ticker):
        self.ticker_factory = ticker_factory
        self.errors: dict[str, str] = {}

    def fetch(self, symbols: Iterable[str] | None = None) -> list[Quote]:
        labels = list(symbols) if symbols is not None else list(self.symbol_map)
        out, self.errors = [], {}
        for label in labels:
            ysym = self.symbol_map.get(label, label)
            try:
                out.append(yahoo_quote(self.ticker_factory(ysym), ysym, kind=self.kind,
                                       label=label))
            except Exception as e:  # noqa: BLE001 - one bad symbol must not sink the rest
                self.errors[label] = f"{type(e).__name__}: {e}"
                log.info("yahoo %s failed: %s", ysym, e)
        if labels and not out:
            raise FeedError(f"{self.name}: no symbols returned ({self.errors})")
        return out


class YahooQuotes(YahooBase):
    """Stock quotes from Yahoo via yfinance ``fast_info`` (e.g. ``RELIANCE.NS``)."""

    name = "yahoo_quotes"


# --------------------------------------------------------------------------- broker websocket
BROKERS = {
    # provider: (key env name, access-token env name, websocket url template)
    "kite": ("BONREIN_KITE_API_KEY", "BONREIN_KITE_ACCESS_TOKEN",
             "wss://ws.kite.trade?api_key={key}&access_token={token}"),
    "upstox": ("BONREIN_UPSTOX_API_KEY", "BONREIN_UPSTOX_ACCESS_TOKEN", None),
    "angel": ("BONREIN_ANGEL_API_KEY", "BONREIN_ANGEL_ACCESS_TOKEN", None),
}


def backoff_delays(base: float = 1.0, cap: float = 60.0, jitter: float = 0.0,
                   rng: random.Random | None = None):
    """Exponential reconnect delays: base, 2*base, 4*base ... capped at ``cap``."""
    rng = rng or random.Random()
    n = 0
    while True:
        d = min(cap, base * (2 ** n))
        yield d + (rng.uniform(0, jitter) if jitter else 0.0)
        n += 1


class BrokerWebSocket(Feed):
    """Skeleton for a broker tick feed (Zerodha Kite Connect / Upstox / Angel One SmartAPI).

    * Never connects without a key: :meth:`connect` raises :class:`NeedsKey`.
    * ``connector(url)`` must return an object with ``send(str)``, ``recv()`` and
      ``close()`` (``websocket-client``'s ``create_connection`` fits); injectable for tests.
    * :meth:`parse_tick` handles Kite binary packets (ltp/quote/full modes) and a
      normalised JSON tick ``{"symbol"|"token", "ltp", "exchange_ts", "close"}``
      (Upstox/Angel adapters should decode into that shape).
    * :meth:`run` keeps the socket alive with exponential backoff reconnects.
    Ticks are kind "live"; if a packet carries no exchange timestamp, ``as_of`` is the
    receipt time and ``extra["as_of_is_receipt_time"] = True``.
    """

    name = "broker_ws"
    kind = "live"
    requires_key = True
    licence_note = ("Needs your own broker API subscription (Zerodha Kite Connect is paid; "
                    "Upstox / Angel One SmartAPI: check provider). Data is for your personal "
                    "use under the broker's and exchange's terms; no redistribution.")
    cache_ttl = 0

    def __init__(self, provider: str = "kite", *, api_key: str | None = None,
                 access_token: str | None = None, instruments: dict[str, int] | None = None,
                 connector: Callable[[str], Any] | None = None,
                 sleep: Callable[[float], None] = time.sleep,
                 now: Callable[[], datetime] = utcnow):
        if provider not in BROKERS:
            raise ValueError(f"unknown broker {provider!r}; one of {list(BROKERS)}")
        self.provider = provider
        key_env, tok_env, self.url_template = BROKERS[provider]
        self.key_env, self.token_env = key_env, tok_env
        self.api_key = api_key if api_key is not None else get_key(key_env)
        self.access_token = access_token if access_token is not None else get_key(tok_env)
        self.instruments = dict(instruments or {})          # symbol -> token
        self.tokens = {v: k for k, v in self.instruments.items()}  # token -> symbol
        self.connector, self.sleep, self.now = connector, sleep, now
        self.ws = None
        self.latest: dict[str, Quote] = {}
        self.subscribed: list[str] = []
        self._stop = threading.Event()

    # -- connection ------------------------------------------------------------------
    def has_key(self) -> bool:
        return bool(self.api_key and self.access_token)

    def _require_key(self) -> None:
        if not self.has_key():
            raise NeedsKey(f"{self.provider} live feed needs {self.key_env} and "
                           f"{self.token_env} (OS keychain service 'Bonrein feeds' or env). "
                           f"See tracker/feeds/KEYS.md.")

    def url(self) -> str:
        self._require_key()
        if not self.url_template:
            raise FeedError(f"{self.provider}: websocket URL is obtained via the broker's "
                            f"authorise endpoint; adapter not implemented yet")
        return self.url_template.format(key=self.api_key, token=self.access_token)

    def connect(self):
        self._require_key()
        url = self.url()
        connector = self.connector
        if connector is None:
            try:
                from websocket import create_connection  # websocket-client, optional
            except ImportError as e:
                raise FeedError("install 'websocket-client' to use the broker feed") from e
            connector = lambda u: create_connection(u, timeout=10)  # noqa: E731
        self.ws = connector(url)
        if self.subscribed:
            self._send_subscribe(self.subscribed)
        return self.ws

    def subscribe(self, symbols: Iterable[str], mode: str = "full") -> None:
        self._require_key()
        syms = [s for s in symbols if s not in self.subscribed]
        self.subscribed.extend(syms)
        if self.ws is not None and syms:
            self._send_subscribe(syms, mode)

    def _send_subscribe(self, symbols: list[str], mode: str = "full") -> None:
        tokens = [self.instruments[s] for s in symbols if s in self.instruments]
        if not tokens:
            return
        self.ws.send(json.dumps({"a": "subscribe", "v": tokens}))
        self.ws.send(json.dumps({"a": "mode", "v": [mode, tokens]}))

    def close(self) -> None:
        self._stop.set()
        if self.ws is not None:
            try:
                self.ws.close()
            finally:
                self.ws = None

    def run(self, on_quote: Callable[[Quote], None] | None = None,
            max_reconnects: int | None = None) -> None:
        """Receive loop with exponential-backoff reconnect. Blocks; run in a thread."""
        self._require_key()
        delays = backoff_delays()
        attempts = 0
        while not self._stop.is_set():
            try:
                if self.ws is None:
                    self.connect()
                    delays = backoff_delays()  # reset after a good connect
                msg = self.ws.recv()
                for q in self.parse_tick(msg):
                    self.latest[q.symbol] = q
                    if on_quote:
                        on_quote(q)
            except NeedsKey:
                raise
            except Exception as e:  # noqa: BLE001
                self.ws = None
                attempts += 1
                if max_reconnects is not None and attempts > max_reconnects:
                    raise FeedError(f"{self.provider}: gave up after {attempts - 1} "
                                    f"reconnects: {e}") from e
                d = next(delays)
                log.warning("broker ws error %s; reconnecting in %.1fs", e, d)
                self.sleep(d)

    # -- parsing ---------------------------------------------------------------------
    def parse_tick(self, message: bytes | str | dict) -> list[Quote]:
        if isinstance(message, (bytes, bytearray)):
            if len(message) <= 1:  # Kite heartbeat
                return []
            return self._parse_kite_binary(bytes(message))
        data = json.loads(message) if isinstance(message, str) else message
        items = data if isinstance(data, list) else data.get("ticks", [data])
        return [q for q in (self._parse_json_tick(t) for t in items) if q is not None]

    def _symbol_for(self, token) -> str:
        return self.tokens.get(token, str(token))

    def _parse_json_tick(self, t: dict) -> Quote | None:
        if t.get("type", "tick") != "tick" or t.get("ltp") is None:
            return None
        now = self.now()
        sym = t.get("symbol") or self._symbol_for(t.get("token"))
        ts = t.get("exchange_ts")
        as_of, receipt = now, True
        if isinstance(ts, (int, float)):
            as_of, receipt = datetime.fromtimestamp(ts, timezone.utc), False
        elif isinstance(ts, str):
            as_of, receipt = datetime.fromisoformat(ts), False
            if as_of.tzinfo is None:
                as_of = as_of.replace(tzinfo=IST)
        ltp = float(t["ltp"])
        close = t.get("close")
        change = ltp - float(close) if close else None
        return Quote(symbol=sym, value=ltp, currency=t.get("currency", "INR"), as_of=as_of,
                     fetched_at=now, source=f"{self.provider} websocket", kind="live",
                     change=change, change_pct=(change / float(close) * 100) if close else None,
                     extra={"token": t.get("token"), "volume": t.get("volume"),
                            "as_of_is_receipt_time": receipt})

    def _parse_kite_binary(self, buf: bytes) -> list[Quote]:
        """Kite binary frame: int16 packet count, then per packet int16 length + body.
        Body (big-endian int32): token, ltp ... ; prices in paise (/100).
        Lengths: 8 = LTP, 28/32 = index, 44 = quote, 184 = full (exchange ts @60)."""
        now = self.now()
        (n,) = struct.unpack_from(">H", buf, 0)
        off, out = 2, []
        for _ in range(n):
            (ln,) = struct.unpack_from(">H", buf, off)
            body = buf[off + 2: off + 2 + ln]
            off += 2 + ln
            if len(body) < 8:
                continue
            token, ltp_p = struct.unpack_from(">ii", body, 0)
            div = 100.0
            ltp = ltp_p / div
            close = change = None
            as_of, receipt = now, True
            extra: dict = {"token": token}
            if ln >= 44:
                vals = struct.unpack_from(">9i", body, 8)
                _, _, volume, _, _, o, h, lo, c = vals
                close = c / div
                extra.update(volume=volume, open=o / div, high=h / div, low=lo / div)
            elif ln in (28, 32):  # index: token ltp high low open close change [ts]
                (c,) = struct.unpack_from(">i", body, 20)
                close = c / div
                if ln == 32:
                    (ex_ts,) = struct.unpack_from(">i", body, 28)
                    if ex_ts > 0:
                        as_of, receipt = datetime.fromtimestamp(ex_ts, timezone.utc), False
            if ln >= 64:
                (ex_ts,) = struct.unpack_from(">i", body, 60)
                if ex_ts > 0:
                    as_of, receipt = datetime.fromtimestamp(ex_ts, timezone.utc), False
            extra["as_of_is_receipt_time"] = receipt
            if close:
                change = ltp - close
            out.append(Quote(symbol=self._symbol_for(token), value=ltp, currency="INR",
                             as_of=as_of, fetched_at=now, source=f"{self.provider} websocket",
                             kind="live", change=change,
                             change_pct=(change / close * 100) if close else None, extra=extra))
        return out

    # -- Feed interface --------------------------------------------------------------
    def fetch(self, symbols: Iterable[str] | None = None) -> list[Quote]:
        """Latest ticks received by :meth:`run`. Raises NeedsKey without a key."""
        self._require_key()
        wanted = list(symbols) if symbols is not None else list(self.latest)
        if self.ws is None and not self.latest:
            raise FeedError(f"{self.provider}: not connected; start run() in a thread")
        return [self.latest[s] for s in wanted if s in self.latest]

    def healthy(self) -> bool:
        return self.has_key() and super().healthy()


def stock_feed(provider: str = "kite") -> FallbackFeed:
    """Broker WebSocket when a key is configured, otherwise Yahoo only."""
    key_env = BROKERS[provider][0]
    primary = BrokerWebSocket(provider) if get_key(key_env) else None
    return FallbackFeed(primary, YahooQuotes(), name="stocks")
