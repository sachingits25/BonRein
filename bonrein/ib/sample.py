"""Synthetic demo companies so every tool works offline. All numbers are made up and labelled as such.

Tickers: DEMO (the target), DEMO-A ... DEMO-E (peers), DEMOIN.NS (an Indian demo company in ₹).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

DEMO_TICKERS = ["DEMO", "DEMO-A", "DEMO-B", "DEMO-C", "DEMO-D", "DEMO-E", "DEMOIN.NS"]
_PROFILE = {  # revenue (latest, in currency), growth, EBITDA margin, net margin, shares, price
    "DEMO": (10e9, 0.08, 0.24, 0.12, 500e6, 48.0),
    "DEMO-A": (14e9, 0.06, 0.22, 0.11, 700e6, 41.0),
    "DEMO-B": (6e9, 0.12, 0.28, 0.14, 300e6, 72.0),
    "DEMO-C": (22e9, 0.04, 0.18, 0.08, 1.1e9, 22.0),
    "DEMO-D": (3e9, 0.15, 0.30, 0.15, 150e6, 95.0),
    "DEMO-E": (9e9, 0.07, 0.20, 0.09, 420e6, 35.0),
    "DEMOIN.NS": (2.5e11, 0.11, 0.21, 0.10, 1.2e9, 1450.0),
}


def is_demo(ticker: str) -> bool:
    return (ticker or "").upper() in DEMO_TICKERS


def _rng(ticker: str) -> np.random.Generator:
    return np.random.default_rng(sum(map(ord, ticker.upper())))


def info(ticker: str) -> dict:
    t = ticker.upper()
    rev, g, em, nm, sh, px = _PROFILE[t]
    debt, cash = rev * 0.35, rev * 0.12
    mcap = sh * px
    ni = rev * nm
    return {
        "longName": f"{t} Sample Corp (demo data)", "shortName": f"{t} Sample", "symbol": t,
        "currency": "INR" if t.endswith(".NS") else "USD", "sector": "Industrials", "industry": "Specialty Industrial Machinery",
        "country": "India" if t.endswith(".NS") else "United States", "exchange": "DEMO",
        "longBusinessSummary": "A fictional company used to demonstrate the Bonrein IB Suite without internet. All figures are synthetic.",
        "marketCap": mcap, "enterpriseValue": mcap + debt - cash, "sharesOutstanding": sh, "currentPrice": px,
        "regularMarketPrice": px, "previousClose": px * 0.99, "fiftyTwoWeekHigh": px * 1.22, "fiftyTwoWeekLow": px * 0.78,
        "volume": 3_000_000, "averageVolume": 3_200_000, "beta": 1.05, "trailingPE": mcap / ni, "forwardPE": mcap / (ni * (1 + g)),
        "priceToBook": 3.1, "dividendYield": 1.8, "totalDebt": debt, "totalCash": cash, "totalRevenue": rev,
        "ebitda": rev * em, "grossMargins": 0.42, "ebitdaMargins": em, "operatingMargins": em - 0.05, "profitMargins": nm,
        "revenueGrowth": g, "earningsGrowth": g + 0.02, "returnOnEquity": 0.16, "returnOnAssets": 0.07,
        "targetMeanPrice": px * 1.12, "targetLowPrice": px * 0.9, "targetHighPrice": px * 1.35, "recommendationKey": "buy",
        "fullTimeEmployees": int(rev / 400_000), "city": "Springfield", "website": "https://example.com",
    }


def statements(ticker: str, freq: str = "annual") -> dict[str, pd.DataFrame]:
    """Income statement, balance sheet and cash flow with Yahoo row names, columns = period end dates (newest first)."""
    t = ticker.upper()
    rev0, g, em, nm, sh, _ = _PROFILE[t]
    r = _rng(t)
    n = 5 if freq == "annual" else 8
    step = pd.DateOffset(years=1) if freq == "annual" else pd.DateOffset(months=3)
    end = pd.Timestamp("2025-12-31")
    dates = [end - step * i for i in range(n)]
    scale = 1.0 if freq == "annual" else 0.25
    rev = np.array([rev0 * scale / (1 + (g if freq == "annual" else g / 4)) ** i * (1 + r.normal(0, 0.01)) for i in range(n)])
    cogs = rev * 0.58
    ebitda = rev * (em + r.normal(0, 0.005, n))
    da = rev * 0.045
    ebit = ebitda - da
    interest = rev * 0.012
    pretax = ebit - interest
    tax = pretax * 0.25
    ni = pretax - tax
    inc = pd.DataFrame({
        "Total Revenue": rev, "Cost Of Revenue": cogs, "Gross Profit": rev - cogs, "Selling General And Administration": rev - cogs - ebitda,
        "EBITDA": ebitda, "Reconciled Depreciation": da, "EBIT": ebit, "Operating Income": ebit, "Interest Expense": interest,
        "Pretax Income": pretax, "Tax Provision": tax, "Net Income": ni, "Net Income Common Stockholders": ni,
        "Diluted EPS": ni / sh, "Basic EPS": ni / sh, "Diluted Average Shares": np.full(n, sh), "Tax Rate For Calcs": np.full(n, 0.25),
    }, index=dates).T
    yr = rev / scale
    assets = yr * 1.1
    bal = pd.DataFrame({
        "Total Assets": assets, "Current Assets": yr * 0.42, "Cash And Cash Equivalents": yr * 0.12, "Accounts Receivable": yr * 0.14,
        "Inventory": yr * 0.11, "Net PPE": yr * 0.45, "Goodwill And Other Intangible Assets": yr * 0.1,
        "Current Liabilities": yr * 0.28, "Accounts Payable": yr * 0.09, "Current Debt": yr * 0.05, "Long Term Debt": yr * 0.30,
        "Total Debt": yr * 0.35, "Total Liabilities Net Minority Interest": yr * 0.62, "Stockholders Equity": yr * 0.48,
        "Common Stock Equity": yr * 0.48, "Retained Earnings": yr * 0.30, "Working Capital": yr * 0.14,
        "Ordinary Shares Number": np.full(n, sh), "Share Issued": np.full(n, sh), "Net Debt": yr * 0.23, "Invested Capital": yr * 0.83,
    }, index=dates).T
    capex = rev * 0.055
    cfo = ni + da - rev * 0.01
    cf = pd.DataFrame({
        "Operating Cash Flow": cfo, "Capital Expenditure": -capex, "Free Cash Flow": cfo - capex, "Depreciation And Amortization": da,
        "Change In Working Capital": -rev * 0.01, "Net Income From Continuing Operations": ni, "Cash Dividends Paid": -ni * 0.3,
        "Repurchase Of Capital Stock": -ni * 0.1, "Issuance Of Debt": rev * 0.02, "Repayment Of Debt": -rev * 0.025,
    }, index=dates).T
    return {"income": inc, "balance": bal, "cashflow": cf}


def prices(ticker: str, years: int = 10) -> pd.DataFrame:
    """Geometric Brownian motion price history ending near the demo price."""
    t = ticker.upper()
    px_end = _PROFILE[t][5]
    r = _rng(t)
    idx = pd.bdate_range(end="2025-12-31", periods=252 * years)
    rets = r.normal(0.0004, 0.017, len(idx))
    close = np.exp(np.cumsum(rets))
    close = close / close[-1] * px_end
    high = close * (1 + np.abs(r.normal(0, 0.008, len(idx))))
    low = close * (1 - np.abs(r.normal(0, 0.008, len(idx))))
    open_ = np.r_[close[0], close[:-1]]
    vol = r.integers(1_500_000, 5_000_000, len(idx)).astype(float)
    return pd.DataFrame({"Open": open_, "High": np.maximum(high, np.maximum(open_, close)), "Low": np.minimum(low, np.minimum(open_, close)),
                         "Close": close, "Volume": vol}, index=idx.rename("Date"))


def news(ticker: str) -> list[dict]:
    t = ticker.upper()
    return [
        {"title": f"{t} reports quarterly results ahead of estimates", "publisher": "Demo Wire", "link": "", "date": "2025-12-10"},
        {"title": f"{t} announces acquisition of a regional competitor", "publisher": "Demo Wire", "link": "", "date": "2025-11-28"},
        {"title": f"Analyst upgrades {t} to buy, raises target price", "publisher": "Demo Wire", "link": "", "date": "2025-11-15"},
        {"title": f"{t} names new chief financial officer", "publisher": "Demo Wire", "link": "", "date": "2025-10-30"},
        {"title": f"{t} to expand capacity with new plant", "publisher": "Demo Wire", "link": "", "date": "2025-10-02"},
    ]
