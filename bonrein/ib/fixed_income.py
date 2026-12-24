"""Section 5: bond calculator, Black-Scholes options, credit analysis with a synthetic rating, and a capital structure optimiser."""
from __future__ import annotations

import math

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from scipy import optimize, stats

from . import charts, data
from .core import Field, Result, Table, Tool, register, safe_div
from .dcf import DEFAULTS
from .diligence import altman_z

# Interest coverage → rating → default spread over the risk-free rate, for large non-financial companies.
# Approximate; modelled on Aswath Damodaran's published table (updated each January). Edit to match current data.
RATINGS = [(8.5, "AAA", 0.0059), (6.5, "AA", 0.0070), (5.5, "A+", 0.0092), (4.25, "A", 0.0107), (3.0, "A-", 0.0121), (2.5, "BBB", 0.0147),
           (2.25, "BB+", 0.0174), (2.0, "BB", 0.0231), (1.75, "B+", 0.0285), (1.5, "B", 0.0348), (1.25, "B-", 0.0416), (0.8, "CCC", 0.0650),
           (0.65, "CC", 0.0900), (0.2, "C", 0.1150), (-1e18, "D", 0.1500)]


# ================================================================== bonds
def _times(years: float, freq: int) -> np.ndarray:
    """Times (in coupon periods) of the remaining cash flows. A fractional first period means we are part-way through a coupon period."""
    n = int(math.ceil(years * freq - 1e-9))
    w = years * freq - (n - 1)  # fraction of the current period still to run (1 = just paid a coupon)
    return np.arange(n) + w


def bond_price(face: float, coupon: float, ytm: float, years: float, freq: int = 2) -> dict:
    """Dirty (full) price = Σ cash flow ÷ (1 + y/f)^t, clean price = dirty − accrued interest.
    Macaulay duration = PV-weighted average time (years); modified duration = Macaulay ÷ (1 + y/f); convexity per the standard formula."""
    if years <= 0:
        raise ValueError("Years to maturity must be positive.")
    t = _times(years, freq)
    c = face * coupon / freq
    cf = np.full(len(t), c)
    cf[-1] += face
    df = (1 + ytm / freq) ** -t
    pv = cf * df
    dirty = float(pv.sum())
    accrued = c * (1 - t[0])
    mac = float((pv * t).sum() / dirty / freq)
    mod = mac / (1 + ytm / freq)
    conv = float((pv * t * (t + 1)).sum() / dirty / freq ** 2 / (1 + ytm / freq) ** 2)
    sched = pd.DataFrame({"Period": t, "Years": t / freq, "Cash flow": cf, "Discount factor": df, "Present value": pv})
    return {"dirty": dirty, "clean": dirty - accrued, "accrued": accrued, "macaulay": mac, "modified": mod, "convexity": conv,
            "dv01": mod * dirty / 10000, "current_yield": face * coupon / (dirty - accrued), "schedule": sched}


def bond_ytm(face: float, coupon: float, clean_price: float, years: float, freq: int = 2) -> float:
    """Yield to maturity: the yield that makes the model clean price equal the market clean price (solved numerically)."""
    f = lambda y: bond_price(face, coupon, y, years, freq)["clean"] - clean_price  # noqa: E731
    return float(optimize.brentq(f, -0.5 * freq + 1e-6, 5.0))


def run_bond(x: dict) -> Result:
    face, cpn, yrs, fq = x["face"], x["coupon"], x["years"], int(x["freq"])
    cur = x.get("currency") or "INR"
    if x.get("solve") == "Yield from price":
        if not x.get("price"):
            raise ValueError("Enter the clean price.")
        y = bond_ytm(face, cpn, x["price"], yrs, fq)
    else:
        y = x["ytm"]
    b = bond_price(face, cpn, y, yrs, fq)
    r = Result("Bond calculator", currency=cur)
    r.metric("Yield to maturity", y, "pct", tone="gold")
    r.metric("Clean price", b["clean"], "price", sub=f"{b['clean'] / face:.2%} of face")
    r.metric("Dirty price", b["dirty"], "price")
    r.metric("Accrued interest", b["accrued"], "price")
    r.metric("Macaulay duration", b["macaulay"], "num", sub="years")
    r.metric("Modified duration", b["modified"], "num", help="% price change for a 1-point (100 bp) change in yield, roughly.")
    r.metric("Convexity", b["convexity"], "num")
    r.metric("DV01", b["dv01"], "price", help="Price change for a 0.01% (1 bp) change in yield.")
    r.metric("Current yield", b["current_yield"], "pct")
    r.tables.append(Table("Cash flows", b["schedule"], fmt={"Period": "num", "Years": "num", "Cash flow": "price", "Discount factor": "num", "Present value": "price"},
                          currency=cur))
    shocks = [-200, -100, -50, -25, 0, 25, 50, 100, 200]
    rows = []
    for bp in shocks:
        p = bond_price(face, cpn, y + bp / 10000, yrs, fq)["dirty"]
        approx = b["dirty"] * (1 - b["modified"] * bp / 1e4 + 0.5 * b["convexity"] * (bp / 1e4) ** 2)
        rows.append({"Yield change (bp)": bp, "New yield": y + bp / 1e4, "Price": p, "Change": p / b["dirty"] - 1, "Duration + convexity estimate": approx})
    r.tables.append(Table("Price sensitivity to yield", pd.DataFrame(rows), fmt={"Yield change (bp)": "int", "New yield": "pct", "Price": "price", "Change": "pct",
                                                                                "Duration + convexity estimate": "price"}, currency=cur))
    ys = np.linspace(max(y - 0.04, 0.0005), y + 0.04, 60)
    curve = pd.Series([bond_price(face, cpn, v, yrs, fq)["clean"] for v in ys], index=(ys * 100).round(2), name="Clean price")
    fig = charts.line(curve, "Price-yield curve (convex)")
    fig.update_xaxes(title="Yield (%)")
    r.charts.append(("Price vs yield", fig))
    return r


# ================================================================== Black-Scholes
def black_scholes(S: float, K: float, T: float, r: float, sigma: float, q: float = 0.0, kind: str = "call") -> dict:
    """Black-Scholes-Merton price and Greeks for a European option with continuous dividend yield q.
    Vega and rho are per 1 percentage point; theta is per calendar day."""
    if T <= 0 or sigma <= 0:
        intrinsic = max(S - K, 0) if kind == "call" else max(K - S, 0)
        return {"price": intrinsic, "delta": float(intrinsic > 0) * (1 if kind == "call" else -1), "gamma": 0.0, "vega": 0.0, "theta": 0.0, "rho": 0.0, "d1": None, "d2": None}
    d1 = (math.log(S / K) + (r - q + sigma ** 2 / 2) * T) / (sigma * math.sqrt(T))
    d2 = d1 - sigma * math.sqrt(T)
    N, n = stats.norm.cdf, stats.norm.pdf
    eq, er = math.exp(-q * T), math.exp(-r * T)
    if kind == "call":
        price = S * eq * N(d1) - K * er * N(d2)
        delta = eq * N(d1)
        theta = -S * eq * n(d1) * sigma / (2 * math.sqrt(T)) - r * K * er * N(d2) + q * S * eq * N(d1)
        rho = K * T * er * N(d2)
    else:
        price = K * er * N(-d2) - S * eq * N(-d1)
        delta = -eq * N(-d1)
        theta = -S * eq * n(d1) * sigma / (2 * math.sqrt(T)) + r * K * er * N(-d2) - q * S * eq * N(-d1)
        rho = -K * T * er * N(-d2)
    return {"price": float(price), "delta": float(delta), "gamma": float(eq * n(d1) / (S * sigma * math.sqrt(T))), "vega": float(S * eq * n(d1) * math.sqrt(T) / 100),
            "theta": float(theta / 365), "rho": float(rho / 100), "d1": d1, "d2": d2}


def implied_vol(price: float, S: float, K: float, T: float, r: float, q: float = 0.0, kind: str = "call") -> float:
    f = lambda s: black_scholes(S, K, T, r, s, q, kind)["price"] - price  # noqa: E731
    try:
        return float(optimize.brentq(f, 1e-4, 5.0))
    except ValueError:
        raise ValueError("No volatility matches that option price (check it's above intrinsic value).")


def prefill_options(x: dict) -> dict:
    t = x["ticker"]
    s = data.snapshot(t)
    px = data.price_history(t, "1y")
    vol = float(px["Close"].pct_change().std() * np.sqrt(252)) if px is not None and len(px) > 30 else 0.25
    m = DEFAULTS["IN" if s["currency"] == "INR" else "US"]
    S = s.get("price")
    return {"spot": S, "strike": round(S, 0) if S else None, "vol": round(vol, 4), "rate": m["rf"], "div_yield": round(s.get("dividend_yield") or 0, 4)}


def run_options(x: dict) -> Result:
    S, K, T, rr, vol, q = x["spot"], x["strike"], x["days"] / 365, x["rate"], x["vol"], x.get("div_yield") or 0
    if not S or not K:
        raise ValueError("Enter the share price and strike (or click 'Load company data').")
    kind = "call" if x["kind"] == "Call" else "put"
    if x.get("market_price"):
        vol = implied_vol(x["market_price"], S, K, T, rr, q, kind)
    cur = data.currency(x["ticker"]) if x.get("ticker") else "USD"
    g = black_scholes(S, K, T, rr, vol, q, kind)
    other = black_scholes(S, K, T, rr, vol, q, "put" if kind == "call" else "call")
    r = Result(f"{x.get('ticker') or ''} {x['kind']} option · Black-Scholes", currency=cur, disclaimer=True)
    r.metric(f"{x['kind']} value", g["price"], "price", tone="gold")
    if x.get("market_price"):
        r.metric("Implied volatility", vol, "pct")
    r.metric("Delta", g["delta"], "num", help="Change in option value for a 1-unit move in the share price.")
    r.metric("Gamma", g["gamma"], "num", help="Change in delta for a 1-unit move in the share price.")
    r.metric("Vega (per 1% vol)", g["vega"], "price")
    r.metric("Theta (per day)", g["theta"], "price", help="Value lost each day from time decay.")
    r.metric("Rho (per 1% rate)", g["rho"], "price")
    call, put = (g, other) if kind == "call" else (other, g)
    parity = call["price"] - put["price"] - (S * math.exp(-q * T) - K * math.exp(-rr * T))
    r.notes.append(f"Put-call parity check: call − put − (S·e^(−qT) − K·e^(−rT)) = {parity:.2e} (should be 0).")
    spots = np.linspace(S * 0.6, S * 1.4, 81)
    val = [black_scholes(s_, K, T, rr, vol, q, kind)["price"] for s_ in spots]
    pay = [max(s_ - K, 0) if kind == "call" else max(K - s_, 0) for s_ in spots]
    fig = go.Figure([go.Scatter(x=spots, y=val, name="Value today", line={"color": charts.GOLD}),
                     go.Scatter(x=spots, y=pay, name="Payoff at expiry", line={"dash": "dash", "color": charts.BLUE}),
                     go.Scatter(x=spots, y=np.array(pay) - g["price"], name="Profit at expiry (after premium)", line={"dash": "dot", "color": charts.GREEN})])
    fig.add_vline(x=S, line={"color": "#888", "dash": "dot"})
    r.charts.append(("Value and payoff", charts.base(fig, f"{x['kind']} value vs share price", xtitle="Share price")))
    gr = pd.DataFrame({k: [black_scholes(s_, K, T, rr, vol, q, kind)[k] for s_ in spots] for k in ("delta", "gamma", "vega", "theta")}, index=spots.round(2))
    r.charts.append(("Greeks", charts.line(gr, "Greeks vs share price")))
    vols = [vol + d for d in (-0.1, -0.05, 0, 0.05, 0.1) if vol + d > 0.01]
    days = [d for d in (7, 30, 60, 90, 180, 365)]
    sens = pd.DataFrame({f"{d}d": [black_scholes(S, K, d / 365, rr, v, q, kind)["price"] for v in vols] for d in days}, index=[f"vol {v:.0%}" for v in vols])
    r.tables.append(Table("Option value: volatility × days to expiry", sens.rename_axis(""), fmt={"*": "price"}, currency=cur, heat=True))
    r.tables.append(Table("Results", pd.DataFrame([{"Item": k, "Value": v} for k, v in (("Call value", call["price"]), ("Put value", put["price"]), ("d1", g["d1"]),
                                                                                       ("d2", g["d2"]), ("Volatility used", vol))]),
                          fmt={"Value": "num"}, row_fmt={"Volatility used": "pct"}))
    return r


# ================================================================== credit
def synthetic_rating(coverage: float | None) -> tuple[str, float]:
    """Rating and default spread from interest coverage (EBIT ÷ interest)."""
    if coverage is None or coverage != coverage:
        return "N/A", float("nan")
    for lo, rating, spread in RATINGS:
        if coverage > lo:
            return rating, spread
    return RATINGS[-1][1], RATINGS[-1][2]


def credit_metrics(f: pd.DataFrame) -> pd.DataFrame:
    """Credit ratios for every year in the statements."""
    def row(item):
        return f.loc[item] if item in f.index else pd.Series(np.nan, index=f.columns)
    ebit, ebitda, intr, debt, cash = row("ebit"), row("ebitda"), row("interest_expense").abs(), row("total_debt"), row("cash")
    eq, cfo, ca, cl = row("equity"), row("cfo"), row("current_assets"), row("current_liabilities")
    out = pd.DataFrame({
        "Interest coverage (EBIT/interest)": ebit / intr.replace(0, np.nan),
        "EBITDA/interest": ebitda / intr.replace(0, np.nan),
        "Debt/EBITDA": debt / ebitda.where(ebitda > 0),
        "Net debt/EBITDA": (debt - cash.fillna(0)) / ebitda.where(ebitda > 0),
        "Debt/equity": debt / eq.where(eq > 0),
        "Cash flow/debt": cfo / debt.replace(0, np.nan),
        "Current ratio": ca / cl.replace(0, np.nan),
    }).T
    out.columns = [str(c)[:10] for c in out.columns]
    return out


def latest_coverage(f: pd.DataFrame, cm: pd.DataFrame) -> tuple[float | None, str]:
    """Coverage for the latest year that has EBIT. A year with EBIT and zero interest is debt-free (infinite coverage,
    top rating). Dropping it as 'no value' had rated the company on an older year's coverage and shown that as current."""
    cols = list(cm.columns)
    ebit = f.loc["ebit"] if "ebit" in f.index else pd.Series(dtype=float)
    intr = f.loc["interest_expense"].abs() if "interest_expense" in f.index else pd.Series(dtype=float)
    yrs = [c for c, e in zip(cols, ebit.values) if pd.notna(e)]
    if not yrs:
        return None, "no EBIT in the statements"
    last = yrs[-1]
    i_last = intr.values[cols.index(last)] if len(intr) else float("nan")
    if pd.notna(i_last) and i_last == 0 and ebit.values[cols.index(last)] > 0:
        return float("inf"), f"{last[:4]}: no interest expense"
    cov = cm.iloc[0].dropna()
    if not len(cov):
        return None, "no interest expense reported"
    used = cov.index[-1]
    return float(cov.iloc[-1]), (f"{used[:4]}" if used == last else f"{used[:4]}, the latest year with interest data ({last[:4]} has none)")


def run_credit(x: dict) -> Result:
    from .statements import load_fundamentals
    f, label, cur = load_fundamentals({**x, "freq": "annual"})
    t = x.get("ticker")
    s = data.snapshot(t) if t and not x.get("file") else {"name": label, "market_cap": None}
    if f.empty:
        raise ValueError("No statements available. Upload them instead.")
    cm = credit_metrics(f)
    c_last, cov_note = latest_coverage(f, cm)
    rating, spread = synthetic_rating(c_last)
    m = DEFAULTS["IN" if cur == "INR" else "US"]
    rf = x.get("rf") or m["rf"]
    kd = rf + spread + (x.get("country_spread") or 0)
    r = Result(f"{s.get('name') or label} · Credit analysis", currency=cur, disclaimer=True)
    r.metric("Synthetic rating", rating, "text", tone="gold", help="Implied by interest coverage, using a Damodaran-style table for large companies.")
    r.metric("Interest coverage", c_last if c_last != float("inf") else "No interest cost", "x" if c_last != float("inf") else "text",
             sub=cov_note)
    r.metric("Default spread", spread, "pct")
    r.metric("Pre-tax cost of debt", kd, "pct", sub="risk-free + spread" + (" + country" if x.get("country_spread") else ""))
    nde = cm.loc["Net debt/EBITDA"].dropna()
    if len(nde):
        r.metric("Net debt / EBITDA", float(nde.iloc[-1]), "x")
    z = altman_z(f, s.get("market_cap"))
    if z["z"] is not None:
        r.metric("Altman Z", z["z"], "num", sub=z["zone"])
    r.tables.append(Table("Credit ratios by year", cm.rename_axis("Ratio"), fmt={"*": "num"}, row_fmt={"Cash flow/debt": "pct"}))
    r.tables.append(Table("Coverage → rating table", pd.DataFrame([{"Coverage above": lo if lo > -1e9 else None, "Rating": rt, "Spread": sp} for lo, rt, sp in RATINGS]),
                          fmt={"Coverage above": "num", "Spread": "pct"}, highlight=[rating],
                          note="Approximate spreads modelled on Damodaran's table for large non-financial firms; refresh with the latest published values."))
    fig = charts.bars(list(cm.columns), {"Interest coverage": cm.iloc[0].values, "Net debt/EBITDA": cm.loc["Net debt/EBITDA"].values}, "Coverage and leverage by year")
    r.charts.append(("Coverage and leverage", fig))
    return r


# ================================================================== capital structure
def optimal_structure(ebit: float, firm_value: float, beta_u: float, rf: float, erp: float, tax: float, g: float = 0.03,
                      ratios: list[float] | None = None, country_spread: float = 0.0) -> pd.DataFrame:
    """Damodaran-style cost of capital approach: for each debt ratio, interest = debt × cost of debt, coverage → rating → cost of debt
    (iterated to be consistent), levered beta = unlevered × (1 + (1 − t) × D/E), cost of equity by CAPM, WACC. Firm value is re-estimated
    with a growing perpetuity whose cash flow is implied by today's value and WACC at the current debt ratio (done by the caller)."""
    ratios = ratios if ratios is not None else [i / 10 for i in range(10)]
    rows = []
    for dv in ratios:
        debt = dv * firm_value
        kd = rf + RATINGS[0][2] + country_spread
        rating = RATINGS[0][1]
        for _ in range(20):
            interest = debt * kd
            cov = ebit / interest if interest else float("inf")
            rating, spread = synthetic_rating(cov)
            new = rf + spread + country_spread
            if abs(new - kd) < 1e-10:
                break
            kd = new
        eff_tax = tax * min(1.0, ebit / interest) if interest and ebit > 0 else (tax if not interest else 0.0)
        bl = beta_u * (1 + (1 - eff_tax) * dv / (1 - dv)) if dv < 1 else float("nan")
        ke = rf + bl * erp
        w = (1 - dv) * ke + dv * kd * (1 - eff_tax)
        rows.append({"Debt ratio": dv, "Debt": debt, "Rating": rating, "Coverage": ebit / interest if interest else None, "Cost of debt": kd,
                     "After-tax cost of debt": kd * (1 - eff_tax), "Levered beta": bl, "Cost of equity": ke, "WACC": w})
    return pd.DataFrame(rows)


def prefill_capstructure(x: dict) -> dict:
    t = x["ticker"]
    s = data.snapshot(t)
    f = data.fundamentals(t)
    m = DEFAULTS["IN" if s["currency"] == "INR" else "US"]
    e, d = s.get("market_cap") or 0, s.get("total_debt") or 0
    bl = s.get("beta") or 1.0
    bu = bl / (1 + (1 - m["tax"]) * d / e) if e else bl
    return {"ebit": data.latest(f, "ebit") if f is not None and not f.empty else None, "equity_value": e or None, "debt": d, "cash": s.get("cash"),
            "beta_u": round(bu, 3), "rf": m["rf"], "erp": m["erp"], "tax": m["tax"]}


def run_capstructure(x: dict) -> Result:
    t = x["ticker"]
    s = data.snapshot(t)
    cur = s["currency"]
    ebit, e, d = x.get("ebit"), x.get("equity_value"), x.get("debt") or 0
    if not ebit or not e:
        raise ValueError("Enter EBIT and the market value of equity (or click 'Load company data').")
    v = e + d
    df = optimal_structure(ebit, v, x["beta_u"], x["rf"], x["erp"], x["tax"], x["g"], country_spread=x.get("country_spread") or 0)
    cur_dv = d / v
    cur_row = optimal_structure(ebit, v, x["beta_u"], x["rf"], x["erp"], x["tax"], x["g"], [cur_dv], x.get("country_spread") or 0).iloc[0]
    fcff = v * (cur_row["WACC"] - x["g"]) / (1 + x["g"])  # cash flow implied by today's value
    df["Firm value"] = [fcff * (1 + x["g"]) / (w - x["g"]) if w > x["g"] else np.nan for w in df["WACC"]]
    best = df.loc[df["WACC"].idxmin()]
    r = Result(f"{s['name']} ({t}) · Capital structure optimiser", currency=cur, disclaimer=True)
    r.metric("Current debt ratio", cur_dv, "pct", sub=f"WACC {cur_row['WACC']:.2%} · rating {cur_row['Rating']}")
    r.metric("Optimal debt ratio", best["Debt ratio"], "pct", tone="gold", sub=f"WACC {best['WACC']:.2%} · rating {best['Rating']}")
    r.metric("Value gain at optimum", best["Firm value"] - v, "money", help="Change in firm value if WACC fell to the optimum (growing perpetuity).")
    if s.get("shares"):
        r.metric("Per share", (best["Firm value"] - v) / s["shares"], "price")
    r.metric("Unlevered beta", x["beta_u"], "num")
    r.tables.append(Table("Cost of capital at each debt ratio", df,
                          fmt={"Debt ratio": "pct", "Debt": "money", "Coverage": "x", "Cost of debt": "pct", "After-tax cost of debt": "pct", "Levered beta": "num",
                               "Cost of equity": "pct", "WACC": "pct", "Firm value": "money"}, currency=cur,
                          note="More debt is cheap (tax shield) until falling coverage drives the rating and cost of debt up, and the cost of equity rises with leverage."))
    fig = go.Figure([go.Scatter(x=df["Debt ratio"], y=df[c], name=c, mode="lines+markers") for c in ("Cost of equity", "After-tax cost of debt", "WACC")])
    fig.add_vline(x=float(best["Debt ratio"]), line={"color": charts.GOLD, "dash": "dash"})
    fig.add_vline(x=cur_dv, line={"color": "#888", "dash": "dot"})
    charts.base(fig, "Cost of capital vs debt ratio (gold = optimum, grey = today)", xtitle="Debt ÷ (debt + equity)")
    fig.update_xaxes(tickformat=".0%")
    fig.update_yaxes(tickformat=".1%")
    r.charts.append(("Cost of capital curve", fig))
    return r


GROUP = "Credit & derivatives"
register(Tool(
    id="bond", name="Bond calculator", group=GROUP, icon="◎", order=60,
    desc="Price from yield or yield from price, accrued interest, Macaulay and modified duration, convexity, DV01, a cash-flow schedule and a rate-shock table.",
    fields=[
        Field("face", "Face value", "number", 1000), Field("coupon", "Coupon rate", "percent", 0.0718),
        Field("years", "Years to maturity", "number", 9.5, help="Fractions allowed: 9.25 on a semi-annual bond means half of the current coupon period has passed, so interest has accrued."),
        Field("freq", "Coupons per year", "select", "2", options=["1", "2", "4", "12"]),
        Field("solve", "Solve for", "select", "Price from yield", options=["Price from yield", "Yield from price"]),
        Field("ytm", "Yield to maturity", "percent", 0.068), Field("price", "Clean price", "number", None),
        Field("currency", "Currency", "select", "INR", options=["INR", "USD"]),
    ],
    run=run_bond, exports=("xlsx", "pdf"),
))
register(Tool(
    id="options", name="Black-Scholes options", group=GROUP, icon="ϐ", order=61,
    desc="European call and put values with dividend yield, all Greeks, implied volatility from a market price, payoff charts and a volatility × time table.",
    fields=[
        Field("ticker", "Underlying", "ticker", "RELIANCE.NS"), Field("kind", "Option", "select", "Call", options=["Call", "Put"]),
        Field("spot", "Share price", "number", None), Field("strike", "Strike", "number", None), Field("days", "Days to expiry", "int", 30),
        Field("vol", "Volatility (annual)", "percent", 0.25, help="Loaded as the last year's historical volatility."),
        Field("rate", "Risk-free rate", "percent", 0.068), Field("div_yield", "Dividend yield", "percent", 0.0),
        Field("market_price", "Market option price (for implied vol)", "number", None),
    ],
    run=run_options, prefill=prefill_options,
))
register(Tool(
    id="credit", name="Credit analysis", group=GROUP, icon="⚖", order=62,
    desc="Coverage, leverage and liquidity ratios by year, a synthetic credit rating and default spread, cost of debt, and the Altman Z-score.",
    fields=[
        Field("ticker", "Company", "ticker", "TATASTEEL.NS"),
        Field("rf", "Risk-free rate", "percent", None, help="Blank = 6.8% India / 4.3% US."),
        Field("country_spread", "Country default spread", "percent", 0.0, help="Extra spread for country risk (Damodaran publishes these), e.g. ~2% for India in USD terms; 0 when using local rates."),
        Field("file", "Or upload statements", "file", None, group="Manual data"), Field("sheet", "Sheet", "select", "", options=[""], group="Manual data"),
        Field("currency", "Currency of uploaded data", "select", "INR", options=["INR", "USD"], group="Manual data"),
    ],
    run=run_credit,
))
register(Tool(
    id="capstructure", name="Capital structure optimiser", group=GROUP, icon="⚙", order=63,
    desc="WACC at debt ratios from 0% to 90%: synthetic rating and cost of debt from interest coverage, re-levered beta and cost of equity; finds the debt ratio with the lowest WACC.",
    fields=[
        Field("ticker", "Company", "ticker", "AAPL"), Field("ebit", "EBIT", "number", None), Field("equity_value", "Market value of equity", "number", None),
        Field("debt", "Debt", "number", None), Field("beta_u", "Unlevered beta", "number", 1.0, help="Business risk without debt: levered beta ÷ (1 + (1 − t) × D/E)."),
        Field("rf", "Risk-free rate", "percent", 0.043), Field("erp", "Equity risk premium", "percent", 0.05), Field("tax", "Tax rate", "percent", 0.21),
        Field("g", "Long-run growth (for firm value)", "percent", 0.03), Field("country_spread", "Country default spread", "percent", 0.0),
    ],
    run=run_capstructure, prefill=prefill_capstructure,
))
