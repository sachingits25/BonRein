"""Step 3a: fetch company details (market cap, HQ city, description, ratios) for every stock.

Saves data/meta.json. Re-run occasionally (market caps change).
"""
import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd
import yfinance as yf

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "meta.json"
FIELDS = ["longName", "marketCap", "city", "state", "country", "sector", "industry", "website",
          "fullTimeEmployees", "longBusinessSummary", "trailingPE", "forwardPE", "priceToBook",
          "dividendYield", "returnOnEquity", "profitMargins", "debtToEquity", "beta",
          "fiftyTwoWeekHigh", "fiftyTwoWeekLow", "currency", "revenueGrowth", "earningsGrowth"]


def fetch(ticker: str) -> tuple[str, dict]:
    for attempt in range(4):
        try:
            info = yf.Ticker(ticker).info
            return ticker, {k: info.get(k) for k in FIELDS}
        except Exception:
            time.sleep(3 * (attempt + 1))
    return ticker, {}


if __name__ == "__main__":
    import sys
    from markets import MARKETS
    tickers = []
    for mk in sys.argv[1:] or list(MARKETS):
        f = ROOT / "data" / "universe" / MARKETS[mk]["file"]
        if f.exists():
            tickers += pd.read_csv(f, dtype={"ticker": str})["ticker"].tolist()
    meta = json.loads(OUT.read_text()) if OUT.exists() else {}
    todo = [t for t in tickers if not meta.get(t, {}).get("marketCap")]
    print(f"fetching {len(todo)} of {len(tickers)}")
    with ThreadPoolExecutor(6) as ex:
        for i, (t, d) in enumerate(ex.map(fetch, todo), 1):
            if d:
                meta[t] = d
            if i % 50 == 0:
                print(f"  {i}/{len(todo)}", flush=True)
                OUT.write_text(json.dumps(meta))
    OUT.write_text(json.dumps(meta))
    print("done", sum(1 for v in meta.values() if v.get("marketCap")), "with market cap")
