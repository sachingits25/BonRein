"""Duplicate-proof transaction fingerprints.

fingerprint = sha256 of
    account_hint | date (ISO) | amount_paise | normalized description | ref | occurrence

* normalized description: lower-case, every run of non-alphanumeric characters
  collapsed to one space (so whitespace/punctuation differences between a CSV and
  an Excel download of the same statement do not matter).
* occurrence: 1 for the first row in the file with that exact
  (account, date, amount, description, ref) combination, 2 for the second, ...
  So two genuinely identical transactions on the same day in one statement both
  survive, while re-importing the same file -- or an overlapping statement that
  covers the same dates -- produces the same fingerprints for the same rows.

Known limitation: if a statement boundary cuts *between* two identical rows of
the same day (statement A ends with the first one, B starts with the second),
the second row in B gets occurrence 1 and collides with A's row. Statements
normally break at day boundaries, so this is rare.
Balance is deliberately NOT part of the key (it is missing in many formats).
"""
from __future__ import annotations

import hashlib
import re
from collections import defaultdict

_NON_ALNUM = re.compile(r"[^0-9a-z]+")


def normalize_for_key(text: str | None) -> str:
    if not text:  # most rows have no reference number
        return ""
    return _NON_ALNUM.sub(" ", text.lower()).strip()


def assign_fingerprints(txns, account_hint: str | None) -> None:
    seen: dict[tuple, int] = defaultdict(int)
    acct = account_hint or ""
    for t in txns:
        base = (acct, t.date.isoformat(), str(t.amount_paise),
                normalize_for_key(t.description), normalize_for_key(t.ref))
        seen[base] += 1
        key = "|".join(base + (str(seen[base]),))
        t.fingerprint = hashlib.sha256(key.encode("utf-8")).hexdigest()
