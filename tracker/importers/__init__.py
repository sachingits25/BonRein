"""Statement importers for Bonrein.

    from tracker.importers import parse
    result = parse(file_bytes, "statement.csv", password=None)

Supported: bank/card statements as CSV/TXT, Excel (.xlsx/.xls) or text PDF
(HDFC, ICICI, SBI, Axis, Kotak, credit-card CSVs and generic Date/Description/Amount
files), and CAMS/KFintech mutual-fund CAS PDFs via casparser.

Money is integer paise (signed: in > 0, out < 0), parsed with Decimal only.
Each Txn carries a sha256 fingerprint for duplicate detection (see fingerprint.py).
"""
from .categories import CATEGORY_RULES, guess_category
from .cas import from_casparser
from .core import MAX_BYTES, check_balances, detect, parse
from .fingerprint import assign_fingerprints
from .models import Holding, ImportError_, ImportFailed, ImportResult, Txn
from .normalize import parse_date, parse_money

__all__ = [
    "parse", "detect", "check_balances", "from_casparser",
    "ImportResult", "Txn", "Holding", "ImportFailed", "ImportError_",
    "CATEGORY_RULES", "guess_category", "assign_fingerprints",
    "parse_date", "parse_money", "MAX_BYTES",
]
