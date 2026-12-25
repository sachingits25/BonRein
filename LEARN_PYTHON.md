# Learn Python from your own code: `src/forecast.py`

This file is 160 lines long and uses most of what a finance analyst needs: functions, dictionaries, pandas, NumPy, caching and a Monte Carlo simulation. Open it next to this guide (`src/forecast.py`). Each section below covers a group of lines: **what it does**, then **the Python idea** to learn, then a **try it** exercise.

To try things, open a Python prompt inside the project:
```
cd C:\Users\usain\yfinance
.venv\Scripts\python
>>> import sys; sys.path.insert(0, "src")
>>> import forecast
```

---

## Lines 1-10: the docstring
```python
"""Forecast engine: ML direction + Monte Carlo price ranges ...
"""
```
**What:** a description of the whole file in plain words.
**Python idea:** a string in triple quotes at the very top of a file (or function) is a **docstring**. Python stores it, so `help(forecast)` prints it. Write one for every file you make: future you is the reader.

## Lines 11-17: imports
```python
import json
import time
import numpy as np
import pandas as pd
from data import INDEX, ROOT, load_ticker
```
**What:** loads tools the file needs.
**Python idea:** `import x` brings in a whole module (`json.loads(...)`). `import numpy as np` gives it a short nickname, which everyone uses for NumPy and pandas. `from data import load_ticker` takes just one name from our own file `src/data.py`. The standard order is: the standard library, then installed packages, then your own files, each in a group.
**Try it:** `>>> import pandas as pd; pd.__version__`

## Lines 19-27: constants
```python
ML_DIR = ROOT / "data" / "ml"
CACHE: dict = {}
HORIZONS = {"week": 5, "month": 21}
FEATURE_NAMES = {"ret_5": "1-week momentum", ...}
```
**What:** settings used everywhere below. 5 and 21 are trading days in a week and a month.
**Python ideas:**
- ALL_CAPS names mean "constant: don't change me" (a convention, Python doesn't enforce it).
- `ROOT / "data"` works because `ROOT` is a `pathlib.Path`. The `/` operator joins folders and works on Windows and Mac alike. Much safer than gluing strings with `"\\"`.
- `{key: value}` is a **dictionary**, a lookup table. `HORIZONS["week"]` gives `5`.
- `CACHE: dict = {}` has a **type hint** (`: dict`). Python ignores it at run time, but it tells readers and editors what goes in it.
**Try it:** `>>> forecast.HORIZONS["month"]` then `>>> list(forecast.FEATURE_NAMES)[:3]`

## Lines 30-46: `per_stock_features()`, turning prices into signals
```python
def per_stock_features(c: pd.Series, idx: pd.Series) -> pd.DataFrame:
    r = c.pct_change()
    f = pd.DataFrame(index=c.index)
    for n in (5, 21, 63, 252):
        f[f"ret_{n}"] = c.pct_change(n)
    f["vol_21"] = r.rolling(21).std() * np.sqrt(252)
    ...
    return f.replace([np.inf, -np.inf], np.nan)
```
**What:** takes a column of closing prices `c` and the index `idx`, and returns a table of features, one row per day: momentum, volatility, distance from moving averages, RSI and the market trend.

**Python and pandas ideas:**
- `def name(arg: type) -> return_type:` defines a **function**. The hints say "give me two Series, I return a DataFrame".
- A **Series** is one labelled column (dates → prices). A **DataFrame** is a table of Series sharing the same index.
- `c.pct_change()`: today ÷ yesterday − 1, the daily return. `c.pct_change(21)`: the return over 21 days (1-month momentum).
- `for n in (5, 21, 63, 252):` is a **loop** over a tuple. `f"ret_{n}"` is an **f-string**: Python puts the value of `n` inside, giving `"ret_5"`, `"ret_21"`…
- `r.rolling(21).std()`: the standard deviation of the last 21 returns, for each day. `* np.sqrt(252)` **annualises** daily volatility. Volatility grows with the square root of time, and a year has about 252 trading days. (Good interview fact.)
- `c / c.rolling(200).mean() - 1`: how far the price is above its 200-day average (0.10 = 10% above).
- `c / c.rolling(252).max() - 1`: the **drawdown** from the 1-year high (−0.25 = 25% below the peak).
- Lines 40-42 compute **RSI**. `d.clip(lower=0)` keeps only up-moves, `ewm(alpha=1/14)` is Wilder's 14-day smoothing, and `.replace(0, np.nan)` avoids dividing by zero.
- `idx.reindex(c.index).ffill()`: lines the index up with the stock's dates, then **forward-fills** gaps (holidays that differ between markets).
- Last line: dividing by zero gives `inf`. It is replaced with `NaN` (missing) so the model doesn't see nonsense.

**Try it:**
```python
>>> from data import load_ticker
>>> c = load_ticker("RELIANCE.NS")["Close"]
>>> c.pct_change(21).tail()            # 1-month return, last 5 days
>>> (c.pct_change().rolling(21).std() * 252**0.5).iloc[-1]   # current annual volatility
```

## Lines 49-58: `_ml()`, loading the model's saved predictions only when they change
```python
_ML: dict = {"mtime": 0}
def _ml():
    f = ML_DIR / "predictions.parquet"
    if f.exists() and f.stat().st_mtime != _ML["mtime"]:
        _ML.update(pred=pd.read_parquet(f).set_index("t"), ...)
        CACHE.clear()
    return _ML
```
**What:** reads the predictions file, but only again if the file has changed since last time (its modification time `st_mtime` is different). When the model is retrained, the cache of old forecasts is wiped.
**Python ideas:**
- A leading underscore (`_ml`) means "internal: not meant to be used from other files".
- `dict.update(key=value)` changes several entries at once.
- **Parquet** is a fast, compressed file format for tables. It is much quicker than CSV for millions of rows.
- This is a simple **cache**: avoid repeating slow work. It is a pattern you'll use in every data project.

## Lines 61-75: `_direction()`, the ML up/down chance and its test scores
**What:** looks up this stock's predicted chance of rising (`p_up`) and attaches the model's real test results (accuracy against "always up", confidence intervals), so the screen can show how good the model really is.
**Python ideas:**
- `"IN" if ticker.endswith(".NS") else "US"` is a one-line **if/else expression**.
- `ml["pred"].loc[ticker]` gets a row **by label** (`.iloc[0]` would get it by position).
- `float(...)` converts NumPy numbers to plain Python numbers so they can be sent as JSON to the browser.
- `ml["pred"].loc[ml["pred"].mk == mk, ...]` is **boolean filtering**: keep the rows where the market column equals `mk`. This is the pandas version of an Excel filter.

## Lines 78-95: `forecast()` part 1, the cache, loading data and guards
```python
hit = CACHE.get(key)
if hit and time.time() - hit[0] < 6 * 3600:
    return hit[1]
...
try:
    idx = load_ticker(INDEX[market_of(ticker)])["Close"]
except FileNotFoundError:
    idx = load_ticker(INDEX["US"])["Close"]
if len(c) < 600:
    return {"ticker": ticker, "error": "Needs at least ~2.5 years of history to forecast."}
```
**Python ideas:**
- `dict.get(key)` returns `None` instead of crashing when the key is missing.
- The cache stores `(time_saved, result)` as a **tuple**, and reuses it for 6 hours (`6 * 3600` seconds).
- `try: ... except FileNotFoundError:` handles one *specific* error with a sensible fallback. Never write a bare `except:` that hides every bug.
- **Guard clause:** return early with a clear message when the input is too short, instead of producing a garbage forecast. Finance code should refuse rather than guess.

## Lines 96-101: volatility for the simulation
```python
r = np.log(c).diff().dropna().iloc[-756:]
r = r[r.abs() < 0.5]
ewma_vol = float(np.sqrt((r ** 2).ewm(alpha=0.06).mean().iloc[-1]))
year_vol = float(np.sqrt((r.iloc[-252:] ** 2).mean()))
sim_vol = float(np.sqrt(0.5 * ewma_vol ** 2 + 0.5 * year_vol ** 2))
```
**Finance ideas:**
- **Log returns** (`np.log(c).diff()`) add up over time, which makes multi-day maths simple. `.iloc[-756:]` keeps the last 3 years (3 × 252).
- `r[r.abs() < 0.5]` drops impossible 50% one-day moves (usually data errors such as unadjusted splits).
- **EWMA volatility** weights recent days more (it reacts fast). The 1-year volatility is stable. The code blends the two by averaging **variances** (squares), not volatilities, which is the correct way to combine them. This blend tested best of 5 methods (`src/ml_ranges.py`).

## Lines 102-117: the Monte Carlo simulation
```python
shocks = ((r - r.mean()) / r.std() * sim_vol).to_numpy()
rng = np.random.default_rng(42)
n, H = 4000, 21
sims = rng.choice(shocks, size=(n, H))
cum = sims.cumsum(axis=1)
...
prices = last * np.exp(cum)
```
**What:** imagines 4,000 possible next months for the stock. For each path and each of the 21 days it picks a real past daily move at random (**bootstrapping**), rescaled to today's volatility, and adds them up.
**Python and NumPy ideas:**
- `n, H = 4000, 21` is **tuple unpacking**, two assignments in one line.
- `default_rng(42)`: a random generator with a fixed **seed**, so the same input gives the same forecast every time. That makes it reproducible and testable.
- `rng.choice(shocks, size=(4000, 21))` builds a 4000 × 21 **array** in one call. No loops: NumPy does it in fast C code. This "vectorised" style is why NumPy is fast.
- `.cumsum(axis=1)`: a running total along each row (each path).
- `last * np.exp(cum)`: turns cumulative log returns back into prices.
- Lines 107-115 add a small **drift** so that the share of paths ending up matches the ML model's probability. The direction comes from the model, the spread from the stock's own history.

**Try it** (a mini Monte Carlo on your own):
```python
>>> import numpy as np
>>> rng = np.random.default_rng(1)
>>> daily = rng.normal(0, 0.015, size=(10000, 21))     # 1.5% daily vol, 21 days
>>> end = 100 * np.exp(daily.sum(axis=1))
>>> np.quantile(end, [0.05, 0.5, 0.95])               # 90% range for a Rs 100 stock
```
You should get roughly 89 to 112. Check: 1.5% × √21 ≈ 6.9%, and ±1.645 × 6.9% ≈ ±11%.

## Lines 118-130: dates, bands and `horizon_stats()`
**Python ideas:**
- `pd.bdate_range(start, periods=21)` gives the next 21 **business days**.
- A **dict comprehension**: `{k: np.quantile(prices, v, axis=0) for k, v in {...}.items()}` builds a dictionary in one line, giving the 5th/25th/50th/75th/95th percentile price for each day (the fan chart).
- `def horizon_stats(day):` is a function **inside** a function. It can see `prices` and `last` from the outer function (a **closure**).
- `(end > last).mean()`: comparing an array gives True/False values, and the mean of booleans is the **fraction that are True**, here the probability of ending higher. This trick is used constantly in data analysis.
- `path.max(axis=1) > last * 1.05`: did the path **touch** +5% at any point (not just at the end)? That is useful for stop-loss and target thinking.

## Lines 132-147: building the answer
**What:** picks 36 sample paths for the animation, collects today's signals, and returns one big dictionary that FastAPI sends to the browser as JSON. It saves it in the cache first.
**Python ideas:**
- A **list comprehension**: `[{"name": ..., "value": ...} for k in FEATURE_NAMES]`.
- `None if pd.isna(x) else float(x)`: JSON has no `NaN`, so missing values become `null`.
- `{**a, "ml": b}` **merges** dictionaries (`**` unpacks one dict into another).

## Lines 150-159: `summary()`
**Python ideas:**
- `pick = lambda h: {...}` is a **lambda**, a tiny unnamed function. (A normal `def` is usually clearer. Lambdas suit one-liners.)
- `dict_a | dict_b` merges two dicts (Python 3.9+), with values on the right winning.

---

## What to learn next, in order
1. **pandas basics** with your own data: `read_parquet`, `loc`/`iloc`, boolean filters, `groupby`, `rolling`, `merge`. Practise on `data/prices/*.parquet`.
2. **NumPy vectorising:** rewrite one loop as an array operation and time both with `%timeit` in Jupyter.
3. **Functions and tests:** write a function `annual_vol(prices)` and a pytest test that checks it on numbers you worked out by hand (see `tests/` for many examples).
4. **Read next:** `bonrein/ib/dcf.py` (finance logic, no web code) and `tracker/feeds/base.py` `freshness()` (a small function with a big job).

## Exercises (answers are in the code)
1. Change `HORIZONS` to add `"quarter": 63`. What else in the file would need to change? *(Hint: `H = 21` and the drift lines.)*
2. Why does the code multiply by `np.sqrt(252)` and not by `252`?
3. Why is `rng` seeded with 42? What would users notice if it weren't?
4. What does `(end > last).mean()` return if all 4,000 paths end higher?
5. Find a place where the code chooses to return an error instead of a number. Why is that better in finance?
