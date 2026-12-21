"""Missing-tests round: file readers for bank statements (73% covered). The untested paths were real binary .xls
files (several Indian banks still export them), UTF-16 text (Excel's "Unicode text" save), semicolon CSVs, and the
refusals for macro, damaged and binary files."""
import datetime as dt
import io
import sys
import zipfile

import pytest

from tracker.importers import ImportFailed, parse
from tracker.importers import readers as R


# ------------------------------------------------------------------ real binary .xls (through xlrd)
class _Cell:
    def __init__(self, value, ctype):
        self.value, self.ctype = value, ctype


class _Sheet:
    def __init__(self, rows):
        self._rows = rows
        self.nrows = len(rows)

    def row(self, i):
        return self._rows[i]


class _Book:
    datemode = 0

    def __init__(self, sheets):
        self._sheets = sheets

    def sheets(self):
        return self._sheets


def _xls(monkeypatch, sheets):
    """Stand in for xlrd's reader (no .xls writer is installed); everything after open_workbook is the app's code."""
    import xlrd
    monkeypatch.setattr(xlrd, "open_workbook", lambda file_contents, on_demand: _Book(sheets))
    return b"\xd0\xcf\x11\xe0" + b"\x00" * 600          # the OLE2 signature a real .xls starts with


def _statement_sheet():
    import xlrd
    T, N, D = xlrd.XL_CELL_TEXT, xlrd.XL_CELL_NUMBER, xlrd.XL_CELL_DATE
    rows = [
        [_Cell("Statement of account", T)],
        [_Cell("Date", T), _Cell("Narration", T), _Cell("Withdrawal Amt.", T), _Cell("Deposit Amt.", T), _Cell("Closing Balance", T)],
        # 45292 is 1 Jan 2024 in Excel's 1900 date system
        [_Cell(45292.0, D), _Cell("UPI-SWIGGY", T), _Cell(250.5, N), _Cell("", T), _Cell(9749.5, N)],
        [_Cell(45323.0, D), _Cell("SALARY JAN", T), _Cell("", T), _Cell(50000.0, N), _Cell(59749.5, N)],
    ]
    return _Sheet(rows)


def test_binary_xls_dates_and_amounts(monkeypatch):
    import xlrd
    empty = _Sheet([[_Cell("Cover sheet", xlrd.XL_CELL_TEXT)]])
    data = _xls(monkeypatch, [empty, _statement_sheet()])
    rows, _ = R.read_xls_rows(data)
    assert rows[2][0] == dt.datetime(2024, 1, 1) and rows[3][0] == dt.datetime(2024, 2, 1)   # Excel serials -> dates
    r = parse(data, "hdfc.xls")
    t = [(x.date, x.amount_paise, x.description) for x in r.transactions]
    assert t == [(dt.date(2024, 1, 1), -25050, "UPI-SWIGGY"), (dt.date(2024, 2, 1), 5000000, "SALARY JAN")]


def test_damaged_binary_xls_is_refused_in_words(monkeypatch):
    import xlrd

    def boom(**kw):
        raise xlrd.XLRDError("corrupt")
    monkeypatch.setattr(xlrd, "open_workbook", boom)
    with pytest.raises(ImportFailed, match="damaged"):
        R.read_xls_rows(b"\xd0\xcf\x11\xe0" + b"\x00" * 100)


def test_xls_without_xlrd_says_what_to_do(monkeypatch):
    monkeypatch.setitem(sys.modules, "xlrd", None)          # import xlrd now raises ImportError
    with pytest.raises(ImportFailed, match="xlsx or CSV"):
        R.read_xls_rows(b"\xd0\xcf\x11\xe0" + b"\x00" * 100)


def test_xls_that_is_really_xlsx_inside():
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Date", "Description", "Amount"])
    ws.append([dt.datetime(2024, 3, 5), "UPI-ZOMATO", -120])
    buf = io.BytesIO()
    wb.save(buf)
    r = parse(buf.getvalue(), "renamed.xls")
    assert [(x.date, x.amount_paise) for x in r.transactions] == [(dt.date(2024, 3, 5), -12000)]


# ------------------------------------------------------------------ text encodings and delimiters
CSV = "Date,Description,Amount\n05/03/2024,Café Coffee Day,-180.00\n06/03/2024,SALARY,50000.00\n"


@pytest.mark.parametrize("encoding", ["utf-16", "utf-16-le", "utf-8-sig", "cp1252"])
def test_csv_in_every_common_encoding(encoding):
    r = parse(CSV.encode(encoding), "statement.csv")
    assert [(x.description, x.amount_paise) for x in r.transactions] == [("Café Coffee Day", -18000), ("SALARY", 5000000)]


def test_semicolon_csv_with_decimal_comma():
    data = "Date;Description;Amount\n05/03/2024;UPI-ZOMATO;-1.234,50\n".encode()
    r = parse(data, "eu.csv")
    assert [x.amount_paise for x in r.transactions] == [-123450]


def test_binary_junk_named_csv_is_refused():
    with pytest.raises(ImportFailed, match="text/CSV"):
        R.read_csv_rows(bytes(range(1, 32)) * 200)
    with pytest.raises(ImportFailed, match="empty"):
        R.read_csv_rows(b"   \n\n")


# ------------------------------------------------------------------ .xlsx refusals and sheet choice
def _zip(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, body in files.items():
            z.writestr(name, body)
    return buf.getvalue()


def test_macro_workbook_is_refused():
    with pytest.raises(ImportFailed, match="Macro"):
        R.read_xlsx_rows(_zip({"xl/vbaProject.bin": b"x", "[Content_Types].xml": b"<x/>"}))


def test_zip_that_is_not_a_workbook_is_refused():
    with pytest.raises(ImportFailed, match="damaged"):
        R.read_xlsx_rows(_zip({"hello.txt": b"hi"}))
    with pytest.raises(ImportFailed, match="damaged or not really"):
        R.read_xlsx_rows(b"PK\x03\x04 not a zip at all")


def test_the_sheet_with_the_transactions_is_picked():
    import openpyxl
    wb = openpyxl.Workbook()
    wb.active.title = "Summary"
    wb.active.append(["Customer", "A. Person"])
    ws = wb.create_sheet("Transactions")
    ws.append(["Txn Date", "Narration", "Debit", "Credit", "Balance"])
    ws.append([dt.datetime(2024, 4, 1), "ATM WDL", 2000, None, 8000])
    buf = io.BytesIO()
    wb.save(buf)
    rows, _ = R.read_xlsx_rows(buf.getvalue())
    assert rows[0][0] == "Txn Date"
    r = parse(buf.getvalue(), "two_sheets.xlsx")
    assert [(x.description, x.amount_paise) for x in r.transactions] == [("ATM WDL", -200000)]
