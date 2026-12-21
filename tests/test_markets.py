"""The market registry (src/markets.py): every market is complete, tickers map to the right market and Yahoo form."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import markets as MK  # noqa: E402


def test_registry_is_complete():
    assert len(MK.MARKETS) >= 23
    for code, m in MK.MARKETS.items():
        assert m["code"] == code and m["name"] and m["currency"] and m["tz"] and m["index"], code
        assert len(m["view"]) == 3 and m["step"] > 0 and m["live"], code
        o, c = m["hours"]
        assert o < c, code


def test_market_of():
    cases = {"AAPL": "US", "RELIANCE.NS": "IN", "500325.BO": "IN", "600519.SS": "CN", "000001.SZ": "CN", "0005.HK": "HK", "7203.T": "JP",
             "005930.KS": "KR", "2330.TW": "TW", "BP.L": "GB", "SAP.DE": "DE", "MC.PA": "FR", "ASML.AS": "NL", "NESN.SW": "CH",
             "ENI.MI": "IT", "SAN.MC": "ES", "VOLV-B.ST": "SE", "RY.TO": "CA", "VALE3.SA": "BR", "WALMEX.MX": "MX", "BHP.AX": "AU",
             "D05.SI": "SG", "2222.SR": "SA", "NPN.JO": "ZA", "BBCA.JK": "ID", "BRK-B": "US"}
    for t, mk in cases.items():
        assert MK.market_of(t) == mk, t


def test_yahoo_ticker_forms():
    assert MK.yahoo_ticker("CN", "SSE: 600519") == "600519.SS"
    assert MK.yahoo_ticker("CN", "SZSE: 1289") == "001289.SZ"
    assert MK.yahoo_ticker("HK", "SEHK:\xa05") == "0005.HK"
    assert MK.yahoo_ticker("KR", "5930") == "005930.KS"
    assert MK.yahoo_ticker("GB", "BT.A") == "BT-A.L"
    assert MK.yahoo_ticker("DE", "AIR.PA") == "AIR.DE"  # Airbus is in the DAX: use its Frankfurt listing
    assert MK.yahoo_ticker("CA", "BBD.B") == "BBD-B.TO"
    assert MK.yahoo_ticker("SG", "SGX: D05") == "D05.SI"
    assert MK.yahoo_ticker("ID", "IDX:\xa0BBCA") == "BBCA.JK"
    assert MK.yahoo_ticker("GB", "nan") is None


def test_hand_kept_lists_parse():
    for mk in ("TW", "MX", "SA", "ZA"):
        df = MK.members(mk)
        assert len(df) >= 30, mk
        assert df["ticker"].str.endswith(MK.MARKETS[mk]["suffix"]).all(), mk
        assert df["ticker"].is_unique


def test_public_view_has_what_the_page_needs():
    p = MK.public("JP")
    for k in ("code", "name", "currency", "tz", "hours", "view", "step", "scale", "flag", "live"):
        assert k in p
    assert "source" not in p
