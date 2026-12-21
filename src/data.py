"""Load the saved price files into one table: rows = dates, columns = tickers."""
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
PRICES = ROOT / "data" / "prices"
UNIVERSE = ROOT / "data" / "universe"

from markets import MARKETS

UNIVERSE_FILES = {k: m["file"] for k, m in MARKETS.items()}
INDEX = {k: m["index"] for k, m in MARKETS.items()}  # benchmark index per market (S&P 500, Nifty 500, Nikkei 225...)
INDEX_NAME = {k: m["index_name"] for k, m in MARKETS.items()}


def universe(market: str) -> pd.DataFrame:
    f = UNIVERSE / UNIVERSE_FILES[market]
    if not f.exists():
        return pd.DataFrame(columns=["ticker", "symbol", "name", "sector", "industry", "market"])
    return pd.read_csv(f, dtype={"ticker": str, "symbol": str}).fillna({"sector": "", "name": ""})


def bad_ticks(close: pd.Series) -> pd.Series:
    """True where Yahoo's price is clearly a glitch. Two cases:

    1. A spike lasting up to 15 trading days that jumps 40%+ and then jumps straight back to where it was (within 20%).
       Example: Reliance on 2005-07-28 shows 187, but it was 43 the day before and 43 the day after.
       Real crashes are kept, because they don't fully reverse in one equally huge jump.
    2. Adjusted prices at or below zero (Yahoo's dividend adjustment broke): drop everything up to that point.
    """
    x = np.log(close.where(close > 0)).to_numpy()
    n = len(x)
    bad = np.zeros(n, bool)
    neg = np.flatnonzero(close.to_numpy() <= 0)
    if len(neg):
        bad[: neg[-1] + 1] = True
    step = np.diff(x, prepend=np.nan)
    for t in np.flatnonzero(np.abs(step) > np.log(1.4)):
        for k in range(1, 16):
            lim = np.log(1.4 if k <= 3 else 1.7)  # longer spikes must be far bigger, so real crash-and-rebound weeks are kept
            if abs(step[t]) > lim and t + k < n and step[t] * step[t + k] < 0 and abs(step[t + k]) > lim and abs(x[t + k] - x[t - 1]) < np.log(1.2):
                bad[t: t + k] = True
                break
    return pd.Series(bad, index=close.index)


def load_ticker(ticker: str) -> pd.DataFrame:
    df = pd.read_parquet(PRICES / f"{ticker.replace('^', 'IDX_')}.parquet").dropna(subset=["Close"])
    return df if ticker.startswith("^") else df[~bad_ticks(df["Close"])]


PANELS = PRICES / "_panels"  # inside data/prices, so it is git-ignored with the prices it is built from
PANEL_VERSION = 1  # bump when close_panel's cleaning (bad_ticks) changes, so old cached panels are rebuilt


def _fingerprint(tickers) -> str:
    """Changes whenever any price file is added, removed, re-downloaded or rewritten."""
    import hashlib
    h = hashlib.sha256(f"v{PANEL_VERSION}".encode())
    for t in tickers:
        p = PRICES / f"{t}.parquet"
        st = p.stat() if p.exists() else None
        h.update((f"|{t}:{st.st_size}:{st.st_mtime_ns}" if st else f"|{t}:-").encode())
    return h.hexdigest()


def _build_panel(tickers) -> pd.DataFrame:
    cols = {}
    for t in tickers:
        p = PRICES / f"{t}.parquet"
        if p.exists():
            try:
                c = pd.read_parquet(p, columns=["Close"])["Close"].dropna()
            except Exception as e:  # one truncated download (a 4-byte file) used to drop the whole market
                print(f"[data] {t} skipped, unreadable price file: {type(e).__name__}", flush=True)
                continue
            cols[t] = c[~bad_ticks(c)]
    return pd.DataFrame(cols).sort_index()


def close_panel(market: str, start: str | None = None) -> pd.DataFrame:
    """Adjusted closing prices (splits + dividends) for every stock in the market.

    Reading 500 files and lining them up took ~6 s per market at every app start; the result is cached as one
    file and reused while no price file has changed (0.2 s)."""
    tickers = list(universe(market)["ticker"])
    fp = _fingerprint(tickers)
    cache, stamp = PANELS / f"{market}.parquet", PANELS / f"{market}.key"
    px = None
    try:
        if stamp.exists() and stamp.read_text() == fp:
            px = pd.read_parquet(cache)
    except Exception:  # a damaged cache is simply rebuilt
        px = None
    if px is None:
        px = _build_panel(tickers)
        try:
            import os, threading
            PANELS.mkdir(parents=True, exist_ok=True)
            stamp.unlink(missing_ok=True)  # key removed first and written last: a half-written panel is never trusted
            tmp = PANELS / f"{market}.{os.getpid()}.{threading.get_ident()}.tmp"
            px.to_parquet(tmp)
            os.replace(tmp, cache)  # atomic, so two threads building the same market cannot interleave bytes
            stamp.write_text(fp)
        except Exception as e:
            print(f"[data] panel cache for {market} not saved: {type(e).__name__}", flush=True)
    if start:
        px = px.loc[start:]
    return px.dropna(how="all")


def daily_returns(px: pd.DataFrame) -> pd.DataFrame:
    r = px.pct_change(fill_method=None)
    # Yahoo occasionally has bad ticks; a >80% one-day move in a large-cap is almost always an error
    return r.mask(r.abs() > 0.8)
