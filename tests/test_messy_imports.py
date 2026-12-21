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
