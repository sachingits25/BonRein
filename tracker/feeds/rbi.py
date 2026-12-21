"""RBI policy and key rates, parsed from the "Current Rates" panel of rbi.org.in.

RBI has no clean public API for these; the home page (https://www.rbi.org.in/home.aspx)
shows a "Current Rates" panel of ``<th>name</th><td>: value</td>`` rows. We parse that
HTML with the stdlib parser. If RBI changes the layout the parser returns nothing and
the feed reports a failure (never a made-up value).

kind "eod". ``as_of`` = the page's "(As at 1.00pm of December 21, 2026)" stamp (the
reference-rate time); policy rates carry no date of their own on the page, so they
share that stamp, meaning "in force as of". ``value`` is a Decimal percentage (5.50 =
5.50 %) or rupees for exchange rates; ranges ("8.40% - 10.00%") give the low end in
``value`` and ``extra["high"]``.
"""
from __future__ import annotations

import re
import urllib.request
from datetime import datetime
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser
from pathlib import Path
from typing import Callable, Iterable

from .base import Feed, FeedError, IST, Quote, utcnow

RBI_URL = "https://www.rbi.org.in/home.aspx"

#: page label (normalised lowercase) -> stable symbol
KEY_RATES = {
    "policy repo rate": "repo",
    "standing deposit facility rate": "sdf",
    "marginal standing facility rate": "msf",
    "bank rate": "bank_rate",
    "fixed reverse repo rate": "reverse_repo",
    "crr": "crr",
    "slr": "slr",
    "inr / 1 usd": "INR/USD",
    "inr / 1 eur": "INR/EUR",
    "inr / 1 gbp": "INR/GBP",
    "base rate": "base_rate",
    "mclr (overnight)": "mclr_overnight",
    "savings deposit rate": "savings_deposit",
    "term deposit rate > 1 year": "term_deposit_1y",
    "91 day t-bills": "tbill_91d",
    "182 day t-bills": "tbill_182d",
    "364 day t-bills": "tbill_364d",
}

_AS_AT = re.compile(r"As at\s+([\d.]+\s*[ap]m)\s+of\s+([A-Za-z]+ \d{1,2}, \d{4})", re.I)
_NUM = re.compile(r"-?\d+(?:\.\d+)?")


class _RowParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows: list[tuple[str, str]] = []
        self.text: list[str] = []
        self._cell: str | None = None
        self._buf: list[str] = []
        self._th: str | None = None

    def handle_starttag(self, tag, attrs):
        if tag in ("th", "td"):
            self._cell, self._buf = tag, []

    def handle_endtag(self, tag):
        if tag == self._cell:
            txt = " ".join("".join(self._buf).split())
            if tag == "th":
                self._th = txt
            elif self._th is not None:
                self.rows.append((self._th, txt))
                self._th = None
            self._cell = None

    def handle_data(self, data):
        self.text.append(data)
        if self._cell:
            self._buf.append(data)


def _norm(label: str) -> str:
    return " ".join(label.replace("\xa0", " ").split()).lower()


def parse_rbi_current_rates(html: str, *, fetched_at: datetime | None = None,
                            all_rows: bool = False) -> list[Quote]:
    """Parse the Current Rates panel. Only ``KEY_RATES`` rows unless ``all_rows``."""
    fetched_at = fetched_at or utcnow()
    p = _RowParser()
    p.feed(html)
    m = _AS_AT.search(" ".join(p.text))
    if not m:
        raise FeedError("RBI: could not find the 'As at ... of <date>' stamp")
    t = m.group(1).replace(" ", "").lower()
    as_of = datetime.strptime(f"{m.group(2)} {t}", "%B %d, %Y %I.%M%p").replace(tzinfo=IST)
    out = []
    for label, cell in p.rows:
        key = _norm(label)
        sym = KEY_RATES.get(key) or (key if all_rows else None)
        if not sym:
            continue
        nums = _NUM.findall(cell.replace(",", ""))
        if not nums:
            continue  # e.g. "-%" when the market did not trade
        try:
            vals = [Decimal(n) for n in nums]
        except InvalidOperation:
            continue
        is_fx = key.startswith("inr /")
        extra = {"label": " ".join(label.split()), "raw": cell}
        if "-" in cell and len(vals) >= 2 and "%" in cell:
            extra["high"] = vals[1]
        out.append(Quote(symbol=sym, value=vals[0], currency="INR" if is_fx else "%",
                         as_of=as_of, fetched_at=fetched_at, source="RBI", kind="eod",
                         extra=extra))
    if not out:
        raise FeedError("RBI: no rates found; page layout may have changed")
    return out


def _download(url: str = RBI_URL, timeout: float = 30) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Bonrein)"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", errors="replace")


class RbiRates(Feed):
    name = "rbi_rates"
    kind = "eod"
    requires_key = False
    licence_note = ("Public RBI website (rbi.org.in) 'Current Rates' panel; free, no key. "
                    "No official API: parsed from HTML, may break if RBI changes the page. "
                    "Attribute RBI (FX reference rates are FBIL's).")
    cache_ttl = 6 * 3600.0

    def __init__(self, fetch_html: Callable[[], str] | None = None,
                 path: str | Path | None = None):
        if path is not None:
            fetch_html = lambda: Path(path).read_text(encoding="utf-8")  # noqa: E731
        self.fetch_html = fetch_html or _download

    def fetch(self, symbols: Iterable[str] | None = None) -> list[Quote]:
        quotes = parse_rbi_current_rates(self.fetch_html())
        return quotes if symbols is None else [q for q in quotes if q.symbol in set(symbols)]
