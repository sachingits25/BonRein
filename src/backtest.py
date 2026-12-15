"""Step 2b: backtest every strategy on both markets.

Rules: decide weights with month-end closing prices, hold them through the next month,
pay transaction costs on every change. Results -> data/results/
"""
from pathlib import Path

import numpy as np
import pandas as pd

from data import INDEX, INDEX_NAME, close_panel, daily_returns, load_ticker
from strategies import STRATEGIES

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "data" / "results"
COST_BPS = {"US": 10, "IN": 25}  # cost per unit traded (brokerage + spread + taxes), in basis points
START = {"US": "1990-01-01", "IN": "2000-01-01"}


def month_ends(px: pd.DataFrame) -> pd.DatetimeIndex:
    s = px.index.to_series()
    return pd.DatetimeIndex(s.groupby(px.index.to_period("M")).max().values)


def run(weights: pd.DataFrame, r: pd.DataFrame, cost_bps: float) -> pd.Series:
    daily_w = weights.reindex(r.index).ffill().shift(1).fillna(0.0)  # no look-ahead
    gross = (daily_w * r.fillna(0.0)).sum(axis=1)
    turnover = weights.diff().abs().sum(axis=1)
    cost = (turnover * cost_bps / 1e4).reindex(r.index).shift(1).fillna(0.0)
    return gross - cost


def stats(ret: pd.Series) -> dict:
    ret = ret.dropna()
    years = len(ret) / 252
    equity = (1 + ret).cumprod()
    cagr = equity.iloc[-1] ** (1 / years) - 1
    vol = ret.std() * np.sqrt(252)
    dd = (equity / equity.cummax() - 1).min()
    yearly = (1 + ret).groupby(ret.index.year).prod() - 1
    return {
        "CAGR %": round(cagr * 100, 1),
        "Volatility %": round(vol * 100, 1),
        "Sharpe": round(ret.mean() / ret.std() * np.sqrt(252), 2),
        "Max drawdown %": round(dd * 100, 1),
        "Worst year %": round(yearly.min() * 100, 1),
        "Positive years %": round((yearly > 0).mean() * 100),
        "Rs/$1 became": round(equity.iloc[-1], 1),
    }


def backtest_market(market: str):
    px = close_panel(market)
    r = daily_returns(px)
    m = px.loc[month_ends(px)]
    curves = {}
    for name, fn in STRATEGIES.items():
        w = fn(m, r)
        curves[name] = run(w, r, COST_BPS[market])
    idx = load_ticker(INDEX[market])["Close"].pct_change()
    curves[INDEX_NAME[market]] = idx
    daily = pd.DataFrame(curves).loc[START[market]:].dropna(subset=[INDEX_NAME[market]])
    table = pd.DataFrame({k: stats(v) for k, v in daily.items()}).T
    RESULTS.mkdir(parents=True, exist_ok=True)
    daily.to_parquet(RESULTS / f"{market}_daily_returns.parquet")
    table.to_csv(RESULTS / f"{market}_summary.csv")
    return daily, table


if __name__ == "__main__":
    pd.set_option("display.width", 200)
    for mk in ["US", "IN"]:
        daily, table = backtest_market(mk)
        print(f"\n=== {mk}: {daily.index[0].date()} -> {daily.index[-1].date()} "
              f"(costs {COST_BPS[mk]} bps per trade) ===")
        print(table.sort_values("Sharpe", ascending=False).to_string())
