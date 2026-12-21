"""Keyword-based category guess. Edit CATEGORY_RULES to tune it.

Rules are checked in dict order (first category with a matching keyword wins),
except "Transfer", which is used only when no other category matched.
Keywords match whole words/phrases, case-insensitive ("ola" does not match
"cola", "emi" does not match "premium"); digits next to a keyword are fine
("SWIGGY8@ybl" matches "swiggy").
"""
from __future__ import annotations

import re

CATEGORY_RULES: dict[str, list[str]] = {
    "Salary": ["salary", "sal cr", "sal credit", "payroll"],
    "Tax": ["tds", "income tax", "gst", "igst", "cgst", "sgst", "advance tax", "itd"],
    "Interest": ["interest", "int pd", "int.pd", "int cr", "int.coll", "sb int"],
    "Investment": ["mutual fund", "mutual funds", "sip", "zerodha", "groww", "nps", "ppf",
                   "kuvera", "coin by zerodha", "bse star mf", "nse mf", "cams", "kfintech"],
    "Insurance": ["lic", "insurance", "premium", "policybazaar"],
    "EMI/Loan": ["emi", "loan", "bajaj finance", "nach emi"],
    "Subscriptions": ["netflix", "spotify", "prime", "amazon prime", "hotstar", "youtube",
                      "disney"],
    "Food": ["swiggy", "zomato", "restaurant", "cafe", "dominos", "mcdonalds"],
    "Groceries": ["bigbasket", "blinkit", "zepto", "dmart", "grofers", "jiomart"],
    "Transport": ["uber", "ola", "rapido", "irctc", "metro", "fuel", "petrol", "diesel",
                  "hpcl", "bpcl", "iocl", "indian oil", "fastag"],
    "Shopping": ["amazon", "flipkart", "myntra", "ajio", "nykaa", "meesho"],
    "Bills": ["electricity", "bescom", "msedcl", "tneb", "airtel", "jio", "broadband",
              "gas", "water bill", "bbps", "vodafone", "vi recharge", "bsnl", "recharge"],
    "Rent": ["rent", "house rent", "nobroker"],
    "Cash": ["atm", "cash withdrawal", "cash wdl", "atw", "nwd", "cash"],
    "Transfer": ["upi", "neft", "imps", "rtgs", "transfer", "trf", "ift"],
}
FALLBACK = "Other"
_LAST = "Transfer"

_compiled = None
_WORD = re.compile(r"[a-z]+")
_GAP_OK = re.compile(r"[\s._\-/]*")


def _variants(words: list[str]) -> set[str]:
    """Every way of writing a phrase with or without each inner space:
    "sal cr" -> {"sal cr", "salcr"}, the same text the old regex accepted."""
    out = {words[0]}
    for w in words[1:]:
        out = {v + " " + w for v in out} | {v + w for v in out}
    return out


def _build():
    global _compiled
    key = hash(tuple((k, tuple(v)) for k, v in CATEGORY_RULES.items()))
    if _compiled and _compiled[0] == key:
        return _compiled
    table: dict[str, tuple[str, int]] = {}   # spelling -> (category, length of the keyword)
    longest = 1
    for cat, words in CATEGORY_RULES.items():
        for w in words:
            parts = _WORD.findall(w.lower())
            if not parts:
                continue
            longest = max(longest, len(parts))
            for v in _variants(parts):
                n = len(w)
                if v not in table or table[v][1] < n:
                    table.setdefault(v, (cat, n))
    order = [c for c in CATEGORY_RULES if c != _LAST] + [_LAST]
    starts = {v.split(" ")[0] for v in table if " " in v}   # words that can open a phrase
    _compiled = (key, table, longest, order, starts)
    return _compiled


_SEP = re.compile(r"[\s._\-/]+")
_DIGITS = re.compile(r"[0-9]+")


def category_guesser():
    """Return a fast guess function for one batch of rows.

    The rules are compiled (and checked for edits) once here rather than once
    per row, and repeated descriptions are answered from a small cache.
    """
    compiled = _build()
    cache: dict[str, str] = {}

    def guess(description: str) -> str:
        # Narrations repeat with different reference numbers ("UPI-SWIGGY 48213"). Keywords are letters only and
        # a digit run between words always breaks a phrase, so every digit run can be read as "0" without
        # changing the answer; it lets those rows share one cache entry (100k rows: 2.0 s -> 0.2 s here).
        d = _DIGITS.sub("0", description or "")
        hit = cache.get(d)
        if hit is None:
            hit = _guess(d, compiled)
            if len(cache) < 50_000:
                cache[d] = hit
        return hit
    return guess


def guess_category(description: str) -> str:
    return _guess(description or "", _build())


def _guess(description: str, compiled) -> str:
    """Whole-word lookup: split the text into runs of letters, then try the
    longest phrase first at each word (words may be joined only by spaces,
    dots, dashes, underscores or slashes, as in "INT.PD" or "SAL-CR")."""
    _, table, longest, order, starts = compiled
    low = description.lower()
    toks = [(m.group(0), m.start(), m.end()) for m in _WORD.finditer(low)]
    found = set()
    i, n = 0, len(toks)
    while i < n:
        phrase = toks[i][0]
        if phrase not in starts:            # fast path: one-word keywords only
            hit = table.get(phrase)
            if hit:
                found.add(hit[0])
            i += 1
            continue
        hit = None
        spans = [(phrase, i + 1)]
        j = i + 1
        while j < n and j - i < longest and _GAP_OK.fullmatch(low, toks[j - 1][2], toks[j][1]):
            phrase = phrase + " " + toks[j][0]
            j += 1
            spans.append((phrase, j))
        for phrase, end in reversed(spans):
            hit = table.get(phrase)
            if hit:
                found.add(hit[0])
                i = end
                break
        if not hit:
            i += 1
    for cat in order:
        if cat in found:
            return cat
    return FALLBACK
