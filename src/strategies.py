"""Step 2: strategies, based on PUBLISHED research behind famous funds.

Honest note: Renaissance (Medallion), D.E. Shaw, Two Sigma etc. keep their exact models secret.
What IS public is the family of ideas they are known for and the academic papers their founders
or researchers published. Each strategy below cites where the idea comes from.

Every function takes month-end prices `m` (rows = month-ends, cols = tickers) and daily returns `r`,
and returns portfolio WEIGHTS decided at each month-end (rows sum to <= 1, rest is cash).
"""
import threading

import numpy as np
import pandas as pd

MIN_HISTORY_DAYS = 252  # a stock needs 1 year of history before we trade it


_LAST = threading.local()


def _same_inputs(fn):
    """Remember the last result per thread. Every strategy asks for the same rolling history check and volatility
    of the same (m, r): on the US panel (60+ years x 500 stocks) that was 6 + 4 identical rolling passes, ~3.5 s of
    each market's start-up. Inputs are matched by identity, and the cached frames are only ever read."""
    def wrapped(m, r, *args):
        key = (fn.__name__, id(m), id(r), args)
        hit = getattr(_LAST, fn.__name__, None)
        if hit is not None and hit[0] == key and hit[1] is m and hit[2] is r:
            return hit[3]
        out = fn(m, r, *args)
        setattr(_LAST, fn.__name__, (key, m, r, out))
        return out
    wrapped.__name__, wrapped.__doc__ = fn.__name__, fn.__doc__
    return wrapped


@_same_inputs
def _eligible(m: pd.DataFrame, r: pd.DataFrame) -> pd.DataFrame:
    count = r.notna().rolling(MIN_HISTORY_DAYS, min_periods=1).sum().reindex(m.index)
    return (count >= MIN_HISTORY_DAYS * 0.9) & m.notna()


def _top_fraction(score: pd.DataFrame, ok: pd.DataFrame, frac: float, highest=True) -> pd.DataFrame:
    s = score.where(ok)
    rank = s.rank(axis=1, pct=True, ascending=not highest)
    pick = (rank <= frac) & s.notna()
    return pick.div(pick.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)


@_same_inputs
def _vol(m: pd.DataFrame, r: pd.DataFrame, days=252) -> pd.DataFrame:
    return (r.rolling(days, min_periods=int(days * 0.8)).std() * np.sqrt(252)).reindex(m.index)


# ---------------------------------------------------------------- benchmark
def equal_weight(m, r):
    """Buy every eligible stock in equal amounts. The 'do nothing clever' baseline."""
    ok = _eligible(m, r)
    return ok.div(ok.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)


# ---------------------------------------------------------------- 1. Momentum (AQR)
def momentum(m, r, frac=0.1):
    """Cross-sectional momentum, 12-1 month.
    Source: Jegadeesh & Titman (1993); the core factor at AQR (Cliff Asness's PhD thesis).
    Buy the 10% of stocks with the best return over the last 12 months, skipping the latest month."""
    score = m.shift(1) / m.shift(12) - 1
    return _top_fraction(score, _eligible(m, r), frac)


# ---------------------------------------------------------------- 2. Trend following (Man AHL / Winton)
def trend_following(m, r):
    """Time-series momentum: only hold a stock while it is in an uptrend, otherwise hold cash.
    Source: Moskowitz, Ooi & Pedersen (2012); the engine of CTA funds like Man AHL, Winton,
    and the trend rules made famous by the Turtle Traders (Richard Dennis).
    Uptrend = positive 12-month return AND price above its 10-month average."""
    ok = _eligible(m, r)
    up = (m / m.shift(12) - 1 > 0) & (m > m.rolling(10).mean()) & ok
    n = ok.sum(axis=1).replace(0, np.nan)
    return up.div(n, axis=0).fillna(0.0)  # uninvested share stays in cash


# ---------------------------------------------------------------- 3. Mean reversion (stat-arb style)
def mean_reversion(m, r, frac=0.1):
    """Short-term reversal: buy last month's biggest losers, expecting a bounce.
    Source: Lehmann (1990), Lo & MacKinlay (1990). Short-horizon mean reversion is the family
    of signals Renaissance and D.E. Shaw are widely reported to trade, but at much higher
    frequency (minutes to days), across thousands of instruments and with tiny costs."""
    score = m / m.shift(1) - 1
    return _top_fraction(score, _eligible(m, r), frac, highest=False)


# ---------------------------------------------------------------- 4. Low volatility (AQR / Robeco)
def low_volatility(m, r, frac=0.1):
    """Buy the 10% calmest stocks.
    Source: 'Betting Against Beta', Frazzini & Pedersen (2014, AQR); Robeco's low-vol funds.
    Finding: boring stocks have historically given almost the same return with much less risk."""
    return _top_fraction(_vol(m, r), _eligible(m, r), frac, highest=False)


# ---------------------------------------------------------------- 5. Risk parity (Bridgewater)
def risk_parity(m, r):
    """Weight every stock by 1 / volatility so each contributes similar risk.
    Source: the idea behind Bridgewater's All Weather fund (Ray Dalio), applied here to stocks."""
    inv = (1 / _vol(m, r)).where(_eligible(m, r))
    return inv.div(inv.sum(axis=1), axis=0).fillna(0.0)


# ---------------------------------------------------------------- 6. Multi-factor (AQR / Two Sigma style)
def multi_factor(m, r, frac=0.1):
    """Combine signals instead of betting on one: average rank of momentum and low volatility.
    Combining many weak signals is the core philosophy quant funds (Renaissance, Two Sigma, AQR)
    describe publicly. Jim Simons: 'We're right 50.75% of the time... but 100% right 50.75% of the time.'"""
    ok = _eligible(m, r)
    mom = (m.shift(1) / m.shift(12) - 1).where(ok).rank(axis=1, pct=True)
    calm = _vol(m, r).where(ok).rank(axis=1, pct=True, ascending=False)
    return _top_fraction((mom + calm) / 2, ok, frac)


STRATEGIES = {
    "Equal weight (baseline)": equal_weight,
    "Momentum (AQR)": momentum,
    "Trend following (Man AHL)": trend_following,
    "Mean reversion (stat-arb)": mean_reversion,
    "Low volatility (AQR BAB)": low_volatility,
    "Risk parity (Bridgewater)": risk_parity,
    "Multi-factor (quant combo)": multi_factor,
}
