"""Offline tests for tracker.feeds (recorded fixtures + fakes; no network)."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest

from tracker.feeds import base, stocks
from tracker.feeds.amfi import AmfiNav, parse_navall
from tracker.feeds.announcements import (NseAnnouncements, parse_announcements,
                                         parse_event_calendar, yahoo_results_dates)
from tracker.feeds.base import (CLOSED_MAX_AGE_S, DELAYED_MAX_AGE_S, EOD_MAX_AGE_S, IST,
                                LIVE_MAX_AGE_S, CircuitBreaker, FallbackFeed, Feed, FeedError,
                                FeedUnavailable, NeedsKey, Quote, Recorded, TTLCache, freshness,
                                get_key, market_open_for, nse_market_open, record)
from tracker.feeds.gold import GOLD_SYMBOL, GoldINR, gold_inr_per_gram
from tracker.feeds.news import RssFeed, UnsafeXml, parse_rss, parse_yahoo_news
from tracker.feeds.rbi import RbiRates, parse_rbi_current_rates
from tracker.feeds.stocks import (BrokerWebSocket, YahooQuotes, backoff_delays, market_of,
                                  stock_feed, yahoo_quote)

FIX = Path(__file__).parent / "fixtures" / "feeds"
NOW = datetime(2026, 12, 21, 11, 0, tzinfo=IST)  # Monday, market open


def q(kind="delayed", age=0, value=100.0, market="NSE", symbol="X", source="test"):
    return Quote(symbol=symbol, value=value, currency="INR", as_of=NOW - timedelta(seconds=age),
                 fetched_at=NOW, source=source, kind=kind, extra={"market": market})


@pytest.fixture(autouse=True)
def no_keys(monkeypatch):
    """No keychain and no key env vars unless a test sets them."""
    monkeypatch.setattr(base, "_keyring_get", lambda s, n: None)
    for v in ("BONREIN_KITE_API_KEY", "BONREIN_KITE_ACCESS_TOKEN"):
        monkeypatch.delenv(v, raising=False)


# ----------------------------------------------------------------------------- freshness
class TestFreshness:
    def test_live_fresh_is_live(self):
        f = freshness(q("live", age=5), NOW, True)
        assert f["label"] == "Live" and f["age_seconds"] == 5
        assert f["as_of"] == (NOW - timedelta(seconds=5)).isoformat()

    def test_dead_live_feed_never_looks_live(self):
        f = freshness(q("live", age=LIVE_MAX_AGE_S + 1), NOW, True)
        assert f["label"] == "Stale"
        assert "do not treat this as current" in f["detail"]
        assert freshness(q("live", age=3 * 3600), NOW, True)["label"] == "Stale"

    def test_live_boundary(self):
        assert freshness(q("live", age=LIVE_MAX_AGE_S), NOW, True)["label"] == "Live"

    def test_never_live_when_market_closed(self):
        f = freshness(q("live", age=1), NOW, False)
        assert f["label"] == "End of day"
        assert f["display"].startswith("Market closed · last ")

    def test_closed_too_old_is_stale(self):
        assert freshness(q("delayed", age=CLOSED_MAX_AGE_S + 1), NOW, False)["label"] == "Stale"

    def test_delayed_label(self):
        f = freshness(q("delayed", age=15 * 60), NOW, True)
        assert f["label"] == "Delayed" and f["display"] == "Delayed 15 min"

    def test_delayed_too_old_is_stale(self):
        assert freshness(q("delayed", age=DELAYED_MAX_AGE_S + 1), NOW, True)["label"] == "Stale"

    def test_eod(self):
        f = freshness(q("eod", age=3 * 86400), NOW, True)
        assert f["label"] == "End of day" and f["display"] == "End of day 18 Dec 2026"
        assert freshness(q("eod", age=3 * 86400), NOW, False)["label"] == "End of day"

    def test_eod_too_old_is_stale(self):
        assert freshness(q("eod", age=EOD_MAX_AGE_S + 1), NOW, True)["label"] == "Stale"

    def test_no_data(self):
        assert freshness(None, NOW, True)["label"] == "No data"
        assert freshness(q(value=None), NOW, True)["label"] == "No data"

    def test_future_timestamp_clamped(self):
        assert freshness(q("live", age=-30), NOW, True)["age_seconds"] == 0

    def test_naive_datetimes_rejected(self):
        with pytest.raises(ValueError):
            Quote("X", 1.0, "INR", datetime(2026, 1, 1), NOW, "t", "live")
        with pytest.raises(ValueError):
            Quote("X", 1.0, "INR", NOW, NOW, "t", "realtime")
        with pytest.raises(ValueError):
            freshness(q(), datetime(2026, 1, 1), True)


class TestMarketHours:
    def test_nse(self):
        assert nse_market_open(datetime(2026, 12, 21, 9, 15, tzinfo=IST))
        assert not nse_market_open(datetime(2026, 12, 21, 15, 30, tzinfo=IST))
        assert not nse_market_open(datetime(2026, 12, 19, 11, 0, tzinfo=IST))  # Saturday
        assert not nse_market_open(NOW, holidays={NOW.date()})

    def test_other_markets(self):
        assert not market_open_for("US", NOW)  # 00:30 New York
        assert market_open_for("US", datetime(2026, 12, 21, 15, 0, tzinfo=timezone.utc))
        assert market_open_for("FX", NOW)
        assert not market_open_for("FX", datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc))
        assert market_of("RELIANCE.NS") == "NSE" and market_of("^GSPC") == "US"
        assert market_of("INR=X") == "FX" and market_of("^INDIAVIX") == "NSE"


# ----------------------------------------------------------------------------- feeds plumbing
class StubFeed(Feed):
    kind = "delayed"
    cache_ttl = 0

    def __init__(self, name, result=None, exc=None):
        self.name, self.result, self.exc, self.calls = name, result or [], exc, 0

    def fetch(self, symbols=None):
        self.calls += 1
        if self.exc:
            raise self.exc
        return [x for x in self.result if symbols is None or x.symbol in symbols]


class TestFallback:
    def ff(self, primary, backup):
        return FallbackFeed(primary, backup, market_open=lambda q, now: True, now=lambda: NOW)

    def test_primary_answers_when_fresh(self):
        p = StubFeed("p", [q("live", 2, symbol="A", source="p")])
        b = StubFeed("b", [q("delayed", 60, symbol="A", source="b")])
        out = self.ff(p, b).fetch(["A"])
        assert out[0].source == "p" and out[0].extra["answered_by"] == "p" and b.calls == 0

    def test_falls_back_when_primary_raises(self):
        f = self.ff(StubFeed("p", exc=ConnectionError("down")),
                    StubFeed("b", [q("delayed", 60, symbol="A", source="b")]))
        out = f.fetch(["A"])
        assert out[0].source == "b" and f.last_answered_by == {"A": "b"}
        assert "ConnectionError" in f.last_errors["p"]

    def test_falls_back_when_primary_stale(self):
        f = self.ff(StubFeed("p", [q("live", 600, symbol="A", source="p")]),
                    StubFeed("b", [q("delayed", 60, symbol="A", source="b")]))
        assert f.fetch(["A"])[0].source == "b"

    def test_falls_back_when_primary_empty_and_per_symbol(self):
        p = StubFeed("p", [q("live", 1, symbol="A", source="p")])
        b = StubFeed("b", [q("delayed", 60, symbol="B", source="b")])
        f = self.ff(p, b)
        assert {x.symbol: x.source for x in f.fetch(["A", "B"])} == {"A": "p", "B": "b"}

    def test_no_primary(self):
        f = self.ff(None, StubFeed("b", [q(symbol="A", source="b")]))
        assert f.fetch(["A"])[0].extra["answered_by"] == "b"
        assert f.name == "none>b" and f.requires_key is False

    def test_all_fail(self):
        f = self.ff(StubFeed("p", exc=OSError("x")), StubFeed("b", exc=OSError("y")))
        with pytest.raises(FeedError):
            f.fetch(["A"])


class TestBreakerAndCache:
    def test_breaker_opens_after_three_failures(self):
        clock = [0.0]
        feed = StubFeed("dead", exc=TimeoutError("slow"))
        feed.breaker = CircuitBreaker(clock=lambda: clock[0])
        for _ in range(3):
            with pytest.raises(TimeoutError):
                feed.get(["A"])
        assert feed.breaker.state == "open" and not feed.healthy()
        with pytest.raises(FeedUnavailable):
            feed.get(["A"])
        assert feed.calls == 3  # skipped, not called
        clock[0] += base.BREAKER_COOLDOWN_S
        assert feed.breaker.state == "half-open"
        feed.exc, feed.result = None, [q(symbol="A")]
        assert feed.get(["A"]) and feed.breaker.state == "closed" and feed.healthy()

    def test_empty_results_count_as_failures(self):
        feed = StubFeed("empty")
        for _ in range(3):
            assert feed.get(["A"]) == []
        with pytest.raises(FeedUnavailable):
            feed.get(["A"])

    def test_fallback_skips_open_breaker(self):
        p = StubFeed("p", exc=OSError("down"))
        b = StubFeed("b", [q(symbol="A", source="b")])
        f = FallbackFeed(p, b, market_open=lambda q, n: True, now=lambda: NOW)
        for _ in range(5):
            assert f.fetch(["A"])[0].source == "b"
        assert p.calls == 3

    def test_ttl_cache(self):
        clock = [0.0]
        c = TTLCache(ttl=10, clock=lambda: clock[0])
        c.set("k", 1)
        assert c.get("k") == 1
        clock[0] = 10.1
        assert c.get("k") is None
        assert c.get_or_set("k", lambda: 2) == 2 and c.get("k") == 2


# ----------------------------------------------------------------------------- keys
def test_get_key_keyring_then_env(monkeypatch):
    assert get_key("BONREIN_KITE_API_KEY") is None
    monkeypatch.setenv("BONREIN_KITE_API_KEY", " env-key ")
    assert get_key("BONREIN_KITE_API_KEY") == "env-key"
    seen = []
    monkeypatch.setattr(base, "_keyring_get", lambda s, n: seen.append(s) or "ring-key")
    assert get_key("BONREIN_KITE_API_KEY") == "ring-key" and seen == ["Bonrein feeds"]


# ----------------------------------------------------------------------------- recorded
def test_recorded_preserves_as_of_and_source():
    raw = json.loads((FIX / "yahoo_recorded.json").read_text(encoding="utf-8"))
    feed = Recorded(FIX / "yahoo_recorded.json", now=lambda: NOW)
    out = feed.fetch(["RELIANCE.NS", "USD/INR"])
    assert len(out) == 2
    orig = {d["symbol"]: d for d in raw["quotes"]}
    for x in out:
        assert x.as_of == datetime.fromisoformat(orig[x.symbol]["as_of"])
        assert x.fetched_at == NOW and x.source.startswith("recorded:")
        assert x.kind == "delayed"
    later = NOW + timedelta(days=30)
    assert freshness(out[0], later, True)["label"] == "Stale"  # replay never looks fresh


def test_record_roundtrip_keeps_decimal(tmp_path):
    src = Quote("120503", Decimal("120.0649"), "INR", NOW, NOW, "AMFI", "eod",
                extra={"scheme_name": "x"})
    path = record([src], tmp_path / "r.json")
    back = Recorded(path).fetch()[0]
    assert back.value == Decimal("120.0649") and back.as_of == NOW and back.kind == "eod"


# ----------------------------------------------------------------------------- AMFI
class TestAmfi:
    def test_parse_fixture(self):
        quotes = parse_navall((FIX / "amfi_navall_trimmed.txt").read_text(encoding="utf-8"))
        assert len(quotes) > 100
        by = {x.symbol: x for x in quotes}
        ppfas = by["122639"]
        assert ppfas.value == Decimal("96.5337") and isinstance(ppfas.value, Decimal)
        assert ppfas.as_of == datetime(2026, 12, 18, 15, 30, tzinfo=IST)
        assert ppfas.kind == "eod" and ppfas.currency == "INR"
        assert ppfas.extra["isin_growth"] == "INF879O01027"
        assert ppfas.extra["scheme_name"] == "Parag Parikh Flexi Cap Fund"
        assert ppfas.extra["plan"] == "Direct Plan"
        axis = by["135762"]
        assert axis.extra["fund_house"] == "Axis Mutual Fund"
        assert axis.extra["category"].startswith("Open Ended Schemes")
        assert axis.extra["isin_reinvest"] is None
        assert by["119551"].extra["isin_reinvest"] == "INF209KA13Z9"

    def test_feed_by_code_or_isin(self):
        feed = AmfiNav(path=FIX / "amfi_navall_trimmed.txt")
        got = {x.symbol for x in feed.fetch(["118989", "INF846K01EW2"])}
        assert got == {"118989", "120503"}
        assert freshness(feed.fetch(["118989"])[0], NOW, True)["display"] == "End of day 18 Dec 2026"

    def test_old_six_column_format_and_bad_rows(self):
        text = ("Scheme Code;ISIN Div Payout/ ISIN Growth;ISIN Div Reinvestment;Scheme Name;"
                "Net Asset Value;Date\n\nOpen Ended Schemes(Equity Scheme - Large Cap Fund)\n\n"
                "Some Mutual Fund\n\n100001;INF000000001;-;Some Fund - Growth;12.3456;02-Jan-2024\n"
                "100002;INF000000002;-;Dead Fund;N.A.;02-Jan-2024\n")
        out = parse_navall(text)
        assert len(out) == 1 and out[0].value == Decimal("12.3456")
        assert out[0].extra["fund_house"] == "Some Mutual Fund"

    def test_bad_file(self):
        with pytest.raises(FeedError):
            parse_navall("<html>moved</html>")


# ----------------------------------------------------------------------------- RBI
class TestRbi:
    def test_parse_fixture(self):
        quotes = parse_rbi_current_rates((FIX / "rbi_current_rates.html").read_text(encoding="utf-8"))
        by = {x.symbol: x for x in quotes}
        assert by["repo"].value == Decimal("6.00") and by["repo"].currency == "%"
        assert by["sdf"].value == Decimal("5.75") and by["msf"].value == Decimal("6.25")
        assert by["crr"].value == Decimal("3.00") and by["slr"].value == Decimal("18.00")
        assert by["INR/USD"].value == Decimal("92.3532") and by["INR/USD"].currency == "INR"
        assert by["base_rate"].value == Decimal("8.40")
        assert by["base_rate"].extra["high"] == Decimal("10.00")
        assert by["tbill_91d"].value == Decimal("6.1342")
        assert by["repo"].as_of == datetime(2026, 12, 21, 13, 0, tzinfo=IST)
        assert all(x.kind == "eod" and x.source == "RBI" for x in quotes)

    def test_feed_filter(self):
        out = RbiRates(path=FIX / "rbi_current_rates.html").fetch(["repo", "crr"])
        assert sorted(x.symbol for x in out) == ["crr", "repo"]

    def test_layout_change_fails_loudly(self):
        with pytest.raises(FeedError):
            parse_rbi_current_rates("<html><body>new design</body></html>")


# ----------------------------------------------------------------------------- RSS / news
class TestNews:
    def test_rss_fixture(self):
        title, items = parse_rss((FIX / "rss_sample.xml").read_bytes())
        assert title == "Sample Markets Wire" and len(items) == 2  # undated item dropped
        assert items[0].published == datetime(2026, 12, 21, 10, 5, tzinfo=timezone.utc)
        feed = RssFeed(path=FIX / "rss_sample.xml")
        quote = feed.fetch()[0]
        assert quote.value == 2.0
        assert quote.as_of == datetime(2026, 12, 21, 10, 10, tzinfo=timezone.utc)  # 15:40 IST
        assert quote.extra["items"][0]["title"].startswith("Rupee")

    def test_rss_refuses_entities(self):
        with pytest.raises(UnsafeXml):
            parse_rss((FIX / "rss_entity_attack.xml").read_bytes())
        with pytest.raises(UnsafeXml):
            parse_rss('<?xml version="1.0"?><!doctype x SYSTEM "file:///etc/passwd"><rss/>')
        with pytest.raises(UnsafeXml):
            parse_rss('<!DOCTYPE x><rss/>'.encode("utf-16"))

    def test_atom(self):
        atom = ('<feed xmlns="http://www.w3.org/2005/Atom"><title>A</title><entry><title>T</title>'
                '<link href="https://example.com/t"/><updated>2026-12-21T05:00:00Z</updated>'
                '</entry></feed>')
        title, items = parse_rss(atom)
        assert title == "A" and items[0].link == "https://example.com/t"

    def test_unconfigured_rss_is_unhealthy(self):
        feed = RssFeed()
        assert not feed.healthy()
        with pytest.raises(FeedError):
            feed.fetch()

    def test_yahoo_news_shapes(self):
        new = [{"id": "1", "content": {"title": "New", "pubDate": "2026-12-21T05:00:00Z",
                                       "provider": {"displayName": "Reuters"},
                                       "canonicalUrl": {"url": "https://x/1"}}}]
        old = [{"title": "Old", "publisher": "PTI", "link": "https://x/2",
                "providerPublishTime": 1766293200}]
        items = parse_yahoo_news(new + old + [{"junk": 1}])
        assert [i.title for i in items] == ["New", "Old"]
        assert items[0].publisher == "Reuters" and items[0].published.tzinfo


# ----------------------------------------------------------------------------- announcements
class TestAnnouncements:
    def data(self):
        return json.loads((FIX / "nse_announcements.json").read_text(encoding="utf-8"))

    def test_parsers(self):
        anns = parse_announcements(self.data()["announcements"])
        assert anns[0].symbol == "RELIANCE"
        assert anns[0].at == datetime(2026, 12, 21, 12, 15, 30, tzinfo=IST)
        cr = [a for a in anns if a.subject == "Credit Rating"][0]
        assert cr.attachment_url is None
        cal = parse_event_calendar(self.data()["event_calendar"])
        assert [(e.symbol, e.date) for e in cal] == [
            ("TCS", date(2027, 1, 8)), ("INFY", date(2027, 1, 15)), ("RELIANCE", date(2027, 1, 16))]

    def test_feed_defaults_to_recorded(self):
        feed = NseAnnouncements(fixture=FIX / "nse_announcements.json")
        assert feed.mode == "recorded" and not feed.requires_key
        assert "terms" in feed.licence_note
        out = {x.symbol: x for x in feed.fetch(["RELIANCE", "TCS", "NOPE"])}
        assert set(out) == {"RELIANCE", "TCS"}
        rel = out["RELIANCE"]
        assert rel.value == 2.0 and rel.as_of == datetime(2026, 12, 21, 12, 15, 30, tzinfo=IST)
        assert rel.source == "NSE (recorded)"
        assert rel.extra["results"][0]["date"] == date(2027, 1, 16)
        assert [e.symbol for e in feed.results_calendar(["INFY"])] == ["INFY"]

    def test_bundled_sample_matches_fixture(self):
        assert NseAnnouncements().fetch(["TCS"])[0].value == 1.0

    def test_yahoo_results_fallback(self):
        class T:
            calendar = {"Earnings Date": [date(2027, 1, 16)]}

        out = yahoo_results_dates("RELIANCE.NS", ticker_factory=lambda s: T())
        assert out[0].date == date(2027, 1, 16) and out[0].source == "Yahoo Finance"


# ----------------------------------------------------------------------------- yahoo adapters (fakes)
class FakeTicker:
    def __init__(self, price, prev, when, currency="INR"):
        self.fast_info = {"lastPrice": price, "previousClose": prev, "currency": currency}
        self.history_metadata = {"regularMarketTime": when, "exchangeName": "NSI"}


class TestYahoo:
    def test_quote_uses_market_time_not_fetch_time(self):
        when = int(datetime(2026, 12, 21, 10, 45, tzinfo=IST).timestamp())
        x = yahoo_quote(FakeTicker(110.0, 100.0, when), "RELIANCE.NS", now=NOW)
        assert x.as_of == datetime(2026, 12, 21, 10, 45, tzinfo=IST)
        assert x.change == pytest.approx(10.0) and x.change_pct == pytest.approx(10.0)
        assert x.kind == "delayed" and x.extra["market"] == "NSE"
        assert freshness(x, NOW, True)["display"] == "Delayed 15 min"

    def test_no_market_time_refused(self):
        with pytest.raises(FeedError):
            yahoo_quote(FakeTicker(1.0, 1.0, None), "X.NS")

    def test_partial_failure(self):
        when = int(NOW.timestamp())

        def factory(s):
            if s == "BAD.NS":
                raise ValueError("delisted")
            return FakeTicker(5.0, 4.0, when)

        feed = YahooQuotes(ticker_factory=factory)
        assert [x.symbol for x in feed.fetch(["GOOD.NS", "BAD.NS"])] == ["GOOD.NS"]
        assert "BAD.NS" in feed.errors
        with pytest.raises(FeedError):
            feed.fetch(["BAD.NS"])

    def test_gold(self):
        assert gold_inr_per_gram(2000, 83) == pytest.approx(2000 * 83 / 31.1034768)
        t_gc = datetime(2026, 12, 21, 10, 30, tzinfo=IST)
        t_fx = datetime(2026, 12, 21, 10, 55, tzinfo=IST)
        tick = {"GC=F": FakeTicker(4000.0, 3960.0, t_gc, "USD"),
                "INR=X": FakeTicker(92.0, 92.0, t_fx)}
        g = GoldINR(ticker_factory=tick.__getitem__).fetch()[0]
        assert g.symbol == GOLD_SYMBOL
        assert g.value == pytest.approx(4000 * 92 / 31.1034768)
        assert g.as_of == t_gc  # as fresh as the older input
        assert "GST" in g.extra["note"]


# ----------------------------------------------------------------------------- broker websocket
TICKS = json.loads((FIX / "broker_tick_synthetic.json").read_text(encoding="utf-8"))


class FakeWS:
    def __init__(self, messages):
        self.messages, self.sent, self.closed = list(messages), [], False

    def send(self, m):
        self.sent.append(m)

    def recv(self):
        if not self.messages:
            raise ConnectionError("socket closed")
        return self.messages.pop(0)

    def close(self):
        self.closed = True


class TestBroker:
    def test_refuses_without_key(self):
        ws = BrokerWebSocket(connector=lambda url: pytest.fail("must not connect"))
        assert ws.requires_key and not ws.has_key() and not ws.healthy()
        for call in (ws.connect, lambda: ws.subscribe(["RELIANCE"]), ws.fetch, ws.run):
            with pytest.raises(NeedsKey, match="BONREIN_KITE_API_KEY"):
                call()

    def test_needs_key_not_counted_as_breaker_failure(self):
        ws = BrokerWebSocket()
        for _ in range(5):
            with pytest.raises(NeedsKey):
                ws.get(["RELIANCE"])

    def ws(self, **kw):
        return BrokerWebSocket(api_key="k", access_token="t", instruments=TICKS["instruments"],
                               now=lambda: NOW, **kw)

    def test_parse_kite_binary(self):
        out = self.ws().parse_tick(bytes.fromhex(TICKS["kite_binary_hex"]))
        rel, nifty = out
        ts = datetime.fromisoformat(TICKS["exchange_ts_iso"])
        assert rel.symbol == "RELIANCE" and rel.value == pytest.approx(1233.40)
        assert rel.kind == "live" and rel.as_of == ts and rel.currency == "INR"
        assert rel.change == pytest.approx(1233.40 - 1256.00)
        assert rel.extra["volume"] == 4021337 and rel.extra["as_of_is_receipt_time"] is False
        assert nifty.symbol == "NIFTY 50" and nifty.value == pytest.approx(25728.55)
        assert nifty.as_of == ts
        assert freshness(rel, ts + timedelta(seconds=10), True)["label"] == "Live"
        assert freshness(rel, ts + timedelta(minutes=5), True)["label"] == "Stale"

    def test_parse_json_tick_and_heartbeat(self):
        b = self.ws()
        t = b.parse_tick(json.dumps(TICKS["json_tick"]))[0]
        assert t.symbol == "TCS" and t.value == 4012.55 and t.kind == "live"
        assert t.as_of == datetime(2026, 12, 21, 13, 57, 1, tzinfo=IST)
        assert t.change == pytest.approx(22.55)
        assert b.parse_tick(b"\x00") == []
        assert b.parse_tick({"type": "order", "data": {}}) == []
        no_ts = b.parse_tick({"symbol": "SBIN", "ltp": 800})[0]
        assert no_ts.as_of == NOW and no_ts.extra["as_of_is_receipt_time"] is True

    def test_reconnect_with_backoff(self):
        frame = bytes.fromhex(TICKS["kite_binary_hex"])
        attempts, sleeps, got = [], [], []

        def connector(url):
            attempts.append(url)
            if len(attempts) < 3:
                raise ConnectionError("refused")
            return FakeWS([frame])

        b = self.ws(connector=connector, sleep=sleeps.append)
        b.subscribe(["RELIANCE"])

        def on_quote(x):
            got.append(x)
            b.close()

        b.run(on_quote=on_quote, max_reconnects=5)
        assert sleeps == [1.0, 2.0] and len(attempts) == 3
        assert "api_key=k" in attempts[0]
        assert got and b.fetch(["RELIANCE"])[0].value == pytest.approx(1233.40)

    def test_gives_up_after_max_reconnects(self):
        def connector(url):
            raise ConnectionError("down")

        b = self.ws(connector=connector, sleep=lambda s: None)
        with pytest.raises(FeedError, match="gave up"):
            b.run(max_reconnects=2)

    def test_backoff_caps(self):
        g = backoff_delays(base=1, cap=8)
        assert [next(g) for _ in range(6)] == [1, 2, 4, 8, 8, 8]

    def test_stock_feed_selection(self, monkeypatch):
        f = stock_feed()
        assert f.primary is None and isinstance(f.backup, YahooQuotes)
        monkeypatch.setenv("BONREIN_KITE_API_KEY", "k")
        assert isinstance(stock_feed().primary, BrokerWebSocket)


# ----------------------------------------------------------------------------- registry
def test_catalog():
    from tracker.feeds import REGISTRY, catalog

    for name in ("stocks", "broker_ws", "amfi_nav", "fx", "gold", "indices",
                 "nse_announcements", "rbi_rates", "yahoo_news", "rss"):
        assert name in REGISTRY
    rows = {r["name"]: r for r in catalog()}
    assert set(rows["fx"]) == {"name", "kind", "requires_key", "licence_note", "healthy"}
    assert rows["broker_ws"]["requires_key"] is True
    assert rows["amfi_nav"]["kind"] == "eod" and rows["fx"]["kind"] == "delayed"
    assert all(r["licence_note"] for r in rows.values())


@pytest.mark.skip(reason="live network smoke test; run manually")
def test_live_smoke():
    from tracker.feeds import REGISTRY

    now = datetime.now(timezone.utc)
    for name in ("fx", "indices", "amfi_nav", "rbi_rates"):
        quotes = REGISTRY[name].get()
        assert quotes, name
        assert freshness(quotes[0], now, nse_market_open(now))["label"] != "No data"
