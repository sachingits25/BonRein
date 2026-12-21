"""Data types returned by the importers.

All money is stored as integer paise (1 rupee = 100 paise) so totals are exact.
"""
from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass, field
from decimal import Decimal


class ImportFailed(ValueError):
    """Raised for any file we cannot import. The message is plain English and
    safe to show to the user (it never contains passwords or account numbers)."""


# Alias kept for callers that refer to the error by its descriptive name.
ImportError_ = ImportFailed


@dataclass
class Txn:
    date: _dt.date
    amount_paise: int            # signed: money IN > 0, money OUT < 0
    description: str             # cleaned; 9+ digit runs masked to last 4
    balance_paise: int | None = None
    ref: str | None = None
    category: str = "Other"
    fingerprint: str = ""


@dataclass
class Holding:
    scheme: str
    isin: str | None = None
    amfi_code: str | None = None
    folio_hint: str | None = None    # masked, e.g. "XXXX1234"
    units: Decimal | None = None     # Decimal keeps the statement's precision
    nav_paise: int | None = None
    value_paise: int | None = None
    as_of: _dt.date | None = None


@dataclass
class ImportResult:
    kind: str                        # "bank" | "card" | "cas"
    source: str                      # e.g. "HDFC Bank CSV", "Generic CSV"
    account_hint: str | None = None  # masked, last 4 digits only
    currency: str = "INR"
    transactions: list[Txn] = field(default_factory=list)
    holdings: list[Holding] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    # Convenience totals (handy for "totals match to the rupee" checks).
    @property
    def credits_paise(self) -> int:
        return sum(t.amount_paise for t in self.transactions if t.amount_paise > 0)

    @property
    def debits_paise(self) -> int:
        return sum(t.amount_paise for t in self.transactions if t.amount_paise < 0)
