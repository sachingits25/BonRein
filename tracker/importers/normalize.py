"""Low-level parsing helpers: money (Decimal only), dates (day-first), text cleanup
and masking of account-like numbers."""
from __future__ import annotations

import datetime as _dt
import re
from functools import lru_cache
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

# ---------------------------------------------------------------- money

_CURRENCY = re.compile(r"(₹|\bINR\b|\bRs\.?|\bRS\.?)", re.IGNORECASE)
_SIDE = re.compile(r"^(?P<a>.*?)\s*(?<![A-Za-z])(?P<s>dr|cr|debit|credit)\.?$|^(?P<s2>dr|cr)\.?\s*(?P<a2>[\d(.+\-].*)$",
                   re.IGNORECASE)
_NUM = re.compile(r"^[0-9]+(\.[0-9]+)?$|^\.[0-9]+$")
_PLAIN = re.compile(r"-?[0-9]+(?:\.[0-9]+)?")
_EMPTY = {"", "-", "--", "nil", "na", "n/a", "none", "null", "0.00-"}


def parse_money(value) -> tuple[Decimal | None, str | None]:
    """Parse a money cell. Returns (amount, side) where side is "dr", "cr" or None.

    The amount keeps its printed sign ("(300.00)" and "-300" are negative);
    a trailing/leading Dr/Cr marker is returned separately so the caller decides
    the direction. Blank or unparseable cells return (None, None).
    """
    if value is None:
        return None, None
    if isinstance(value, bool):
        return None, None
    if isinstance(value, Decimal):
        return value, None
    if isinstance(value, int):
        return Decimal(value), None
    if isinstance(value, float):
        # Excel stores numbers as binary floats; repr gives the shortest exact
        # decimal text, which is what the spreadsheet showed.
        if value != value:  # NaN
            return None, None
        return Decimal(repr(value)).quantize(Decimal("0.0001")).normalize(), None
    s = str(value).strip()
    if _PLAIN.fullmatch(s):        # fast path: "1234.50" / "-300" (most cells)
        return Decimal(s), None
    s = s.replace(" ", " ")
    if s.lower() in _EMPTY:
        return None, None
    side = None
    s = _CURRENCY.sub("", s).strip()
    m = _SIDE.match(s)
    if m:
        if m.group("s"):
            s, side = m.group("a"), m.group("s")
        else:
            s, side = m.group("a2"), m.group("s2")
        side = "dr" if side.lower().startswith("d") else "cr"
        s = s.strip()
    neg = False
    if s.startswith("(") and s.endswith(")"):
        neg, s = True, s[1:-1].strip()
    if s.startswith("-"):
        neg, s = not neg, s[1:].strip()
    elif s.startswith("+"):
        s = s[1:].strip()
    elif s.endswith("-"):           # "500.00-" style
        neg, s = not neg, s[:-1].strip()
    s = _CURRENCY.sub("", s).replace(",", "").replace(" ", "").replace("'", "")
    if not _NUM.match(s):
        return None, None
    try:
        d = Decimal(s)
    except InvalidOperation:
        return None, None
    return (-d if neg else d), side


MAX_PAISE = 10 ** 12   # same ceiling as the vault: Rs 1,000 crore per row


def to_paise(amount: Decimal) -> int:
    p = int((Decimal(amount) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    if abs(p) > MAX_PAISE:
        from .models import ImportFailed
        raise ImportFailed("A row has an amount above Rs 1,000 crore; this doesn't look like a bank statement.")
    return p


def money_paise(value) -> int | None:
    """Parse a money cell straight to signed paise (Dr => negative)."""
    amt, side = parse_money(value)
    if amt is None:
        return None
    if side == "dr":
        amt = -abs(amt)
    elif side == "cr":
        amt = abs(amt)
    return to_paise(amt)


# ---------------------------------------------------------------- dates

_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
_MONTHS["sept"] = 9
_ISO = re.compile(r"^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?:$|[ T])")
_DMY = re.compile(r"^(\d{1,2})[/\-. ](\d{1,2})[/\-. ](\d{2}|\d{4})(?:$|\s)")
_DMONY = re.compile(r"^(\d{1,2})(?:st|nd|rd|th)?[\s\-/.,]*([A-Za-z]{3,9})[\s\-/.,']*(\d{2}|\d{4})(?:$|\s)")
_MONDY = re.compile(r"^([A-Za-z]{3,9})[\s\-/.]*(\d{1,2}),?[\s\-/.,]*(\d{4})(?:$|\s)")


def _year(y: str) -> int:
    n = int(y)
    if len(y) == 2:
        n += 2000 if n <= 69 else 1900
    return n


def _mk(y: int, m: int, d: int) -> _dt.date | None:
    if not (1900 <= y <= 2100):
        return None
    try:
        return _dt.date(y, m, d)
    except ValueError:
        return None


def parse_date(value) -> _dt.date | None:
    """Parse a statement date. Indian statements are day-first, so "03/04/2026"
    is 3 April 2026. Month-first is used only when day-first is impossible."""
    if value is None:
        return None
    if isinstance(value, _dt.datetime):
        return value.date()
    if isinstance(value, _dt.date):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        # An Excel date cell saved as a plain number (days since 30 Dec 1899): 46329 is 3 Nov 2026.
        # Only real numbers from a spreadsheet reach here; "46329" typed in a CSV stays text and is refused.
        if value == value and 36_526 <= value < 73_051:          # 2000-01-01 .. 2099-12-31
            return _dt.date(1899, 12, 30) + _dt.timedelta(days=int(value))
        return None
    return _parse_date_text(str(value).strip())


@lru_cache(maxsize=8192)
def _parse_date_text(s: str) -> _dt.date | None:
    # Statements repeat the same dates many times; dates are immutable, so
    # answering repeats from a cache is safe.
    if not s or len(s) > 40:
        return None
    m = _ISO.match(s)
    if m:
        return _mk(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    m = _DMY.match(s)
    if m:
        a, b, y = int(m.group(1)), int(m.group(2)), _year(m.group(3))
        return _mk(y, b, a) or _mk(y, a, b)
    m = _DMONY.match(s)
    if m:
        mon = _MONTHS.get(m.group(2).lower()[:3])
        return _mk(_year(m.group(3)), mon, int(m.group(1))) if mon else None
    m = _MONDY.match(s)
    if m:
        mon = _MONTHS.get(m.group(1).lower()[:3])
        if mon:
            return _mk(int(m.group(3)), mon, int(m.group(2)))
    return None


# ---------------------------------------------------------------- text

_WS = re.compile(r"\s+")
_LONG_DIGITS = re.compile(r"\d{9,}")


def mask_long_numbers(text: str) -> str:
    """Replace any run of 9+ digits with XXXX + its last 4 digits."""
    return _LONG_DIGITS.sub(lambda m: "XXXX" + m.group(0)[-4:], text)


def clean_text(value) -> str:
    """Collapse whitespace. split()/join treats exactly the same characters as whitespace as the old
    whitespace regex (checked over every Unicode code point) and is ~3x faster; it runs 4 times per imported row."""
    if value is None:
        return ""
    return " ".join(str(value).split())


def clean_description(value) -> str:
    return mask_long_numbers(clean_text(value))


def mask_account(raw: str | None) -> str | None:
    """'50100012341234' / 'XXXX XXXX 1234' -> 'XXXX1234'. None if <4 digits."""
    if not raw:
        return None
    digits = re.sub(r"\D", "", str(raw))
    if len(digits) < 4:
        return None
    return "XXXX" + digits[-4:]


_ACCT = re.compile(
    r"(?:a/?c|account|acct|card)\s*(?:no|number|num|#)?\.?\s*[:\-]?\s*"
    r"((?:[0-9Xx*]{2,}[\s\-]?){1,6})",
    re.IGNORECASE)


def find_account_hint(text: str) -> str | None:
    """Find 'Account No: 1234...' / 'Card No: XXXX XXXX XXXX 1234' in header text
    and return only the masked last 4 digits."""
    for m in _ACCT.finditer(text or ""):
        hint = mask_account(m.group(1))
        if hint and re.search(r"\d{4}\s*$", m.group(1).strip()):
            return hint
    return None
