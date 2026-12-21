"""Regenerate the SYNTHETIC statement fixtures used by tests/test_importers.py.

Everything here is fake: names are 'TEST USER', account numbers are made-up
patterns (99999999991234 etc.), merchants are generic. Run:
    .venv/Scripts/python tests/fixtures/importers/make_fixtures.py
"""
from __future__ import annotations

import csv
import datetime as dt
from pathlib import Path

HERE = Path(__file__).resolve().parent


def write_csv(name, rows, delimiter=","):
    with open(HERE / name, "w", newline="", encoding="utf-8") as f:
        csv.writer(f, delimiter=delimiter).writerows(rows)


HDFC_HEADER = ["Date", "Narration", "Chq./Ref.No.", "Value Dt", "Withdrawal Amt.",
               "Deposit Amt.", "Closing Balance"]
HDFC_ROWS = [  # opening balance 10,000.00
    ["01/01/26", "UPI-SWIGGY-SWIGGY8@YBL-123456789012-FOOD", "0000123456789012", "01/01/26", "450.00", "", "9550.00"],
    ["02/01/26", "NEFT CR-ACME CORP-SALARY JAN 2026", "N000000001", "02/01/26", "", "50,000.00", "59550.00"],
    ["05/01/26", "ATW-512345XXXXXX6789-ATM CASH WDL", "0000000000000000", "05/01/26", "2,000.00", "", "57550.00"],
    ["10/01/26", "POS AMAZON PAY INDIA", "000000000000000", "10/01/26", "1,299.99", "", "56250.01"],
    ["15/01/26", "INTEREST PAID TILL 14-JAN-2026", "", "15/01/26", "", "1250.50", "57500.51"],
]


def hdfc_csv():
    rows = [["HDFC BANK Ltd. (SYNTHETIC TEST DATA - NOT A REAL STATEMENT)"],
            ["Account Holder : TEST USER (FAKE)"],
            ["Account No : 99999999991234"],
            ["Statement From : 01/01/2026 To : 31/01/2026"],
            [],
            HDFC_HEADER,
            ["********", "********", "********", "********", "********", "********", "********"],
            *HDFC_ROWS,
            [],
            ["STATEMENT SUMMARY :-"],
            ["Opening Balance", "Dr Count", "Cr Count", "Debits", "Credits", "Closing Bal"],
            ["10000.00", "3", "2", "3749.99", "51250.50", "57500.51"]]
    write_csv("hdfc_statement.csv", rows)


def hdfc_xlsx():
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Statement"
    ws.append(["HDFC BANK Ltd. (SYNTHETIC TEST DATA - NOT A REAL STATEMENT)"])
    ws.append(["Account No : 99999999991234"])
    ws.append([])
    ws.append(HDFC_HEADER)
    for r in HDFC_ROWS:
        d = dt.datetime.strptime(r[0], "%d/%m/%y")
        num = lambda s: float(s.replace(",", "")) if s else None  # noqa: E731
        ws.append([d, r[1], r[2], d, num(r[4]), num(r[5]), num(r[6])])
    wb.save(HERE / "hdfc_statement.xlsx")


def icici_csv():
    rows = [["ICICI BANK LIMITED (SYNTHETIC TEST DATA)"],
            ["Account Number", "XXXXXXXX5678 ( INR ) - TEST USER"],
            ["Transaction Date from 01/02/2026 to 28/02/2026"],
            [],
            ["S No.", "Value Date", "Transaction Date", "Cheque Number", "Transaction Remarks",
             "Withdrawal Amount (INR )", "Deposit Amount (INR )", "Balance (INR )"],
            # opening balance 25,000.00
            ["1", "01/02/2026", "01/02/2026", "-", "BIL/ONL/000123456789/BESCOM BANGALORE/Electricity", "1500.00", "0.00", "23,500.00"],
            ["2", "03/02/2026", "03/02/2026", "-", "MMT/IMPS/987654321098/RENT FEB/LANDLORD", "15000.00", "0.00", "8,500.00"],
            ["3", "05/02/2026", "05/02/2026", "-", "ACH/ZERODHA BROKING/SIP FEB", "5000.00", "0.00", "3,500.00"],
            ["4", "07/02/2026", "07/02/2026", "123456", "CLG/REFUND FROM FRIEND", "0.00", "2,750.25", "6,250.25"],
            ["5", "10/02/2026", "10/02/2026", "-", "UPI/412345678901/NETFLIX/netflix@icici", "649.00", "0.00", "5,601.25"],
            [],
            ["Legends Used in Account Statement"]]
    write_csv("icici_statement.csv", rows)


def sbi_xls_tsv():
    # SBI's ".xls" download is really tab-separated text.
    rows = [["Account Name", ":TEST USER (FAKE)"],
            ["Account Number", ":00000099995555"],
            ["Branch", ":SYNTHETIC BRANCH"],
            ["State Bank of India - synthetic statement"],
            [],
            ["Txn Date", "Value Date", "Description", "Ref No./Cheque No.", "Debit", "Credit", "Balance"],
            # opening balance 10,000.00
            ["1 Mar 2026", "1 Mar 2026", "TO TRANSFER-UPI/DR/600112345678/ZEPTO/YESB/zepto@ybl/Groceries", "TRANSFER TO 4897691162093", " 812.40", " ", "9,187.60"],
            ["2 Mar 2026", "2 Mar 2026", "BY TRANSFER-NEFT*SYNB0000001*N061260000123*ACME CORP SALARY", "", " ", " 45,000.00", "54,187.60"],
            ["5 Mar 2026", "5 Mar 2026", "ATM WDL-ATM CASH 1234 SYNTH CITY", "", " 3,000.00", " ", "51,187.60"],
            ["8 Mar 2026", "8 Mar 2026", "DEBIT-LIC PREMIUM ECS", "", " 2,345.67", " ", "48,841.93"],
            ["12 Mar 2026", "12 Mar 2026", "CREDIT INTEREST", "", " ", " 123.45", "48,965.38"],
            ["**This is a computer generated statement**"]]
    write_csv("sbi_statement.xls", rows, delimiter="\t")


def axis_csv():
    rows = [["AXIS BANK LTD (SYNTHETIC TEST DATA)"],
            ["Name : TEST USER (FAKE)"],
            ["Account No : 917010099997777"],
            [],
            ["SRL NO", "Tran Date", "CHQNO", "PARTICULARS", "DR", "CR", "BAL", "SOL"],
            # opening balance 20,000.00
            ["1", "01-04-2026", "", "UPI/P2M/612345678901/BLINKIT/Groceries", "1,234.50", "", "18,765.50", "1234"],
            ["2", "03-04-2026", "", "UPI/P2A/612345678902/TEST FRIEND/Dinner split", "", "600.00", "19,365.50", "1234"],
            ["3", "07-04-2026", "000045", "BY CLG/REF CHQ 45", "", "10,000.00", "29,365.50", "1234"],
            ["4", "15-04-2026", "", "ECS/HOME LOAN EMI/APR26", "12,500.00", "", "16,865.50", "1234"],
            ["5", "20-04-2026", "", "POS/IRCTC/E-TICKET", "1,865.50", "", "15,000.00", "1234"],
            ["", "TRANSACTION TOTAL", "", "", "15,600.00", "10,600.00", "", ""],
            ["", "CLOSING BALANCE", "", "", "", "", "15,000.00", ""]]
    write_csv("axis_statement.csv", rows)


def kotak_csv():
    rows = [["Kotak Mahindra Bank (SYNTHETIC TEST DATA)"],
            ["Account No. 0000999988882222", "TEST USER (FAKE)"],
            [],
            ["Sl. No.", "Transaction Date", "Value Date", "Description", "Chq / Ref No.", "Amount",
             "Dr / Cr", "Balance", "Dr / Cr"],
            # opening balance 8,000.00
            ["1", "01-May-2026", "01-May-2026", "UPI/ZOMATO/zomato@hdfc", "UPI-612300000001", "523.00", "DR", "7,477.00", "CR"],
            ["2", "02-May-2026", "02-May-2026", "IMPS-REFUND FLIPKART", "IMPS-612300000002", "1,099.00", "CR", "8,576.00", "CR"],
            ["3", "06-May-2026", "06-May-2026", "AIRTEL BROADBAND BILL", "", "999.00", "DR", "7,577.00", "CR"],
            ["4", "09-May-2026", "09-May-2026", "MB:SENT TO SELF RD", "", "5,000.00", "DR", "2,577.00", "CR"],
            ["5", "30-May-2026", "30-May-2026", "Int.Pd:01-05-2026 to 30-05-2026", "", "12.34", "CR", "2,589.34", "CR"]]
    write_csv("kotak_statement.csv", rows)


def card_csv():
    rows = [["Credit Card Statement (SYNTHETIC TEST DATA)"],
            ["Card No: XXXX XXXX XXXX 4321"],
            ["Statement Date: 15/06/2026"],
            [],
            ["Date", "Transaction Details", "Amount (Rs.)"],
            ["20/05/2026", "SWIGGY BANGALORE", "349.00 Dr"],
            ["22/05/2026", "AMAZON PRIME MEMBERSHIP", "1,499.00 Dr"],
            ["25/05/2026", "HPCL FUEL STATION", "₹ 2,000.00 Dr"],
            ["01/06/2026", "PAYMENT RECEIVED - THANK YOU", "5,000.00 Cr"],
            ["03/06/2026", "MYNTRA REFUND", "(799.00)"],
            ["05/06/2026", "GST ON FEES", "18.00Dr"]]
    write_csv("card_statement.csv", rows)


def generic_csv():
    rows = [["Date", "Description", "Amount"],
            ["2026-07-01", "Salary July", "75000.00"],
            ["2026-07-02", "Uber trip", "-250.00"],
            ["2026-07-02", "Uber trip", "-250.00"],   # genuine identical second trip
            ["2026-07-03", "Rent July", "-20000"],
            ["2026-07-04", "DMart groceries", "Rs. -1,234.56"],
            ["2026-07-05", "- refund adjustment", "+99.44"],
            ["", "Total", "53364.88"]]
    write_csv("generic.csv", rows)


def pdf_table():
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    from reportlab.lib.styles import getSampleStyleSheet
    ss = getSampleStyleSheet()
    doc = SimpleDocTemplate(str(HERE / "bank_statement_table.pdf"), pagesize=A4)
    data = [["Date", "Description", "Ref No", "Debit", "Credit", "Balance"],
            # opening balance 5,000.00
            ["01/08/2026", "UPI/BIGBASKET/ORDER 1", "UPI001", "1,200.00", "", "3,800.00"],
            ["02/08/2026", "SALARY AUG 2026", "NEFT01", "", "60,000.00", "63,800.00"],
            ["04/08/2026", "JIO RECHARGE", "", "299.00", "", "63,501.00"],
            ["10/08/2026", "SIP MUTUAL FUND", "", "10,000.00", "", "53,501.00"]]
    t = Table(data)
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.black)]))
    doc.build([Paragraph("Demo Savings Bank - SYNTHETIC TEST STATEMENT", ss["Title"]),
               Paragraph("Account No: 88888888883333 &nbsp; Name: TEST USER (FAKE)", ss["Normal"]),
               Spacer(1, 12), t])


def pdf_text():
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    c = canvas.Canvas(str(HERE / "bank_statement_text.pdf"), pagesize=A4)
    lines = ["Demo Savings Bank - SYNTHETIC TEXT STATEMENT",
             "Account No: XXXXXXXX6666",
             "Opening Balance: 1,000.00",
             "Date Description Amount Balance",
             "01-Sep-2026 UPI ZOMATO ORDER 250.00 750.00",
             "03-Sep-2026 REFUND ZOMATO 100.00 850.00",
             "05-Sep-2026 ATM CASH WITHDRAWAL 500.00 Dr 350.00",
             "07-Sep-2026 IMPS FROM FRIEND 1,650.00 Cr 2,000.00",
             "Closing Balance: 2,000.00"]
    y = 800
    for ln in lines:
        c.drawString(50, y, ln)
        y -= 18
    c.save()


def pdf_image_only():
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    c = canvas.Canvas(str(HERE / "scanned_image.pdf"), pagesize=A4)
    for i in range(20):  # draw "ink" shapes only; no text objects at all
        c.rect(50 + i * 10, 700 - i * 15, 200, 8, fill=1)
    c.save()


if __name__ == "__main__":
    for fn in (hdfc_csv, hdfc_xlsx, icici_csv, sbi_xls_tsv, axis_csv, kotak_csv, card_csv,
               generic_csv, pdf_table, pdf_text, pdf_image_only):
        fn()
    print("fixtures written to", HERE)
