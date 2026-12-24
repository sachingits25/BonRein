"""Section 5 valuation models: dividend discount (DDM), sum-of-the-parts (SOTP), residual income / EVA, and an IPO pricing helper."""
from __future__ import annotations

import math

import numpy as np
import pandas as pd
import plotly.graph_objects as go

from . import charts, data
from .core import Field, Result, Table, Tool, register, safe_div
from .dcf import DEFAULTS, capm


BETA_FLOOR = 0.5


def usable_beta(beta: float | None) -> tuple[float, str | None]:
    """Yahoo betas below 0.5 (sometimes negative) give a cost of equity near or below the risk-free rate, which is not
    credible for a stock. Floor them at 0.5 and say so."""
    if beta is None or not np.isfinite(beta):
        return 1.0, "No beta available; using 1.0."
    if beta < BETA_FLOOR:
        return BETA_FLOOR, f"Reported beta {beta:.2f} is implausibly low for a cost of equity; using {BETA_FLOOR}. Edit it if you disagree."
    return float(beta), None


def market_defaults(ticker: str) -> dict:
    """Risk-free rate, equity risk premium, cost of debt and tax for the ticker's country."""
    return DEFAULTS["IN" if data.currency(ticker) == "INR" else "US"]


# ================================================================== DDM
def gordon(d0: float, g: float, ke: float) -> float:
    """Gordon growth: value = D1 ÷ (ke − g), with D1 = D0 × (1 + g). Needs ke > g."""
    if ke <= g:
        raise ValueError("The cost of equity must be above the long-run growth rate.")
    return d0 * (1 + g) / (ke - g)


def two_stage(d0: float, g1: float, years: int, g2: float, ke: float) -> dict:
    """Dividends grow at g1 for `years`, then at g2 forever. Value = PV(stage-1 dividends) + PV(Gordon value at the end of stage 1)."""
    if ke <= g2:
        raise ValueError("The cost of equity must be above the long-run growth rate.")
    divs = [d0 * (1 + g1) ** t for t in range(1, years + 1)]
    pv1 = sum(d / (1 + ke) ** t for t, d in enumerate(divs, 1))
    tv = divs[-1] * (1 + g2) / (ke - g2) if divs else d0 * (1 + g2) / (ke - g2)
    pv_tv = tv / (1 + ke) ** years
    return {"value": pv1 + pv_tv, "pv_dividends": pv1, "pv_terminal": pv_tv, "dividends": divs}


def three_stage(d0: float, g1: float, n1: int, n2: int, g2: float, ke: float) -> dict:
    """High growth g1 for n1 years, growth fading in a straight line from g1 to g2 over the next n2 years, then g2 forever."""
    if ke <= g2:
        raise ValueError("The cost of equity must be above the long-run growth rate.")
    growth = [g1] * n1 + [g1 + (g2 - g1) * k / (n2 + 1) for k in range(1, n2 + 1)]
    d, divs = d0, []
    for g in growth:
        d *= 1 + g
        divs.append(d)
    n = len(divs)
    pv1 = sum(dv / (1 + ke) ** t for t, dv in enumerate(divs, 1))
    tv = (divs[-1] if divs else d0) * (1 + g2) / (ke - g2)
    return {"value": pv1 + tv / (1 + ke) ** n, "pv_dividends": pv1, "pv_terminal": tv / (1 + ke) ** n, "dividends": divs, "growth": growth}


def annual_dividends(ticker: str) -> pd.Series:
    s = data.dividends(ticker)
    if s is None or s.empty:
        return pd.Series(dtype=float)
    a = s.groupby(s.index.year).sum()
    this_year = pd.Timestamp.today().year
    return a[a.index < this_year] if len(a) > 1 else a  # the current year is incomplete


def prefill_ddm(x: dict) -> dict:
    t = x["ticker"]
    s = data.snapshot(t)
    m = market_defaults(t)
    divs = data.dividends(t)
    d0 = float(divs[divs.index > divs.index.max() - pd.Timedelta(days=365)].sum()) if divs is not None and len(divs) else None
    if not d0 and s.get("dividend_yield") and s.get("price"):
        d0 = s["dividend_yield"] * s["price"]
    a = annual_dividends(t)
    g = None
    if len(a) >= 6 and a.iloc[-6] > 0 and a.iloc[-1] > 0:
        g = (a.iloc[-1] / a.iloc[-6]) ** (1 / 5) - 1
    beta, bnote = usable_beta(s.get("beta"))
    out = {"d0": round(d0, 4) if d0 else None, "rf": m["rf"], "erp": m["erp"], "beta": round(beta, 2),
           "g1": round(min(max(g, 0.0), 0.25), 4) if g is not None else 0.06, "g2": 0.04 if m is DEFAULTS["IN"] else 0.025}
    if not d0:
        out["_warning"] = "This company pays no dividend; a dividend discount model doesn't fit. Use the DCF or residual income model."
    elif bnote:
        out["_note"] = bnote
    return out


def run_ddm(x: dict) -> Result:
    t = x["ticker"]
    s = data.snapshot(t)
    cur = s["currency"]
    d0 = x.get("d0")
    if not d0 or d0 <= 0:
        raise ValueError("Enter the latest annual dividend per share (D0). Companies that pay no dividend can't be valued with a DDM.")
    ke = x.get("ke_override") or capm(x["rf"], x["beta"], x["erp"])
    g1, g2, n1, n2 = x["g1"], x["g2"], int(x["years"]), int(x["fade_years"])
    r = Result(f"{s['name']} ({t}) · Dividend discount model", currency=cur, disclaimer=True)
    if ke - g2 < 0.02:
        r.warnings.append(f"The cost of equity ({ke:.1%}) is within 2 points of long-run growth ({g2:.1%}): the value is extremely sensitive. Check beta and growth.")
    models = {"Gordon growth (single stage)": gordon(d0, g2, ke), f"Two-stage ({n1} yrs at {g1:.1%})": two_stage(d0, g1, n1, g2, ke)["value"],
              f"Three-stage ({n1} high + {n2} fade)": three_stage(d0, g1, n1, n2, g2, ke)["value"]}
    price = s.get("price")
    r.metric("Cost of equity (CAPM)", ke, "pct", help="Risk-free + beta × equity risk premium.")
    for k, v in models.items():
        r.metric(k.split(" (")[0], v, "price", sub=f"{(v / price - 1) * 100:+.0f}% vs price" if price else "", tone="gold" if k.startswith("Two") else "")
    r.metric("Current price", price, "price")
    r.metric("Dividend yield", safe_div(d0, price), "pct")
    ts = three_stage(d0, g1, n1, n2, g2, ke)
    proj = pd.DataFrame({"Year": range(1, len(ts["dividends"]) + 1), "Growth": ts["growth"], "Dividend": ts["dividends"],
                         "Discount factor": [1 / (1 + ke) ** k for k in range(1, len(ts["dividends"]) + 1)]})
    proj["Present value"] = proj["Dividend"] * proj["Discount factor"]
    r.tables.append(Table("Three-stage dividend projection", proj, fmt={"Year": "int", "Growth": "pct", "Dividend": "price", "Discount factor": "num", "Present value": "price"},
                          currency=cur, note=f"Terminal value at year {len(proj)}: PV {ts['pv_terminal']:,.2f} ({ts['pv_terminal'] / ts['value']:.0%} of the value)."))
    kes = [ke + d for d in (-0.02, -0.01, 0, 0.01, 0.02)]
    gs = [g2 + d for d in (-0.01, -0.005, 0, 0.005, 0.01)]
    sens = pd.DataFrame({f"g {g:.1%}": [two_stage(d0, g1, n1, g, k)["value"] if k > g else np.nan for k in kes] for g in gs}, index=[f"ke {k:.1%}" for k in kes])
    r.tables.append(Table("Two-stage value: cost of equity × long-run growth", sens.rename_axis(""), fmt={"*": "price"}, currency=cur, heat=True))
    a = annual_dividends(t)
    if len(a):
        r.charts.append(("Dividend history", charts.bars([str(i) for i in a.index], {"Dividend per share": a.values}, "Dividends per share by year")))
    r.charts.append(("Model comparison", charts.bars(list(models), {"Value per share": list(models.values())}, "Value per share by model", horizontal=True)))
    vals = sens.values[~np.isnan(sens.values)]
    r.data["football"] = {"label": "Dividend discount model", "low": float(np.percentile(vals, 20)), "high": float(np.percentile(vals, 80)), "mid": models[list(models)[1]]}
    return r


# ================================================================== SOTP
def sotp(segments: list[dict], net_debt: float, other: float, shares: float, discount: float) -> dict:
    """Sum of the parts: each segment's metric × multiple (low and high), added up, less net debt, plus other assets
    (investments, stakes) less a holding-company discount on the equity, per share."""
    rows = []
    for sg in segments:
        m, lo, hi = sg.get("metric"), sg.get("mult_low"), sg.get("mult_high")
        if m is None or lo is None:
            continue
        hi = hi if hi is not None else lo
        rows.append({"Segment": sg.get("name") or "Segment", "Metric": m, "Multiple low": lo, "Multiple high": hi, "EV low": m * lo, "EV high": m * hi,
                     "EV mid": m * (lo + hi) / 2})
    df = pd.DataFrame(rows)
    if df.empty:
        raise ValueError("Add at least one segment with a metric and a multiple.")
    out = {"table": df}
    for k in ("low", "mid", "high"):
        ev = float(df[f"EV {k}"].sum())
        eq = (ev - net_debt + other) * (1 - discount)
        out[k] = {"ev": ev, "equity": eq, "per_share": eq / shares if shares else None}
    return out


def prefill_sotp(x: dict) -> dict:
    s = data.snapshot(x["ticker"])
    seg = [{"name": s.get("industry") or "Core business", "metric": s.get("ebitda"), "mult_low": round((s.get("ev_ebitda") or 10) * 0.85, 1),
            "mult_high": round((s.get("ev_ebitda") or 10) * 1.15, 1)}]
    return {"segments": seg, "net_debt": s.get("net_debt"), "shares": s.get("shares"),
            "_note": "Yahoo has no segment data: split the EBITDA into segments yourself and use peer multiples for each."}


def run_sotp(x: dict) -> Result:
    t = x["ticker"]
    s = data.snapshot(t)
    cur = s["currency"]
    shares = x.get("shares") or s.get("shares")
    if not shares:
        raise ValueError("Enter shares outstanding.")
    res = sotp(x.get("segments") or [], x.get("net_debt") or 0, x.get("other") or 0, shares, x.get("discount") or 0)
    r = Result(f"{s['name']} ({t}) · Sum of the parts", currency=cur, disclaimer=True)
    for k in ("low", "mid", "high"):
        r.metric(f"Value per share ({k})", res[k]["per_share"], "price", tone="gold" if k == "mid" else "")
    r.metric("Enterprise value (mid)", res["mid"]["ev"], "money")
    r.metric("Equity value (mid)", res["mid"]["equity"], "money")
    if s.get("price"):
        r.metric("Upside vs price (mid)", res["mid"]["per_share"] / s["price"] - 1, "pct")
    r.tables.append(Table("Segments", res["table"], fmt={"Metric": "money", "Multiple low": "x", "Multiple high": "x", "EV low": "money", "EV high": "money", "EV mid": "money"},
                          currency=cur))
    df = res["table"]
    nd, oth, disc = x.get("net_debt") or 0, x.get("other") or 0, x.get("discount") or 0
    pre = res["mid"]["ev"] - nd + oth
    fig = go.Figure(go.Waterfall(x=list(df["Segment"]) + ["Less net debt", "Plus other assets", "Holding discount", "Equity value"],
                                 measure=["relative"] * len(df) + ["relative", "relative", "relative", "total"],
                                 y=list(df["EV mid"]) + [-nd, oth, -pre * disc, 0], connector={"line": {"color": "#888"}},
                                 increasing={"marker": {"color": charts.GREEN}}, decreasing={"marker": {"color": charts.RED}}, totals={"marker": {"color": charts.GOLD}}))
    r.charts.append(("Value bridge", charts.base(fig, "From segment values to equity value (mid multiples)", legend=False)))
    r.data["football"] = {"label": "Sum of the parts", "low": res["low"]["per_share"], "high": res["high"]["per_share"], "mid": res["mid"]["per_share"]}
    return r


# ================================================================== Residual income / EVA
def residual_income(b0: float, roe0: float, ke: float, payout: float, years: int, roe_end: float | None = None, g: float = 0.0) -> dict:
    """Residual income model. Each year: NI = ROE × opening book value; RI = NI − ke × opening book; book grows by retained profit
    (clean surplus). ROE moves in a straight line from roe0 to roe_end over the years. Value = B0 + PV(RI) + PV(terminal RI),
    terminal = RI(N) × (1 + g) ÷ (ke − g)."""
    if ke <= g:
        raise ValueError("The cost of equity must be above the terminal growth rate.")
    roe_end = roe0 if roe_end is None else roe_end
    b, rows = b0, []
    for k in range(1, years + 1):
        roe = roe0 + (roe_end - roe0) * (k - 1) / max(years - 1, 1)
        ni = roe * b
        ri = ni - ke * b
        rows.append({"Year": k, "Opening book": b, "ROE": roe, "Net income": ni, "Equity charge": ke * b, "Residual income": ri, "PV of RI": ri / (1 + ke) ** k})
        b += ni * (1 - payout)
    df = pd.DataFrame(rows)
    tv = df["Residual income"].iloc[-1] * (1 + g) / (ke - g)
    pv_tv = tv / (1 + ke) ** years
    return {"table": df, "value": b0 + df["PV of RI"].sum() + pv_tv, "pv_ri": float(df["PV of RI"].sum()), "pv_tv": pv_tv}


def eva(ebit: float, tax: float, invested_capital: float, wacc_: float) -> dict:
    """EVA = NOPAT − WACC × invested capital, with NOPAT = EBIT × (1 − tax). ROIC = NOPAT ÷ invested capital."""
    nopat = ebit * (1 - tax)
    return {"nopat": nopat, "roic": safe_div(nopat, invested_capital), "charge": wacc_ * invested_capital, "eva": nopat - wacc_ * invested_capital}


def prefill_ri(x: dict) -> dict:
    t = x["ticker"]
    s = data.snapshot(t)
    m = market_defaults(t)
    f = data.fundamentals(t)
    eq = data.latest(f, "equity") if f is not None and not f.empty else None
    payout = safe_div((s.get("dividend_yield") or 0) * (s.get("price") or 0), s.get("eps")) if s.get("eps") and s["eps"] > 0 else 0.3
    ebit = data.latest(f, "ebit") if f is not None and not f.empty else None
    return {"book": eq or ((s.get("book_value") or 0) * (s.get("shares") or 0)) or None, "roe": round(s.get("roe") or 0.12, 4), "rf": m["rf"], "erp": m["erp"],
            "beta": round(usable_beta(s.get("beta"))[0], 2), "payout": round(min(max(payout or 0, 0), 0.9), 3), "shares": s.get("shares"), "ebit": ebit, "tax": m["tax"],
            "invested": (eq or 0) + (s.get("total_debt") or 0) - (s.get("cash") or 0) or None, "kd": m["kd"]}


def run_ri(x: dict) -> Result:
    t = x["ticker"]
    s = data.snapshot(t)
    cur = s["currency"]
    if not x.get("book") or not x.get("shares"):
        raise ValueError("Enter book equity and shares outstanding (or click 'Load company data').")
    ke = capm(x["rf"], x["beta"], x["erp"])
    roe_end = x.get("roe_end") if x.get("roe_end") is not None else ke
    ri = residual_income(x["book"], x["roe"], ke, x["payout"], int(x["years"]), roe_end, x.get("g") or 0)
    ps = ri["value"] / x["shares"]
    r = Result(f"{s['name']} ({t}) · Residual income and EVA", currency=cur, disclaimer=True)
    r.metric("Value per share (residual income)", ps, "price", tone="gold")
    r.metric("Book value per share", x["book"] / x["shares"], "price")
    r.metric("Cost of equity", ke, "pct")
    r.metric("Current ROE", x["roe"], "pct", sub="above ke creates value" if x["roe"] > ke else "below ke destroys value", tone="up" if x["roe"] > ke else "down")
    if s.get("price"):
        r.metric("Upside vs price", ps / s["price"] - 1, "pct")
    r.tables.append(Table("Residual income projection", ri["table"], fmt={"Year": "int", "Opening book": "money", "ROE": "pct", "Net income": "money", "Equity charge": "money",
                                                                         "Residual income": "money", "PV of RI": "money"}, currency=cur,
                          note=f"Value = book {x['book']:,.0f} + PV of residual income {ri['pv_ri']:,.0f} + PV of terminal {ri['pv_tv']:,.0f}."))
    if x.get("ebit") and x.get("invested"):
        e_, d_ = s.get("market_cap") or x["book"], s.get("total_debt") or 0
        w = (e_ * ke + d_ * x["kd"] * (1 - x["tax"])) / (e_ + d_)
        ev_ = eva(x["ebit"], x["tax"], x["invested"], w)
        r.metric("EVA (latest year)", ev_["eva"], "money", tone="up" if ev_["eva"] > 0 else "down", help="NOPAT − WACC × invested capital.")
        r.metric("ROIC − WACC", (ev_["roic"] or 0) - w, "pct")
        mva = (s.get("market_cap") or 0) + (s.get("net_debt") or 0) - x["invested"] if s.get("market_cap") else None
        rows = [("NOPAT = EBIT × (1 − tax)", ev_["nopat"]), ("Invested capital", x["invested"]), ("WACC", w), ("Capital charge = WACC × capital", ev_["charge"]),
                ("EVA", ev_["eva"]), ("ROIC", ev_["roic"]), ("Market value added (EV − invested capital)", mva)]
        r.tables.append(Table("Economic value added", pd.DataFrame(rows, columns=["Item", "Value"]),
                              row_fmt={"WACC": "pct", "ROIC": "pct"}, fmt={"Value": "money"}, currency=cur))
    r.charts.append(("Residual income", charts.bars([f"Y{k}" for k in ri["table"]["Year"]], {"Residual income": ri["table"]["Residual income"].values,
                                                                                             "PV": ri["table"]["PV of RI"].values}, "Residual income by year")))
    lo = residual_income(x["book"], x["roe"], ke + 0.01, x["payout"], int(x["years"]), roe_end, x.get("g") or 0)["value"] / x["shares"]
    hi = residual_income(x["book"], x["roe"], ke - 0.01, x["payout"], int(x["years"]), roe_end, x.get("g") or 0)["value"] / x["shares"] if ke - 0.01 > (x.get("g") or 0) else ps
    r.data["football"] = {"label": "Residual income", "low": min(lo, hi), "high": max(lo, hi), "mid": ps}
    return r


# ================================================================== IPO helper
def ipo_pricing(metric: float, multiple: float, net_debt: float, ev_basis: bool, pre_shares: float, discount_low: float, discount_high: float,
                fresh_issue: float, ofs_shares: float) -> dict:
    """Price band for an IPO. Fair pre-money equity = multiple × metric (minus net debt if the multiple is an EV multiple);
    the band applies an IPO discount (investors expect a first-day pop). New shares = fresh issue ÷ price."""
    equity = multiple * metric - (net_debt if ev_basis else 0)
    if equity <= 0 or pre_shares <= 0:
        raise ValueError("Fair equity value and pre-IPO shares must be positive.")
    fair = equity / pre_shares
    band = {}
    for k, d in (("low", discount_high), ("high", discount_low)):
        p = fair * (1 - d)
        new = fresh_issue / p if p else 0
        post = pre_shares + new
        band[k] = {"price": p, "new_shares": new, "post_shares": post, "market_cap": p * post, "issue_size": fresh_issue + ofs_shares * p,
                   "float": (new + ofs_shares) / post, "dilution": new / post}
    return {"fair": fair, "equity": equity, "band": band}


def india_lot(price: float, min_app: float = 14000.0) -> int:
    """SEBI: the minimum application must be ₹14,000-15,000, so lot = ceil(14,000 ÷ upper price)."""
    return max(1, math.ceil(min_app / price))


def run_ipo(x: dict) -> Result:
    cur = x.get("currency") or "INR"
    mult = x.get("multiple")
    peers = [p for p in (x.get("peers") or []) if p]
    r = Result(f"{x.get('name') or 'IPO'} · IPO pricing helper", currency=cur, disclaimer=True)
    basis = x.get("basis") or "P/E"
    if peers:
        snaps = [data.snapshot(p) for p in peers]
        key = {"P/E": "pe", "EV/EBITDA": "ev_ebitda", "EV/Revenue": "ev_revenue", "P/B": "pb"}[basis]
        vals = pd.Series({s["ticker"]: s.get(key) for s in snaps}, dtype=float).dropna()
        vals = vals[vals > 0]
        if len(vals):
            r.tables.append(Table(f"Listed peers: {basis}", vals.rename(basis).rename_axis("Ticker").reset_index(), fmt={basis: "x"}))
            if not mult:
                mult = float(vals.median())
                r.notes.append(f"Using the peer median {basis} of {mult:.1f}x.")
    if not mult:
        raise ValueError("Enter a valuation multiple or listed peer tickers.")
    ev_basis = basis.startswith("EV")
    res = ipo_pricing(x["metric"], mult, x.get("net_debt") or 0, ev_basis, x["pre_shares"], x["discount_low"], x["discount_high"],
                      x.get("fresh_issue") or 0, x.get("ofs_shares") or 0)
    lo, hi = res["band"]["low"], res["band"]["high"]
    r.metric("Fair value per share", res["fair"], "price")
    r.metric("Price band", f"{lo['price']:,.2f} – {hi['price']:,.2f}", "text", tone="gold", sub=f"{x['discount_high']:.0%}–{x['discount_low']:.0%} IPO discount")
    r.metric("Market cap at upper band", hi["market_cap"], "money")
    r.metric("Issue size at upper band", hi["issue_size"], "money")
    r.metric("Free float (upper band)", hi["float"], "pct")
    r.metric("Dilution from fresh issue", hi["dilution"], "pct")
    rows = [{"Item": k, "Lower band": lo[v], "Upper band": hi[v]} for k, v in (("Price", "price"), ("New shares issued", "new_shares"), ("Post-IPO shares", "post_shares"),
                                                                               ("Market cap", "market_cap"), ("Issue size", "issue_size"), ("Free float", "float"),
                                                                               ("Dilution", "dilution"))]
    r.tables.append(Table("Price band", pd.DataFrame(rows), fmt={"Lower band": "money", "Upper band": "money"}, currency=cur,
                          row_fmt={"Price": "price", "New shares issued": "num0", "Post-IPO shares": "num0", "Free float": "pct", "Dilution": "pct"}))
    if cur == "INR":
        lot = india_lot(hi["price"])
        alloc = {"QIB (institutions)": 0.50, "NII (high net worth)": 0.15, "Retail": 0.35} if x.get("profitable", True) else \
            {"QIB (institutions)": 0.75, "NII (high net worth)": 0.15, "Retail": 0.10}
        r.metric("Lot size", lot, "int", sub=f"min application ₹{lot * hi['price']:,.0f}")
        r.tables.append(Table("SEBI allocation (book-built issue)", pd.DataFrame([{"Category": k, "Share": v, "Amount (upper band)": v * hi["issue_size"],
                                                                                   "Lots": v * hi["issue_size"] / (lot * hi["price"])} for k, v in alloc.items()]),
                              fmt={"Share": "pct", "Amount (upper band)": "money", "Lots": "num0"}, currency=cur,
                              note="Profitable companies (Reg 6(1)): 50/15/35. Others (Reg 6(2)): at least 75% QIB, up to 15% NII, up to 10% retail."))
    prices = np.linspace(lo["price"] * 0.8, hi["price"] * 1.2, 30)
    mcap = [p * (x["pre_shares"] + (x.get("fresh_issue") or 0) / p) for p in prices]
    r.charts.append(("Market cap vs price", charts.line(pd.Series(mcap, index=prices.round(2), name="Post-IPO market cap"), "Post-IPO market cap at each price")))
    return r


register(Tool(
    id="ddm", name="Dividend discount model", group="Valuation", icon="◷", order=36,
    desc="Gordon growth, two-stage and three-stage dividend discount models with a cost of equity × growth sensitivity, for dividend-paying companies (banks, utilities, FMCG).",
    fields=[
        Field("ticker", "Company", "ticker", "ITC.NS"),
        Field("d0", "Latest annual dividend per share (D0)", "number", None, help="Dividends paid over the last 12 months."),
        Field("g1", "High growth rate (stage 1)", "percent", 0.08),
        Field("years", "High-growth years", "int", 5),
        Field("fade_years", "Fade years (three-stage)", "int", 5),
        Field("g2", "Long-run growth", "percent", 0.04, help="Must be below the cost of equity; around nominal GDP growth at most."),
        Field("rf", "Risk-free rate", "percent", 0.068, group="Cost of equity"),
        Field("beta", "Beta", "number", 1.0, group="Cost of equity"),
        Field("erp", "Equity risk premium", "percent", 0.07, group="Cost of equity"),
        Field("ke_override", "Cost of equity override", "percent", None, group="Cost of equity", help="Leave blank to use CAPM."),
    ],
    run=run_ddm, prefill=prefill_ddm,
))
register(Tool(
    id="sotp", name="Sum of the parts", group="Valuation", icon="⊞", order=37,
    desc="Value each business segment at its own multiple, add them up, subtract net debt, add investments, apply a holding-company discount, with a value bridge chart.",
    fields=[
        Field("ticker", "Company", "ticker", "RELIANCE.NS"),
        Field("segments", "Segments", "grid", [], columns=[{"name": "name", "label": "Segment"}, {"name": "metric", "label": "EBITDA (or other metric)", "type": "number"},
                                                          {"name": "mult_low", "label": "Multiple low", "type": "number"}, {"name": "mult_high", "label": "Multiple high", "type": "number"}],
              help="e.g. Oil to chemicals | 60,000 Cr | 7 | 9; Retail | 25,000 Cr | 25 | 35."),
        Field("net_debt", "Net debt", "number", None),
        Field("other", "Other assets (investments, stakes)", "number", 0),
        Field("discount", "Holding-company discount", "percent", 0.10, help="Conglomerates often trade 10-25% below the sum of their parts."),
        Field("shares", "Shares outstanding", "number", None),
    ],
    run=run_sotp, prefill=prefill_sotp,
))
register(Tool(
    id="residual", name="Residual income & EVA", group="Valuation", icon="Ʃ", order=38,
    desc="Residual income valuation (book value + present value of profits above the cost of equity), suited to banks; plus economic value added (EVA), ROIC vs WACC and market value added.",
    fields=[
        Field("ticker", "Company", "ticker", "HDFCBANK.NS"),
        Field("book", "Book equity", "number", None),
        Field("shares", "Shares outstanding", "number", None),
        Field("roe", "Current ROE", "percent", 0.15),
        Field("roe_end", "ROE in the final year", "percent", None, help="Blank = fades to the cost of equity (competition erodes excess returns)."),
        Field("payout", "Dividend payout ratio", "percent", 0.3),
        Field("years", "Forecast years", "int", 10),
        Field("g", "Terminal growth of residual income", "percent", 0.0),
        Field("rf", "Risk-free rate", "percent", 0.068, group="Cost of capital"),
        Field("beta", "Beta", "number", 1.0, group="Cost of capital"),
        Field("erp", "Equity risk premium", "percent", 0.07, group="Cost of capital"),
        Field("kd", "Cost of debt", "percent", 0.09, group="Cost of capital"),
        Field("ebit", "EBIT (latest year)", "number", None, group="EVA"),
        Field("tax", "Tax rate", "percent", 0.25, group="EVA"),
        Field("invested", "Invested capital", "number", None, group="EVA", help="Equity + debt − cash."),
    ],
    run=run_ri, prefill=prefill_ri,
))
register(Tool(
    id="ipo", name="IPO pricing helper", group="Valuation", icon="⇡", order=39,
    desc="Price band from peer multiples and an IPO discount, issue size, dilution and free float; for India, lot size and SEBI QIB/NII/retail allocation.",
    fields=[
        Field("name", "Company name", "text", "Sample Fintech Ltd"),
        Field("currency", "Currency", "select", "INR", options=["INR", "USD"]),
        Field("basis", "Valuation multiple", "select", "P/E", options=["P/E", "EV/EBITDA", "EV/Revenue", "P/B"]),
        Field("metric", "Company metric (net income, EBITDA, revenue or book)", "number", 2_000_000_000, help="The figure the multiple applies to."),
        Field("peers", "Listed peers", "tickers", ["BAJFINANCE.NS", "CHOLAFIN.NS", "SHRIRAMFIN.NS"], help="The peer median multiple is used unless you type one."),
        Field("multiple", "Multiple override", "number", None),
        Field("net_debt", "Net debt (for EV multiples)", "number", 0),
        Field("pre_shares", "Shares before the IPO", "number", 100_000_000),
        Field("discount_low", "IPO discount (upper band)", "percent", 0.10),
        Field("discount_high", "IPO discount (lower band)", "percent", 0.20),
        Field("fresh_issue", "Fresh issue amount (new money)", "number", 5_000_000_000),
        Field("ofs_shares", "Offer for sale (existing shares sold)", "number", 10_000_000),
        Field("profitable", "Profitable track record (SEBI Reg 6(1))", "bool", True),
    ],
    run=run_ipo,
))
