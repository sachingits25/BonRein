"""Turn a grid of cells (from CSV, Excel or PDF tables) into transactions.

Steps: find the header row by known column names, map columns to roles, work out
each row's signed amount, skip rows without a valid date, and detect the bank.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .categories import category_guesser
from .models import ImportFailed, Txn
from .normalize import (clean_description, clean_text, find_account_hint, mask_long_numbers,
                        money_paise, parse_date, parse_money, to_paise)

HEADER_SCAN_ROWS = 120

# ------------------------------------------------------------------ headers

_HNORM = re.compile(r"[^a-z0-9/]+")
_TYPE_NAMES = {"dr/cr", "cr/dr", "dr / cr", "cr / dr", "type", "transaction type", "txn type",
               "debit/credit", "credit/debit", "d/c", "c/d", "dr cr", "cr dr", "drcr",
               "debit credit", "credit debit", "dr/cr indicator", "transaction mode"}


def _norm_header(h) -> str:
    s = clean_text(h).lower()
    s = re.sub(r"\((?:inr|rs\.?|₹)?\s*\)|\binr\b|₹|\brs\.?(?=\s|$)", " ", s)
    s = _HNORM.sub(" ", s)
    s = re.sub(r"\s*/\s*", "/", s).strip(" /")
    return re.sub(r"\s+", " ", s)


def classify_header(h) -> str | None:
    n = _norm_header(h)
    if not n or len(n) > 40:
        return None
    words = n.replace("/", " ").split()
    if n in _TYPE_NAMES or n.replace("/", " ") in _TYPE_NAMES:
        return "type"
    if "balance" in n or n in ("bal", "closing bal", "running bal"):
        return "balance"
    if "withdraw" in n or words[0] in ("debit", "debits", "dr") or n in ("paid out", "money out"):
        return "debit"
    if "deposit" in n or words[0] in ("credit", "credits", "cr") or n in ("paid in", "money in"):
        return "credit"
    if "date" in words or "dt" in words or n.endswith("date"):
        return "value_date" if "value" in words else "date"
    if "amount" in n or n in ("amt", "amt inr", "txn amt", "transaction amt"):
        return "amount"
    if any(k in n for k in ("narration", "description", "particular", "detail", "remark")):
        return "desc"
    if any(k in n for k in ("chq", "cheque", "ref", "utr")) or n in ("transaction id", "txn id"):
        return "ref"
    return None


@dataclass
class Layout:
    header_row: int
    cols: dict[str, int] = field(default_factory=dict)
    headers: list[str] = field(default_factory=list)


def find_header(rows: list[list]) -> Layout | None:
    for i, row in enumerate(rows[:HEADER_SCAN_ROWS]):
        cols: dict[str, int] = {}
        for j, cell in enumerate(row):
            role = classify_header(cell)
            if role and role not in cols:
                cols[role] = j
        if "date" not in cols and "value_date" in cols:
            cols["date"] = cols["value_date"]
        if "date" in cols and ({"amount", "debit", "credit"} & cols.keys()):
            return Layout(i, cols, [_norm_header(c) for c in row])
    return None


# ------------------------------------------------------------------ source detection

BANKS = [  # (display name, patterns in preamble text)
    ("HDFC Bank", [r"\bhdfc\s*bank\b", r"\bhdfc\b"]),
    ("ICICI Bank", [r"\bicici\b"]),
    ("SBI", [r"state\s+bank\s+of\s+india", r"\bsbi\b"]),
    ("Axis Bank", [r"\baxis\s*bank\b"]),
    ("Kotak Mahindra Bank", [r"\bkotak\b"]),
]


def _bank_from_headers(h: list[str]) -> str | None:
    hs = set(h)
    if "narration" in hs and ("chq/ref no" in hs or "withdrawal amt" in hs or "value dt" in hs):
        return "HDFC Bank"
    if "transaction remarks" in hs or ("withdrawal amount" in hs and "cheque number" in hs):
        return "ICICI Bank"
    if "txn date" in hs and "ref no/cheque no" in hs:
        return "SBI"
    if "tran date" in hs and ("chqno" in hs or "particulars" in hs):
        return "Axis Bank"
    if "chq/ref no" in hs and "dr/cr" in hs:
        return "Kotak Mahindra Bank"
    return None


def detect_bank(preamble: str, headers: list[str]) -> str | None:
    low = preamble.lower()
    for name, pats in BANKS:
        if any(re.search(p, low) for p in pats):
            return name
    return _bank_from_headers(headers)


def detect_card(preamble: str, headers: list[str]) -> bool:
    low = preamble.lower()
    if re.search(r"credit\s*card|card\s*(?:statement|no|number)", low):
        return True
    return any("reward" in h or "card no" in h for h in headers)


# ------------------------------------------------------------------ rows -> txns

_SEPARATOR = re.compile(r"^[\s*\-=_.]*$")


def _cell(row, idx):
    if idx is None or idx >= len(row):
        return None
    return row[idx]


def _side_from_type(v) -> str | None:
    s = clean_text(v).lower().strip(" .")
    if not s:
        return None
    if s.startswith(("deposit", "credit", "refund", "payment", "reversal")) or s in ("c", "cr"):
        return "cr"
    if s.startswith(("debit", "withdraw", "purchase", "spend")) or s in ("d", "dr", "db"):
        return "dr"
    return None


def rows_to_txns(rows: list[list], layout: Layout, kind: str, warnings: list[str]) -> list[Txn]:
    c = layout.cols
    di, desc_i, ref_i = c.get("date"), c.get("desc"), c.get("ref")
    deb_i, cred_i, amt_i, typ_i, bal_i = (c.get("debit"), c.get("credit"), c.get("amount"),
                                          c.get("type"), c.get("balance"))
    out: list[Txn] = []
    no_date = no_amount = 0
    guessed_sign = False
    guess_category = category_guesser()
    for row in rows[layout.header_row + 1:]:
        if not row or all(clean_text(x) == "" for x in row):
            continue
        d = parse_date(_cell(row, di))
        if d is None:
            text = " ".join(clean_text(x) for x in row)
            if _SEPARATOR.match(text):
                continue
            # A narration that wrapped onto the next line: no date, no money.
            has_money = any(parse_money(_cell(row, k))[0] is not None
                            for k in (deb_i, cred_i, amt_i, bal_i) if k is not None)
            dtext = clean_text(_cell(row, desc_i))
            if out and dtext and not has_money and not clean_text(_cell(row, di)):
                out[-1].description = clean_description(out[-1].description + " " + dtext)
                continue
            no_date += 1
            continue

        amount = None
        if deb_i is not None or cred_i is not None:
            dv, _ = parse_money(_cell(row, deb_i))
            cv, _ = parse_money(_cell(row, cred_i))
            if dv is not None or cv is not None:
                amount = to_paise(abs(cv or 0)) - to_paise(abs(dv or 0))
        if amount is None and amt_i is not None:
            av, side = parse_money(_cell(row, amt_i))
            if av is not None:
                tside = _side_from_type(_cell(row, typ_i)) if typ_i is not None else None
                side = tside or side
                if side == "dr":
                    amount = -to_paise(abs(av))
                elif side == "cr":
                    amount = to_paise(abs(av))
                elif kind == "card":
                    # Card statements list spends as plain positive numbers.
                    amount = -to_paise(av)
                    guessed_sign = True
                else:
                    amount = to_paise(av)
        if amount is None:
            no_amount += 1
            continue
        ref = clean_text(_cell(row, ref_i)) or None
        if ref and set(ref) <= {"0", "-", " "}:
            ref = None
        elif ref:
            ref = mask_long_numbers(ref)
        desc = clean_description(_cell(row, desc_i))
        out.append(Txn(
            date=d, amount_paise=amount, description=desc,
            balance_paise=money_paise(_cell(row, bal_i)) if bal_i is not None else None,
            ref=ref, category=guess_category(desc)))
    if no_date:
        warnings.append(f"{no_date} row{'s' if no_date != 1 else ''} skipped: no date")
    if no_amount:
        warnings.append(f"{no_amount} row{'s' if no_amount != 1 else ''} skipped: no amount")
    if guessed_sign:
        warnings.append("Amounts had no Dr/Cr marker; plain amounts were treated as card spends "
                        "(money out) and negative amounts as refunds/payments")
    return out


def parse_grid(rows: list[list], fmt: str, extra_preamble: str = "") -> dict:
    """Parse a cell grid. Returns dict(kind, source, account_hint, transactions, warnings)."""
    rows = [[("" if v is None else v) for v in r] for r in rows]
    layout = find_header(rows)
    if layout is None:
        raise ImportFailed(
            "Couldn't find the transaction table: no header row with a Date column and an "
            "Amount (or Debit/Credit) column was found.")
    preamble = extra_preamble + "\n" + "\n".join(
        " ".join(clean_text(x) for x in r) for r in rows[:layout.header_row])
    kind = "card" if detect_card(preamble, layout.headers) else "bank"
    bank = detect_bank(preamble, layout.headers)
    if kind == "card":
        source = f"{bank + ' ' if bank else ''}Credit Card {fmt}"
    else:
        source = f"{bank} {fmt}" if bank else f"Generic {fmt}"
    warnings: list[str] = []
    txns = rows_to_txns(rows, layout, kind, warnings)
    return dict(kind=kind, source=source, account_hint=find_account_hint(preamble),
                transactions=txns, warnings=warnings)
