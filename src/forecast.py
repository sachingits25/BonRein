"""Forecast engine: ML direction + Monte Carlo price ranges for the next week and month.

1. Direction (machine learning): src/ml.py trains one model on about 1,000 stocks together (a million examples).
   It gives P(price higher) and P(beats the typical stock) for the next 5 and 21 trading days.
   Its probabilities are calibrated: how far they move from the usual odds is learned from past results.
2. Range (Monte Carlo): 4,000 price paths are simulated by bootstrapping the stock's last 3 years of daily
   returns, scaled to a blend of today's and the past year's volatility (tested best in src/ml_ranges.py),
   and tilted so the paths agree with the ML probabilities.
Output: per-day percentile bands, sample paths for the animation, and probabilities.
"""
import json
import time

import numpy as np
import pandas as pd

from data import INDEX, ROOT, load_ticker

ML_DIR = ROOT / "data" / "ml"
CACHE: dict = {}
HORIZONS = {"week": 5, "month": 21}
FEATURE_NAMES = {
    "ret_5": "1-week momentum", "ret_21": "1-month momentum", "ret_63": "3-month momentum",
    "ret_252": "12-month momentum", "vol_21": "recent volatility", "vol_ratio": "volatility rising/falling",
    "ma50": "distance from 50-day average", "ma200": "distance from 200-day average",
    "dd_252": "distance below 1-year high", "rsi": "RSI", "mkt_21": "market 1-month trend", "mkt_63": "market 3-month trend",
}


def per_stock_features(c: pd.Series, idx: pd.Series) -> pd.DataFrame:
    r = c.pct_change()
    f = pd.DataFrame(index=c.index)
    for n in (5, 21, 63, 252):
        f[f"ret_{n}"] = c.pct_change(n)
    f["vol_21"] = r.rolling(21).std() * np.sqrt(252)
    f["vol_ratio"] = f["vol_21"] / (r.rolling(126).std() * np.sqrt(252))
    f["ma50"] = c / c.rolling(50).mean() - 1
    f["ma200"] = c / c.rolling(200).mean() - 1
    f["dd_252"] = c / c.rolling(252).max() - 1
    d = c.diff()
    up, dn = d.clip(lower=0).ewm(alpha=1 / 14).mean(), (-d.clip(upper=0)).ewm(alpha=1 / 14).mean()
    f["rsi"] = 100 - 100 / (1 + up / dn.replace(0, np.nan))
    ia = idx.reindex(c.index).ffill()
    f["mkt_21"] = ia.pct_change(21)
    f["mkt_63"] = ia.pct_change(63)
    return f.replace([np.inf, -np.inf], np.nan)


_ML: dict = {"mtime": 0}


def _ml():
    """Load the saved predictions and exam report (reloaded automatically when the model is retrained)."""
    f = ML_DIR / "predictions.parquet"
    if f.exists() and f.stat().st_mtime != _ML["mtime"]:
        _ML.update(pred=pd.read_parquet(f).set_index("t"), report=json.loads((ML_DIR / "report.json").read_text()), mtime=f.stat().st_mtime)
        CACHE.clear()
    return _ML


def _direction(ticker: str, hz: str) -> dict:
    ml = _ml()
    if "pred" not in ml:
        return {"p_up": None, "note": "model not trained yet: run python src/ml.py train"}
    up, beat = ml["report"]["results"][f"up_{hz}"], ml["report"]["results"][f"beat_{hz}"]
    out = {"test_accuracy": up["accuracy"], "always_up_accuracy": up["always_accuracy"], "accuracy_edge_ci": up["accuracy_edge_ci"],
           "brier_skill_ci": up["brier_skill_ci"], "test_rows": up["n"], "exam": ml["report"]["exam"], "stocks": ml["report"]["stocks"],
           "rank_ic": beat["rank_ic"], "rank_ic_ci": beat["rank_ic_ci"], "p_up": None}
    mk = "IN" if ticker.endswith(".NS") else "US"
    if ticker in ml["pred"].index:
        r = ml["pred"].loc[ticker]
        out.update(p_up=float(r[f"p_up_{hz}"]), base_rate=float(r[f"base_up_{hz}"]), p_beat=float(r[f"p_beat_{hz}"]), beat_rank=float(r[f"rank_beat_{hz}"]))
    else:  # too new to have a year of history: use the market's usual odds
        out["p_up"] = out["base_rate"] = float(ml["pred"].loc[ml["pred"].mk == mk, f"base_up_{hz}"].iloc[0])
    return out


def forecast(ticker: str) -> dict:
    _ml()  # clears CACHE if the model was retrained
    key = ticker
    hit = CACHE.get(key)
    if hit and time.time() - hit[0] < 6 * 3600:
        return hit[1]
    df = load_ticker(ticker)
    c = df["Close"].dropna()
    from markets import market_of
    try:
        idx = load_ticker(INDEX[market_of(ticker)])["Close"]
    except FileNotFoundError:  # benchmark not downloaded yet: compare against the S&P 500
        idx = load_ticker(INDEX["US"])["Close"]
    if len(c) < 600:
        return {"ticker": ticker, "error": "Needs at least ~2.5 years of history to forecast."}
    f = per_stock_features(c, idx)
    dirs = {name: _direction(ticker, name) for name in HORIZONS}

    # Monte Carlo price ranges
    r = np.log(c).diff().dropna().iloc[-756:]
    r = r[r.abs() < 0.5]
    ewma_vol = float(np.sqrt((r ** 2).ewm(alpha=0.06).mean().iloc[-1]))
    year_vol = float(np.sqrt((r.iloc[-252:] ** 2).mean()))
    sim_vol = float(np.sqrt(0.5 * ewma_vol ** 2 + 0.5 * year_vol ** 2))  # best of 5 methods in src/ml_ranges.py
    shocks = ((r - r.mean()) / r.std() * sim_vol).to_numpy()
    rng = np.random.default_rng(42)
    n, H = 4000, 21
    sims = rng.choice(shocks, size=(n, H))
    cum = sims.cumsum(axis=1)
    # tilt paths so P(up) at day 5 and day 21 match the ML probabilities
    drift = np.zeros(H)
    p5 = dirs["week"]["p_up"] or 0.5
    p21 = dirs["month"]["p_up"] or 0.5
    c5 = -np.quantile(cum[:, 4], 1 - p5)
    c21 = -np.quantile(cum[:, 20], 1 - p21)
    drift[:5] = c5 / 5
    drift[5:] = (c21 - c5) / 16
    cum = cum + drift.cumsum()[None, :]
    last = float(c.iloc[-1])
    prices = last * np.exp(cum)
    dates = [d.strftime("%Y-%m-%d") for d in pd.bdate_range(c.index[-1] + pd.Timedelta(days=1), periods=H)]
    q = {k: np.quantile(prices, v, axis=0).round(4).tolist() for k, v in
         {"p5": .05, "p25": .25, "p50": .5, "p75": .75, "p95": .95}.items()}

    def horizon_stats(day):
        end = prices[:, day - 1]
        path = prices[:, :day]
        return {"p_up": float((end > last).mean()), "median": float(np.median(end)),
                "median_ret": float(np.median(end) / last - 1),
                "p_gain_5": float((end > last * 1.05).mean()), "p_loss_5": float((end < last * 0.95).mean()),
                "p_touch_up_5": float((path.max(axis=1) > last * 1.05).mean()),
                "p_touch_down_5": float((path.min(axis=1) < last * 0.95).mean()),
                "range_90": [float(np.quantile(end, .05)), float(np.quantile(end, .95))]}

    sample = prices[rng.choice(n, 36, replace=False)].round(4).tolist()
    now = f.iloc[-1]
    signals = [{"name": FEATURE_NAMES[k], "value": None if pd.isna(now[k]) else float(now[k])} for k in FEATURE_NAMES]
    out = {
        "ticker": ticker, "last_date": c.index[-1].strftime("%Y-%m-%d"), "last_price": last,
        "daily_vol": sim_vol, "dates": dates, "bands": q, "paths": sample,
        "days": [{"date": dates[i], "median": float(np.median(prices[:, i])), "p_up": float((prices[:, i] > last).mean()),
                  "low": float(np.quantile(prices[:, i], .1)), "high": float(np.quantile(prices[:, i], .9))} for i in range(5)],
        "week": {**horizon_stats(5), "ml": dirs["week"]},
        "month": {**horizon_stats(21), "ml": dirs["month"]},
        "signals": signals,
        "method": "Direction: one model trained on about 1,000 US and Indian stocks together, tested on years it never saw. "
                  "Range: 4,000 simulated paths from the stock's own daily moves.",
    }
    CACHE[key] = (time.time(), out)
    return out


def summary(ticker: str) -> dict:
    """Compact version for the AI chat tool."""
    f = forecast(ticker)
    if "error" in f:
        return f
    pick = lambda h: {k: f[h][k] for k in ("p_up", "median_ret", "p_gain_5", "p_loss_5", "range_90")} | {
        "model_test_accuracy": f[h]["ml"].get("test_accuracy"), "always_up_accuracy": f[h]["ml"].get("always_up_accuracy"),
        "chance_beats_typical_stock": f[h]["ml"].get("p_beat"), "usual_chance_up": f[h]["ml"].get("base_rate")}
    return {"ticker": ticker, "last_price": f["last_price"], "as_of": f["last_date"],
            "next_week": pick("week"), "next_month": pick("month"), "signals": f["signals"], "method": f["method"]}
