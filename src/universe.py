"""Step 1a: build the list of stocks to analyse, for every market in src/markets.py.

USA   -> S&P 500 constituents (from Wikipedia)
India -> Nifty 500 constituents (from NSE's official CSV)
Others -> their main index (Wikipedia) or a hand-kept list of the largest companies (markets.LISTS)

Saves data/universe/<file> for each market (us_sp500.csv, in_nifty500.csv, jp.csv, ...).
Usage:  python src/universe.py            # every market
        python src/universe.py JP GB      # only these
"""
from io import StringIO
from pathlib import Path

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "universe"
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) stock-research-student-project"}


def get_sp500() -> pd.DataFrame:
    url = "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"
    html = requests.get(url, headers=HEADERS, timeout=30).text
    df = pd.read_html(StringIO(html), attrs={"id": "constituents"})[0]
    df = df.rename(columns={"Symbol": "symbol", "Security": "name", "GICS Sector": "sector",
                            "GICS Sub-Industry": "industry"})
    # Yahoo uses '-' where Wikipedia uses '.', e.g. BRK.B -> BRK-B
    df["ticker"] = df["symbol"].str.replace(".", "-", regex=False)
    df["market"] = "US"
    return df[["ticker", "symbol", "name", "sector", "industry", "market"]]


def get_nifty500() -> pd.DataFrame:
    urls = [
        "https://archives.nseindia.com/content/indices/ind_nifty500list.csv",
        "https://www.niftyindices.com/IndexConstituent/ind_nifty500list.csv",
    ]
    last_err = None
    for url in urls:
        try:
            r = requests.get(url, headers=HEADERS, timeout=30)
            r.raise_for_status()
            df = pd.read_csv(StringIO(r.text))
            break
        except Exception as e:  # try the next mirror
            last_err = e
    else:
        raise RuntimeError(f"Could not download Nifty 500 list: {last_err}")
    df = df.rename(columns={"Symbol": "symbol", "Company Name": "name", "Industry": "sector"})
    df["ticker"] = df["symbol"] + ".NS"  # Yahoo suffix for NSE
    df["industry"] = df["sector"]
    df["market"] = "IN"
    return df[["ticker", "symbol", "name", "sector", "industry", "market"]]


def build(mk: str) -> pd.DataFrame:
    from markets import MARKETS, members
    src = MARKETS[mk]["source"]
    df = get_sp500() if src == "sp500" else get_nifty500() if src == "nifty500" else members(mk)
    df.to_csv(OUT / MARKETS[mk]["file"], index=False)
    return df


if __name__ == "__main__":
    import sys
    from markets import MARKETS
    OUT.mkdir(parents=True, exist_ok=True)
    for mk in sys.argv[1:] or list(MARKETS):
        try:
            print(f"{mk}: {len(build(mk))} stocks", flush=True)
        except Exception as e:  # keep the old file if a page changed shape
            print(f"{mk}: FAILED ({e}); keeping the previous list if there is one", flush=True)
