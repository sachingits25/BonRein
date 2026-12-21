"""Entry points: parse(), detect(), check_balances()."""
from __future__ import annotations

import os

from .cas import looks_like_cas, parse_cas_pdf
from .fingerprint import assign_fingerprints
from .models import ImportFailed, ImportResult
from .pdf_statement import open_pdf, parse_bank_pdf, pdf_text_and_tables
from .readers import read_csv_rows, read_xls_rows, read_xlsx_rows
from .tabular import parse_grid

MAX_BYTES = 20 * 1024 * 1024

_TEXT_EXT = {".csv", ".txt", ".tsv"}
_XLSX_EXT = {".xlsx"}
_XLS_EXT = {".xls"}
_PDF_EXT = {".pdf"}
_REJECT_EXT = {".xlsm", ".xlsb", ".xltm", ".xlam", ".docm", ".exe", ".js", ".vbs", ".bat"}


def _ext(filename: str) -> str:
    return os.path.splitext((filename or "").strip().lower())[1]


def _sniff(data: bytes, filename: str) -> str:
    """Return 'pdf', 'xlsx', 'xls' or 'text'. Content wins over a wrong extension."""
    ext = _ext(filename)
    if ext in _REJECT_EXT:
        raise ImportFailed(f"'{ext}' files are not accepted (they can contain macros or code). "
                           "Please upload a CSV, Excel (.xlsx) or PDF statement.")
    head = data[:1024].lstrip()
    if head.startswith(b"%PDF"):
        return "pdf"
    if data.startswith(b"PK\x03\x04"):
        return "xlsx"
    if data.startswith(b"\xd0\xcf\x11\xe0"):
        return "xls"
    if ext in _PDF_EXT:
        raise ImportFailed("This file is named .pdf but isn't a real PDF.")
    if ext in _XLSX_EXT:
        raise ImportFailed("This file is named .xlsx but isn't a real Excel file.")
    if ext in _XLS_EXT:
        return "xls"   # HTML/TSV disguised as .xls is handled by the xls reader
    if ext in _TEXT_EXT or ext == "":
        return "text"
    raise ImportFailed(f"Unsupported file type '{ext}'. Please upload CSV, Excel or PDF.")


def _check_size(data: bytes) -> None:
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise ImportFailed("No file data was received.")
    if len(data) == 0:
        raise ImportFailed("The file is empty.")
    if len(data) > MAX_BYTES:
        raise ImportFailed("The file is larger than 20 MB. Please upload a smaller statement "
                           "(e.g. one year at a time).")


def parse(data: bytes, filename: str, password: str | None = None) -> ImportResult:
    """Parse a statement file into an ImportResult. Raises ImportFailed with a plain-English
    message for anything it can't read. `password` is used in memory only."""
    _check_size(data)
    data = bytes(data)
    try:
        return _parse(data, filename, password)
    except ImportFailed:
        raise
    except RecursionError:
        raise ImportFailed("This file is too deeply nested to read safely.") from None
    except MemoryError:
        raise ImportFailed("This file is too large to read.") from None
    except Exception:  # noqa: BLE001 - never leak a raw traceback to the user
        raise ImportFailed("Something in this file couldn't be understood. Please check it is "
                           "a bank/card statement or CAS exported from the bank's website.") from None


def _parse(data: bytes, filename: str, password: str | None) -> ImportResult:
    kind = _sniff(data, filename)
    if kind == "pdf":
        try:
            pdf = open_pdf(data, password)
        except ImportFailed as e:
            # An encrypted PDF's text can't be read without the password, so use the
            # file name to word the message for CAS files.
            if password and "cas" in (filename or "").lower() and str(e).startswith("Wrong password"):
                raise ImportFailed("Wrong password for this CAS file") from None
            raise
        try:
            first_text = (pdf.pages[0].extract_text() or "") if pdf.pages else ""
            if looks_like_cas(first_text):
                pdf.close()
                return parse_cas_pdf(data, password)
            texts, tables = pdf_text_and_tables(pdf)
        finally:
            pdf.close()
        res = parse_bank_pdf(texts, tables)
    elif kind == "xlsx":
        rows, _ = read_xlsx_rows(data)
        res = parse_grid(rows, "Excel")
    elif kind == "xls":
        rows, _ = read_xls_rows(data)
        res = parse_grid(rows, "Excel")
    else:
        rows = read_csv_rows(data)
        res = parse_grid(rows, "CSV")
    result = ImportResult(kind=res["kind"], source=res["source"],
                          account_hint=res["account_hint"], transactions=res["transactions"],
                          warnings=res["warnings"])
    if not result.transactions:
        result.warnings.append("No transactions were found in this file.")
    issues = check_balances(result.transactions)
    if issues:
        result.warnings.append(
            f"{len(issues)} row{'s' if len(issues) != 1 else ''} where the running balance "
            "doesn't add up; please review: " + "; ".join(issues[:3]))
    assign_fingerprints(result.transactions, result.account_hint)
    return result


def detect(data: bytes, filename: str) -> str:
    """Return the detected source name (e.g. 'HDFC Bank CSV', 'CAS PDF'), or
    'Unknown' if the file isn't recognised. Never raises."""
    try:
        _check_size(data)
        data = bytes(data)
        kind = _sniff(data, filename)
        if kind == "pdf":
            try:
                pdf = open_pdf(data, None)
            except ImportFailed:
                return "CAS PDF (password-protected)" if "cas" in (filename or "").lower() \
                    else "Password-protected PDF"
            try:
                text = (pdf.pages[0].extract_text() or "") if pdf.pages else ""
            finally:
                pdf.close()
            if looks_like_cas(text):
                return "CAS PDF"
        return _parse(data, filename, None).source
    except Exception:  # noqa: BLE001
        return "Unknown"


def check_balances(txns) -> list[str]:
    """Report rows where previous balance + amount != printed balance.

    Works for statements in either date order (oldest-first or newest-first):
    both orders are tried and the one with fewer mismatches is reported.
    Rows without a balance are skipped (the chain restarts at the next balance)."""
    def run(seq):
        issues = []
        prev = None
        for idx, t in seq:
            if t.balance_paise is None:
                prev = None
                continue
            if prev is not None and prev + t.amount_paise != t.balance_paise:
                exp = prev + t.amount_paise
                issues.append(f"row {idx + 1} ({t.date.isoformat()}): expected balance "
                              f"{exp / 100:,.2f}, statement shows {t.balance_paise / 100:,.2f}")
            prev = t.balance_paise
        return issues

    indexed = list(enumerate(txns))
    fwd = run(indexed)
    if not fwd:
        return fwd
    rev = run(list(reversed(indexed)))
    return rev if len(rev) < len(fwd) else fwd
