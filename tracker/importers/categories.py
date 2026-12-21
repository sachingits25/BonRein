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


def _build():
    global _compiled
    key = hash(tuple((k, tuple(v)) for k, v in CATEGORY_RULES.items()))
    if _compiled and _compiled[0] == key:
        return _compiled
    kw_to_cat: dict[str, str] = {}
    for cat, words in CATEGORY_RULES.items():
        for w in words:
            kw_to_cat.setdefault(w.lower(), cat)
    words = sorted(kw_to_cat, key=len, reverse=True)
    alt = "|".join(re.escape(w).replace(r"\ ", r"[\s._\-/]*") for w in words)
    pat = re.compile(rf"(?<![a-z])(?:{alt})(?![a-z])", re.IGNORECASE)
    order = [c for c in CATEGORY_RULES if c != _LAST] + [_LAST]
    _compiled = (key, pat, kw_to_cat, order)
    return _compiled


def guess_category(description: str) -> str:
    _, pat, kw_to_cat, order = _build()
    found = set()
    for m in pat.finditer(description or ""):
        word = re.sub(r"[\s._\-/]+", " ", m.group(0).lower())
        cat = kw_to_cat.get(word) or kw_to_cat.get(m.group(0).lower())
        if cat:
            found.add(cat)
    for cat in order:
        if cat in found:
            return cat
    return FALLBACK
