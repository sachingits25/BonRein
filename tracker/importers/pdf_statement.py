"""Bank/card statement PDFs (text-based). Tables are extracted with pdfplumber;
if no usable table is found we fall back to reading text lines of the form
    <date> <description> <amount> [Dr|Cr] <balance> [Dr|Cr]
"""
from __future__ import annotations

import io
import re

from .categories import guess_category
from .models import ImportFailed, Txn
from .normalize import clean_description, find_account_hint, parse_date, parse_money, to_paise
from .tabular import detect_bank, detect_card, find_header, parse_grid

MAX_PAGES = 500

_PW_ERRORS = ("PDFPasswordIncorrect", "PdfminerException", "PDFEncryptionError")


def open_pdf(data: bytes, password: str | None):
    """Open with pdfplumber; turn every failure into a plain-English ImportFailed."""
    import pdfplumber
    try:
        pdf = pdfplumber.open(io.BytesIO(data), password=password or "")
        _ = len(pdf.pages)
        return pdf
    except Exception as e:  # noqa: BLE001 - every library error becomes ImportFailed
        name = type(e).__name__
        inner = " ".join(type(a).__name__ for a in getattr(e, "args", ()) if isinstance(a, Exception))
        if "Password" in name or "Password" in inner or "Encrypt" in name or "Encrypt" in inner:
            if password:
                raise ImportFailed("Wrong password for this PDF file.") from None
            raise ImportFailed("This PDF is password-protected. Enter the file password "
                               "and try again.") from None
        raise ImportFailed("This PDF is damaged or not a real PDF file.") from None


def pdf_text_and_tables(pdf) -> tuple[list[str], list[list]]:
    texts: list[str] = []
    table_rows: list[list] = []
    if len(pdf.pages) > MAX_PAGES:
        raise ImportFailed(f"This PDF has more than {MAX_PAGES} pages.")
    try:
        for page in pdf.pages:
            texts.append(page.extract_text() or "")
            for tbl in page.extract_tables() or []:
                table_rows.extend([["" if c is None else c for c in r] for r in tbl])
    except ImportFailed:
        raise
    except Exception:
        raise ImportFailed("This PDF couldn't be read (its content is damaged).") from None
    return texts, table_rows


_AMT = r"\(?-?[\d,]+\.\d{2}\)?"
_LINE = re.compile(
    rf"^(?P<date>\d{{1,2}}[/\-.]\d{{1,2}}[/\-.]\d{{2,4}}|\d{{1,2}}[\s\-/]?[A-Za-z]{{3}}[\s\-/,]?\d{{2,4}}"
    rf"|\d{{4}}-\d{{2}}-\d{{2}})\s+"
    rf"(?P<desc>.*?)\s+"
    rf"(?P<amt>{_AMT})\s*(?P<side>Dr|Cr|DR|CR)?\.?\s+"
    rf"(?P<bal>{_AMT})\s*(?P<bside>Dr|Cr|DR|CR)?\.?\s*$")
_OPENING = re.compile(rf"opening\s+balance\s*[:\-]?\s*(?:₹|rs\.?|inr)?\s*(?P<bal>{_AMT})\s*(?P<bside>Dr|Cr)?",
                      re.IGNORECASE)


def _signed(v: str, side: str | None) -> int:
    amt, _ = parse_money(v)
    p = to_paise(amt)
    if side and side.lower() == "dr":
        return -abs(p)
    if side and side.lower() == "cr":
        return abs(p)
    return p


_MONEY_IN = re.compile(r"\b(?:deposit|refund|cashback|reversal|reversed|credited)\b", re.IGNORECASE)


def _infer(rows: list[dict], opening: int | None) -> tuple[list[int], int, int]:
    """Signed amounts for rows in time order: the marker if printed, else the change in balance from the row before.
    Returns (amounts, rows guessed as money out, rows whose direction the balance confirmed)."""
    prev, out, guessed, matched = opening, [], 0, 0
    for r in rows:
        if r["side"]:
            amount = -r["amt"] if r["side"].lower() == "dr" else r["amt"]
        elif prev is not None and abs(r["bal"] - prev) == r["amt"]:
            amount = r["bal"] - prev
            matched += 1
        else:
            # nothing to compare with (usually the first row and no opening balance): the words decide if they can
            amount = r["amt"] if _MONEY_IN.search(r["desc"]) or guess_category(r["desc"]) in ("Salary", "Interest") else -r["amt"]
            guessed += 1
        out.append(amount)
        prev = r["bal"]
    return out, guessed, matched


def parse_text_lines(lines: list[str], warnings: list[str]) -> list[Txn]:
    opening = None
    for ln in lines:
        m = _OPENING.search(ln)
        if m:
            opening = _signed(m.group("bal"), m.group("bside"))
            break
    rows = []
    for ln in lines:
        m = _LINE.match(ln.strip())
        if not m:
            continue
        d = parse_date(m.group("date"))
        if d is None:
            continue
        rows.append({"date": d, "desc": clean_description(m.group("desc")), "side": m.group("side"),
                     "amt": abs(to_paise(parse_money(m.group("amt"))[0])), "bal": _signed(m.group("bal"), m.group("bside"))})
    if not rows:
        return []
    # Many bank PDFs list the newest row first. Reading those top-down made every balance change point the wrong way,
    # so a salary became spending. Try both orders and keep the one whose balances reconcile with more rows.
    fwd = _infer(rows, opening)
    rev_rows = rows[::-1]
    rev = _infer(rev_rows, opening)
    if rev[2] > fwd[2]:
        rows, (amounts, guessed, _) = rev_rows, rev
        warnings.append("Rows are listed newest first; read in date order")
    else:
        amounts, guessed, _ = fwd
    if guessed:
        warnings.append(f"{guessed} row{'s' if guessed != 1 else ''}: direction (in/out) couldn't be "
                        "worked out from the balance; read from the description (money out unless it says salary, interest, deposit or refund)")
    return [Txn(date=r["date"], amount_paise=a, description=r["desc"], balance_paise=r["bal"], category=guess_category(r["desc"]))
            for r, a in zip(rows, amounts)]


def parse_bank_pdf(texts: list[str], table_rows: list[list]) -> dict:
    full_text = "\n".join(texts)
    if not full_text.strip():
        raise ImportFailed("This PDF has no readable text (it may be a scanned image). Download "
                           "a text PDF or a CSV/Excel statement from your bank instead.")
    if table_rows and find_header(table_rows):
        res = parse_grid(table_rows, "PDF", extra_preamble=full_text[:3000])
        if res["transactions"]:
            return res
    warnings: list[str] = []
    lines = full_text.splitlines()
    txns = parse_text_lines(lines, warnings)
    head = full_text[:3000]
    kind = "card" if detect_card(head, []) else "bank"
    bank = detect_bank(head, [])
    source = (f"{bank + ' ' if bank else ''}Credit Card PDF" if kind == "card"
              else (f"{bank} PDF" if bank else "Generic PDF"))
    if not txns:
        warnings.append("No transactions were found in this PDF.")
    return dict(kind=kind, source=source, account_hint=find_account_hint(head),
                transactions=txns, warnings=warnings)
