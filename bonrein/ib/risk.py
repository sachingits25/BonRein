"""Module 12: risk and portfolio analytics.

Risk of one stock (volatility, beta, Sharpe, Sortino, drawdown, VaR / CVaR) and of a watchlist as a portfolio
(correlations, efficient frontier, maximum-Sharpe and minimum-variance weights).
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from scipy import optimize, stats

from . import charts, data
from .core import Field, Result, Table, Tool, register

TRADING_DAYS = 252


def benchmark_for(ticker: str) -> str:
    """Nifty 50 for Indian stocks, S&P 500 otherwise."""
    return "^NSEI" if ticker.upper().endswith((".NS", ".BO")) else "^GSPC"


def ann_vol(r: pd.Series) -> float:
    """Annualised volatility = daily standard deviation × √252."""
    return float(r.std() * np.sqrt(TRADING_DAYS))


def beta(r: pd.Series, m: pd.Series) -> float:
    """Beta = covariance(stock, market) ÷ variance(market), on the dates both traded."""
    d = pd.concat([r, m], axis=1).dropna()
    if len(d) < 20:
        return np.nan
    return float(np.cov(d.iloc[:, 0], d.iloc[:, 1], ddof=1)[0, 1] / d.iloc[:, 1].var(ddof=1))


def sharpe(r: pd.Series, rf: float = 0.0) -> float:
    """Sharpe = (annualised mean return − risk-free rate) ÷ annualised volatility."""
    v = ann_vol(r)
    return float((r.mean() * TRADING_DAYS - rf) / v) if v else np.nan


def sortino(r: pd.Series, rf: float = 0.0) -> float:
    """Sortino = (annualised mean return − risk-free) ÷ annualised downside deviation (only returns below the
    daily risk-free rate count as risk)."""
    daily_rf = rf / TRADING_DAYS
    dd = np.sqrt(np.mean(np.minimum(r - daily_rf, 0) ** 2)) * np.sqrt(TRADING_DAYS)
    return float((r.mean() * TRADING_DAYS - rf) / dd) if dd else np.nan


def max_dd_from_returns(ret: pd.Series) -> float:
    """Worst fall from a peak, from daily returns. The wealth index starts at 1 before the first return: without that
    start, a fall on day one was never counted (100 -> 90 -> 95 showed -3.2% instead of -10%)."""
    wealth = np.concatenate([[1.0], np.cumprod(1 + np.asarray(ret, dtype=float))])
    return float((wealth / np.maximum.accumulate(wealth) - 1).min())


def drawdown(close: pd.Series) -> pd.Series:
    """Fall from the running peak: price ÷ highest price so far − 1."""
    return close / close.cummax() - 1


def var_historical(r: pd.Series, conf: float = 0.95) -> float:
    """Historical Value at Risk: the loss exceeded on only (1 − conf) of days (a positive number)."""
    return float(-np.quantile(r.dropna(), 1 - conf))


def cvar_historical(r: pd.Series, conf: float = 0.95) -> float:
    """Conditional VaR (expected shortfall): the average loss on days worse than the VaR."""
    v = var_historical(r, conf)
    tail = r[r <= -v]
    return float(-tail.mean()) if len(tail) else v


def var_parametric(r: pd.Series, conf: float = 0.95) -> float:
    """Normal-distribution VaR = −(mean + z × standard deviation), z = the (1 − conf) quantile of the normal."""
    z = stats.norm.ppf(1 - conf)
    return float(-(r.mean() + z * r.std()))


def cvar_parametric(r: pd.Series, conf: float = 0.95) -> float:
    """Normal-distribution CVaR = −mean + standard deviation × φ(z) ÷ (1 − conf)."""
    z = stats.norm.ppf(1 - conf)
    return float(-r.mean() + r.std() * stats.norm.pdf(z) / (1 - conf))


# ------------------------------------------------------------------ portfolio
def port_stats(w: np.ndarray, mu: np.ndarray, cov: np.ndarray, rf: float = 0.0) -> tuple[float, float, float]:
    """(annual return, annual volatility, Sharpe) of weights w, with annualised mean returns mu and covariance cov."""
    ret = float(w @ mu)
    vol = float(np.sqrt(w @ cov @ w))
    return ret, vol, (ret - rf) / vol if vol else np.nan


def _solve(obj, n: int, max_w: float, extra: list | None = None) -> np.ndarray:
    cons = [{"type": "eq", "fun": lambda w: w.sum() - 1}] + (extra or [])
    best = None
    for start in (np.full(n, 1 / n), np.eye(n)[0] * 0.5 + 0.5 / n):
        res = optimize.minimize(obj, start, method="SLSQP", bounds=[(0, max_w)] * n, constraints=cons, options={"maxiter": 500, "ftol": 1e-12})
        if res.success and (best is None or res.fun < best.fun):
            best = res
    if best is None:
        raise ValueError("The optimiser could not find a solution: raise the maximum weight per stock.")
    w = np.clip(best.x, 0, None)
    return w / w.sum()


def min_variance(cov: np.ndarray, max_w: float = 1.0) -> np.ndarray:
    """Long-only weights with the lowest volatility."""
    return _solve(lambda w: w @ cov @ w, len(cov), max_w)


def max_sharpe(mu: np.ndarray, cov: np.ndarray, rf: float = 0.0, max_w: float = 1.0) -> np.ndarray:
    """Long-only weights with the highest Sharpe ratio (the tangency portfolio)."""
    return _solve(lambda w: -(w @ mu - rf) / np.sqrt(w @ cov @ w), len(mu), max_w)


def frontier(mu: np.ndarray, cov: np.ndarray, points: int = 30, max_w: float = 1.0) -> pd.DataFrame:
    """Efficient frontier: for target returns between the minimum-variance return and the highest achievable,
    the lowest-volatility long-only portfolio."""
    w0 = min_variance(cov, max_w)
    lo = float(w0 @ mu)
    hi = float(np.sort(mu)[::-1][: int(np.ceil(1 / max_w))].mean()) if max_w < 1 else float(mu.max())
    rows = []
    for tgt in np.linspace(lo, hi * 0.999, points):
        try:
            w = _solve(lambda w: w @ cov @ w, len(mu), max_w, [{"type": "eq", "fun": lambda w, t=tgt: w @ mu - t}])
            rows.append({"Return": float(w @ mu), "Volatility": float(np.sqrt(w @ cov @ w))})
        except ValueError:
            continue
    return pd.DataFrame(rows)


# ------------------------------------------------------------------ tools
def run_risk(x: dict) -> Result:
    t = x["ticker"]
    bench = x.get("benchmark") or benchmark_for(t)
    px = data.close_prices([t, bench], x.get("period") or "5y")
    cur = data.currency(t)
    r = Result(f"{data.info(t).get('longName') or t} ({t}) · Risk analytics", currency=cur, disclaimer=True)
    if t not in px or px[t].dropna().shape[0] < 60:
        r.warnings.append("Not enough price history for risk statistics (need 60+ days).")
        return r
    close = px[t].dropna()
    ret = close.pct_change().dropna()
    mret = px[bench].pct_change().dropna() if bench in px else pd.Series(dtype=float)
    rf, conf = x["rf"], x["confidence"]
    dd = drawdown(close)
    b = beta(ret, mret) if len(mret) else np.nan
    r.metric("Annualised volatility", ann_vol(ret), "pct")
    r.metric(f"Beta vs {bench}", b, "num", help="1.0 = moves with the market; 1.5 = moves 50% more.")
    r.metric("Sharpe ratio", sharpe(ret, rf), "num", help="Return above the risk-free rate per unit of volatility.")
    r.metric("Sortino ratio", sortino(ret, rf), "num", help="Like Sharpe but only downside moves count as risk.")
    r.metric("Maximum drawdown", float(dd.min()), "pct", tone="down", sub=f"on {dd.idxmin():%Y-%m-%d}")
    r.metric(f"1-day VaR ({conf * 100:.0f}%)", var_historical(ret, conf), "pct", help="Historical: losses worse than this happened on only "
             f"{(1 - conf) * 100:.0f}% of days.")
    r.metric(f"1-day CVaR ({conf * 100:.0f}%)", cvar_historical(ret, conf), "pct", help="Average loss on those worst days.")
    pos = x.get("position") or 0
    rows = []
    for lab, fn in (("Historical VaR", var_historical), ("Parametric VaR (normal)", var_parametric),
                    ("Historical CVaR", cvar_historical), ("Parametric CVaR (normal)", cvar_parametric)):
        v1 = fn(ret, conf)
        rows.append({"Measure": lab, "1-day loss": v1, "10-day loss (√10 rule)": v1 * np.sqrt(10),
                     "1-day loss on position": v1 * pos if pos else None})
    r.tables.append(Table(f"Value at Risk ({conf * 100:.0f}% confidence)", pd.DataFrame(rows),
                          fmt={"1-day loss": "pct", "10-day loss (√10 rule)": "pct", "1-day loss on position": "money"}, currency=cur,
                          note="Parametric figures assume normally distributed returns, which understates crash risk (fat tails)."))
    stats_rows = []
    for lab, s_ in ((t, ret), (bench, mret)):
        if len(s_) < 20:
            continue
        c = (1 + s_).prod()
        yrs = len(s_) / TRADING_DAYS
        stats_rows.append({"Series": lab, "Annual return (CAGR)": c ** (1 / yrs) - 1, "Volatility": ann_vol(s_), "Sharpe": sharpe(s_, rf),
                           "Sortino": sortino(s_, rf), "Max drawdown": max_dd_from_returns(s_),
                           "Worst day": float(s_.min()), "Best day": float(s_.max()), "Skew": float(s_.skew()), "Excess kurtosis": float(s_.kurt())})
    r.tables.append(Table("Risk and return vs benchmark", pd.DataFrame(stats_rows),
                          fmt={"Annual return (CAGR)": "pct", "Volatility": "pct", "Sharpe": "num", "Sortino": "num", "Max drawdown": "pct", "Worst day": "pct",
                               "Best day": "pct", "Skew": "num", "Excess kurtosis": "num"}))
    fig = go.Figure(go.Scatter(x=dd.index, y=dd.values, fill="tozeroy", line={"color": charts.RED, "width": 1}, name="Drawdown"))
    r.charts.append(("Drawdown", charts.base(fig, "Drawdown from previous peak", legend=False)))
    r.charts[-1][1].update_yaxes(tickformat=".0%")
    rv = ret.rolling(63).std() * np.sqrt(TRADING_DAYS)
    rb = pd.Series({d: beta(ret.loc[:d].iloc[-252:], mret) for d in ret.index[252::21]}) if len(mret) and len(ret) > 300 else pd.Series(dtype=float)
    r.charts.append(("Rolling volatility", charts.line(rv.rename("3-month volatility"), "Rolling 3-month volatility (annualised)", pct_axis=True)))
    if len(rb):
        r.charts.append(("Rolling beta", charts.line(rb.rename("1-year beta"), f"Rolling 1-year beta vs {bench}")))
    hfig = go.Figure(go.Histogram(x=ret, nbinsx=80, marker_color=charts.BLUE, name="Daily returns"))
    v = var_historical(ret, conf)
    hfig.add_shape(type="line", x0=-v, x1=-v, xref="x", yref="paper", y0=0, y1=1, line={"color": charts.RED, "dash": "dash"})
    r.charts.append(("Return distribution", charts.base(hfig, f"Daily returns (red line = {conf * 100:.0f}% VaR)", legend=False)))
    r.charts[-1][1].update_xaxes(tickformat=".0%")
    r.data["risk"] = {"vol": ann_vol(ret), "beta": b, "max_dd": float(dd.min()), "var": v, "sharpe": sharpe(ret, rf)}
    return r


def run_portfolio(x: dict) -> Result:
    tickers = list(dict.fromkeys(str(t).strip().upper() for t in x.get("tickers") or [] if str(t).strip()))  # "infy.ns" crashed
    if len(tickers) < 2:
        raise ValueError("Enter at least two tickers for a portfolio.")
    px = data.close_prices(tickers, x.get("period") or "5y").dropna(axis=1, thresh=120)
    missing = [t for t in tickers if t not in px.columns]
    px = px.dropna()
    r = Result("Portfolio analytics", disclaimer=True)
    if missing:
        r.warnings.append(f"No price history for {', '.join(missing)}; left out.")
    curs = {data.currency(t) for t in px.columns}
    if len(curs) > 1:
        r.warnings.append("Mixed currencies (₹ and $): returns are in each stock's own currency, so currency moves are ignored.")
    if px.shape[1] < 2 or len(px) < 60:
        r.warnings.append("Need at least two stocks with 60+ overlapping days of prices.")
        return r
    ret = px.pct_change().dropna()
    mu = ret.mean().values * TRADING_DAYS
    cov = ret.cov().values * TRADING_DAYS
    rf, max_w = x["rf"], max(x["max_weight"], 1 / px.shape[1] + 1e-9)
    names = list(px.columns)
    corr = ret.corr()
    r.tables.append(Table("Correlation matrix (daily returns)", corr.rename_axis(""), fmt={"*": "num"}, heat=True))
    r.charts.append(("Correlation heatmap", charts.heatmap(corr, "Correlation of daily returns", ".2f", center=0, colorscale="RdBu")))
    w_mv, w_ms = min_variance(cov, max_w), max_sharpe(mu, cov, rf, max_w)
    w_eq = np.full(len(names), 1 / len(names))
    cur_w = None
    if x.get("weights"):
        vals = [float(v) for v in str(x["weights"]).replace("%", "").split(",") if v.strip()]
        if len(vals) == len(tickers) and sum(vals) > 0:
            m = {t: v for t, v in zip(tickers, vals)}
            cur_w = np.array([m[n] for n in names], dtype=float)
            cur_w = cur_w / cur_w.sum()
        else:
            r.warnings.append(f"Your weights: {len(vals)} numbers for {len(tickers)} tickers (they must match and add up "
                              "to more than 0), so that row is left out.")
    ports = {"Equal weight": w_eq, "Minimum variance": w_mv, "Maximum Sharpe": w_ms}
    if cur_w is not None:
        ports = {"Your weights": cur_w, **ports}
    rows = []
    for nm, w in ports.items():
        ret_, vol_, sh_ = port_stats(w, mu, cov, rf)
        pr = ret.values @ w
        rows.append({"Portfolio": nm, "Expected return": ret_, "Volatility": vol_, "Sharpe": sh_,
                     "VaR 95% (1-day)": var_historical(pd.Series(pr), 0.95), "Max drawdown": max_dd_from_returns(pd.Series(pr))})
    r.tables.append(Table("Portfolio comparison", pd.DataFrame(rows),
                          fmt={"Expected return": "pct", "Volatility": "pct", "Sharpe": "num", "VaR 95% (1-day)": "pct", "Max drawdown": "pct"},
                          note="Expected returns are historical averages, which are a poor guide to the future; the optimiser leans hard on them."))
    wt = pd.DataFrame({nm: w for nm, w in ports.items()}, index=names)
    r.tables.append(Table("Weights", wt.rename_axis("Ticker"), fmt={"*": "pct"}))
    fr = frontier(mu, cov, 25, max_w)
    fig = go.Figure()
    rng = np.random.default_rng(0)
    rand = rng.dirichlet(np.ones(len(names)), 1500)
    rand = rand[(rand <= max_w + 1e-9).all(axis=1)]
    if len(rand):
        rs = np.array([port_stats(w, mu, cov, rf) for w in rand])
        fig.add_trace(go.Scatter(x=rs[:, 1], y=rs[:, 0], mode="markers", name="Random portfolios",
                                 marker={"size": 4, "color": rs[:, 2], "colorscale": "Viridis", "opacity": 0.5, "showscale": False}))
    if not fr.empty:
        fig.add_trace(go.Scatter(x=fr["Volatility"], y=fr["Return"], mode="lines", name="Efficient frontier", line={"color": charts.GOLD, "width": 3}))
    for nm, w in ports.items():
        ret_, vol_, _ = port_stats(w, mu, cov, rf)
        fig.add_trace(go.Scatter(x=[vol_], y=[ret_], mode="markers+text", text=[nm], textposition="top center", name=nm, marker={"size": 13, "symbol": "star"}))
    for i, n in enumerate(names):
        fig.add_trace(go.Scatter(x=[np.sqrt(cov[i, i])], y=[mu[i]], mode="markers+text", text=[n], textposition="bottom center", showlegend=False,
                                 marker={"size": 8, "color": "grey"}))
    charts.base(fig, "Efficient frontier (long only)", xtitle="Volatility", ytitle="Expected return")
    fig.update_xaxes(tickformat=".0%")
    fig.update_yaxes(tickformat=".0%")
    r.charts.append(("Efficient frontier", fig))
    r.charts.append(("Maximum-Sharpe allocation", charts.pie(names, w_ms, "Maximum-Sharpe weights")))
    r.charts.append(("Minimum-variance allocation", charts.pie(names, w_mv, "Minimum-variance weights")))
    reb = (px / px.iloc[0] * 100)
    r.charts.append(("Performance rebased to 100", charts.line(reb, "Price performance (rebased to 100)")))
    ms = port_stats(w_ms, mu, cov, rf)
    r.metric("Max-Sharpe expected return", ms[0], "pct")
    r.metric("Max-Sharpe volatility", ms[1], "pct")
    r.metric("Max-Sharpe ratio", ms[2], "num", tone="gold")
    r.metric("Min-variance volatility", port_stats(w_mv, mu, cov, rf)[1], "pct")
    r.metric("Average correlation", float(corr.values[np.triu_indices(len(names), 1)].mean()), "num",
             help="Lower correlation = more diversification benefit.")
    return r


register(Tool(
    id="risk", name="Risk analytics", group="Markets", icon="⚠", order=41,
    desc="Volatility, beta vs Nifty 50 / S&P 500, Sharpe, Sortino, drawdowns, and Value at Risk / CVaR (historical and parametric).",
    fields=[
        Field("ticker", "Company", "ticker", "AAPL"),
        Field("benchmark", "Benchmark", "text", "", help="Blank = ^NSEI (Nifty 50) for Indian stocks, ^GSPC (S&P 500) otherwise."),
        Field("period", "Period", "select", "5y", options=["1y", "2y", "5y", "10y", "max"]),
        Field("rf", "Risk-free rate", "percent", 0.043, help="Annual. US ≈ 4.3%, India ≈ 6.8%."),
        Field("confidence", "VaR confidence", "percent", 0.95, help="95% or 99% are standard."),
        Field("position", "Position size (optional)", "number", None, help="Money invested, to show VaR in currency."),
    ],
    run=run_risk,
))
register(Tool(
    id="portfolio", name="Portfolio optimiser", group="Markets", icon="◔", order=42,
    desc="Correlation matrix for a watchlist, efficient frontier, and maximum-Sharpe and minimum-variance portfolios with allocation charts.",
    fields=[
        Field("tickers", "Watchlist", "tickers", ["RELIANCE.NS", "TCS.NS", "HDFCBANK.NS", "INFY.NS", "TATASTEEL.NS"],
              help="Comma-separated tickers (2-30)."),
        Field("weights", "Your current weights (optional)", "text", "", help="Comma-separated, same order as the tickers, e.g. 30, 20, 20, 15, 15."),
        Field("period", "History", "select", "5y", options=["1y", "2y", "5y", "10y"]),
        Field("rf", "Risk-free rate", "percent", 0.068),
        Field("max_weight", "Maximum weight per stock", "percent", 0.40, help="Caps concentration; 100% allows a single-stock portfolio."),
    ],
    run=run_portfolio,
))
