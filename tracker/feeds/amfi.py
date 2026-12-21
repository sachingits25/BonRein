"""AMFI daily mutual-fund NAVs from the public NAVAll.txt file (free, no key).

File format (semicolon separated, header-driven; AMFI has used both layouts)::

    Scheme Code;ISIN Div Payout/ ISIN Growth;ISIN Div Reinvestment;Scheme Name;Plan;Option;Net Asset Value;Date
    Scheme Code;ISIN Div Payout/ ISIN Growth;ISIN Div Reinvestment;Scheme Name;Net Asset Value;Date

interleaved with category lines ("Open Ended Schemes(...)") and fund-house lines.
NAVs are end-of-day: ``as_of`` is the NAV date at 15:30 IST (market close, the prices
the NAV is struck on), kind "eod". ``value`` is a ``Decimal`` with the published digits.
"""
from __future__ import annotations

import urllib.request
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Callable, Iterable

from .base import Feed, FeedError, IST, Quote, utcnow

AMFI_URL = "https://www.amfiindia.com/spages/NAVAll.txt"
CATEGORY_PREFIXES = ("open ended", "close ended", "interval fund")

_COLS = {  # header text (lowercase, startswith) -> field
    "scheme code": "code",
    "isin div payout": "isin_growth",
    "isin div reinvestment": "isin_reinvest",
    "scheme name": "name",
    "plan": "plan",
    "option": "option",
    "net asset value": "nav",
    "date": "date",
}


def _header_map(line: str) -> dict[str, int]:
    out = {}
    for i, col in enumerate(c.strip().lower() for c in line.split(";")):
        for prefix, fld in _COLS.items():
            if col.startswith(prefix) and fld not in out:
                out[fld] = i
                break
    return out


def parse_navall(text: str, *, fetched_at: datetime | None = None) -> list[Quote]:
    """Parse NAVAll.txt into Quotes (symbol = AMFI scheme code). Rows with N.A. NAV or
    a bad date are skipped."""
    fetched_at = fetched_at or utcnow()
    lines = text.lstrip("﻿").splitlines()
    if not lines or "scheme code" not in lines[0].lower():
        raise FeedError("AMFI: unexpected file format (no header)")
    cols = _header_map(lines[0])
    need = {"code", "name", "nav", "date"}
    if not need <= cols.keys():
        raise FeedError(f"AMFI: header missing columns {need - cols.keys()}")
    category = fund_house = None
    out: list[Quote] = []
    for raw in lines[1:]:
        line = raw.strip()
        if not line:
            continue
        if ";" not in line:
            if line.lower().startswith(CATEGORY_PREFIXES):
                category = line
            else:
                fund_house = line
            continue
        parts = [p.strip() for p in line.split(";")]
        if len(parts) <= max(cols.values()):
            continue

        def col(f):
            v = parts[cols[f]] if f in cols else None
            return None if v in (None, "", "-") else v

        try:
            nav = Decimal(col("nav"))
            day = datetime.strptime(col("date"), "%d-%b-%Y")
        except (InvalidOperation, TypeError, ValueError):
            continue
        out.append(Quote(
            symbol=col("code"), value=nav, currency="INR",
            as_of=day.replace(hour=15, minute=30, tzinfo=IST), fetched_at=fetched_at,
            source="AMFI", kind="eod",
            extra={"scheme_name": col("name"), "isin_growth": col("isin_growth"),
                   "isin_reinvest": col("isin_reinvest"), "plan": col("plan"),
                   "option": col("option"), "fund_house": fund_house, "category": category},
        ))
    return out


def _download(url: str = AMFI_URL, timeout: float = 30) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "Bonrein/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:  # follows the portal redirect
        return r.read().decode("utf-8", errors="replace")


class AmfiNav(Feed):
    """Symbols may be AMFI scheme codes or ISINs (growth or reinvestment)."""

    name = "amfi_nav"
    kind = "eod"
    requires_key = False
    licence_note = ("Free public daily NAV file published by AMFI (amfiindia.com); no key. "
                    "End-of-day values, usually posted by 11 pm IST. Attribute AMFI.")
    cache_ttl = 6 * 3600.0  # file changes once a day

    def __init__(self, fetch_text: Callable[[], str] | None = None,
                 path: str | Path | None = None):
        if path is not None:
            fetch_text = lambda: Path(path).read_text(encoding="utf-8")  # noqa: E731
        self.fetch_text = fetch_text or _download

    def fetch(self, symbols: Iterable[str] | None = None) -> list[Quote]:
        quotes = parse_navall(self.fetch_text())
        if symbols is None:
            return quotes
        wanted = set(symbols)
        return [q for q in quotes if q.symbol in wanted
                or q.extra.get("isin_growth") in wanted or q.extra.get("isin_reinvest") in wanted]
