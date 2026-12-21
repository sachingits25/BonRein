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


def close_panel(market: str, start: str | None = None) -> pd.DataFrame:
    """Adjusted closing prices (splits + dividends) for every stock in the market."""
    cols = {}
    for t in universe(market)["ticker"]:
        p = PRICES / f"{t}.parquet"
        if p.exists():
            c = pd.read_parquet(p, columns=["Close"])["Close"].dropna()
            cols[t] = c[~bad_ticks(c)]
    px = pd.DataFrame(cols).sort_index()
    if start:
        px = px.loc[start:]
    return px.dropna(how="all")


def daily_returns(px: pd.DataFrame) -> pd.DataFrame:
    r = px.pct_change(fill_method=None)
    # Yahoo occasionally has bad ticks; a >80% one-day move in a large-cap is almost always an error
    return r.mask(r.abs() > 0.8)
