"""Mutual-fund Consolidated Account Statements (CAMS / KFintech) via casparser.

The password is passed straight to casparser in memory and is never logged,
stored or included in any error message.
"""
from __future__ import annotations

import datetime as _dt
import io
import re
from decimal import Decimal

from .fingerprint import assign_fingerprints
from .models import Holding, ImportFailed, ImportResult, Txn
from .normalize import clean_description, mask_account, parse_date, parse_money, to_paise

CAS_MARKERS = re.compile(
    r"consolidated\s+account\s+statement|\bcams\b|kfintech|kfin\s+technologies|karvy",
    re.IGNORECASE)

# casparser transaction type -> cash-flow direction for the investor's bank account
_OUT = {"PURCHASE", "PURCHASE_SIP", "STT_TAX", "STAMP_DUTY_TAX", "TDS_TAX"}
_IN = {"REDEMPTION", "DIVIDEND_PAYOUT"}
_TAX = {"STT_TAX", "STAMP_DUTY_TAX", "TDS_TAX"}


def looks_like_cas(text: str) -> bool:
    t = text or ""
    return bool(re.search(r"consolidated\s+account\s+statement", t, re.IGNORECASE)
                and (re.search(r"folio", t, re.IGNORECASE) or CAS_MARKERS.search(t)))


def _dec(v) -> Decimal | None:
    if v is None or v == "":
        return None
    amt, _ = parse_money(v)
    return amt


def _paise(v) -> int | None:
    d = _dec(v)
    return None if d is None else to_paise(d)


def _date(v) -> _dt.date | None:
    if isinstance(v, str):
        # casparser emits ISO dates ("2026-01-05") or statement text ("05-Jan-2026")
        return parse_date(v)
    return parse_date(v)


def _type_name(t) -> str:
    v = getattr(t, "value", t)
    return str(v or "").upper().split(".")[-1]


def from_casparser(data) -> ImportResult:
    """Map casparser output (dict, or the pydantic CASData model) to an ImportResult."""
    if hasattr(data, "model_dump"):
        data = data.model_dump(by_alias=True)
    if not isinstance(data, dict) or "folios" not in data:
        if isinstance(data, dict) and ("accounts" in data or "demat" in str(data.get("file_type", "")).lower()):
            raise ImportFailed("This is a depository (NSDL/CDSL) CAS; only CAMS/KFintech mutual "
                               "fund CAS files are supported right now.")
        raise ImportFailed("This CAS file's contents couldn't be understood.")
    holdings: list[Holding] = []
    txns: list[Txn] = []
    warnings: list[str] = list(data.get("parse_warnings") or [])
    skipped_noncash = 0
    folio_hints: set[str] = set()
    for folio in data.get("folios") or []:
        fhint = mask_account(folio.get("folio"))
        if fhint:
            folio_hints.add(fhint)
        for sch in folio.get("schemes") or []:
            name = clean_description(sch.get("scheme"))
            val = sch.get("valuation") or {}
            units = _dec(sch.get("close"))
            holdings.append(Holding(
                scheme=name, isin=sch.get("isin") or None,
                amfi_code=(str(sch["amfi"]) if sch.get("amfi") else None),
                folio_hint=fhint, units=units,
                nav_paise=_paise(val.get("nav")), value_paise=_paise(val.get("value")),
                as_of=_date(val.get("date"))))
            for t in sch.get("transactions") or []:
                ttype = _type_name(t.get("type"))
                amt = _dec(t.get("amount"))
                d = _date(t.get("date"))
                if amt is None or d is None or (ttype not in _OUT and ttype not in _IN):
                    skipped_noncash += 1
                    continue
                p = abs(to_paise(amt))
                if ttype in _OUT:
                    # A negative purchase amount is a reversal: money came back.
                    signed = -p if amt >= 0 else p
                else:
                    signed = p
                desc = clean_description(
                    f"{t.get('description') or ttype.title()} | {name} | Folio {fhint or '-'}")
                txns.append(Txn(date=d, amount_paise=signed, description=desc,
                                balance_paise=None, ref=None,
                                category="Tax" if ttype in _TAX else "Investment"))
    if skipped_noncash:
        warnings.append(f"{skipped_noncash} fund transaction{'s' if skipped_noncash != 1 else ''} "
                        "with no bank cash flow (switches, reinvestments, bonus units, etc.) "
                        "were not listed as transactions")
    ft = str(data.get("file_type") or "").upper()
    source = {"CAMS": "CAMS CAS", "KFINTECH": "KFintech CAS"}.get(ft.split(".")[-1], "CAS PDF")
    hint = next(iter(folio_hints)) if len(folio_hints) == 1 else None
    assign_fingerprints(txns, hint)
    return ImportResult(kind="cas", source=source, account_hint=hint, transactions=txns,
                        holdings=holdings, warnings=warnings)


def parse_cas_pdf(data: bytes, password: str | None) -> ImportResult:
    try:
        import casparser
        from casparser.exceptions import IncorrectPasswordError
    except ImportError:
        raise ImportFailed("CAS support needs the 'casparser' package.") from None
    try:
        out = casparser.read_cas_pdf(io.BytesIO(data), password or "")
    except IncorrectPasswordError:
        if password:
            raise ImportFailed("Wrong password for this CAS file") from None
        raise ImportFailed("This CAS file is password-protected. Enter the file password "
                           "(usually your PAN in capitals) and try again.") from None
    except Exception:  # noqa: BLE001 - never surface raw library errors (they may echo input)
        raise ImportFailed("This CAS file couldn't be read. Make sure it is the original PDF "
                           "e-mailed by CAMS/KFintech.") from None
    return from_casparser(out)
