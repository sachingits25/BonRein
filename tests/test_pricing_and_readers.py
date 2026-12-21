"""Missing-tests round: the two least-covered modules people actually hit.
pricing.build_pricer (feeds failing, hanging, fund ISIN mapping, gold label) and readers (bank '.xls' files that are
really HTML or tab-separated text, damaged files)."""
import time
from datetime import datetime, timedelta, timezone

import pytest

from tracker import pricing
from tracker.feeds.base import Quote
from tracker.importers import readers
from tracker.importers.models import ImportFailed

NOW = datetime.now(timezone.utc)


def q(sym, v, kind="delayed", age=timedelta(minutes=16), **extra):
    return Quote(symbol=sym, value=v, currency="INR", as_of=NOW - age, fetched_at=NOW, source="test", kind=kind, extra=extra)


class Feed:
    def __init__(self, fn):
        self.fn = fn

    def get(self, symbols):
        return self.fn(symbols)


def test_pricer_maps_funds_by_both_isins_and_labels_gold():
    reg = {"stocks": Feed(lambda s: [q("TCS.NS", 3500.5)]),
           "amfi_nav": Feed(lambda s: [q("120503", 88.12, kind="eod", age=timedelta(hours=10),
                                         isin_growth="INF000G", isin_reinvest="INF000R")]),
           "gold": Feed(lambda s: [q(pricing.GOLD_SYMBOL, 7400.0)])}
    hold = [{"kind": "demat", "symbol": "TCS.NS"}, {"kind": "mf", "symbol": "INF000R"}, {"kind": "gold", "symbol": None}]
    p = pricing.build_pricer(hold, registry=reg)
    assert float(p("demat", "TCS.NS").value) == 3500.5
    assert float(p("mf", "INF000G").value) == float(p("mf", "INF000R").value) == 88.12   # either ISIN finds the NAV
    assert "excl. duty & GST" in p("gold", "anything").display
    assert p("demat", "NOPE.NS") is None


def test_a_failing_feed_never_breaks_the_screen(monkeypatch):
    def boom(_):
        raise ConnectionError("feed down")
    monkeypatch.setattr(pricing, "_cache_close", lambda s: q(s, 100.0, kind="eod", age=timedelta(days=1)) if s == "INFY.NS" else None)
    p = pricing.build_pricer([{"kind": "demat", "symbol": "INFY.NS"}, {"kind": "demat", "symbol": "X.NS"},
                              {"kind": "mf", "symbol": "INF1"}], registry={"stocks": Feed(boom), "amfi_nav": Feed(boom)})
    assert p("demat", "INFY.NS").source == "test"            # fell back to the local end-of-day cache
    assert p("demat", "X.NS") is None and p("mf", "INF1") is None   # no price: the ledger shows cost and says so


def test_a_hung_feed_is_cut_off_at_the_time_limit(monkeypatch):
    monkeypatch.setattr(pricing, "_cache_close", lambda s: None)

    def slow(_):
        time.sleep(3)
        return [q("SLOW.NS", 1.0)]
    t = time.time()
    p = pricing.build_pricer([{"kind": "demat", "symbol": "SLOW.NS"}], registry={"stocks": Feed(slow)}, timeout=0.3)
    assert time.time() - t < 2
    assert p("demat", "SLOW.NS") is None


def test_feed_values_of_none_are_skipped(monkeypatch):
    monkeypatch.setattr(pricing, "_cache_close", lambda s: None)
    p = pricing.build_pricer([{"kind": "demat", "symbol": "A.NS"}], registry={"stocks": Feed(lambda s: [q("A.NS", None)])})
    assert p("demat", "A.NS") is None


def test_offline_uses_only_the_cache(monkeypatch):
    monkeypatch.setattr(pricing, "_cache_close", lambda s: None)
    called = []
    p = pricing.build_pricer([{"kind": "demat", "symbol": "A.NS"}], offline=True,
                             registry={"stocks": Feed(lambda s: called.append(s) or [])})
    assert called == [] and p("demat", "A.NS") is None


def test_cache_cannot_be_read_outside_its_folder():
    assert pricing._cache_close("../../secrets") is None


# ------------------------------------------------------------------ readers
def test_bank_xls_that_is_really_html():
    html = (b"<html><body><table><tr><th>Date</th><th>Narration</th><th>Withdrawal</th></tr>"
            b"<tr><td>01/12/2026</td><td>UPI  Swiggy</td><td>250.00</td></tr></table></body></html>")
    rows, _ = readers.read_xls_rows(html)
    assert rows == [["Date", "Narration", "Withdrawal"], ["01/12/2026", "UPI Swiggy", "250.00"]]


def test_bank_xls_that_is_really_tab_separated_text():
    rows, _ = readers.read_xls_rows(b"Date\tNarration\tAmount\n01/12/2026\tRent\t-15000\n")
    assert rows[1][:3] == ["01/12/2026", "Rent", "-15000"]


def test_damaged_xls_and_empty_html_say_so():
    with pytest.raises(ImportFailed, match="damaged"):
        readers.read_xls_rows(b"\xd0\xcf\x11\xe0" + b"\x00" * 600)
    with pytest.raises(ImportFailed, match="No table"):
        readers.read_html_rows(b"<html><body><p>Session expired, please log in again</p></body></html>")


def test_xls_name_with_xlsx_inside_is_read_as_xlsx():
    import io

    from openpyxl import Workbook
    wb = Workbook()
    wb.active.append(["Date", "Description", "Amount"])
    wb.active.append(["02/12/2026", "Salary", 50000])
    buf = io.BytesIO()
    wb.save(buf)
    rows, _ = readers.read_xls_rows(buf.getvalue())
    assert rows[0] == ["Date", "Description", "Amount"] and rows[1][2] == 50000
