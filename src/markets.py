"""The market registry: every stock market the app knows about, in one place.

Everything that used to say "US" or "IN" (World View, downloads, search, currencies, placement on the globe) reads from MARKETS.
Each entry says where its index members come from (a Wikipedia index page, or a hand-kept list of the largest companies
when no clean table exists), the Yahoo suffix, currency, time zone, trading hours, globe camera, benchmark index and FX pair.
"""
from __future__ import annotations

import re
from io import StringIO

import pandas as pd
import requests

HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) stock-research-student-project"}
WIKI = "https://en.wikipedia.org/wiki/"


def M(code, name, country, iso, suffix, currency, tz, hours, view, step, index, index_name, live, source, scale=1.0, flag="", alias=()):
    return {"code": code, "name": name, "country": country, "aliases": list(alias), "iso": iso, "suffix": suffix, "currency": currency,
            "tz": tz, "hours": hours, "view": view, "step": step, "scale": scale, "index": index, "index_name": index_name,
            "live": live, "source": source, "flag": flag, "file": f"{code.lower()}.csv"}


# live: [(yahoo symbol, label)] shown in the index strip. FX pairs are quoted as local currency per US dollar.
MARKETS: dict[str, dict] = {m["code"]: m for m in [
    M("US", "United States", "United States", "USA", "", "USD", "America/New_York", ("09:30", "16:00"), (37, -96, 1.1), 0.75,
      "^GSPC", "S&P 500 index", [("^GSPC", "S&P 500"), ("^IXIC", "NASDAQ"), ("^DJI", "DOW JONES"), ("^VIX", "VIX")], "sp500", 1.0, "🇺🇸"),
    M("IN", "India", "India", "IND", ".NS", "INR", "Asia/Kolkata", ("09:15", "15:30"), (21, 79, 0.75), 0.45,
      "^CRSLDX", "Nifty 500 index", [("^NSEI", "NIFTY 50"), ("^BSESN", "SENSEX"), ("^NSEBANK", "BANK NIFTY"), ("INR=X", "USD/INR")], "nifty500", 0.8, "🇮🇳"),
    M("CN", "China", "China", "CHN", ".SS", "CNY", "Asia/Shanghai", ("09:30", "15:00"), (33, 108, 0.9), 0.7,
      "000300.SS", "CSI 300 index", [("000300.SS", "CSI 300"), ("000001.SS", "SHANGHAI"), ("CNY=X", "USD/CNY")], ("wiki", "CSI_300_Index"), 0.8, "🇨🇳"),
    M("HK", "Hong Kong", "Hong Kong", "HKG", ".HK", "HKD", "Asia/Hong_Kong", ("09:30", "16:00"), (22.3, 114.2, 0.25), 0.1,
      "^HSI", "Hang Seng index", [("^HSI", "HANG SENG"), ("HKD=X", "USD/HKD")], ("wiki", "Hang_Seng_Index"), 0.6, "🇭🇰"),
    M("JP", "Japan", "Japan", "JPN", ".T", "JPY", "Asia/Tokyo", ("09:00", "15:30"), (36, 138, 0.6), 0.35,
      "^N225", "Nikkei 225 index", [("^N225", "NIKKEI 225"), ("JPY=X", "USD/JPY")], ("nikkei", "Nikkei_225"), 0.8, "🇯🇵"),
    M("KR", "South Korea", "South Korea", "KOR", ".KS", "KRW", "Asia/Seoul", ("09:00", "15:30"), (36, 128, 0.45), 0.25,
      "^KS11", "KOSPI index", [("^KS11", "KOSPI"), ("KRW=X", "USD/KRW")], ("wiki", "KOSPI_200"), 0.7, "🇰🇷", ("Korea",)),
    M("TW", "Taiwan", "Taiwan", "TWN", ".TW", "TWD", "Asia/Taipei", ("09:00", "13:30"), (23.7, 121, 0.35), 0.15,
      "^TWII", "TAIEX index", [("^TWII", "TAIEX"), ("TWD=X", "USD/TWD")], ("list", "TW"), 0.7, "🇹🇼"),
    M("GB", "United Kingdom", "United Kingdom", "GBR", ".L", "GBP", "Europe/London", ("08:00", "16:30"), (54, -2.5, 0.5), 0.3,
      "^FTSE", "FTSE 100 index", [("^FTSE", "FTSE 100"), ("GBP=X", "USD/GBP")], ("wiki", "FTSE_100_Index"), 0.8, "🇬🇧"),
    M("DE", "Germany", "Germany", "DEU", ".DE", "EUR", "Europe/Berlin", ("09:00", "17:30"), (51, 10, 0.45), 0.3,
      "^GDAXI", "DAX index", [("^GDAXI", "DAX"), ("EUR=X", "USD/EUR")], ("wiki", "DAX"), 0.8, "🇩🇪"),
    M("FR", "France", "France", "FRA", ".PA", "EUR", "Europe/Paris", ("09:00", "17:30"), (46.5, 2.5, 0.5), 0.35,
      "^FCHI", "CAC 40 index", [("^FCHI", "CAC 40"), ("EUR=X", "USD/EUR")], ("wiki", "CAC_40"), 0.8, "🇫🇷"),
    M("NL", "Netherlands", "Netherlands", "NLD", ".AS", "EUR", "Europe/Amsterdam", ("09:00", "17:30"), (52.2, 5.3, 0.3), 0.12,
      "^AEX", "AEX index", [("^AEX", "AEX"), ("EUR=X", "USD/EUR")], ("wiki", "AEX_index"), 0.6, "🇳🇱"),
    M("CH", "Switzerland", "Switzerland", "CHE", ".SW", "CHF", "Europe/Zurich", ("09:00", "17:30"), (46.8, 8.2, 0.3), 0.12,
      "^SSMI", "SMI index", [("^SSMI", "SMI"), ("CHF=X", "USD/CHF")], ("wiki", "Swiss_Market_Index"), 0.6, "🇨🇭"),
    M("IT", "Italy", "Italy", "ITA", ".MI", "EUR", "Europe/Rome", ("09:00", "17:30"), (42.5, 12.5, 0.5), 0.3,
      "FTSEMIB.MI", "FTSE MIB index", [("FTSEMIB.MI", "FTSE MIB"), ("EUR=X", "USD/EUR")], ("wiki", "FTSE_MIB"), 0.7, "🇮🇹"),
    M("ES", "Spain", "Spain", "ESP", ".MC", "EUR", "Europe/Madrid", ("09:00", "17:30"), (40.2, -3.7, 0.5), 0.35,
      "^IBEX", "IBEX 35 index", [("^IBEX", "IBEX 35"), ("EUR=X", "USD/EUR")], ("wiki", "IBEX_35"), 0.7, "🇪🇸"),
    M("SE", "Sweden", "Sweden", "SWE", ".ST", "SEK", "Europe/Stockholm", ("09:00", "17:30"), (61, 15, 0.6), 0.4,
      "^OMX", "OMX Stockholm 30 index", [("^OMX", "OMXS30"), ("SEK=X", "USD/SEK")], ("wiki", "OMX_Stockholm_30"), 0.7, "🇸🇪"),
    M("CA", "Canada", "Canada", "CAN", ".TO", "CAD", "America/Toronto", ("09:30", "16:00"), (52, -95, 1.0), 0.9,
      "^GSPTSE", "S&P/TSX composite", [("^GSPTSE", "TSX"), ("CAD=X", "USD/CAD")], ("wiki", "S%26P/TSX_60"), 0.8, "🇨🇦"),
    M("BR", "Brazil", "Brazil", "BRA", ".SA", "BRL", "America/Sao_Paulo", ("10:00", "17:00"), (-12, -52, 0.95), 0.7,
      "^BVSP", "Ibovespa index", [("^BVSP", "IBOVESPA"), ("BRL=X", "USD/BRL")], ("wiki", "List_of_companies_listed_on_B3"), 0.7, "🇧🇷"),
    M("MX", "Mexico", "Mexico", "MEX", ".MX", "MXN", "America/Mexico_City", ("08:30", "15:00"), (23, -102, 0.7), 0.45,
      "^MXX", "S&P/BMV IPC index", [("^MXX", "IPC"), ("MXN=X", "USD/MXN")], ("list", "MX"), 0.7, "🇲🇽"),
    M("AU", "Australia", "Australia", "AUS", ".AX", "AUD", "Australia/Sydney", ("10:00", "16:00"), (-26, 134, 1.0), 0.8,
      "^AXJO", "S&P/ASX 200 index", [("^AXJO", "ASX 200"), ("AUD=X", "USD/AUD")], ("wiki", "S%26P/ASX_200"), 0.8, "🇦🇺"),
    M("SG", "Singapore", "Singapore", "SGP", ".SI", "SGD", "Asia/Singapore", ("09:00", "17:00"), (1.35, 103.8, 0.2), 0.05,
      "^STI", "Straits Times index", [("^STI", "STI"), ("SGD=X", "USD/SGD")], ("wiki", "Straits_Times_Index"), 0.5, "🇸🇬"),
    M("SA", "Saudi Arabia", "Saudi Arabia", "SAU", ".SR", "SAR", "Asia/Riyadh", ("10:00", "15:00"), (24, 45, 0.7), 0.5,
      "^TASI.SR", "Tadawul All Share index", [("^TASI.SR", "TASI"), ("SAR=X", "USD/SAR")], ("list", "SA"), 0.7, "🇸🇦"),
    M("ZA", "South Africa", "South Africa", "ZAF", ".JO", "ZAR", "Africa/Johannesburg", ("09:00", "17:00"), (-29, 25, 0.65), 0.45,
      "^J203.JO", "JSE All Share index", [("^J203.JO", "JSE ALSI"), ("ZAR=X", "USD/ZAR")], ("list", "ZA"), 0.7, "🇿🇦"),
    M("ID", "Indonesia", "Indonesia", "IDN", ".JK", "IDR", "Asia/Jakarta", ("09:00", "16:00"), (-3, 115, 0.85), 0.5,
      "^JKSE", "Jakarta Composite index", [("^JKSE", "JAKARTA"), ("IDR=X", "USD/IDR")], ("wiki", "LQ45"), 0.7, "🇮🇩"),
]}
MARKETS["US"]["file"], MARKETS["IN"]["file"] = "us_sp500.csv", "in_nifty500.csv"  # the original two lists
SUFFIX_TO_MARKET = {m["suffix"]: k for k, m in MARKETS.items() if m["suffix"]}
SUFFIX_TO_MARKET.update({".SZ": "CN", ".BO": "IN"})
CURRENCY_OF = {k: m["currency"] for k, m in MARKETS.items()}


def market_of(ticker: str) -> str:
    """Market code from the Yahoo suffix (AAPL -> US, 7203.T -> JP, 600519.SS -> CN). Unknown suffixes -> US."""
    t = ticker.upper()
    if t.startswith("^") or "=" in t:
        return next((k for k, m in MARKETS.items() if any(s == ticker for s, _ in m["live"]) or m["index"] == ticker), "US")
    if "." in t:
        return SUFFIX_TO_MARKET.get("." + t.rsplit(".", 1)[1], "US")
    return "US"


def home_countries(mk: str) -> set[str]:
    m = MARKETS[mk]
    return {m["country"], *m["aliases"]}


def public(mk: str | None = None) -> list[dict] | dict:
    """What the web page needs (no parser details)."""
    keys = ("code", "name", "country", "iso", "suffix", "currency", "tz", "hours", "view", "step", "scale", "index", "index_name", "live", "flag")
    out = [{k: m[k] for k in keys} for m in MARKETS.values()]
    return out if mk is None else next(o for o in out if o["code"] == mk)


# ------------------------------------------------------------------ hand-kept lists (no clean index table online)
# The largest listed companies of each market by market value. Tickers Yahoo does not know are dropped at download time.
LISTS = {
    "TW": "2330 TSMC|2317 Hon Hai Precision|2454 MediaTek|2308 Delta Electronics|2382 Quanta Computer|2881 Fubon Financial|2882 Cathay Financial|"
          "2412 Chunghwa Telecom|2891 CTBC Financial|3711 ASE Technology|2303 United Microelectronics|2886 Mega Financial|1216 Uni-President|"
          "2884 E.Sun Financial|2357 Asustek|3008 Largan Precision|2002 China Steel|1301 Formosa Plastics|1303 Nan Ya Plastics|2892 First Financial|"
          "5880 Taiwan Cooperative Financial|2885 Yuanta Financial|2603 Evergreen Marine|2207 Hotai Motor|3034 Novatek|2379 Realtek|2345 Accton|"
          "3231 Wistron|2395 Advantech|4938 Pegatron|2912 President Chain Store|1326 Formosa Chemicals|6505 Formosa Petrochemical|2880 Hua Nan Financial|"
          "3045 Taiwan Mobile|4904 Far EasTone|2301 Lite-On|2327 Yageo|3037 Unimicron|2615 Wan Hai Lines|2609 Yang Ming Marine|1101 Taiwan Cement|"
          "5871 Chailease|3661 Alchip|6669 Wiwynn|2376 Gigabyte|3017 Asia Vital Components|2383 Elite Material|2890 SinoPac Financial|5876 Shanghai Commercial Bank",
    "MX": "WALMEX Walmart de Mexico|AMXB America Movil|GFNORTEO Grupo Financiero Banorte|FEMSAUBD FEMSA|GMEXICOB Grupo Mexico|CEMEXCPO Cemex|"
          "BIMBOA Grupo Bimbo|GAPB Grupo Aeroportuario del Pacifico|ASURB Grupo Aeroportuario del Sureste|OMAB Grupo Aeroportuario Centro Norte|"
          "KOFUBL Coca-Cola FEMSA|AC Arca Continental|GRUMAB Gruma|TLEVISACPO Televisa|PE&OLES Penoles|ORBIA Orbia|KIMBERA Kimberly-Clark de Mexico|"
          "GCARSOA1 Grupo Carso|ALSEA Alsea|LIVEPOLC-1 Liverpool|CHDRAUIB Chedraui|BBAJIOO Banco del Bajio|GFINBURO Grupo Financiero Inbursa|"
          "RA Regional|Q Qualitas|LABB Genomma Lab|MEGACPO Megacable|GENTERA Gentera|VESTA Vesta|PINFRA Pinfra|ALFAA Alfa|CUERVO Becle|BOLSAA Bolsa Mexicana|GCC GCC",
    "SA": "2222 Saudi Aramco|1120 Al Rajhi Bank|1180 Saudi National Bank|2010 SABIC|7010 Saudi Telecom|1150 Alinma Bank|1010 Riyad Bank|1060 Saudi Awwal Bank|"
          "1140 Bank Albilad|1050 Banque Saudi Fransi|2082 ACWA Power|1211 Maaden|5110 Saudi Electricity|2280 Almarai|4013 Dr Sulaiman Al Habib|"
          "2020 SABIC Agri-Nutrients|1111 Saudi Tadawul Group|7020 Mobily|4190 Jarir Marketing|2050 Savola|2310 Sipchem|4280 Kingdom Holding|"
          "8210 Bupa Arabia|4002 Mouwasat|2350 Saudi Kayan|2290 Yanbu National Petrochemical|1030 Saudi Investment Bank|4300 Dar Al Arkan|4003 United Electronics|"
          "1080 Arab National Bank|2380 Petro Rabigh|4263 SAL Saudi Logistics|1810 Seera|4164 Nahdi Medical",
    "ZA": "NPN Naspers|PRX Prosus|FSR FirstRand|SBK Standard Bank|CFR Richemont|BTI British American Tobacco|AGL Anglo American|GFI Gold Fields|"
          "ANG AngloGold Ashanti|MTN MTN Group|VOD Vodacom|CPI Capitec|ABG Absa|NED Nedbank|SOL Sasol|SHP Shoprite|BHG BHP Group|GLN Glencore|"
          "IMP Impala Platinum|AMS Valterra Platinum|SSW Sibanye Stillwater|HAR Harmony Gold|BID Bid Corporation|BVT Bidvest|CLS Clicks|REM Remgro|"
          "SLM Sanlam|OMU Old Mutual|DSY Discovery|MNP Mondi|INL Investec|NRP NEPI Rockcastle|GRT Growthpoint|APN Aspen Pharmacare|WHL Woolworths|"
          "MRP Mr Price|EXX Exxaro|KIO Kumba Iron Ore|NPH Northam Platinum|ANH Anheuser-Busch InBev|PPH Pepkor|OUT OUTsurance",
}


# ------------------------------------------------------------------ fetching index members
def _get(page: str) -> str:
    r = requests.get(WIKI + page, headers=HEADERS, timeout=30)
    r.raise_for_status()
    return r.text


def _pick(tabs: list[pd.DataFrame], keys=("ticker", "symbol", "code")) -> tuple[pd.DataFrame, str]:
    best = None
    for t in tabs:
        t.columns = [" ".join(map(str, c)) if isinstance(c, tuple) else str(c) for c in t.columns]
        col = next((c for c in t.columns if any(k in c.lower() for k in keys) and "isin" not in c.lower()), None)
        if col and len(t) >= 10 and (best is None or len(t) > len(best[0])):
            best = (t, col)
    if best is None:
        raise RuntimeError("no constituent table found")
    return best


def _col(t: pd.DataFrame, words) -> str | None:
    return next((c for c in t.columns if any(w in c.lower() for w in words)), None)


def yahoo_ticker(mk: str, raw: str) -> str | None:
    """Turn a ticker as written on an index page into Yahoo's form for that market."""
    s = str(raw).replace("\xa0", " ").strip()
    if not s or s.lower() == "nan":
        return None
    s = re.sub(r"\[.*?\]", "", s).strip()
    if ":" in s:
        exch, s = [p.strip() for p in s.split(":", 1)]
    else:
        exch = ""
    s = s.split()[0] if s else s
    if mk == "CN":
        code = re.sub(r"\D", "", s).zfill(6)
        return code + (".SZ" if "SZ" in exch.upper() or code.startswith(("0", "3")) else ".SS")
    if mk == "HK":
        return re.sub(r"\D", "", s).zfill(4) + ".HK"
    if mk == "KR":
        return re.sub(r"\D", "", s.split(".")[0]).zfill(6) + ".KS"
    if mk in ("JP", "TW", "SA"):
        return re.sub(r"\D", "", s) + MARKETS[mk]["suffix"]
    base = s.split(".")[0] if re.search(r"\.[A-Z]{1,3}$", s) and mk in ("DE", "FR", "NL", "IT", "ES", "SE") else s
    base = base.replace(".", "-")  # BT.A -> BT-A, BBD.B -> BBD-B
    return base + MARKETS[mk]["suffix"]


def members(mk: str) -> pd.DataFrame:
    """Index members as ticker, symbol, name, sector, industry, market."""
    kind, arg = MARKETS[mk]["source"]
    if kind == "list":
        rows = []
        for item in LISTS[arg].split("|"):
            sym, name = item.strip().split(" ", 1)
            rows.append({"ticker": yahoo_ticker(mk, sym), "symbol": sym, "name": name, "sector": ""})
        df = pd.DataFrame(rows)
    elif kind == "nikkei":
        text = re.sub(r"<[^>]+>", "", _get(arg))
        rows = re.findall(r"\n\s*([^\n()]{2,80}?)\s*\(TYO:\s*(\d{4})\)", text)
        df = pd.DataFrame([{"ticker": f"{c}.T", "symbol": c, "name": n.strip(" *"), "sector": ""} for n, c in rows])
    else:
        t, col = _pick(pd.read_html(StringIO(_get(arg)), flavor="lxml"))
        name = _col(t, ("company", "name", "security"))
        sector = _col(t, ("sector", "industry", "segment", "sub-index"))
        t = t[t[col].notna()]
        df = pd.DataFrame({"ticker": [yahoo_ticker(mk, v) for v in t[col]], "symbol": t[col].astype(str).str.replace("\xa0", " ").str.split(":").str[-1].str.strip(),
                           "name": t[name].astype(str) if name else t[col].astype(str), "sector": t[sector].astype(str) if sector else ""})
    df = df[df["ticker"].notna()].drop_duplicates("ticker")
    df["sector"] = df["sector"].replace({"nan": ""})
    df["industry"] = df["sector"]
    df["market"] = mk
    return df[["ticker", "symbol", "name", "sector", "industry", "market"]].reset_index(drop=True)
