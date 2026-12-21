"""Currency detection and money formatting for Indian (₹, lakh/crore) and US ($) companies."""
from __future__ import annotations

import math

INR_SUFFIXES = (".NS", ".BO")
# Yahoo suffix -> currency for the markets in src/markets.py (so a currency is known without asking Yahoo)
SUFFIX_CURRENCY = {".SS": "CNY", ".SZ": "CNY", ".HK": "HKD", ".T": "JPY", ".KS": "KRW", ".TW": "TWD", ".L": "GBP", ".DE": "EUR", ".PA": "EUR",
                   ".AS": "EUR", ".SW": "CHF", ".MI": "EUR", ".MC": "EUR", ".ST": "SEK", ".TO": "CAD", ".SA": "BRL", ".MX": "MXN", ".AX": "AUD",
                   ".SI": "SGD", ".SR": "SAR", ".JO": "ZAR", ".JK": "IDR"}
SYMBOLS = {"INR": "₹", "USD": "$", "EUR": "€", "GBP": "£", "JPY": "¥", "CNY": "¥", "HKD": "HK$", "KRW": "₩", "TWD": "NT$", "CHF": "CHF ",
           "SEK": "kr ", "CAD": "C$", "BRL": "R$", "MXN": "MX$", "AUD": "A$", "SGD": "S$", "SAR": "SAR ", "ZAR": "R ", "IDR": "Rp "}
INR_INDICES = {"^NSEI", "^BSESN", "^NSEBANK", "^CRSLDX", "^CNXIT", "^NSMIDCP"}


def currency_of(ticker: str, info_currency: str | None = None) -> str:
    """INR for NSE (.NS) / BSE (.BO) tickers and Indian indices, else the currency Yahoo reports, else USD."""
    t = (ticker or "").upper()
    if t.endswith(INR_SUFFIXES) or t in INR_INDICES:
        return "INR"
    if info_currency:
        return info_currency.upper()
    if "." in t:
        return SUFFIX_CURRENCY.get("." + t.rsplit(".", 1)[1], "USD")
    return "USD"


def symbol(cur: str) -> str:
    return SYMBOLS.get((cur or "USD").upper(), (cur or "") + " ")


def add_suffix(sym: str, exchange: str = "") -> str:
    """Attach the Yahoo exchange suffix: NSE -> .NS, BSE -> .BO. Leaves US tickers and existing suffixes alone."""
    s = (sym or "").strip().upper()
    ex = (exchange or "").strip().upper()
    if not s or "." in s or s.startswith("^"):
        return s
    if ex in ("NSE", "NS"):
        return s + ".NS"
    if ex in ("BSE", "BO"):
        return s + ".BO"
    return s


def indian_digits(n: float, decimals: int = 0) -> str:
    """Group digits the Indian way: 12345678 -> 1,23,45,678."""
    neg = n < 0
    n = abs(n)
    whole = int(math.floor(n))
    frac = f"{n - whole:.{decimals}f}"[1:] if decimals else ""
    s = str(whole)
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        s = ",".join(parts) + "," + tail
    return ("-" if neg else "") + s + frac


def money(v: float | None, cur: str = "USD", style: str = "short", decimals: int = 1) -> str:
    """Format money. INR uses crore (1 Cr = 1,00,00,000) / lakh (1 L = 1,00,000); USD uses K/M/B/T.

    style: short (₹1,234 Cr / $1.2B) | full (₹12,34,00,000 / $1,234,000,000)
    """
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return "N/A"
    sym = symbol(cur)
    neg = "-" if v < 0 else ""
    a = abs(v)
    if style == "full":
        return neg + sym + (indian_digits(a, 0) if cur == "INR" else f"{a:,.0f}")
    if cur == "INR":
        if a >= 1e7:
            return f"{neg}{sym}{indian_digits(a / 1e7, 0 if a >= 1e9 else decimals)} Cr"
        if a >= 1e5:
            return f"{neg}{sym}{a / 1e5:.{decimals}f} L"
        return f"{neg}{sym}{indian_digits(a, 2)}"
    for div, unit in ((1e12, "T"), (1e9, "B"), (1e6, "M"), (1e3, "K")):
        if a >= div:
            return f"{neg}{sym}{a / div:.{decimals}f}{unit}"
    return f"{neg}{sym}{a:,.2f}"


def pct(v: float | None, decimals: int = 1) -> str:
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return "N/A"
    return f"{v * 100:.{decimals}f}%"


def mult(v: float | None, decimals: int = 1) -> str:
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return "N/A"
    return f"{v:.{decimals}f}x"
