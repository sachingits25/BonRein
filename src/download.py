"""Step 1b: download the FULL price history of every stock (as far back as Yahoo has it).

- First run: period="max" for every ticker -> data/prices/<TICKER>.parquet
- Later runs: only fetches the days after the last saved date (incremental update)

Usage:
    python src/download.py            # every market in src/markets.py
    python src/download.py US         # only USA
    python src/download.py JP GB      # only these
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
CHUNK = 40


def benchmarks(market: str) -> list[str]:
    """The market's benchmark index plus its index strip symbols (not FX pairs)."""
    from markets import MARKETS
    m = MARKETS[market]
    return list(dict.fromkeys([m["index"]] + [s for s, _ in m["live"] if s.startswith("^") or s[0].isdigit() or ".MI" in s]))


def tickers_for(market: str) -> list[str]:
    from markets import MARKETS
    f = UNIVERSE / MARKETS[market]["file"]
    if not f.exists():
        return []
    return pd.read_csv(f, dtype={"ticker": str})["ticker"].tolist() + benchmarks(market)


def path_for(ticker: str) -> Path:
    return PRICES / f"{ticker.replace('^', 'IDX_')}.parquet"


def readable(p: Path) -> bool:
    """A price file that exists AND opens. A truncated download (a 4-byte file was found for 300223.SZ) used to
    count as present, so it was never fetched again and the incremental update crashed on it every day."""
    if not p.exists():
        return False
    try:
        import pyarrow.parquet as pq
        pq.read_metadata(p)
        return True
    except Exception:
        return False


def save(ticker: str, new: pd.DataFrame) -> None:
    new = new.dropna(how="all")
    if new.empty:
        return
    p = path_for(ticker)
    if readable(p):  # an unreadable file is replaced by the fresh full history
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
    fresh = [t for t in tickers if not readable(path_for(t))]
    existing = [t for t in tickers if t not in set(fresh)]
    if fresh:
        print(f"[{market}] full history for {len(fresh)} tickers")
        fetch(fresh, period="max")
    if existing:
        last = min(pd.read_parquet(path_for(t)).index.max() for t in existing)
        start = (last - timedelta(days=5)).strftime("%Y-%m-%d")
        print(f"[{market}] updating {len(existing)} tickers since {start}")
        fetch(existing, start=start)
    missing = [t for t in tickers if not readable(path_for(t))]
    for round_ in range(2):  # Yahoo rate-limits big batches ("possibly delisted"): retry slowly in small groups
        if not missing:
            break
        print(f"[{market}] retry {round_ + 1}: {len(missing)} tickers in small batches")
        time.sleep(20)
        for i in range(0, len(missing), 8):
            fetch(missing[i:i + 8], period="max")
            time.sleep(4)
        missing = [t for t in missing if not readable(path_for(t))]
    if missing:
        print(f"[{market}] no data for {len(missing)}: {missing}")


if __name__ == "__main__":
    from markets import MARKETS
    markets = sys.argv[1:] or list(MARKETS)
    for m in markets:
        update(m)
