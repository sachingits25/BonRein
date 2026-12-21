"""Tests for tracker.importers. All fixtures are SYNTHETIC (fake names/accounts).

Every expected total below was computed by hand from the fixture rows
(see tests/fixtures/importers/make_fixtures.py) and is written out in the comments.
"""
from __future__ import annotations

import datetime as dt
import io
import time
import zipfile
from decimal import Decimal
from pathlib import Path

import pytest

from tracker.importers import (CATEGORY_RULES, ImportError_, ImportFailed, ImportResult, Txn,
                               check_balances, detect, from_casparser, guess_category, parse,
                               parse_date, parse_money)
from tracker.importers.normalize import find_account_hint, mask_long_numbers, money_paise

FIX = Path(__file__).parent / "fixtures" / "importers"


def load(name: str, password=None) -> ImportResult:
    return parse((FIX / name).read_bytes(), name, password)


# ------------------------------------------------------------------ per-fixture totals

CASES = {
    # HDFC CSV, opening 10,000.00
    #   debits 3 rows: 450.00 + 2,000.00 + 1,299.99 = 3,749.99 -> -374999 paise
    #   credits 2 rows: 50,000.00 + 1,250.50 = 51,250.50 -> 5125050 paise
    #   3 footer rows skipped (summary title, summary header, summary numbers)
    "hdfc_statement.csv": dict(kind="bank", source="HDFC Bank CSV", hint="XXXX1234", n=5,
                               credits=5125050, debits=-374999, closing=5750051,
                               warnings=["3 rows skipped: no date"],
                               cats=["Food", "Salary", "Cash", "Shopping", "Interest"]),
    # Same rows as an .xlsx with real date cells and numeric amounts.
    "hdfc_statement.xlsx": dict(kind="bank", source="HDFC Bank Excel", hint="XXXX1234", n=5,
                                credits=5125050, debits=-374999, closing=5750051, warnings=[],
                                cats=["Food", "Salary", "Cash", "Shopping", "Interest"]),
    # ICICI, opening 25,000.00
    #   debits 4: 1,500.00 + 15,000.00 + 5,000.00 + 649.00 = 22,149.00 -> -2214900
    #   credits 1: 2,750.25 -> 275025
    "icici_statement.csv": dict(kind="bank", source="ICICI Bank CSV", hint="XXXX5678", n=5,
                                credits=275025, debits=-2214900, closing=560125,
                                warnings=["1 row skipped: no date"],
                                cats=["Bills", "Rent", "Investment", "Other", "Subscriptions"]),
    # SBI (tab-separated text saved as .xls, like SBI's real download), opening 10,000.00
    #   debits 3: 812.40 + 3,000.00 + 2,345.67 = 6,158.07 -> -615807
    #   credits 2: 45,000.00 + 123.45 = 45,123.45 -> 4512345
    "sbi_statement.xls": dict(kind="bank", source="SBI Excel", hint="XXXX5555", n=5,
                              credits=4512345, debits=-615807, closing=4896538,
                              warnings=["1 row skipped: no date"],
                              cats=["Groceries", "Salary", "Cash", "Insurance", "Interest"]),
    # Axis, opening 20,000.00
    #   debits 3: 1,234.50 + 12,500.00 + 1,865.50 = 15,600.00 -> -1560000
    #   credits 2: 600.00 + 10,000.00 = 10,600.00 -> 1060000
    "axis_statement.csv": dict(kind="bank", source="Axis Bank CSV", hint="XXXX7777", n=5,
                               credits=1060000, debits=-1560000, closing=1500000,
                               warnings=["2 rows skipped: no date"],
                               cats=["Groceries", "Transfer", "Other", "EMI/Loan", "Transport"]),
    # Kotak (single Amount + Dr/Cr column), opening 8,000.00
    #   debits 3: 523.00 + 999.00 + 5,000.00 = 6,522.00 -> -652200
    #   credits 2: 1,099.00 + 12.34 = 1,111.34 -> 111134
    "kotak_statement.csv": dict(kind="bank", source="Kotak Mahindra Bank CSV", hint="XXXX2222",
                                n=5, credits=111134, debits=-652200, closing=258934, warnings=[],
                                cats=["Food", "Shopping", "Bills", "Other", "Interest"]),
    # Credit card (amount with Dr/Cr suffix; one "(799.00)" refund with no suffix)
    #   debits 4: 349.00 + 1,499.00 + 2,000.00 + 18.00 = 3,866.00 -> -386600
    #   credits 2: 5,000.00 + 799.00 = 5,799.00 -> 579900
    "card_statement.csv": dict(kind="card", source="Credit Card CSV", hint="XXXX4321", n=6,
                               credits=579900, debits=-386600, closing=None, warnings=None,
                               cats=["Food", "Subscriptions", "Transport", "Other", "Shopping",
                                     "Tax"]),
    # Generic Date/Description/Amount, two genuinely identical Uber rows
    #   credits 2: 75,000.00 + 99.44 = 75,099.44 -> 7509944
    #   debits 4: 250.00 + 250.00 + 20,000.00 + 1,234.56 = 21,734.56 -> -2173456
    "generic.csv": dict(kind="bank", source="Generic CSV", hint=None, n=6,
                        credits=7509944, debits=-2173456, closing=None,
                        warnings=["1 row skipped: no date"],
                        cats=["Salary", "Transport", "Transport", "Rent", "Groceries", "Other"]),
    # PDF with a ruled table, opening 5,000.00
    #   debits 3: 1,200.00 + 299.00 + 10,000.00 = 11,499.00 -> -1149900
    #   credits 1: 60,000.00 -> 6000000
    "bank_statement_table.pdf": dict(kind="bank", source="Generic PDF", hint="XXXX3333", n=4,
                                     credits=6000000, debits=-1149900, closing=5350100,
                                     warnings=[],
                                     cats=["Groceries", "Salary", "Bills", "Investment"]),
    # PDF with plain text lines (no table), opening 1,000.00; direction from balance / Dr / Cr
    #   debits 2: 250.00 + 500.00 = 750.00 -> -75000
    #   credits 2: 100.00 + 1,650.00 = 1,750.00 -> 175000
    "bank_statement_text.pdf": dict(kind="bank", source="Generic PDF", hint="XXXX6666", n=4,
                                    credits=175000, debits=-75000, closing=200000, warnings=[],
                                    cats=["Food", "Food", "Cash", "Transfer"]),
}


@pytest.mark.parametrize("name", sorted(CASES))
def test_fixture_totals(name):
    exp = CASES[name]
    r = load(name)
    assert r.kind == exp["kind"]
    assert r.source == exp["source"]
    assert r.account_hint == exp["hint"]
    assert r.currency == "INR"
    assert len(r.transactions) == exp["n"]
    assert r.credits_paise == exp["credits"]
    assert r.debits_paise == exp["debits"]
    assert [t.category for t in r.transactions] == exp["cats"]
    if exp["warnings"] is not None:
        assert r.warnings == exp["warnings"]
    if exp["closing"] is not None:
        assert r.transactions[-1].balance_paise == exp["closing"]
        assert check_balances(r.transactions) == []
    for t in r.transactions:
        assert isinstance(t.amount_paise, int) and isinstance(t.date, dt.date)
        assert len(t.fingerprint) == 64
    assert len({t.fingerprint for t in r.transactions}) == len(r.transactions)


def test_detect_names():
    assert detect((FIX / "hdfc_statement.csv").read_bytes(), "x.csv") == "HDFC Bank CSV"
    assert detect((FIX / "kotak_statement.csv").read_bytes(), "x.csv") == "Kotak Mahindra Bank CSV"
    assert detect((FIX / "generic.csv").read_bytes(), "g.csv") == "Generic CSV"
    assert detect(b"\x00\x01garbage", "g.bin") == "Unknown"


def test_no_full_account_numbers_anywhere():
    for name in CASES:
        blob = repr(load(name))
        for full in ("99999999991234", "00000099995555", "917010099997777",
                     "0000999988882222", "88888888883333", "4897691162093", "123456789012"):
            assert full not in blob, (name, full)


def test_description_masking_and_raw_text():
    r = load("hdfc_statement.csv")
    assert r.transactions[0].description == "UPI-SWIGGY-SWIGGY8@YBL-XXXX9012-FOOD"
    assert mask_long_numbers("A/C 123456789 x 12345678") == "A/C XXXX6789 x 12345678"
    g = load("generic.csv")
    assert g.transactions[-1].description == "- refund adjustment"   # leading '-' kept


def test_cross_format_same_fingerprints():
    # The CSV and the Excel download of the same statement must not double-import.
    a = [t.fingerprint for t in load("hdfc_statement.csv").transactions]
    b = [t.fingerprint for t in load("hdfc_statement.xlsx").transactions]
    assert a == b


# ------------------------------------------------------------------ duplicates

def _hdfc_csv(days):
    lines = ["HDFC BANK (SYNTHETIC)", "Account No : 99999999991234", "",
             "Date,Narration,Chq./Ref.No.,Value Dt,Withdrawal Amt.,Deposit Amt.,Closing Balance"]
    for d in days:
        lines.append(f"{d:02d}/03/26,UPI-TESTSHOP{d}-PAYMENT,REF{d:04d},{d:02d}/03/26,{d * 10}.00,,")
    return ("\n".join(lines) + "\n").encode()


def test_reimport_same_file_identical_fingerprints():
    data = (FIX / "hdfc_statement.csv").read_bytes()
    a = [t.fingerprint for t in parse(data, "a.csv").transactions]
    b = [t.fingerprint for t in parse(data, "a.csv").transactions]
    assert a == b and len(set(a)) == 5


def test_overlapping_statement_shares_exactly_five():
    a = parse(_hdfc_csv(range(1, 11)), "a.csv")    # 1..10 March
    b = parse(_hdfc_csv(range(6, 16)), "b.csv")    # 6..15 March -> 6,7,8,9,10 overlap
    fa = {t.fingerprint for t in a.transactions}
    fb = {t.fingerprint for t in b.transactions}
    assert len(fa) == 10 and len(fb) == 10
    assert len(fa & fb) == 5


def test_identical_rows_in_one_file_both_survive():
    g = load("generic.csv")
    uber = [t for t in g.transactions if t.description == "Uber trip"]
    assert len(uber) == 2 and uber[0].fingerprint != uber[1].fingerprint
    again = load("generic.csv")
    assert [t.fingerprint for t in again.transactions] == [t.fingerprint for t in g.transactions]


# ------------------------------------------------------------------ money & dates

@pytest.mark.parametrize("raw,expected", [
    ("1,23,456.78", 12345678), ("₹ 1,234.00", 123400), ("Rs. 500", 50000), ("Rs.500", 50000),
    ("(300.00)", -30000), ("1,234.00 Dr", -123400), ("1,234.00 Cr", 123400),
    ("1,234.00Dr", -123400), ("-45.5", -4550), ("+99.44", 9944), ("INR 10", 1000),
    ("500.00-", -50000), ("0.005", 1), (1250.5, 125050), (Decimal("3.10"), 310), (7, 700),
])
def test_money(raw, expected):
    assert money_paise(raw) == expected


@pytest.mark.parametrize("raw", ["", "  ", None, "-", "abc", "1.2.3", "12,34x"])
def test_money_blank_or_bad(raw):
    assert parse_money(raw) == (None, None)


@pytest.mark.parametrize("raw,expected", [
    ("03/04/2026", dt.date(2026, 4, 3)),        # day-first
    ("03/04/26", dt.date(2026, 4, 3)),
    ("03-04-2026", dt.date(2026, 4, 3)),
    ("03-Apr-2026", dt.date(2026, 4, 3)),
    ("2026-04-03", dt.date(2026, 4, 3)),
    ("01 Jan 2026", dt.date(2026, 1, 1)),
    ("1 Mar 2026", dt.date(2026, 3, 1)),
    ("13/12/2026", dt.date(2026, 12, 13)),
    ("12/25/2026", dt.date(2026, 12, 25)),      # only month-first is possible
    ("03/04/2026 10:22:01", dt.date(2026, 4, 3)),
    (dt.datetime(2026, 5, 6, 7, 8), dt.date(2026, 5, 6)),
])
def test_dates(raw, expected):
    assert parse_date(raw) == expected


@pytest.mark.parametrize("raw", ["", "31/02/2026", "Total", "10000.00", "99/99/99", None])
def test_bad_dates(raw):
    assert parse_date(raw) is None


def test_account_hint():
    assert find_account_hint("Account No : 50100012341234") == "XXXX1234"
    assert find_account_hint("Card No: XXXX XXXX XXXX 4321") == "XXXX4321"
    assert find_account_hint("Account Holder : TEST USER") is None


# ------------------------------------------------------------------ categories

@pytest.mark.parametrize("desc,cat", [
    ("UPI-SWIGGY8@ybl", "Food"), ("BIGBASKET ORDER", "Groceries"), ("UBER INDIA", "Transport"),
    ("COCA COLA", "Other"), ("LIC PREMIUM", "Insurance"), ("NEFT SALARY", "Salary"),
    ("UPI/RANDOM PERSON", "Transfer"), ("TDS ON INTEREST", "Tax"), ("AMAZON PRIME", "Subscriptions"),
    ("AMAZON.IN ORDER", "Shopping"), ("NACH HOME LOAN EMI", "EMI/Loan"), ("SIP GROWW", "Investment"),
    ("BESCOM BILL", "Bills"), ("ATM WDL", "Cash"), ("HOUSE RENT", "Rent"), ("CURRENT A/C", "Other"),
])
def test_category(desc, cat):
    assert guess_category(desc) == cat


def test_category_rules_editable():
    CATEGORY_RULES.setdefault("Pets", []).append("petshop")
    try:
        assert guess_category("THE PETSHOP") == "Pets"
    finally:
        del CATEGORY_RULES["Pets"]
    assert guess_category("THE PETSHOP") == "Other"


# ------------------------------------------------------------------ balance check

def _t(day, amt, bal):
    return Txn(date=dt.date(2026, 1, day), amount_paise=amt, description="x", balance_paise=bal)


def test_check_balances_ok_and_broken():
    good = [_t(1, -100, 900), _t(2, 500, 1400), _t(3, -400, 1000)]
    assert check_balances(good) == []
    assert check_balances(list(reversed(good))) == []   # newest-first statements
    bad = [_t(1, -100, 900), _t(2, 500, 1500), _t(3, -400, 1100)]
    issues = check_balances(bad)
    assert len(issues) == 1 and "row 2" in issues[0] and "14.00" in issues[0]
    assert check_balances([_t(1, 5, None), _t(2, 5, 10)]) == []


def test_balance_mismatch_becomes_warning():
    csv = (b"Date,Narration,Withdrawal Amt.,Deposit Amt.,Closing Balance\n"
           b"01/01/26,A,100.00,,900.00\n02/01/26,B,,50.00,999.00\n")
    r = parse(csv, "x.csv")
    assert any("running balance" in w for w in r.warnings)


# ------------------------------------------------------------------ CAS

def _cas_dict():
    # Mirrors casparser's documented CASData layout: folios -> schemes -> transactions.
    return {
        "statement_period": {"from": "01-Oct-2026", "to": "15-Dec-2026"},
        "file_type": "CAMS", "cas_type": "DETAILED",
        "investor_info": {"name": "TEST USER", "email": "test@example.invalid",
                          "address": "SYNTHETIC", "mobile": "0000000000"},
        "folios": [
            {"folio": "12345678/90", "amc": "Demo Mutual Fund", "PAN": "XXXXX0000X",
             "schemes": [{
                 "scheme": "Demo Flexi Cap Fund - Direct Growth", "advisor": "DIRECT",
                 "rta_code": "D1", "rta": "CAMS", "type": "EQUITY",
                 "isin": "INF000A01AA1", "amfi": "100001",
                 "open": "0", "close": "150.123", "close_calculated": "150.123",
                 "valuation": {"date": "2026-12-15", "nav": "52.3456", "value": "7858.32"},
                 "transactions": [
                     {"date": "2026-10-05", "description": "SIP Purchase", "amount": "5000.00",
                      "units": "100.000", "nav": "50.00", "balance": "100.000",
                      "type": "PURCHASE_SIP"},
                     {"date": "2026-10-05", "description": "*** Stamp Duty ***", "amount": "0.25",
                      "units": None, "nav": None, "balance": None, "type": "STAMP_DUTY_TAX"},
                     {"date": "2026-11-05", "description": "SIP Purchase", "amount": "2500.00",
                      "units": "48.000", "nav": "52.08", "balance": "148.000",
                      "type": "PURCHASE_SIP"},
                     {"date": "2026-11-20", "description": "Dividend Reinvested", "amount": "100.00",
                      "units": "1.923", "nav": "52.00", "balance": "149.923",
                      "type": "DIVIDEND_REINVEST"},
                     {"date": "2026-12-01", "description": "Redemption", "amount": "-1000.00",
                      "units": "-19.000", "nav": "52.63", "balance": "130.923",
                      "type": "REDEMPTION"},
                 ]}]},
            {"folio": "55556666", "amc": "Sample Mutual Fund",
             "schemes": [{
                 "scheme": "Sample Liquid Fund - Direct Growth", "rta_code": "S1", "rta": "KFINTECH",
                 "isin": None, "amfi": None, "open": "10.5", "close": "10.5",
                 "close_calculated": "10.5",
                 "valuation": {"date": "2026-12-15", "nav": "3000.1234", "value": "31501.30"},
                 "transactions": [
                     {"date": "2026-11-15", "description": "Dividend Paid", "amount": "150.00",
                      "type": "DIVIDEND_PAYOUT"},
                     {"date": "2026-11-16", "description": "Switch In", "amount": "2000.00",
                      "units": "0.666", "type": "SWITCH_IN"},
                 ]}]},
        ],
    }


def test_cas_mapping():
    r = from_casparser(_cas_dict())
    assert r.kind == "cas" and r.source == "CAMS CAS" and r.account_hint is None
    # holdings
    assert len(r.holdings) == 2
    h = r.holdings[0]
    assert h.scheme == "Demo Flexi Cap Fund - Direct Growth" and h.isin == "INF000A01AA1"
    assert h.amfi_code == "100001" and h.folio_hint == "XXXX7890"
    assert h.units == Decimal("150.123")
    assert h.nav_paise == 5235            # 52.3456 -> 5234.56 paise -> 5235
    assert h.value_paise == 785832 and h.as_of == dt.date(2026, 12, 15)
    assert r.holdings[1].nav_paise == 300012 and r.holdings[1].value_paise == 3150130
    assert r.holdings[1].folio_hint == "XXXX6666" and r.holdings[1].isin is None
    # transactions: out 5,000.00 + 0.25 + 2,500.00 = 7,500.25 -> -750025
    #               in 1,000.00 (redemption) + 150.00 (dividend) = 1,150.00 -> 115000
    assert len(r.transactions) == 5
    assert r.debits_paise == -750025 and r.credits_paise == 115000
    assert [t.category for t in r.transactions] == ["Investment", "Tax", "Investment",
                                                     "Investment", "Investment"]
    assert r.warnings == ["2 fund transactions with no bank cash flow (switches, reinvestments, "
                          "bonus units, etc.) were not listed as transactions"]
    assert "12345678" not in repr(r)
    assert [t.fingerprint for t in from_casparser(_cas_dict()).transactions] == \
        [t.fingerprint for t in r.transactions]


def test_cas_pydantic_model_input():
    from casparser.types import CASData
    model = CASData.model_validate(_cas_dict())
    r = from_casparser(model)
    assert len(r.holdings) == 2 and r.debits_paise == -750025 and r.credits_paise == 115000


def test_cas_garbage_dict():
    with pytest.raises(ImportFailed):
        from_casparser({"nothing": 1})


def _encrypted_cas_pdf(pw: str) -> bytes:
    from pypdf import PdfReader, PdfWriter
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(50, 800, "Consolidated Account Statement (SYNTHETIC)")
    c.save()
    w = PdfWriter()
    w.append(PdfReader(io.BytesIO(buf.getvalue())))
    w.encrypt(pw, algorithm="AES-256")
    out = io.BytesIO()
    w.write(out)
    return out.getvalue()


def test_cas_wrong_password_message_does_not_echo_password():
    data = _encrypted_cas_pdf("FAKEP1234Z")
    with pytest.raises(ImportFailed) as ei:
        parse(data, "my_cas.pdf", password="WRONGSECRET99")
    assert str(ei.value) == "Wrong password for this CAS file"
    assert "WRONGSECRET99" not in str(ei.value) and ei.value.__cause__ is None
    from tracker.importers.cas import parse_cas_pdf
    with pytest.raises(ImportFailed) as ei2:
        parse_cas_pdf(data, "WRONGSECRET99")
    assert str(ei2.value) == "Wrong password for this CAS file"
    with pytest.raises(ImportFailed, match="password-protected"):
        parse(data, "my_cas.pdf")
    # Right password: casparser can't read our fake CAS -> clean message, no password.
    with pytest.raises(ImportFailed) as ei3:
        parse(data, "my_cas.pdf", password="FAKEP1234Z")
    assert "FAKEP1234Z" not in str(ei3.value) and "CAS" in str(ei3.value)


# ------------------------------------------------------------------ safety / self-attack

def test_exception_alias():
    assert ImportError_ is ImportFailed and issubclass(ImportFailed, ValueError)


@pytest.mark.parametrize("data,name", [
    (b"", "empty.csv"),
    (bytes(range(256)) * 50, "garbage.csv"),
    (b"\x89PNG\r\n\x1a\n" + b"\x00" * 100, "photo.png"),
    (b"not a pdf at all", "fake.pdf"),
    (b"PK\x03\x04garbage", "broken.xlsx"),
    (b"%PDF-1.4 garbage garbage", "broken.pdf"),
    (b"just,some,words\nno,dates,here\n", "nohdr.csv"),
])
def test_garbage_fails_cleanly(data, name):
    with pytest.raises(ImportFailed) as ei:
        parse(data, name)
    assert ei.value.__cause__ is None and str(ei.value)


def test_too_big():
    with pytest.raises(ImportFailed, match="20 MB"):
        parse(b"a" * (20 * 1024 * 1024 + 1), "big.csv")


def test_xlsm_and_macro_rejected():
    with pytest.raises(ImportFailed, match="not accepted"):
        parse((FIX / "hdfc_statement.xlsx").read_bytes(), "evil.xlsm")
    buf = io.BytesIO()
    src = zipfile.ZipFile(io.BytesIO((FIX / "hdfc_statement.xlsx").read_bytes()))
    with zipfile.ZipFile(buf, "w") as z:
        for i in src.infolist():
            z.writestr(i, src.read(i))
        z.writestr("xl/vbaProject.bin", b"fake macro")
    with pytest.raises(ImportFailed, match="Macro"):
        parse(buf.getvalue(), "renamed.xlsx")


def test_headers_only_gives_empty_result_with_warning():
    r = parse(b"Date,Description,Amount\n", "h.csv")
    assert r.transactions == [] and r.warnings == ["No transactions were found in this file."]


def test_scanned_pdf():
    with pytest.raises(ImportFailed, match="scanned image"):
        load("scanned_image.pdf")


def test_formula_text_is_never_evaluated():
    r = parse(b"Date,Description,Amount\n01/01/2026,=1+1,-5\n02/01/2026,@SUM(A1),5\n", "f.csv")
    assert [t.description for t in r.transactions] == ["=1+1", "@SUM(A1)"]


def test_wrapped_narration_is_joined():
    csv = (b"Date,Narration,Withdrawal Amt.,Deposit Amt.\n"
           b"01/01/26,UPI-SOME LONG,100.00,\n,MERCHANT NAME,,\n02/01/26,NEXT,,5.00\n")
    r = parse(csv, "w.csv")
    assert [t.description for t in r.transactions] == ["UPI-SOME LONG MERCHANT NAME", "NEXT"]
    assert r.warnings == []


def test_large_csv_performance():
    lines = ["Date,Description,Amount"]
    base = dt.date(2020, 1, 1)
    for i in range(100_000):
        d = base + dt.timedelta(days=i % 2000)
        lines.append(f"{d:%d/%m/%Y},UPI-SWIGGY ORDER {i},-{i % 997}.{i % 100:02d}")
    data = ("\n".join(lines) + "\n").encode()
    t0 = time.perf_counter()
    r = parse(data, "big.csv")
    elapsed = time.perf_counter() - t0
    assert len(r.transactions) == 100_000
    assert elapsed < 5.0, f"took {elapsed:.2f}s"
