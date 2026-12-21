"""Read CSV/TXT, XLSX, legacy XLS (incl. the HTML/TSV files some banks name .xls)
into a plain list of rows. Nothing is ever executed or evaluated."""
from __future__ import annotations

import csv
import io
import zipfile

from .models import ImportFailed

MAX_UNZIPPED = 200 * 1024 * 1024   # zip-bomb guard for .xlsx
MAX_ROWS = 1_000_000


def decode_text(data: bytes) -> str:
    if data.startswith(b"\xff\xfe") or data.startswith(b"\xfe\xff"):
        return data.decode("utf-16")
    if b"\x00" in data[:4096]:
        # Probably UTF-16 without BOM, or binary junk.
        try:
            return data.decode("utf-16-le")
        except UnicodeDecodeError:
            raise ImportFailed("This doesn't look like a text/CSV file.") from None
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1")


def _looks_binary(text: str) -> bool:
    sample = text[:4096]
    if not sample:
        return False
    bad = sum(1 for ch in sample if (ord(ch) < 32 and ch not in "\r\n\t\f") or ch == "�")
    return bad / len(sample) > 0.05


def read_csv_rows(data: bytes) -> list[list[str]]:
    text = decode_text(data)
    if not text.strip():
        raise ImportFailed("The file is empty.")
    if _looks_binary(text):
        raise ImportFailed("This doesn't look like a text/CSV file.")
    sample = "\n".join(text.splitlines()[:50])
    counts = {d: sample.count(d) for d in (",", "\t", ";", "|")}
    delim = max(counts, key=counts.get)
    if counts[delim] == 0:
        delim = ","
    csv.field_size_limit(1 << 20)
    try:
        reader = csv.reader(io.StringIO(text, newline=""), delimiter=delim)
        rows = []
        for i, r in enumerate(reader):
            if i >= MAX_ROWS:
                raise ImportFailed("The file has more than 1,000,000 rows; please split it.")
            rows.append(r)
        return rows
    except csv.Error:
        raise ImportFailed("The CSV file is malformed and couldn't be read.") from None


def read_xlsx_rows(data: bytes) -> tuple[list[list], str]:
    """Returns (rows of the first sheet that has a transaction table, all-sheet preamble)."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise ImportFailed("This Excel file is damaged or not really an .xlsx file.") from None
    names = zf.namelist()
    if any(n.lower().endswith("vbaproject.bin") for n in names):
        raise ImportFailed("Macro-enabled Excel files are not accepted. Save it as a plain "
                           ".xlsx or CSV and try again.")
    if sum(i.file_size for i in zf.infolist()) > MAX_UNZIPPED or len(names) > 5000:
        raise ImportFailed("This Excel file is too large once unpacked.")
    import openpyxl
    try:
        # data_only=True: read cached cell values, never formulas; nothing runs.
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception:
        raise ImportFailed("This Excel file is damaged and couldn't be opened.") from None
    sheets = []
    try:
        for ws in wb.worksheets:
            rows = []
            for i, r in enumerate(ws.iter_rows(values_only=True)):
                if i >= MAX_ROWS:
                    break
                rows.append(list(r))
            sheets.append(rows)
    finally:
        wb.close()
    return _pick_sheet(sheets)


def _pick_sheet(sheets: list[list[list]]):
    from .tabular import find_header
    for rows in sheets:
        if find_header([[("" if v is None else v) for v in r] for r in rows[:150]]):
            return rows, ""
    return (sheets[0] if sheets else []), ""


def read_xls_rows(data: bytes) -> tuple[list[list], str]:
    """Legacy .xls. Many Indian banks' '.xls' downloads are really HTML or
    tab-separated text, so sniff the content first."""
    head = data[:2048].lstrip().lower()
    if data.startswith(b"\xd0\xcf\x11\xe0"):
        try:
            import xlrd
        except ImportError:
            raise ImportFailed("Old .xls files need the 'xlrd' package. Save the file as "
                               ".xlsx or CSV instead.") from None
        try:
            book = xlrd.open_workbook(file_contents=data, on_demand=True)
        except Exception:
            raise ImportFailed("This .xls file is damaged or not a real Excel file.") from None
        sheets = []
        for sh in book.sheets():
            rows = []
            for i in range(min(sh.nrows, MAX_ROWS)):
                row = []
                for cell in sh.row(i):
                    v = cell.value
                    if cell.ctype == xlrd.XL_CELL_DATE:
                        try:
                            v = xlrd.xldate.xldate_as_datetime(v, book.datemode)
                        except Exception:
                            pass
                    row.append(v)
                rows.append(row)
            sheets.append(rows)
        return _pick_sheet(sheets)
    if data.startswith(b"PK"):
        return read_xlsx_rows(data)
    if head.startswith((b"<", b"\xef\xbb\xbf<")) or b"<table" in head:
        return read_html_rows(data), ""
    return read_csv_rows(data), ""


def read_html_rows(data: bytes) -> list[list[str]]:
    import lxml.html
    try:
        doc = lxml.html.fromstring(data)
    except Exception:
        raise ImportFailed("This file couldn't be read as a spreadsheet.") from None
    rows = []
    for tr in doc.iter("tr"):
        rows.append([" ".join(td.text_content().split()) for td in tr if td.tag in ("td", "th")])
    if not rows:
        raise ImportFailed("No table was found in this file.")
    return rows
