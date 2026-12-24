"""Messy-data round: real-world statement quirks that used to import silently wrong."""
from datetime import date

from tracker.importers import core


def txns(text: str, name: str = "s.csv"):
    r = core.parse(text.encode("utf-8"), name)
    return (getattr(r, "transactions", None) or r.txns), r.warnings


def test_decimal_comma_amounts_are_not_inflated_100x():
    t, w = txns("Date;Description;Amount\n03.12.2026;Grocery;-1.234,56\n04.12.2026;Refund;250,00\n")
    assert [x.amount_paise for x in t] == [-123456, 25000]        # was -123 and 2500000
    assert any("decimal comma" in x for x in w)


def test_indian_grouping_is_not_mistaken_for_decimal_comma():
    t, w = txns('Date,Narration,Withdrawal Amt.,Deposit Amt.\n02/12/26,SALARY,,"1,50,000"\n03/12/26,RENT,"24,000",\n')
    assert [x.amount_paise for x in t] == [1_50_000_00, -24_000_00]
    assert not any("decimal comma" in x for x in w)


def test_dated_total_lines_are_not_transactions():
    t, w = txns("Date,Details,Amount\n2026-12-07,Card fee,(499.00)\n2026-12-08,Cashback,120\n2026-12-09,Total,(379.00)\n"
                "2026-12-09,Closing Balance:,5000\n")
    assert [x.description for x in t] == ["Card fee", "Cashback"]
    assert any("2 total/balance lines skipped" in x for x in w)


def test_month_first_file_is_read_month_first_throughout():
    t, w = txns("Date,Description,Amount\n12/11/2026,Coffee,-4.50\n12/13/2026,Paycheck,2500\n")
    assert [x.date for x in t] == [date(2026, 12, 11), date(2026, 12, 13)]   # 12/11 was read as 12 Nov
    assert any("month-first" in x for x in w)


def test_day_first_stays_default_and_mixed_files_warn():
    t, _ = txns("Date,Description,Amount\n03/04/2026,A,-1\n05/06/2026,B,-1\n")
    assert [x.date for x in t] == [date(2026, 4, 3), date(2026, 6, 5)]
    t, w = txns("Date,Description,Amount\n13/04/2026,A,-1\n04/13/2026,B,-1\n")
    assert t[0].date == date(2026, 4, 13) and any("mix day-first and month-first" in x for x in w)


def test_identical_same_day_rows_both_survive_and_reimport_matches():
    body = "Date,Narration,Withdrawal Amt.,Deposit Amt.\n01/12/26,UPI-COFFEE,40.00,\n01/12/26,UPI-COFFEE,40.00,\n"
    a, _ = txns(body)
    b, _ = txns(body)
    assert len(a) == 2 and len({x.fingerprint for x in a}) == 2
    assert [x.fingerprint for x in a] == [x.fingerprint for x in b]


def test_latin1_file_keeps_accents():
    r = core.parse("Date,Description,Amount\n17/12/2026,Caf\xe9 Mocha,-250\n".encode("latin-1"), "x.csv")
    assert (getattr(r, "transactions", None) or r.txns)[0].description == "Caf\xe9 Mocha"


# ---- second messy-data pass (2026-12-24): 9 new files, 2 imported wrong

def test_only_credits_marked_means_unmarked_rows_are_spends():
    """A card export with one Amount column marks payments 'CR' and leaves spends bare: spends had been
    read as money in (Rs 1,685 of spending showed as income)."""
    t, w = txns("Date,Transaction Details,Amount\n03/11/2026,SWIGGY BANGALORE,450.50\n"
                "05/11/2026,PAYMENT RECEIVED THANK YOU,75000.00 CR\n09/11/2026,AMAZON,1234.50\n")
    assert [x.amount_paise for x in t] == [-45050, 7_500_000, -123450]
    assert any("Cr marker" in x for x in w)


def test_only_debits_marked_means_unmarked_rows_are_money_in():
    t, _ = txns("Date,Narration,Amount\n03/11/2026,ATM,2000.00 Dr\n05/11/2026,SALARY,90000.00\n")
    assert [x.amount_paise for x in t] == [-200000, 9_000_000]


def test_both_markers_or_none_keep_the_old_reading():
    t, w = txns("Date,Narration,Amount\n03/11/2026,ATM,2000.00 Dr\n05/11/2026,SALARY,90000.00 Cr\n")
    assert [x.amount_paise for x in t] == [-200000, 9_000_000]
    t, w = txns("Date,Narration,Amount\n03/11/2026,ATM,-2000.00\n05/11/2026,SALARY,90000.00\n")
    assert [x.amount_paise for x in t] == [-200000, 9_000_000] and not any("marker" in x for x in w)


def test_excel_dates_saved_as_serial_numbers():
    """An .xlsx whose date cells are plain numbers (46329) had imported 0 rows: 'no date'."""
    import io
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Date", "Description", "Withdrawal", "Deposit"])
    ws.append([46329, "UPI SWIGGY", "₹450.50", None])
    ws.append([46331.0, "SALARY ACME", None, "₹75,000.00"])
    b = io.BytesIO()
    wb.save(b)
    r = core.parse(b.getvalue(), "s.xlsx")
    assert [(x.date, x.amount_paise) for x in r.transactions] == [(date(2026, 11, 3), -45050), (date(2026, 11, 5), 7_500_000)]


def test_serial_number_text_in_a_csv_is_not_a_date():
    from tracker.importers.normalize import parse_date
    assert parse_date("46329") is None and parse_date(46329) == date(2026, 11, 3)
    assert parse_date(12) is None and parse_date(True) is None and parse_date(float("nan")) is None


# ---- third messy-data pass (2026-12-24): text PDFs, 4 files, 3 imported wrong

def _pdf(lines):
    import io
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    b = io.BytesIO()
    c = canvas.Canvas(b, pagesize=A4)
    for i, ln in enumerate(lines):
        c.drawString(40, 800 - 16 * i, ln)
    c.save()
    return core.parse(b.getvalue(), "s.pdf")


_ROWS = ["03/11/2026 UPI-SWIGGY-BLR 450.50 9,549.50", "05/11/2026 NEFT SALARY ACME LTD 75,000.00 84,549.50",
         "09/11/2026 AMAZON PAY INDIA 1,234.50 83,315.00"]
_HEAD = ["Example Bank - Statement of Account", "Date Narration Amount Balance"]


def test_pdf_listed_newest_first_keeps_salary_as_money_in():
    """Read top-down, a newest-first PDF turned every balance change around: the Rs 75,000 salary became spending."""
    for opening in (["Opening Balance: 10,000.00"], []):
        r = _pdf(_HEAD + opening + _ROWS[::-1])
        assert [t.amount_paise for t in r.transactions] == [-45050, 7_500_000, -123450]
        assert [t.date for t in r.transactions] == sorted(t.date for t in r.transactions)
        assert any("newest first" in w for w in r.warnings)


def test_pdf_in_date_order_is_unchanged():
    r = _pdf(_HEAD + ["Opening Balance: 10,000.00"] + _ROWS)
    assert [t.amount_paise for t in r.transactions] == [-45050, 7_500_000, -123450] and not r.warnings


def test_pdf_first_row_without_opening_balance_reads_its_words():
    r = _pdf(_HEAD + ["01/11/2026 CASH DEPOSIT 5,000.00 15,000.00", "03/11/2026 UPI-SWIGGY-BLR 450.50 14,549.50"])
    assert [t.amount_paise for t in r.transactions] == [500000, -45050]          # deposit was read as money out
    r = _pdf(_HEAD + ["01/11/2026 UPI-SWIGGY-BLR 450.50 9,549.50", "03/11/2026 AMAZON 1,234.50 8,315.00"])
    assert [t.amount_paise for t in r.transactions] == [-45050, -123450]
