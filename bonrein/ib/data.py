"""Shared data layer for every IB tool.

Wraps Yahoo Finance (yfinance, no API key) and the app's saved price files, with a SQLite cache:
a fresh copy is used while it is young, a stale copy is used when Yahoo is unreachable, and None is returned when
nothing is available, so the page can ask for manual input instead of crashing.
"""
from __future__ import annotations

import json
import logging
import os
import pickle
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Callable

import numpy as np
import pandas as pd

from . import sample
from .fmt import currency_of

ROOT = Path(__file__).resolve().parents[2]
DB_PATH = Path(os.environ.get("BONREIN_DB", ROOT / "data" / "bonrein.db"))
PRICES = ROOT / "data" / "prices"
UNIVERSE = ROOT / "data" / "universe"
META = ROOT / "data" / "meta.json"
log = logging.getLogger("bonrein")

_STATE = {"offline": os.environ.get("BONREIN_OFFLINE") == "1"}
_LOCK = threading.Lock()


def set_offline(on: bool) -> None:
    """Offline / demo mode: never call Yahoo, use only cached data and demo companies."""
    _STATE["offline"] = bool(on)


def is_offline() -> bool:
    return _STATE["offline"]


# ------------------------------------------------------------------ SQLite cache
def connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH, timeout=30, check_same_thread=False)
    con.execute("CREATE TABLE IF NOT EXISTS cache (key TEXT PRIMARY KEY, ts REAL, value BLOB)")
    return con


def cache_get(key: str) -> tuple[Any, float] | None:
    """(value, saved-at unix time) or None."""
    try:
        with connect() as con:
            row = con.execute("SELECT value, ts FROM cache WHERE key=?", (key,)).fetchone()
        return (pickle.loads(row[0]), row[1]) if row else None
    except Exception as e:  # a corrupt row should never break a page
        log.warning("cache read %s: %s", key, e)
        return None


def cache_set(key: str, value: Any) -> None:
    try:
        with _LOCK, connect() as con:
            con.execute("INSERT OR REPLACE INTO cache VALUES (?,?,?)", (key, time.time(), pickle.dumps(value)))
    except Exception as e:
        log.warning("cache write %s: %s", key, e)


def _empty(v: Any) -> bool:
    if v is None:
        return True
    if isinstance(v, (pd.DataFrame, pd.Series)):
        return v.empty
    if isinstance(v, (dict, list)):
        return len(v) == 0
    return False


def cached(key: str, ttl: float, fetch: Callable[[], Any]) -> Any:
    """Return a cached value younger than ttl seconds, else fetch and save it.
    If fetching fails or returns nothing, fall back to the last saved copy (however old), else None."""
    hit = cache_get(key)
    if hit and time.time() - hit[1] < ttl:
        return hit[0]
    if not is_offline():
        try:
            v = fetch()
            if not _empty(v):
                cache_set(key, v)
                return v
        except Exception as e:
            log.warning("fetch %s failed: %s", key, e)
    return hit[0] if hit else None


def cache_age(key: str) -> float | None:
    hit = cache_get(key)
    return time.time() - hit[1] if hit else None


# ------------------------------------------------------------------ tickers
def normalize(ticker: str) -> str:
    return (ticker or "").strip().upper()


_UNI: dict = {}


def _universe() -> pd.DataFrame:
    """Every market's company list (data/universe/*.csv: S&P 500, Nifty 500, Nikkei 225, FTSE 100...), read once per file change."""
    files = sorted(UNIVERSE.glob("*.csv")) if UNIVERSE.exists() else []
    key = tuple((p.name, p.stat().st_mtime) for p in files)
    if _UNI.get("key") != key:
        frames = [pd.read_csv(p, dtype={"ticker": str, "symbol": str}) for p in files]
        _UNI["df"] = (pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=["ticker", "symbol", "name", "sector", "industry", "market"])).fillna("")
        _UNI["key"] = key
    return _UNI["df"]


_META_CACHE: dict = {}


def meta() -> dict:
    """The app's saved company details (market cap, sector, industry, multiples) for ~1,000 companies."""
    if not _META_CACHE and META.exists():
        try:
            _META_CACHE.update(json.loads(META.read_text(encoding="utf-8")))
        except Exception:
            pass
    return _META_CACHE


def search(q: str, limit: int = 12) -> list[dict]:
    """Find tickers by symbol or name: the saved market lists (23 markets) first, then Yahoo search."""
    q = (q or "").strip()
    if not q:
        return []
    out, seen = [], set()
    for t in sample.DEMO_TICKERS:
        if q.upper() in t:
            out.append({"ticker": t, "name": sample.info(t)["longName"], "exchange": "DEMO"})
            seen.add(t)
    u = _universe()
    if not u.empty:
        ql = q.lower()
        m = u[u["ticker"].str.lower().str.startswith(ql) | u["symbol"].astype(str).str.lower().str.startswith(ql) | u["name"].str.lower().str.contains(ql, regex=False)]
        m = m.assign(_exact=(m["symbol"].astype(str).str.lower() == ql)).sort_values("_exact", ascending=False)
        for r in m.head(limit).itertuples():
            if r.ticker not in seen:
                out.append({"ticker": r.ticker, "name": r.name, "exchange": "NSE" if r.ticker.endswith(".NS") else (r.market or "US")})
                seen.add(r.ticker)
    if len(out) < limit and not is_offline():
        def fetch():
            import yfinance as yf
            return [{"ticker": x.get("symbol"), "name": x.get("longname") or x.get("shortname") or x.get("symbol"), "exchange": x.get("exchange", "")}
                    for x in yf.Search(q, max_results=10, news_count=0).quotes if x.get("symbol")]
        for x in cached(f"search:{q.lower()}", 7 * 86400, fetch) or []:
            if x["ticker"] not in seen:
                out.append(x)
                seen.add(x["ticker"])
    return out[:limit]


def validate(ticker: str) -> bool:
    """True if the ticker has price data (live or cached)."""
    px = price_history(ticker, "1y")
    return px is not None and not px.empty


# ------------------------------------------------------------------ prices
PERIOD_DAYS = {"1mo": 31, "3mo": 92, "6mo": 183, "1y": 366, "2y": 731, "5y": 1827, "10y": 3653, "ytd": None, "max": None}


def _trim(df: pd.DataFrame, period: str) -> pd.DataFrame:
    if df is None or df.empty or period == "max":
        return df
    end = df.index[-1]
    if period == "ytd":
        return df[df.index >= pd.Timestamp(end.year, 1, 1)]
    days = PERIOD_DAYS.get(period)
    return df[df.index >= end - pd.Timedelta(days=days)] if days else df


def price_history(ticker: str, period: str = "max") -> pd.DataFrame | None:
    """Daily OHLCV, adjusted for splits and dividends. Uses the app's saved files when present (fast, offline)."""
    t = normalize(ticker)
    if not t:
        return None
    if sample.is_demo(t):
        return _trim(sample.prices(t), period)
    local = PRICES / f"{t.replace('^', 'IDX_')}.parquet"
    if local.exists():
        try:
            df = pd.read_parquet(local).dropna(subset=["Close"])
            df.index = pd.to_datetime(df.index).tz_localize(None) if getattr(df.index, "tz", None) else pd.to_datetime(df.index)
            if not df.empty and (pd.Timestamp.now() - df.index[-1]).days < 5:
                return _trim(df[["Open", "High", "Low", "Close", "Volume"]], period)
        except Exception as e:
            log.warning("local prices %s: %s", t, e)

    def fetch():
        import yfinance as yf
        df = yf.Ticker(t).history(period="max", auto_adjust=True)
        if df is None or df.empty:
            return None
        df.index = pd.to_datetime(df.index).tz_localize(None)
        return df[["Open", "High", "Low", "Close", "Volume"]].dropna(subset=["Close"])
    df = cached(f"px:{t}", 6 * 3600, fetch)
    if (df is None or df.empty) and local.exists():  # stale local file beats nothing
        df = pd.read_parquet(local).dropna(subset=["Close"])[["Open", "High", "Low", "Close", "Volume"]]
    return _trim(df, period) if df is not None else None


def close_prices(tickers: list[str], period: str = "5y") -> pd.DataFrame:
    """Closing prices for several tickers side by side (dates aligned, gaps forward-filled up to 5 days)."""
    cols = {}
    for t in tickers:
        df = price_history(t, period)
        if df is not None and not df.empty:
            cols[normalize(t)] = df["Close"]
    if not cols:
        return pd.DataFrame()
    return pd.DataFrame(cols).sort_index().ffill(limit=5).dropna(how="all")


# ------------------------------------------------------------------ company info
def info(ticker: str) -> dict:
    """Yahoo's company profile (name, sector, market cap, multiples...). Missing fields are simply absent."""
    t = normalize(ticker)
    if sample.is_demo(t):
        return sample.info(t)

    def fetch():
        import yfinance as yf
        d = yf.Ticker(t).info or {}
        return d if len(d) > 3 else None
    d = dict(cached(f"info:{t}", 6 * 3600, fetch) or {})
    m = meta().get(t, {})
    for k, v in m.items():  # the app's saved details fill gaps when Yahoo is unreachable
        d.setdefault(k, v)
    d.setdefault("symbol", t)
    d.setdefault("currency", currency_of(t))
    return d


def quote(ticker: str) -> dict:
    """Latest price, change and day range. Falls back to the last close in the price history."""
    t = normalize(ticker)
    if sample.is_demo(t):
        i = sample.info(t)
        return {"price": i["currentPrice"], "prev": i["previousClose"], "change": i["currentPrice"] / i["previousClose"] - 1, "time": None, "live": False}

    def fetch():
        import yfinance as yf
        fi = yf.Ticker(t).fast_info
        p, prev = fi.get("lastPrice"), fi.get("previousClose")
        return {"price": float(p), "prev": float(prev) if prev else None, "day_high": fi.get("dayHigh"), "day_low": fi.get("dayLow"),
                "volume": fi.get("lastVolume"), "time": time.time(), "live": True} if p else None
    q = cached(f"quote:{t}", 60, fetch)
    if q:
        q = dict(q)
        q["change"] = q["price"] / q["prev"] - 1 if q.get("prev") else None
        return q
    px = price_history(t, "1mo")
    if px is not None and len(px) >= 2:
        return {"price": float(px["Close"].iloc[-1]), "prev": float(px["Close"].iloc[-2]), "change": float(px["Close"].iloc[-1] / px["Close"].iloc[-2] - 1),
                "time": None, "live": False}
    return {"price": None, "prev": None, "change": None, "live": False}


def currency(ticker: str) -> str:
    t = normalize(ticker)
    if t.endswith((".NS", ".BO")):
        return "INR"
    return currency_of(t, (info(t) or {}).get("currency") if not t.startswith("^") else None)


# ------------------------------------------------------------------ statements
def statements(ticker: str, freq: str = "annual") -> dict[str, pd.DataFrame]:
    """{'income', 'balance', 'cashflow'}: rows = Yahoo line items, columns = period end dates, oldest first.
    Empty DataFrames when not available."""
    t = normalize(ticker)
    if sample.is_demo(t):
        raw = sample.statements(t, freq)
    else:
        def fetch():
            import yfinance as yf
            tk = yf.Ticker(t)
            q = freq == "quarterly"
            d = {"income": tk.quarterly_income_stmt if q else tk.income_stmt,
                 "balance": tk.quarterly_balance_sheet if q else tk.balance_sheet,
                 "cashflow": tk.quarterly_cashflow if q else tk.cashflow}
            return d if any(v is not None and not v.empty for v in d.values()) else None
        raw = cached(f"stmt:{freq}:{t}", 24 * 3600, fetch) or {}
    out = {}
    for k in ("income", "balance", "cashflow"):
        df = raw.get(k)
        if df is None or df.empty:
            out[k] = pd.DataFrame()
            continue
        df = df.copy()
        df.columns = pd.to_datetime(df.columns)
        df = df.loc[:, df.notna().sum() > 2].sort_index(axis=1)  # drop near-empty periods, oldest first
        out[k] = df.apply(pd.to_numeric, errors="coerce")
    return out


STANDARD = {  # standard name -> (statement, Yahoo row names to try in order)
    "revenue": ("income", ["Total Revenue", "Operating Revenue"]),
    "cogs": ("income", ["Cost Of Revenue", "Reconciled Cost Of Revenue"]),
    "gross_profit": ("income", ["Gross Profit"]),
    "sga": ("income", ["Selling General And Administration"]),
    "rnd": ("income", ["Research And Development"]),
    "ebitda": ("income", ["EBITDA", "Normalized EBITDA"]),
    "da": ("income", ["Reconciled Depreciation", "Depreciation And Amortization In Income Statement", "Depreciation Income Statement"]),
    "ebit": ("income", ["EBIT", "Operating Income"]),
    "operating_income": ("income", ["Operating Income", "EBIT"]),
    "interest_expense": ("income", ["Interest Expense", "Interest Expense Non Operating"]),
    "pretax_income": ("income", ["Pretax Income"]),
    "tax": ("income", ["Tax Provision"]),
    "net_income": ("income", ["Net Income Common Stockholders", "Net Income", "Net Income From Continuing Operation Net Minority Interest"]),
    "eps": ("income", ["Diluted EPS", "Basic EPS"]),
    "shares_avg": ("income", ["Diluted Average Shares", "Basic Average Shares"]),
    "tax_rate": ("income", ["Tax Rate For Calcs"]),
    "total_assets": ("balance", ["Total Assets"]),
    "current_assets": ("balance", ["Current Assets"]),
    "cash": ("balance", ["Cash And Cash Equivalents", "Cash Cash Equivalents And Short Term Investments", "Cash Financial"]),
    "cash_sti": ("balance", ["Cash Cash Equivalents And Short Term Investments", "Cash And Cash Equivalents"]),
    "receivables": ("balance", ["Accounts Receivable", "Receivables"]),
    "inventory": ("balance", ["Inventory"]),
    "ppe": ("balance", ["Net PPE"]),
    "goodwill": ("balance", ["Goodwill And Other Intangible Assets", "Goodwill"]),
    "current_liabilities": ("balance", ["Current Liabilities"]),
    "payables": ("balance", ["Accounts Payable", "Payables"]),
    "total_debt": ("balance", ["Total Debt"]),
    "long_term_debt": ("balance", ["Long Term Debt", "Long Term Debt And Capital Lease Obligation"]),
    "total_liabilities": ("balance", ["Total Liabilities Net Minority Interest"]),
    "equity": ("balance", ["Stockholders Equity", "Common Stock Equity"]),
    "retained_earnings": ("balance", ["Retained Earnings"]),
    "shares": ("balance", ["Ordinary Shares Number", "Share Issued"]),
    "invested_capital": ("balance", ["Invested Capital"]),
    "cfo": ("cashflow", ["Operating Cash Flow"]),
    "capex": ("cashflow", ["Capital Expenditure", "Purchase Of PPE"]),
    "fcf": ("cashflow", ["Free Cash Flow"]),
    "da_cf": ("cashflow", ["Depreciation And Amortization", "Depreciation Amortization Depletion"]),
    "change_nwc": ("cashflow", ["Change In Working Capital"]),
    "dividends_paid": ("cashflow", ["Cash Dividends Paid", "Common Stock Dividend Paid"]),
    "buybacks": ("cashflow", ["Repurchase Of Capital Stock"]),
}


def fundamentals(ticker: str, freq: str = "annual") -> pd.DataFrame:
    """Standardised financials: rows = standard names (revenue, ebitda, net_income, total_debt...), columns = periods (oldest first).
    Fills gaps the usual way: EBITDA = EBIT + D&A, gross profit = revenue - COGS, FCF = CFO - capex; capex and
    dividends are made positive (cash spent)."""
    st = statements(ticker, freq)
    cols = sorted(set().union(*[set(df.columns) for df in st.values() if not df.empty])) if any(not d.empty for d in st.values()) else []
    out = pd.DataFrame(index=list(STANDARD), columns=cols, dtype=float)
    for name, (stmt, rows) in STANDARD.items():
        df = st.get(stmt)
        if df is None or df.empty:
            continue
        s = pd.Series(np.nan, index=cols)
        for r in rows:
            if r in df.index:
                s = s.fillna(df.loc[r].reindex(cols))
        out.loc[name] = s.values
    return _fill(out)


def _norm_label(s: str) -> str:
    return "".join(ch for ch in str(s).lower() if ch.isalnum())


_ALIASES = {  # extra labels people use in their own spreadsheets
    "revenue": ["sales", "net sales", "turnover", "revenue from operations", "total income"],
    "cogs": ["cost of goods sold", "cost of sales"], "ebit": ["operating profit"], "da": ["depreciation", "depreciation and amortisation", "d&a"],
    "interest_expense": ["interest", "finance costs", "finance cost"], "pretax_income": ["profit before tax", "pbt", "ebt"],
    "net_income": ["profit after tax", "pat", "net profit"], "total_debt": ["debt", "borrowings", "total borrowings"],
    "equity": ["shareholders equity", "total equity", "net worth"], "cash": ["cash and equivalents", "cash & equivalents"],
    "receivables": ["debtors", "trade receivables"], "payables": ["creditors", "trade payables"], "inventory": ["inventories", "stock"],
    "cfo": ["cash from operations", "operating cash flow", "cash flow from operations"], "capex": ["capital expenditure", "purchase of fixed assets"],
    "shares": ["shares outstanding", "number of shares"],
}


def fundamentals_from_table(df: pd.DataFrame) -> pd.DataFrame:
    """Standardise a user's own table (first column = line item, other columns = periods, oldest or newest first).
    Labels can be standard names (revenue), Yahoo names (Total Revenue) or common ones (Net Sales, PAT, Borrowings)."""
    df = df.copy()
    df = df.set_index(df.columns[0])
    df.index = [_norm_label(i) for i in df.index]
    df = df.apply(lambda c: pd.to_numeric(c.astype(str).str.replace(r"[,₹$\s]", "", regex=True).str.replace(r"^\((.*)\)$", r"-\1", regex=True),
                                          errors="coerce"))
    df = df.loc[:, df.notna().any()]
    cols = list(df.columns)
    try:
        order = sorted(cols, key=lambda c: pd.to_datetime(str(c), errors="raise", format="mixed"))
    except Exception:
        order = cols
    df = df[order]
    out = pd.DataFrame(index=list(STANDARD), columns=order, dtype=float)
    for name, (_, rows) in STANDARD.items():
        for lab in [name, name.replace("_", " ")] + rows + _ALIASES.get(name, []):
            k = _norm_label(lab)
            if k in df.index:
                row = df.loc[k]
                row = row.iloc[0] if isinstance(row, pd.DataFrame) else row
                out.loc[name] = out.loc[name].fillna(row)
    return _fill(out)


def _fill(f: pd.DataFrame) -> pd.DataFrame:
    """Derive missing standard items from the ones present."""
    if f.shape[1] == 0:
        return f.drop(index=["da_cf"], errors="ignore")
    f.loc["da"] = f.loc["da"].fillna(f.loc["da_cf"])
    f.loc["capex"] = f.loc["capex"].abs()
    f.loc["dividends_paid"] = f.loc["dividends_paid"].abs()
    f.loc["buybacks"] = f.loc["buybacks"].abs()
    f.loc["interest_expense"] = f.loc["interest_expense"].abs()
    f.loc["gross_profit"] = f.loc["gross_profit"].fillna(f.loc["revenue"] - f.loc["cogs"])
    f.loc["ebitda"] = f.loc["ebitda"].fillna(f.loc["ebit"] + f.loc["da"])
    f.loc["fcf"] = f.loc["fcf"].fillna(f.loc["cfo"] - f.loc["capex"])
    f.loc["total_debt"] = f.loc["total_debt"].fillna(f.loc["long_term_debt"])
    f.loc["ebit"] = f.loc["ebit"].fillna(f.loc["ebitda"] - f.loc["da"])
    f.loc["operating_income"] = f.loc["operating_income"].fillna(f.loc["ebit"])
    f = f.drop(index=["da_cf"])
    return f.dropna(axis=1, how="all")


def dividend_yield(i: dict, price: float | None) -> float | None:
    """Dividend yield as a decimal (0.0083 = 0.83%). Yahoo's dividendYield is in percent (AVGO 0.83 means 0.83%);
    dividing only values above 1 had shown every yield under 1% as 100x too big (AVGO 83%). The annual dividend
    divided by the price needs no unit guess, so it comes first."""
    rate = i.get("dividendRate")
    if rate is not None and rate >= 0 and price:
        return rate / price
    if i.get("dividendYield") is not None:
        return i["dividendYield"] / 100
    return i.get("trailingAnnualDividendYield")


def latest(f: pd.DataFrame, item: str) -> float | None:
    """Most recent non-missing value of a standard item."""
    if f is None or f.empty or item not in f.index:
        return None
    s = f.loc[item].dropna()
    return float(s.iloc[-1]) if len(s) else None


def ttm(ticker: str, item: str) -> float | None:
    """Trailing twelve months: sum of the last 4 quarters for flow items (revenue, EBITDA, net income...)."""
    q = fundamentals(ticker, "quarterly")
    if q.empty or item not in q.index:
        return None
    s = q.loc[item].dropna()
    return float(s.iloc[-4:].sum()) if len(s) >= 4 else None


def snapshot(ticker: str) -> dict:
    """Key numbers for one company in one dict, from Yahoo's profile with the statements as fallback.
    Every value may be None. Used by tearsheet, comps, DCF prefill, football field and the pitch book."""
    t = normalize(ticker)
    i = info(t)
    f = fundamentals(t)
    q = quote(t)
    cur = currency(t)
    price = q.get("price") or i.get("currentPrice") or i.get("regularMarketPrice") or i.get("previousClose")
    shares = i.get("sharesOutstanding") or i.get("impliedSharesOutstanding") or latest(f, "shares")
    mcap = (price * shares) if (price and shares) else i.get("marketCap")
    debt = i.get("totalDebt") if i.get("totalDebt") is not None else latest(f, "total_debt")
    cash = i.get("totalCash") if i.get("totalCash") is not None else latest(f, "cash_sti")
    ev = (mcap + (debt or 0) - (cash or 0)) if mcap else i.get("enterpriseValue")
    revenue = i.get("totalRevenue") or ttm(t, "revenue") or latest(f, "revenue")
    ebitda = i.get("ebitda") or ttm(t, "ebitda") or latest(f, "ebitda")
    ni = i.get("netIncomeToCommon") or ttm(t, "net_income") or latest(f, "net_income")
    equity = latest(f, "equity")
    rev_s = f.loc["revenue"].dropna() if "revenue" in f.index else pd.Series(dtype=float)
    ni_s = f.loc["net_income"].dropna() if "net_income" in f.index else pd.Series(dtype=float)
    growth = i.get("revenueGrowth")
    if growth is None and len(rev_s) >= 2 and rev_s.iloc[-2] > 0:
        growth = rev_s.iloc[-1] / rev_s.iloc[-2] - 1
    eps_growth = i.get("earningsGrowth")
    if eps_growth is None and len(ni_s) >= 2 and ni_s.iloc[-2] > 0:
        eps_growth = ni_s.iloc[-1] / ni_s.iloc[-2] - 1
    eps = i.get("trailingEps") or ((ni / shares) if ni and shares else None)
    pe = i.get("trailingPE") or ((price / eps) if price and eps and eps > 0 else None)
    from .core import safe_div
    dy = dividend_yield(i, price)
    return {
        "ticker": t, "name": i.get("longName") or i.get("shortName") or t, "currency": cur,
        "sector": i.get("sector"), "industry": i.get("industry"), "country": i.get("country"), "exchange": i.get("exchange"),
        "description": i.get("longBusinessSummary"), "website": i.get("website"), "employees": i.get("fullTimeEmployees"),
        "price": price, "change": q.get("change"), "live": q.get("live"), "shares": shares, "market_cap": mcap,
        "total_debt": debt, "cash": cash, "net_debt": (debt or 0) - (cash or 0) if (debt is not None or cash is not None) else None,
        "enterprise_value": ev, "revenue": revenue, "ebitda": ebitda, "net_income": ni, "eps": eps, "book_value": equity,
        "revenue_growth": growth, "earnings_growth": eps_growth,
        "gross_margin": i.get("grossMargins") or safe_div(latest(f, "gross_profit"), latest(f, "revenue")),
        "ebitda_margin": i.get("ebitdaMargins") or safe_div(ebitda, revenue),
        "operating_margin": i.get("operatingMargins") or safe_div(latest(f, "ebit"), latest(f, "revenue")),
        "net_margin": i.get("profitMargins") or safe_div(ni, revenue),
        "roe": i.get("returnOnEquity") or safe_div(ni, equity), "roa": i.get("returnOnAssets") or safe_div(ni, latest(f, "total_assets")),
        "pe": pe, "forward_pe": i.get("forwardPE"), "pb": i.get("priceToBook") or safe_div(mcap, equity),
        "ev_revenue": safe_div(ev, revenue), "ev_ebitda": safe_div(ev, ebitda) if (ebitda or 0) > 0 else None,
        "peg": (pe / (eps_growth * 100)) if pe and eps_growth and eps_growth > 0 else None,
        "dividend_yield": dy, "beta": i.get("beta"),
        "high_52w": i.get("fiftyTwoWeekHigh"), "low_52w": i.get("fiftyTwoWeekLow"),
        "volume": i.get("volume") or q.get("volume"), "avg_volume": i.get("averageVolume"),
        "target_mean": i.get("targetMeanPrice"), "target_low": i.get("targetLowPrice"), "target_high": i.get("targetHighPrice"),
        "recommendation": i.get("recommendationKey"),
    }


def apply_overrides(s: dict, manual: dict | None) -> dict:
    """Replace snapshot fields with numbers the user typed, then recompute what depends on them
    (market cap = price × shares; EV = market cap + debt − cash; multiples)."""
    from .core import safe_div
    given = {k: v for k, v in (manual or {}).items() if v not in (None, "")}
    if not given:
        return s
    s = dict(s)
    s.update(given)
    if ("price" in given or "shares" in given) and s.get("price") and s.get("shares") and "market_cap" not in given:
        s["market_cap"] = s["price"] * s["shares"]
    if "enterprise_value" not in given and s.get("market_cap") is not None:
        s["enterprise_value"] = s["market_cap"] + (s.get("total_debt") or 0) - (s.get("cash") or 0)
    s["net_debt"] = (s.get("total_debt") or 0) - (s.get("cash") or 0)
    if s.get("net_income") and s.get("shares") and "eps" not in given:
        s["eps"] = s["net_income"] / s["shares"]
    s["pe"] = safe_div(s.get("price"), s.get("eps")) if (s.get("eps") or 0) > 0 else None
    s["pb"] = safe_div(s.get("market_cap"), s.get("book_value"))
    s["ev_revenue"] = safe_div(s.get("enterprise_value"), s.get("revenue"))
    s["ev_ebitda"] = safe_div(s.get("enterprise_value"), s.get("ebitda")) if (s.get("ebitda") or 0) > 0 else None
    return s


# ------------------------------------------------------------------ other data
def news(ticker: str, limit: int = 15) -> list[dict]:
    """Recent headlines: {title, publisher, link, date}."""
    t = normalize(ticker)
    if sample.is_demo(t):
        return sample.news(t)

    def fetch():
        import yfinance as yf
        out = []
        for it in yf.Ticker(t).news or []:
            c = it.get("content", it)
            link = (c.get("canonicalUrl") or {}).get("url") or c.get("link") or ""
            out.append({"title": c.get("title"), "publisher": (c.get("provider") or {}).get("displayName") or c.get("publisher", ""),
                        "link": link, "date": (c.get("pubDate") or "")[:10]})
        return [x for x in out if x["title"]]
    return (cached(f"news:{t}", 1800, fetch) or [])[:limit]


def dividends(ticker: str) -> pd.Series:
    t = normalize(ticker)
    if sample.is_demo(t):
        idx = pd.date_range("2016-03-31", "2025-12-31", freq="QE")
        return pd.Series(np.linspace(0.12, 0.25, len(idx)), index=idx)

    def fetch():
        import yfinance as yf
        s = yf.Ticker(t).dividends
        if s is None or s.empty:
            return None
        s.index = pd.to_datetime(s.index).tz_localize(None)
        return s
    s = cached(f"div:{t}", 24 * 3600, fetch)
    return s if s is not None else pd.Series(dtype=float)


def yf_attr(ticker: str, attr: str, ttl: float = 24 * 3600) -> Any:
    """Any other yfinance Ticker attribute (calendar, earnings_dates, institutional_holders...), cached."""
    t = normalize(ticker)
    if sample.is_demo(t):
        return None

    def fetch():
        import yfinance as yf
        return getattr(yf.Ticker(t), attr)
    return cached(f"attr:{attr}:{t}", ttl, fetch)


def peers_for(ticker: str, n: int = 8) -> list[str]:
    """Same-industry companies from the saved S&P 500 / Nifty 500 details, closest in market value first;
    falls back to the same sector. Prefers the same country (US vs India)."""
    t = normalize(ticker)
    if sample.is_demo(t):
        return [x for x in sample.DEMO_TICKERS if x not in (t, "DEMOIN.NS")][:n]
    m = meta()
    i = info(t)
    ind, sec, cap = i.get("industry"), i.get("sector"), i.get("marketCap") or 0
    india = t.endswith((".NS", ".BO"))
    rows = [(k, v) for k, v in m.items() if k != t and k.endswith(".NS") == india]
    same = [(k, v) for k, v in rows if ind and v.get("industry") == ind]
    if len(same) < 3:
        same += [(k, v) for k, v in rows if sec and v.get("sector") == sec and (k, v) not in same]
    same.sort(key=lambda kv: abs(np.log(max(kv[1].get("marketCap") or 1, 1)) - np.log(max(cap, 1))))
    return [k for k, _ in same[:n]]
