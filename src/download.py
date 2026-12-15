"""Step 1b: download the FULL price history of every stock (as far back as Yahoo has it).

- First run: period="max" for every ticker -> data/prices/<TICKER>.parquet
- Later runs: only fetches the days after the last saved date (incremental update)

Usage:
    python src/download.py            # both markets
    python src/download.py US         # only USA
    python src/download.py IN         # only India
"""
import sys
import time
from datetime import timedelta
from pathlib import Path

import pandas as pd
import yfinance as yf

ROOT = Path(__file__).resolve().parent.parent
UNIVERSE = ROOT / "data" / "universe"
PRICES = ROOT / "data" / "prices"
BENCHMARKS = {"US": ["^GSPC"], "IN": ["^NSEI", "^CRSLDX"]}  # S&P 500, Nifty 50, Nifty 500
CHUNK = 40


def tickers_for(market: str) -> list[str]:
    f = {"US": "us_sp500.csv", "IN": "in_nifty500.csv"}[market]
    return pd.read_csv(UNIVERSE / f)["ticker"].tolist() + BENCHMARKS[market]


def path_for(ticker: str) -> Path:
    return PRICES / f"{ticker.replace('^', 'IDX_')}.parquet"


def save(ticker: str, new: pd.DataFrame) -> None:
    new = new.dropna(how="all")
    if new.empty:
        return
    p = path_for(ticker)
    if p.exists():
        old = pd.read_parquet(p)
        new = pd.concat([old, new])
        new = new[~new.index.duplicated(keep="last")].sort_index()
    new.to_parquet(p)


def fetch(tickers: list[str], **kw) -> None:
    for i in range(0, len(tickers), CHUNK):
        batch = tickers[i:i + CHUNK]
        for attempt in range(3):
            try:
                df = yf.download(batch, auto_adjust=True, actions=False, group_by="ticker",
                                 threads=True, progress=False, **kw)
                break
            except Exception as e:
                print(f"  retry {attempt + 1}: {e}")
                time.sleep(5)
        else:
            continue
        for t in batch:
            if t in df.columns.get_level_values(0):
                save(t, df[t])
        print(f"  {min(i + CHUNK, len(tickers))}/{len(tickers)}")
        time.sleep(1)  # be polite to Yahoo


def update(market: str) -> None:
    PRICES.mkdir(parents=True, exist_ok=True)
    tickers = tickers_for(market)
    fresh = [t for t in tickers if not path_for(t).exists()]
    existing = [t for t in tickers if path_for(t).exists()]
    if fresh:
        print(f"[{market}] full history for {len(fresh)} tickers")
        fetch(fresh, period="max")
    if existing:
        last = min(pd.read_parquet(path_for(t)).index.max() for t in existing)
        start = (last - timedelta(days=5)).strftime("%Y-%m-%d")
        print(f"[{market}] updating {len(existing)} tickers since {start}")
        fetch(existing, start=start)
    missing = [t for t in tickers if not path_for(t).exists()]
    if missing:
        print(f"[{market}] no data for {len(missing)}: {missing}")


if __name__ == "__main__":
    markets = sys.argv[1:] or ["US", "IN"]
    for m in markets:
        update(m)
