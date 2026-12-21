"""Build the modelling table: one row per stock per sampled date.

Leak rules (checked by tests/test_quant_leakage.py):
  * every feature at date t uses prices up to and including t's close only (rolling windows look back, never forward);
  * targets are log(price[t+h] / price[t]) and live in their own columns, prefixed `y_`;
  * `end_h` is the date the h-day outcome becomes known, so training can be cut off with a gap before any test date;
  * cross-sectional ranks and market summaries at t use the same day's values only.

Data cleaning: Yahoo glitches (a 40%+ spike that reverses straight back) are removed by src/data.bad_ticks before anything
else. That rule looks at the next few days, which is a form of look-ahead, but only to delete impossible prices. Keeping
them would hand the model a fake "spike then fall back" pattern and inflate accuracy, so removing them is the conservative
choice. One-day moves above 60% that don't reverse (unadjusted splits) are treated as missing returns.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from data import PRICES, bad_ticks, universe  # noqa: E402

OUT = ROOT / "data" / "quant"
HORIZONS = (1, 5, 20)
DEV_MARKETS = ("US", "IN")
START = "2005-01-01"

STOCK = ["r1", "r5", "r20", "r60", "r120", "mom12_1", "vol20", "vol60", "vol250", "vol_ratio", "ma20", "ma50", "ma200",
         "dd250", "rsi14", "updays20", "max20", "min20", "skew60", "volsurge", "beta", "idio", "age"]
ZSCORED = ["z1", "z5", "z20", "z60", "zmom"]          # returns divided by the stock's own volatility
RANKED = ["r5", "r20", "r60", "mom12_1", "vol20", "dd250", "volsurge", "dollarvol", "ma200", "max20"]
RANKS = [f"rk_{k}" for k in RANKED]
MARKET = ["m5", "m20", "m60", "mvol20", "breadth", "dispersion"]
CALENDAR = ["dow", "month"]
SCALE = "sigma"                                       # daily volatility estimate used to scale ranges


def load_market(mk: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    closes, vols = {}, {}
    for t in universe(mk)["ticker"]:
        f = PRICES / f"{t}.parquet"
        if not f.exists():
            continue
        try:
            d = pd.read_parquet(f, columns=["Close", "Volume"]).dropna(subset=["Close"])
        except Exception as e:  # a file being rewritten by the daily download, or damaged: skip it
            print(f"[panel] skip {t}: {type(e).__name__}", flush=True)
            continue
        d = d[~bad_ticks(d["Close"])]
        if len(d) > 300:
            closes[t], vols[t] = d["Close"], d["Volume"]
    if not closes:
        return pd.DataFrame(), pd.DataFrame()
    px = pd.DataFrame(closes).sort_index()
    px.index = pd.DatetimeIndex(px.index).tz_localize(None) if px.index.tz is not None else pd.DatetimeIndex(px.index)
    # rows where only a handful of stocks traded are holiday/feed junk
    cnt = px.notna().sum(axis=1)
    px = px.loc[cnt >= 0.4 * cnt.rolling(250, min_periods=1).median()]
    vol = pd.DataFrame(vols).reindex(px.index)
    return px, vol


def features(px: pd.DataFrame, volume: pd.DataFrame):
    """All features as wide tables (rows = dates, columns = stocks). Only backward-looking windows are used."""
    raw = np.log(px).diff()
    lr = raw.mask(raw.abs() > np.log(1.6))          # unadjusted splits / errors: ignore that day's move
    listed = px.notna().cumsum()
    clean = lr.fillna(0).cumsum().where(px.ffill(limit=5).notna())   # log price index without the masked jumps
    mkt = lr.median(axis=1).fillna(0)
    mkt_idx = mkt.cumsum()

    F: dict[str, pd.DataFrame] = {}
    for n in (1, 5, 20, 60, 120):
        F[f"r{n}"] = clean - clean.shift(n)
    F["mom12_1"] = clean.shift(20) - clean.shift(250)
    for n, mp in ((20, 15), (60, 40), (250, 150)):
        F[f"vol{n}"] = lr.rolling(n, min_periods=mp).std()
    F["vol_ratio"] = np.log(F["vol20"] / F["vol250"])
    for n in (20, 50, 200):
        F[f"ma{n}"] = clean - np.log(np.exp(clean).rolling(n, min_periods=int(n * .8)).mean())
    F["dd250"] = clean - clean.rolling(250, min_periods=150).max()
    d = lr.fillna(0)
    up, dn = d.clip(lower=0).ewm(alpha=1 / 14).mean(), (-d.clip(upper=0)).ewm(alpha=1 / 14).mean()
    F["rsi14"] = 100 - 100 / (1 + up / dn.where(dn > 0))
    F["updays20"] = (lr > 0).astype(float).where(lr.notna()).rolling(20, min_periods=15).mean()
    F["max20"], F["min20"] = lr.rolling(20, min_periods=15).max(), lr.rolling(20, min_periods=15).min()
    F["skew60"] = lr.rolling(60, min_periods=40).skew()
    v = volume.where(volume > 0)
    F["volsurge"] = np.log(v.rolling(5, min_periods=3).mean() / v.rolling(60, min_periods=30).mean())
    F["dollarvol"] = np.log((v * px).rolling(60, min_periods=30).mean())
    mvar = mkt.rolling(250, min_periods=150).var()
    cov = lr.mul(mkt, axis=0).rolling(250, min_periods=150).mean() - lr.rolling(250, min_periods=150).mean().mul(
        mkt.rolling(250, min_periods=150).mean(), axis=0)
    F["beta"] = cov.div(mvar, axis=0)
    F["idio"] = (lr - F["beta"].mul(mkt, axis=0)).rolling(60, min_periods=40).std()
    F["age"] = np.log(listed.clip(lower=1))
    # volatility used to scale ranges: blend of a fast EWMA and the past year (best in src/ml_ranges.py)
    ew = (lr ** 2).ewm(alpha=0.06, min_periods=60).mean()
    yr = (lr ** 2).rolling(250, min_periods=150).mean()
    F[SCALE] = np.sqrt(0.5 * ew + 0.5 * yr)
    s = F[SCALE]
    F["z1"], F["z5"], F["z20"] = F["r1"] / s, F["r5"] / (s * np.sqrt(5)), F["r20"] / (s * np.sqrt(20))
    F["z60"], F["zmom"] = F["r60"] / (s * np.sqrt(60)), F["mom12_1"] / (s * np.sqrt(230))

    M = pd.DataFrame(index=px.index)
    for n in (5, 20, 60):
        M[f"m{n}"] = mkt_idx - mkt_idx.shift(n)
    M["mvol20"] = mkt.rolling(20, min_periods=15).std()
    M["breadth"] = (F["ma200"] > 0).astype(float).where(F["ma200"].notna()).mean(axis=1)
    M["dispersion"] = F["r20"].std(axis=1)
    M["dow"], M["month"] = px.index.dayofweek.astype(float), px.index.month.astype(float)
    return F, M, clean, listed


def market_panel(mk: str, every: int = 5, start: str = START, latest_only: bool = False, offset: int = 0) -> pd.DataFrame:
    px, volume = load_market(mk)
    if px.empty:
        return pd.DataFrame()
    return assemble(px, volume, mk, every=every, start=start, latest_only=latest_only, offset=offset)


def assemble(px, volume, mk, every=5, start=START, latest_only=False, offset=0) -> pd.DataFrame:
    F, M, clean, listed = features(px, volume)
    dates = px.index[px.index >= start]
    if latest_only:
        dates = dates[-1:]
    ok = ((listed >= 260) & px.notna() & (F[SCALE] > 1e-4)).loc[dates]
    if not latest_only and every > 1:
        # keep 1 row in `every` per stock, chosen by a fixed hash of (date, stock) so all weekdays are represented
        day = ((dates - pd.Timestamp("1970-01-01")) // pd.Timedelta(days=1)).to_numpy()
        h = (day[:, None] * 7919 + np.arange(px.shape[1])[None, :] * 104729) % every
        ok &= h == offset
    rows, cols = np.nonzero(ok.to_numpy())
    out = {"date": dates.to_numpy()[rows], "t": px.columns.to_numpy()[cols]}
    for k in STOCK + ZSCORED + [SCALE, "dollarvol"]:
        out[k] = F[k].loc[dates].to_numpy(dtype="float32")[rows, cols]
    for k in RANKED:
        out[f"rk_{k}"] = F[k].loc[dates].where(ok).rank(axis=1, pct=True).to_numpy(dtype="float32")[rows, cols]
    for k in MARKET + CALENDAR:
        out[k] = M[k].loc[dates].to_numpy(dtype="float32")[rows]
    if not latest_only:
        idx = pd.Series(px.index, index=px.index)
        for h in HORIZONS:
            fut = (clean.shift(-h) - clean).where(px.shift(-h).notna())
            out[f"y{h}"] = fut.loc[dates].to_numpy(dtype="float32")[rows, cols]
            out[f"end{h}"] = idx.shift(-h).loc[dates].to_numpy()[rows]
    df = pd.DataFrame(out)
    df["mk"] = mk
    df["close"] = px.loc[dates].to_numpy(dtype="float64")[rows, cols]
    num = df.select_dtypes("float32").columns
    df[num] = df[num].replace([np.inf, -np.inf], np.nan)
    return df


def build(markets, every: int = 5, start: str = START) -> pd.DataFrame:
    parts = []
    for mk in markets:
        t0 = time.time()
        p = market_panel(mk, every=every, start=start)
        if len(p):
            parts.append(p)
        print(f"[panel] {mk}: {len(p):,} rows {p['t'].nunique() if len(p) else 0} stocks {time.time() - t0:.0f}s", flush=True)
    df = pd.concat(parts, ignore_index=True)
    df["t"] = df["t"].astype(str)
    return df.sort_values(["date", "mk", "t"], kind="stable").reset_index(drop=True)


def cached(name: str, markets, every: int = 5) -> pd.DataFrame:
    OUT.mkdir(parents=True, exist_ok=True)
    f = OUT / f"panel_{name}.parquet"
    if f.exists():
        return pd.read_parquet(f)
    df = build(markets, every=every)
    df.to_parquet(f)
    return df
