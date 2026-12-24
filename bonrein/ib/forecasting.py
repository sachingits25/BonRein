"""Module 11: technical indicators and statistical price forecasts, each tested honestly against a naive baseline.

Every model forecasts the log price h trading days ahead. The walk-forward backtest refits each model at many past
dates using only the data available then, so the scores show what each model would really have achieved.
Stock prices are close to a random walk: expect most models to be no better than "tomorrow = today".
"""
from __future__ import annotations

import warnings
from typing import Callable

import numpy as np
import pandas as pd
import plotly.graph_objects as go

from . import charts, data
from .core import Field, Result, Table, Tool, register


# ------------------------------------------------------------------ indicators
def sma(s: pd.Series, n: int) -> pd.Series:
    """Simple moving average: mean of the last n values."""
    return s.rolling(n, min_periods=n).mean()


def ema(s: pd.Series, n: int) -> pd.Series:
    """Exponential moving average with smoothing 2 / (n + 1), recent prices weigh more."""
    return s.ewm(span=n, adjust=False).mean()


def rsi(close: pd.Series, n: int = 14) -> pd.Series:
    """Wilder's RSI = 100 − 100 / (1 + average gain / average loss), averages smoothed with alpha = 1/n.
    Above 70 is called overbought, below 30 oversold."""
    d = close.diff()
    gain = d.clip(lower=0).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    loss = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    rs = gain / loss
    out = 100 - 100 / (1 + rs)
    return out.where(loss != 0, 100.0).where(gain.notna())


def macd(close: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9) -> pd.DataFrame:
    """MACD = EMA(fast) − EMA(slow); signal = EMA of MACD; histogram = MACD − signal."""
    m = ema(close, fast) - ema(close, slow)
    sig = ema(m, signal)
    return pd.DataFrame({"MACD": m, "Signal": sig, "Histogram": m - sig})


def bollinger(close: pd.Series, n: int = 20, k: float = 2.0) -> pd.DataFrame:
    """Middle = n-day SMA; bands = middle ± k × n-day standard deviation (population)."""
    mid = sma(close, n)
    sd = close.rolling(n, min_periods=n).std(ddof=0)
    return pd.DataFrame({"Middle": mid, "Upper": mid + k * sd, "Lower": mid - k * sd})


def atr(df: pd.DataFrame, n: int = 14) -> pd.Series:
    """Average true range (Wilder): true range = max(high − low, |high − previous close|, |low − previous close|)."""
    pc = df["Close"].shift(1)
    tr = pd.concat([df["High"] - df["Low"], (df["High"] - pc).abs(), (df["Low"] - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False, min_periods=n).mean()


def support_resistance(df: pd.DataFrame, window: int = 10, n_levels: int = 3, tol: float = 0.02) -> dict[str, list[float]]:
    """Swing highs/lows (a bar that is the highest/lowest within ±window bars), merged when within tol of each other.
    Resistance = levels above the last close, support = below; the nearest first."""
    hi, lo = df["High"], df["Low"]
    peaks = hi[(hi == hi.rolling(2 * window + 1, center=True).max())].dropna()
    troughs = lo[(lo == lo.rolling(2 * window + 1, center=True).min())].dropna()
    last = float(df["Close"].iloc[-1])

    def cluster(vals: list[float]) -> list[float]:
        out: list[list[float]] = []
        for v in sorted(vals):
            if out and abs(v / np.mean(out[-1]) - 1) <= tol:
                out[-1].append(v)
            else:
                out.append([v])
        return [float(np.mean(c)) for c in out]
    levels = cluster(list(peaks.values) + list(troughs.values))
    res = sorted([v for v in levels if v > last])[:n_levels]
    sup = sorted([v for v in levels if v < last], reverse=True)[:n_levels]
    return {"resistance": res, "support": sup}


def indicator_frame(df: pd.DataFrame) -> pd.DataFrame:
    c = df["Close"]
    out = pd.DataFrame({"Close": c, "SMA 20": sma(c, 20), "SMA 50": sma(c, 50), "SMA 200": sma(c, 200), "EMA 12": ema(c, 12), "EMA 26": ema(c, 26),
                        "RSI 14": rsi(c), "ATR 14": atr(df), "Volume": df["Volume"], "Volume SMA 20": sma(df["Volume"], 20)})
    return out.join(macd(c)).join(bollinger(c).add_prefix("Bollinger "))


# ------------------------------------------------------------------ forecast models (input: log prices; output: h log prices)
def f_naive(y: np.ndarray, h: int) -> np.ndarray:
    """Random walk: every future value = the last value."""
    return np.full(h, y[-1])


def f_drift(y: np.ndarray, h: int) -> np.ndarray:
    """Random walk with drift: continue the average daily change of the window."""
    d = (y[-1] - y[0]) / (len(y) - 1)
    return y[-1] + d * np.arange(1, h + 1)


def f_linear(y: np.ndarray, h: int, window: int = 120) -> np.ndarray:
    """Linear regression of log price on time over the last `window` days, extended forward."""
    w = y[-window:]
    t = np.arange(len(w))
    b, a = np.polyfit(t, w, 1)
    return a + b * (len(w) - 1 + np.arange(1, h + 1))


def arima_order(y: np.ndarray, max_p: int = 2, max_q: int = 2) -> tuple[int, int, int]:
    """Pick (p, 1, q) with the lowest AIC on the differenced log prices (auto order selection)."""
    from statsmodels.tsa.arima.model import ARIMA
    best, best_aic = (0, 1, 0), np.inf
    for p in range(max_p + 1):
        for q in range(max_q + 1):
            try:
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    aic = ARIMA(y, order=(p, 1, q), trend="n").fit().aic
                if aic < best_aic:
                    best, best_aic = (p, 1, q), aic
            except Exception:
                continue
    return best


def f_arima(y: np.ndarray, h: int, order: tuple[int, int, int] | None = None, seasonal: int = 0) -> np.ndarray:
    """ARIMA(p,1,q) on log prices (SARIMA when a seasonal period is given)."""
    from statsmodels.tsa.arima.model import ARIMA
    order = order or arima_order(y)
    so = (1, 0, 0, seasonal) if seasonal and seasonal > 1 else (0, 0, 0, 0)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return np.asarray(ARIMA(y, order=order, seasonal_order=so).fit().forecast(h))


def f_holt(y: np.ndarray, h: int) -> np.ndarray:
    """Holt's exponential smoothing with a damped additive trend (Holt-Winters without seasonality, which daily prices lack)."""
    from statsmodels.tsa.holtwinters import ExponentialSmoothing
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return np.asarray(ExponentialSmoothing(y, trend="add", damped_trend=True, initialization_method="estimated").fit().forecast(h))


def prophet_available() -> bool:
    try:
        import prophet  # noqa: F401
        return True
    except Exception:
        return False


def f_prophet(close: pd.Series, h: int) -> np.ndarray:
    """Facebook/Meta Prophet on log prices (trend changepoints + weekly/yearly seasonality), business-day steps."""
    import logging
    from prophet import Prophet
    logging.getLogger("cmdstanpy").setLevel(logging.WARNING)
    df = pd.DataFrame({"ds": close.index, "y": np.log(close.values)})
    m = Prophet(daily_seasonality=False, weekly_seasonality=False, yearly_seasonality=len(df) > 500)
    m.fit(df)
    fut = pd.DataFrame({"ds": pd.bdate_range(close.index[-1] + pd.Timedelta(days=1), periods=h)})
    return m.predict(fut)["yhat"].to_numpy()


def ml_features(close: pd.Series) -> pd.DataFrame:
    lr = np.log(close).diff()
    f = pd.DataFrame({f"ret_{k}": lr.rolling(k).sum() for k in (1, 5, 10, 21, 63)})
    f["vol_21"] = lr.rolling(21).std()
    f["rsi"] = rsi(close) / 100
    f["ma50_gap"] = close / sma(close, 50) - 1
    f["ma200_gap"] = close / sma(close, 200) - 1
    f["macd"] = macd(close)["Histogram"] / close
    return f


def f_ml(close: pd.Series, h: int, model: str = "gbm") -> np.ndarray:
    """Gradient boosting (or random forest) on lagged returns and indicators, predicting the h-day log return directly."""
    from sklearn.ensemble import HistGradientBoostingRegressor, RandomForestRegressor
    X = ml_features(close)
    yv = np.log(close).shift(-h) - np.log(close)
    train = X.join(yv.rename("y")).dropna()
    if len(train) < 200:
        return np.full(h, np.log(close.iloc[-1]))
    m = (HistGradientBoostingRegressor(max_iter=150, learning_rate=0.05, max_depth=3, random_state=0) if model == "gbm"
         else RandomForestRegressor(n_estimators=150, max_depth=5, min_samples_leaf=20, random_state=0, n_jobs=-1))
    m.fit(train.drop(columns="y").values, train["y"].values)
    pred = float(m.predict(X.iloc[[-1]].fillna(0).values)[0])
    return np.log(close.iloc[-1]) + pred * np.arange(1, h + 1) / h  # straight path to the h-day target


def monte_carlo(close: pd.Series, h: int, n: int = 5000, lookback: int = 756, seed: int = 0, drift: bool = True) -> dict:
    """Geometric Brownian motion: daily log return ~ Normal(μ − σ²/2 ... ) estimated from history.
    With μ and σ the mean and standard deviation of daily log returns over the lookback, paths are
    S_t = S_0 × exp(cumulative sum of Normal(μ, σ)) draws. Returns percentile bands and all final prices."""
    lr = np.log(close).diff().dropna().iloc[-lookback:]
    mu, sigma = (float(lr.mean()) if drift else 0.0), float(lr.std())
    rng = np.random.default_rng(seed)
    steps = rng.normal(mu, sigma, size=(n, h))
    paths = close.iloc[-1] * np.exp(np.cumsum(steps, axis=1))
    pct = {f"p{p}": np.percentile(paths, p, axis=0) for p in (5, 25, 50, 75, 95)}
    return {"mu": mu, "sigma": sigma, "paths": paths, "final": paths[:, -1], **pct}


def prob_above(final: np.ndarray, target: float) -> float:
    return float((final > target).mean())


# ------------------------------------------------------------------ walk-forward backtest
def walk_forward(close: pd.Series, h: int, models: dict[str, Callable[[pd.Series], np.ndarray]], origins: int = 12, min_train: int = 300) -> pd.DataFrame:
    """At each of `origins` past dates (spaced h days apart, ending h days ago), fit every model on data up to that date,
    forecast h days ahead and compare with what happened. Scores per model:
    RMSE of the h-day-ahead price, MAPE (mean absolute % error), directional accuracy (did it call up/down correctly)."""
    n = len(close)
    starts = [n - h - k * h for k in range(origins)][::-1]
    starts = [s for s in starts if s >= min_train]
    rec = {m: {"err": [], "ape": [], "hit": []} for m in models}
    for s in starts:
        train = close.iloc[:s]
        actual = float(close.iloc[s + h - 1])
        last = float(train.iloc[-1])
        for m, fn in models.items():
            try:
                pred = float(np.exp(fn(train)[-1]))
            except Exception:
                continue
            rec[m]["err"].append(pred - actual)
            rec[m]["ape"].append(abs(pred - actual) / actual)
            if m != "Naive (no change)" and abs(pred - last) > 1e-6 * last:
                # a forecast of 'no change' makes no up/down call; counting it scored float noise as hits
                rec[m]["hit"].append(np.sign(pred - last) == np.sign(actual - last))
    rows = []
    for m, r in rec.items():
        if not r["err"]:
            continue
        e = np.array(r["err"])
        rows.append({"Model": m, "Tests": len(e), "RMSE": float(np.sqrt(np.mean(e ** 2))), "MAPE": float(np.mean(r["ape"])),
                     "Directional accuracy": float(np.mean(r["hit"])) if r["hit"] else np.nan})
    out = pd.DataFrame(rows).set_index("Model")
    if "Naive (no change)" in out.index:
        base = out.at["Naive (no change)", "RMSE"]
        out["Skill vs naive"] = 1 - out["RMSE"] / base
        out["Beats naive?"] = np.where(out["Skill vs naive"] > 0, "Yes", "No")
        out.loc["Naive (no change)", "Beats naive?"] = "baseline"
    return out


# ------------------------------------------------------------------ tool
MODEL_KEYS = {"arima": "ARIMA (auto order)", "holt": "Holt-Winters (damped trend)", "linear": "Linear regression trend",
              "drift": "Random walk with drift", "ml": "Gradient boosting (ML)", "rf": "Random forest (ML)"}


def run_forecast(x: dict) -> Result:
    t = x["ticker"]
    px = data.price_history(t, "max")
    cur = data.currency(t)
    r = Result(f"{data.info(t).get('longName') or t} ({t}) · Forecast", currency=cur, disclaimer=True)
    if px is None or len(px) < 260:
        r.warnings.append("Need at least one year of daily prices to forecast.")
        return r
    h = int(np.clip(x["horizon"], 1, 252))
    fit_days = int(np.clip(x["fit_years"] * 252, 300, len(px)))
    close = px["Close"].iloc[-max(fit_days, 1300 if (x.get("use_ml") or x.get("use_rf")) else fit_days):]
    fit = close.iloc[-fit_days:]
    y = np.log(fit.values)
    last = float(close.iloc[-1])
    future = pd.bdate_range(close.index[-1] + pd.Timedelta(days=1), periods=h)

    order = arima_order(y[-500:]) if x.get("use_arima") else None
    seasonal = int(x.get("seasonal") or 0)
    fns: dict[str, Callable[[pd.Series], np.ndarray]] = {"Naive (no change)": lambda s: f_naive(np.log(s.values), h)}
    if x.get("use_drift"):
        fns[MODEL_KEYS["drift"]] = lambda s: f_drift(np.log(s.values[-fit_days:]), h)
    if x.get("use_linear"):
        fns[MODEL_KEYS["linear"]] = lambda s: f_linear(np.log(s.values), h, int(x.get("trend_window") or 120))
    if x.get("use_arima"):
        bt_order: dict = {}

        def _arima(s: pd.Series) -> np.ndarray:
            ys = np.log(s.values[-500:])
            if len(s) == len(close):
                return f_arima(ys, h, order, seasonal)          # the live forecast: order from all the data
            # Backtest: the order is chosen once, from data before the first (earliest) test window, so no
            # test result can steer the model choice (choosing on the full sample overstated the hit rate).
            if "o" not in bt_order:
                bt_order["o"] = arima_order(ys)
            return f_arima(ys, h, bt_order["o"], seasonal)
        fns[MODEL_KEYS["arima"]] = _arima
    if x.get("use_holt"):
        fns[MODEL_KEYS["holt"]] = lambda s: f_holt(np.log(s.values[-500:]), h)
    if x.get("use_ml"):
        fns[MODEL_KEYS["ml"]] = lambda s: f_ml(s, h, "gbm")
    if x.get("use_rf"):
        fns[MODEL_KEYS["rf"]] = lambda s: f_ml(s, h, "rf")
    if x.get("use_prophet"):
        if prophet_available():
            fns["Prophet"] = lambda s: f_prophet(s.iloc[-fit_days:], h)
        else:
            r.warnings.append("Prophet is not installed (pip install prophet); skipped.")

    preds = {}
    for name, fn in fns.items():
        try:
            preds[name] = np.exp(fn(close))
        except Exception as e:
            r.warnings.append(f"{name} failed: {e}")
    bt = pd.DataFrame()
    if x.get("backtest", True):
        bt = walk_forward(close, h, fns, int(np.clip(x.get("origins") or 12, 4, 40)))
    # ensemble: inverse-RMSE weights from the backtest (equal weights without one), naive excluded
    members = [m for m in preds if m != "Naive (no change)"]
    if members:
        if not bt.empty and all(m in bt.index for m in members):
            w = np.array([1 / bt.at[m, "RMSE"] for m in members])
        else:
            w = np.ones(len(members))
        w = w / w.sum()
        preds["Ensemble"] = np.exp(sum(wi * np.log(preds[m]) for wi, m in zip(w, members)))
        r.notes.append("Ensemble = weighted average of the models (weights ∝ 1 / backtest RMSE).")
    mc = monte_carlo(close, h, int(np.clip(x.get("sims") or 5000, 100, 50000)), int(x.get("mc_lookback") or 756), seed=0, drift=bool(x.get("mc_drift", True)))
    target = x.get("target") or last * 1.10

    # summary card
    ens = preds.get("Ensemble", preds["Naive (no change)"])
    r.metric("Last close", last, "price")
    r.metric(f"Ensemble in {h} trading days", float(ens[-1]), "price", sub=f"{(ens[-1] / last - 1) * 100:+.1f}%", tone="gold")
    r.metric("Monte Carlo median", float(mc["p50"][-1]), "price", sub=f"90% range {mc['p5'][-1]:,.2f} – {mc['p95'][-1]:,.2f}")
    r.metric(f"Chance above {target:,.2f}", prob_above(mc["final"], target), "pct", help="Share of simulated paths that finish above the target price.")
    r.metric("Annualised volatility", mc["sigma"] * np.sqrt(252), "pct")
    if not bt.empty and "Skill vs naive" in bt:
        best = bt.drop(index="Naive (no change)", errors="ignore")["Skill vs naive"]
        if len(best):
            winners = int((best > 0).sum())
            r.metric("Models beating naive", f"{winners} of {len(best)}", "text", tone="up" if winners else "down",
                     help="Lower RMSE than 'price stays the same' in the walk-forward backtest.")

    # tables
    ft = pd.DataFrame({"Model": list(preds), f"Price in {h} days": [float(p[-1]) for p in preds.values()],
                       "Change": [float(p[-1] / last - 1) for p in preds.values()]})
    if not bt.empty:
        ft = ft.merge(bt[["RMSE", "MAPE", "Directional accuracy"]].reset_index(), on="Model", how="left")
    r.tables.append(Table("Forecast summary", ft, fmt={f"Price in {h} days": "price", "Change": "pct", "RMSE": "price", "MAPE": "pct", "Directional accuracy": "pct"},
                          currency=cur))
    if not bt.empty:
        r.tables.append(Table("Walk-forward backtest (honest out-of-sample scores)", bt.reset_index(), currency=cur,
                              fmt={"Tests": "int", "RMSE": "price", "MAPE": "pct", "Directional accuracy": "pct", "Skill vs naive": "pct"},
                              note=f"Each model was refitted at {int(bt['Tests'].max())} past dates using only earlier data and scored on the price {h} trading days later. "
                                   "Skill > 0 means a lower error than 'no change'. Directional accuracy near 50% is a coin flip. "
                                   f"With only {int(bt['Tests'].max())} test dates, small differences in either direction are likely to be luck."))
        if (bt.drop(index="Naive (no change)", errors="ignore")["Skill vs naive"] <= 0).all():
            r.notes.append("No model beat the naive 'no change' forecast in the backtest, which is normal for stock prices. Treat the point forecasts as noise; the Monte Carlo range is the more useful output.")
    if order:
        r.notes.append(f"ARIMA order chosen by AIC: {order}.")

    # charts
    hist = close.iloc[-min(len(close), max(120, 3 * h)):]
    fig = go.Figure(go.Scatter(x=hist.index, y=hist.values, name="History", line={"color": charts.NAVY, "width": 2}))
    for i, (name, p) in enumerate(preds.items()):
        fig.add_trace(go.Scatter(x=future, y=p, name=name, line={"width": 3 if name == "Ensemble" else 1.5, "dash": "solid" if name == "Ensemble" else "dot",
                                                                 "color": charts.GOLD if name == "Ensemble" else charts.PALETTE[i % len(charts.PALETTE)]}))
    r.charts.append(("Model forecasts", charts.base(fig, f"{t}: forecasts for the next {h} trading days")))
    r.charts.append(("Monte Carlo fan chart", charts.fan(future, {k: mc[k] for k in ("p5", "p25", "p50", "p75", "p95")}, hist,
                                                         f"Monte Carlo ({len(mc['final']):,} paths): 5th–95th percentile", target)))
    hfig = go.Figure(go.Histogram(x=mc["final"], nbinsx=60, marker_color=charts.BLUE, name="Final price"))
    hfig.add_shape(type="line", x0=target, x1=target, xref="x", yref="paper", y0=0, y1=1, line={"color": charts.RED, "dash": "dash"})
    r.charts.append(("Distribution of simulated prices", charts.base(hfig, f"Simulated price in {h} days (red = target)", legend=False)))
    # technicals
    ind = indicator_frame(px.iloc[-max(400, 260):])
    view = ind.iloc[-int(x.get("chart_days") or 250):]
    pv = px.loc[view.index]
    tfig = charts.candles(pv, f"{t}: price, moving averages and Bollinger Bands", mas=(), volume=False, height=480)
    for col, colr in (("SMA 20", charts.TEAL), ("SMA 50", charts.GOLD), ("SMA 200", charts.PURPLE)):
        tfig.add_trace(go.Scatter(x=view.index, y=view[col], name=col, line={"width": 1.2, "color": colr}))
    tfig.add_trace(go.Scatter(x=view.index, y=view["Bollinger Upper"], name="Bollinger upper", line={"width": 1, "color": "rgba(128,128,128,.7)", "dash": "dot"}))
    tfig.add_trace(go.Scatter(x=view.index, y=view["Bollinger Lower"], name="Bollinger lower", line={"width": 1, "color": "rgba(128,128,128,.7)", "dash": "dot"},
                              fill="tonexty", fillcolor="rgba(128,128,128,.07)"))
    sr = support_resistance(px.iloc[-250:])
    for lv in sr["resistance"]:
        tfig.add_shape(type="line", xref="paper", x0=0, x1=1, y0=lv, y1=lv, line={"color": charts.RED, "width": 1, "dash": "dash"})
    for lv in sr["support"]:
        tfig.add_shape(type="line", xref="paper", x0=0, x1=1, y0=lv, y1=lv, line={"color": charts.GREEN, "width": 1, "dash": "dash"})
    r.charts.append(("Technical chart", tfig))
    from plotly.subplots import make_subplots
    sub = make_subplots(rows=3, cols=1, shared_xaxes=True, vertical_spacing=0.06, subplot_titles=("RSI (14)", "MACD (12, 26, 9)", "Volume vs 20-day average"))
    sub.add_trace(go.Scatter(x=view.index, y=view["RSI 14"], name="RSI", line={"color": charts.BLUE}), row=1, col=1)
    for lv in (30, 70):
        sub.add_shape(type="line", xref="x domain", x0=0, x1=1, y0=lv, y1=lv, row=1, col=1, line={"color": "grey", "dash": "dot", "width": 1})
    sub.add_trace(go.Scatter(x=view.index, y=view["MACD"], name="MACD", line={"color": charts.BLUE}), row=2, col=1)
    sub.add_trace(go.Scatter(x=view.index, y=view["Signal"], name="Signal", line={"color": charts.GOLD}), row=2, col=1)
    sub.add_trace(go.Bar(x=view.index, y=view["Histogram"], name="Histogram", marker_color=[charts.GREEN if v >= 0 else charts.RED for v in view["Histogram"].fillna(0)]), row=2, col=1)
    sub.add_trace(go.Bar(x=view.index, y=view["Volume"], name="Volume", marker_color="rgba(128,128,128,.5)"), row=3, col=1)
    sub.add_trace(go.Scatter(x=view.index, y=view["Volume SMA 20"], name="Volume 20-day avg", line={"color": charts.ORANGE}), row=3, col=1)
    r.charts.append(("RSI, MACD and volume", charts.base(sub, "", 620)))
    lastrow = ind.iloc[-1]
    sig = []
    rv = lastrow["RSI 14"]
    sig.append(("RSI 14", rv, "Overbought (>70)" if rv > 70 else "Oversold (<30)" if rv < 30 else "Neutral"))
    sig.append(("MACD histogram", lastrow["Histogram"], "Bullish (MACD above signal)" if lastrow["Histogram"] > 0 else "Bearish (MACD below signal)"))
    sig.append(("Price vs 50-day avg", last / lastrow["SMA 50"] - 1 if pd.notna(lastrow["SMA 50"]) else np.nan, "Above" if last > (lastrow["SMA 50"] or 0) else "Below"))
    sig.append(("Price vs 200-day avg", last / lastrow["SMA 200"] - 1 if pd.notna(lastrow["SMA 200"]) else np.nan,
                "Above (long-term uptrend)" if pd.notna(lastrow["SMA 200"]) and last > lastrow["SMA 200"] else "Below (long-term downtrend)"))
    bw = (lastrow["Bollinger Upper"] - lastrow["Bollinger Lower"])
    pos = (last - lastrow["Bollinger Lower"]) / bw if bw else np.nan
    sig.append(("Position in Bollinger Bands", pos, "Near upper band" if pos > 0.8 else "Near lower band" if pos < 0.2 else "Mid-band"))
    sig.append(("ATR 14 (% of price)", lastrow["ATR 14"] / last, "Typical daily range"))
    sig.append(("Volume vs 20-day avg", lastrow["Volume"] / lastrow["Volume SMA 20"] - 1 if lastrow["Volume SMA 20"] else np.nan, "Volume trend"))
    st = pd.DataFrame(sig, columns=["Indicator", "Value", "Reading"])
    r.tables.append(Table("Technical indicators (latest)", st, fmt={"Value": "num"},
                          row_fmt={"Price vs 50-day avg": "pct", "Price vs 200-day avg": "pct", "Position in Bollinger Bands": "pct", "ATR 14 (% of price)": "pct",
                                   "Volume vs 20-day avg": "pct"}))
    r.tables.append(Table("Support and resistance (last year, swing highs/lows)",
                          pd.DataFrame({"Level": ["Resistance"] * len(sr["resistance"]) + ["Support"] * len(sr["support"]),
                                        "Price": sr["resistance"] + sr["support"],
                                        "Distance": [v / last - 1 for v in sr["resistance"] + sr["support"]]}),
                          fmt={"Price": "price", "Distance": "pct"}, currency=cur))
    r.tables.append(Table("Indicator history", ind.iloc[-500:].round(4).rename_axis("Date"), fmt={"*": "num", "Volume": "int", "Volume SMA 20": "int"}, currency=cur))
    r.data["forecast"] = {"h": h, "ensemble": float(ens[-1]), "mc_p5": float(mc["p5"][-1]), "mc_p50": float(mc["p50"][-1]), "mc_p95": float(mc["p95"][-1]),
                          "last": last, "vol": mc["sigma"] * np.sqrt(252)}
    return r


register(Tool(
    id="forecast", name="Stock forecasting", group="Markets", icon="⌁", order=40,
    desc="Technical indicators (SMA, EMA, RSI, MACD, Bollinger, ATR, support/resistance), ARIMA, Holt-Winters, regression and ML forecasts, a Monte Carlo fan chart, and an honest walk-forward backtest against a naive baseline.",
    fields=[
        Field("ticker", "Company", "ticker", "AAPL"),
        Field("horizon", "Horizon (trading days)", "int", 21, help="21 ≈ one month, 63 ≈ one quarter, 252 ≈ one year."),
        Field("target", "Target price", "number", None, help="For the probability of finishing above it. Blank = 10% above today."),
        Field("sims", "Monte Carlo simulations", "int", 5000),
        Field("fit_years", "Years of history to fit", "number", 3, group="Models"),
        Field("use_arima", "ARIMA (auto order)", "bool", True, group="Models", help="Order chosen by AIC among p, q ≤ 2 on log prices."),
        Field("seasonal", "SARIMA seasonal period (0 = off)", "int", 0, group="Models", help="e.g. 5 for a weekly cycle. Rarely useful for stocks."),
        Field("use_holt", "Holt-Winters exponential smoothing", "bool", True, group="Models"),
        Field("use_linear", "Linear regression trend", "bool", True, group="Models"),
        Field("trend_window", "Trend window (days)", "int", 120, group="Models"),
        Field("use_drift", "Random walk with drift", "bool", True, group="Models"),
        Field("use_ml", "Gradient boosting (ML)", "bool", True, group="Models", help="Learns from lagged returns and indicators (needs ~5 years of data)."),
        Field("use_rf", "Random forest (ML)", "bool", False, group="Models"),
        Field("use_prophet", "Prophet", "bool", False, group="Models", help="Meta's Prophet model. Slower (fits once per backtest date)."),
        Field("backtest", "Walk-forward backtest", "bool", True, group="Backtest"),
        Field("origins", "Backtest test dates", "int", 12, group="Backtest", help="More dates = more reliable scores but slower."),
        Field("mc_lookback", "Monte Carlo lookback (days)", "int", 756, group="Monte Carlo", help="Days of returns used to estimate drift and volatility."),
        Field("mc_drift", "Include historical drift", "bool", True, group="Monte Carlo", help="Off = zero expected return (only volatility)."),
        Field("chart_days", "Days on the technical chart", "int", 250, group="Charts"),
    ],
    run=run_forecast,
))
