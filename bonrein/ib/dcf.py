"""Module 7: discounted cash flow (DCF) valuation.

A company is worth the cash it will generate for all its investors, discounted back to today:
1. Project revenue and EBIT for 5-10 years.
2. Unlevered free cash flow  FCFF = EBIT × (1 − tax) + D&A − capex − increase in net working capital.
3. Discount at the WACC (the blended return lenders and shareholders require).
4. Add a terminal value for all years after the forecast (Gordon growth or an exit EV/EBITDA multiple).
5. Enterprise value − net debt = equity value; ÷ shares = value per share.
"""
from __future__ import annotations

import io
from dataclasses import dataclass, field, replace

import numpy as np
import pandas as pd

from . import charts, data
from .core import DISCLAIMER, Field, Result, Table, Tool, register, safe_div

DEFAULTS = {  # editable market assumptions per country
    "US": {"rf": 0.043, "erp": 0.050, "kd": 0.060, "tax": 0.21},
    "IN": {"rf": 0.068, "erp": 0.070, "kd": 0.090, "tax": 0.25},
}


# ------------------------------------------------------------------ building blocks
def capm(rf: float, beta: float, erp: float) -> float:
    """Cost of equity (CAPM) = risk-free rate + beta × equity risk premium."""
    return rf + beta * erp


def wacc(equity: float, debt: float, cost_equity: float, cost_debt: float, tax: float) -> float:
    """WACC = E/(D+E) × cost of equity + D/(D+E) × cost of debt × (1 − tax). Debt is cheaper after tax because interest is deductible."""
    total = equity + debt
    if total <= 0:
        raise ValueError("Equity + debt must be positive to weight the WACC")
    return equity / total * cost_equity + debt / total * cost_debt * (1 - tax)


def path(mode: str, start: float, end: float, n: int, manual: list[float] | None = None) -> list[float]:
    """Yearly assumption path. constant: start every year; step-down: straight line from start (year 1) to end (year n);
    manual: the given list, padded with its last value."""
    if mode == "manual" and manual:
        vals = list(manual)[:n]
        return vals + [vals[-1]] * (n - len(vals))
    if mode == "step-down" and n > 1:
        return [start + (end - start) * i / (n - 1) for i in range(n)]
    return [start] * n


@dataclass
class DCFInputs:
    base_revenue: float
    growth: list[float]
    ebit_margin: list[float]
    tax_rate: float = 0.25
    da_pct: float = 0.04          # D&A as % of revenue
    capex_pct: float = 0.05       # capex as % of revenue
    nwc_pct: float = 0.10         # net working capital as % of revenue; ΔNWC = nwc_pct × Δrevenue
    wacc: float = 0.09
    terminal_growth: float = 0.025
    exit_multiple: float = 10.0   # EV / EBITDA in the final year
    tv_method: str = "gordon"     # gordon | exit | average
    mid_year: bool = False
    net_debt: float = 0.0
    shares: float = 1.0
    start_year: int = 2026
    extra: dict = field(default_factory=dict)

    @property
    def years(self) -> int:
        return len(self.growth)


def project(inp: DCFInputs) -> pd.DataFrame:
    """Year-by-year projection with FCFF, discount factors and present values."""
    n = inp.years
    rev, prev = [], inp.base_revenue
    for g in inp.growth:
        prev = prev * (1 + g)
        rev.append(prev)
    rev = np.array(rev)
    prev_rev = np.r_[inp.base_revenue, rev[:-1]]
    ebit = rev * np.array(inp.ebit_margin)
    nopat = ebit * (1 - inp.tax_rate)
    da = rev * inp.da_pct
    capex = rev * inp.capex_pct
    dnwc = (rev - prev_rev) * inp.nwc_pct
    fcff = nopat + da - capex - dnwc
    t = np.arange(1, n + 1) - (0.5 if inp.mid_year else 0.0)
    df = 1 / (1 + inp.wacc) ** t
    return pd.DataFrame({
        "Revenue": rev, "Growth": inp.growth, "EBIT": ebit, "EBIT margin": inp.ebit_margin, "Tax on EBIT": ebit * inp.tax_rate, "NOPAT": nopat,
        "D&A": da, "EBITDA": ebit + da, "Capex": capex, "Increase in NWC": dnwc, "FCFF": fcff, "Discount period": t, "Discount factor": df, "PV of FCFF": fcff * df,
    }, index=[f"FY{inp.start_year + i}" for i in range(n)])


def terminal_value(inp: DCFInputs, proj: pd.DataFrame) -> dict:
    """Terminal value at the end of the final year.
    Gordon growth: TV = FCFF_final × (1 + g) ÷ (WACC − g)  (needs WACC > g).
    Exit multiple: TV = EBITDA_final × exit EV/EBITDA multiple.
    The exit-multiple value is a price at the end of year N, so it is discounted N years. The Gordon value continues the
    cash-flow stream, so under the mid-year convention it is discounted N - 0.5 years, like the flows it extends."""
    if inp.wacc <= inp.terminal_growth:
        gordon = np.nan
    else:
        gordon = proj["FCFF"].iloc[-1] * (1 + inp.terminal_growth) / (inp.wacc - inp.terminal_growth)
    exit_tv = proj["EBITDA"].iloc[-1] * inp.exit_multiple
    chosen = {"gordon": gordon, "exit": exit_tv, "average": np.nanmean([gordon, exit_tv])}[inp.tv_method]
    dfN = 1 / (1 + inp.wacc) ** inp.years
    dfG = 1 / (1 + inp.wacc) ** (inp.years - (0.5 if inp.mid_year else 0.0))
    pv = {"gordon": gordon * dfG, "exit": exit_tv * dfN}
    pv["average"] = np.nanmean([pv["gordon"], pv["exit"]])
    return {"gordon": gordon, "exit": exit_tv, "tv": chosen, "pv_tv": pv[inp.tv_method], "df_n": dfN, "df_g": dfG,
            "implied_multiple": gordon / proj["EBITDA"].iloc[-1] if proj["EBITDA"].iloc[-1] else np.nan,
            "implied_growth": (exit_tv * inp.wacc - proj["FCFF"].iloc[-1]) / (exit_tv + proj["FCFF"].iloc[-1])}


def value(inp: DCFInputs) -> dict:
    """Full DCF: EV = Σ PV(FCFF) + PV(terminal value); equity = EV − net debt; per share = equity ÷ shares."""
    proj = project(inp)
    tv = terminal_value(inp, proj)
    pv_fcf = proj["PV of FCFF"].sum()
    ev = pv_fcf + tv["pv_tv"]
    equity = ev - inp.net_debt
    return {"proj": proj, **tv, "pv_fcf": pv_fcf, "ev": ev, "equity": equity, "per_share": equity / inp.shares if inp.shares else np.nan,
            "tv_share": tv["pv_tv"] / ev if ev else np.nan}


def sensitivity(inp: DCFInputs, waccs: list[float], others: list[float], kind: str = "growth") -> pd.DataFrame:
    """Value per share for each WACC (rows) × terminal growth or exit multiple (columns)."""
    out = pd.DataFrame(index=[f"{w * 100:.1f}%" for w in waccs], columns=[f"{o * 100:.1f}%" if kind == "growth" else f"{o:.1f}x" for o in others], dtype=float)
    for i, w in enumerate(waccs):
        for j, o in enumerate(others):
            k = replace(inp, wacc=w, terminal_growth=o, tv_method="gordon") if kind == "growth" else replace(inp, wacc=w, exit_multiple=o, tv_method="exit")
            out.iloc[i, j] = value(k)["per_share"]
    return out


def scenario_inputs(inp: DCFInputs, growth_shift: float, margin_shift: float, wacc_shift: float) -> DCFInputs:
    return replace(inp, growth=[g + growth_shift for g in inp.growth], ebit_margin=[m + margin_shift for m in inp.ebit_margin], wacc=inp.wacc + wacc_shift)


# ------------------------------------------------------------------ prefill from data
def history(ticker: str) -> pd.DataFrame:
    f = data.fundamentals(ticker)
    if f.empty:
        return pd.DataFrame()
    rows = {"Revenue": f.loc["revenue"], "EBIT": f.loc["ebit"], "D&A": f.loc["da"], "Capex": f.loc["capex"],
            "Net working capital": f.loc["receivables"].fillna(0) + f.loc["inventory"].fillna(0) - f.loc["payables"].fillna(0),
            "Tax rate": f.loc["tax"] / f.loc["pretax_income"].where(f.loc["pretax_income"] > 0)}
    h = pd.DataFrame(rows).T
    h.columns = [f"FY{pd.Timestamp(c).year}" for c in h.columns]
    return h.loc[:, h.loc["Revenue"].notna()]


def prefill_dcf(x: dict) -> dict:
    t = x["ticker"]
    s = data.snapshot(t)
    mk = "IN" if s["currency"] == "INR" else "US"
    d = DEFAULTS[mk]
    h = history(t)
    out = {"rf": d["rf"], "erp": d["erp"], "_note": "Filled from the latest annual statements. Every assumption can be edited."}
    if h.empty:
        out["_warning"] = "No financial statements found: enter base revenue, margins and balance-sheet numbers by hand."
        return out
    rev = h.loc["Revenue"].dropna()
    clip = lambda v, lo, hi, dflt: float(np.clip(v, lo, hi)) if v is not None and np.isfinite(v) else dflt  # noqa: E731
    g_hist = (rev.iloc[-1] / rev.iloc[max(0, len(rev) - 4)]) ** (1 / max(1, min(3, len(rev) - 1))) - 1 if len(rev) >= 2 and rev.iloc[0] > 0 else 0.05
    margin = (h.loc["EBIT"] / h.loc["Revenue"]).dropna().tail(3).mean()
    da = (h.loc["D&A"] / h.loc["Revenue"]).dropna().tail(3).mean()
    capex = (h.loc["Capex"] / h.loc["Revenue"]).dropna().tail(3).mean()
    nwc = (h.loc["Net working capital"] / h.loc["Revenue"]).dropna().tail(1).mean()
    tax = h.loc["Tax rate"].dropna().tail(3).mean()
    beta = s.get("beta")
    f = data.fundamentals(t)
    interest, debt = data.latest(f, "interest_expense"), s.get("total_debt")
    kd = safe_div(interest, debt)
    ev_ebitda = s.get("ev_ebitda")
    out.update({
        "base_revenue": float(rev.iloc[-1]), "growth_start": round(clip(g_hist, -0.05, 0.30, 0.05), 4), "growth_end": round(min(clip(g_hist, -0.05, 0.30, 0.05), 0.04), 4),
        "margin_start": round(clip(margin, -0.2, 0.6, 0.15), 4), "margin_end": round(clip(margin, -0.2, 0.6, 0.15), 4),
        "tax_rate": round(clip(tax, 0.0, 0.40, d["tax"]), 4), "da_pct": round(clip(da, 0, 0.3, 0.04), 4), "capex_pct": round(clip(capex, 0, 0.4, 0.05), 4),
        "nwc_pct": round(clip(nwc, -0.3, 0.5, 0.1), 4), "beta": round(clip(beta, 0.3, 2.5, 1.0), 3), "kd": round(clip(kd, 0.02, 0.15, d["kd"]), 4),
        "equity_value": s.get("market_cap"), "debt_value": debt or 0, "net_debt": s.get("net_debt") or 0, "shares": s.get("shares"),
        "price": s.get("price"), "exit_multiple": round(clip(ev_ebitda, 4, 25, 10), 1), "start_year": int(h.columns[-1][2:]) + 1,
    })
    return out


# ------------------------------------------------------------------ tool
def build_inputs(x: dict) -> tuple[DCFInputs, dict]:
    n = int(np.clip(x.get("years") or 5, 3, 10))
    parse = lambda s: [float(v) / 100 for v in str(s or "").replace("%", "").replace(";", ",").split(",") if v.strip()]  # noqa: E731
    growth = path(x["growth_mode"], x["growth_start"], x["growth_end"], n, parse(x.get("growth_manual")))
    margin = path(x["margin_mode"], x["margin_start"], x["margin_end"], n, parse(x.get("margin_manual")))
    ke = capm(x["rf"], x["beta"], x["erp"])
    w_calc = wacc(x["equity_value"] or 0, x["debt_value"] or 0, ke, x["kd"], x["tax_rate"]) if (x.get("equity_value") or 0) + (x.get("debt_value") or 0) > 0 else ke
    w = x["wacc_manual"] if x.get("wacc_mode") == "manual" and x.get("wacc_manual") else w_calc
    if not x.get("base_revenue"):
        raise ValueError("Base revenue is missing. Click 'Load company data' or type the latest annual revenue.")
    if not x.get("shares"):
        raise ValueError("Shares outstanding are missing. Click 'Load company data' or type the share count.")
    # impossible inputs give a confident-looking but meaningless value, so refuse them with the reason (final sweep 2026-12-25)
    if x["base_revenue"] < 0:
        raise ValueError("Base revenue can't be negative.")
    if x["shares"] < 0:
        raise ValueError("Shares outstanding can't be negative.")
    if not 0 <= (x.get("tax_rate") or 0) < 1:
        raise ValueError("Tax rate must be between 0% and 100%.")
    if (x.get("tv_method") or "Gordon growth") != "Gordon growth" and (x.get("exit_multiple") or 0) <= 0:
        raise ValueError("The exit EV/EBITDA multiple must be above zero.")
    method = {"Gordon growth": "gordon", "Exit multiple": "exit", "Average of both": "average"}[x.get("tv_method") or "Gordon growth"]
    inp = DCFInputs(base_revenue=x["base_revenue"], growth=growth, ebit_margin=margin, tax_rate=x["tax_rate"], da_pct=x["da_pct"],
                    capex_pct=x["capex_pct"], nwc_pct=x["nwc_pct"], wacc=w, terminal_growth=x["terminal_growth"], exit_multiple=x["exit_multiple"],
                    tv_method=method, mid_year=bool(x.get("mid_year")), net_debt=x.get("net_debt") or 0, shares=x["shares"],
                    start_year=int(x.get("start_year") or 2026))
    return inp, {"ke": ke, "wacc_calc": w_calc}


def run_dcf(x: dict) -> Result:
    t = x["ticker"]
    inp, w = build_inputs(x)
    cur = data.currency(t) if t else "USD"
    name = data.info(t).get("longName") or t if t else "Manual model"
    r = Result(f"{name} ({t}) · DCF valuation", currency=cur, disclaimer=True)
    if inp.wacc <= inp.terminal_growth:
        r.warnings.append("WACC must be above terminal growth for the Gordon growth method; that terminal value is N/A.")
    v = value(inp)
    price = x.get("price")
    ps = v["per_share"]
    if v["equity"] is not None and v["equity"] <= 0:
        r.warnings.append(f"The DCF gives a negative equity value: projected free cash flow is worth {v['ev']:,.0f}, less than net debt of {inp.net_debt:,.0f}. "
                          "Check capex (history may include one-off expansion) and margins (the base year may be a cyclical low) before relying on it.")
    elif v["pv_tv"] and v["ev"] and v["pv_tv"] / v["ev"] > 0.85:
        r.warnings.append(f"The terminal value is {v['pv_tv'] / v['ev']:.0%} of enterprise value, so the result depends mostly on long-run assumptions.")
    r.metric("Value per share", ps, "price", tone="gold", help="Equity value ÷ shares outstanding.")
    if price:
        r.metric("Current price", price, "price")
        r.metric("Upside / downside", ps / price - 1, "pct", tone="up" if ps >= price else "down")
    r.metric("Enterprise value", v["ev"], "money")
    r.metric("Equity value", v["equity"], "money", help="Enterprise value − net debt.")
    r.metric("WACC", inp.wacc, "pct", sub=f"cost of equity {w['ke'] * 100:.1f}%")
    r.metric("Terminal value share of EV", v["tv_share"], "pct", tone="amber" if v["tv_share"] > 0.8 else "",
             help="Above ~75% means most of the value comes from years after the forecast: treat with care.")
    r.metric("Implied exit multiple (Gordon)", v["implied_multiple"], "x", help="EV/EBITDA that the Gordon terminal value implies.")
    r.metric("Implied perpetual growth (exit)", v["implied_growth"], "pct", help="Growth rate that the exit-multiple terminal value implies.")

    h = history(t) if t and not x.get("skip_history") else pd.DataFrame()
    proj = v["proj"]
    show = proj.drop(columns=["Discount period"]).T
    if not h.empty:
        hist = h.reindex(["Revenue", "EBIT", "D&A", "Capex"]).iloc[:, -4:]
        show = pd.concat([hist.reindex(show.index), show], axis=1)
    pct_rows = {"Growth": "pct", "EBIT margin": "pct", "Discount factor": "num"}
    r.tables.append(Table("Projected free cash flow (FCFF)", show.rename_axis("Item"), fmt={"*": "money"}, currency=cur, row_fmt=pct_rows,
                          note="FCFF = EBIT × (1 − tax) + D&A − capex − increase in NWC. " + ("Mid-year convention: cash flows discounted from mid-year; the Gordon terminal value from N − 0.5 years to match, "
                                                                                                "the exit-multiple value (a year-end price) from N years. " if inp.mid_year else "")
                          + (f"Historical columns: {', '.join(h.columns[-4:])}." if not h.empty else "")))
    bridge = pd.DataFrame({"Value": [v["pv_fcf"], v["pv_tv"], v["ev"], -inp.net_debt, v["equity"], inp.shares, ps]},
                          index=["PV of forecast FCFF", "PV of terminal value", "Enterprise value", "Less: net debt", "Equity value", "Shares outstanding", "Value per share"])
    r.tables.append(Table("Valuation bridge", bridge.rename_axis("Step"), fmt={"Value": "money"}, currency=cur,
                          row_fmt={"Shares outstanding": "int", "Value per share": "price"}))
    tvt = pd.DataFrame({"Gordon growth": [v["gordon"], v["gordon"] * v["df_g"]], "Exit multiple": [v["exit"], v["exit"] * v["df_n"]]},
                       index=["Terminal value", "Present value"])
    r.tables.append(Table("Terminal value: both methods", tvt.rename_axis(""), fmt={"*": "money"}, currency=cur,
                          note=f"Using: {x.get('tv_method') or 'Gordon growth'}. Gordon: FCFF × (1+g) ÷ (WACC − g). Exit: final-year EBITDA × {inp.exit_multiple:.1f}x."))
    wacc_tbl = pd.DataFrame({"Value": [x["rf"], x["beta"], x["erp"], w["ke"], x["kd"], x["kd"] * (1 - inp.tax_rate),
                                       safe_div(x.get("equity_value") or 0, (x.get("equity_value") or 0) + (x.get("debt_value") or 0)),
                                       safe_div(x.get("debt_value") or 0, (x.get("equity_value") or 0) + (x.get("debt_value") or 0)), w["wacc_calc"], inp.wacc]},
                            index=["Risk-free rate", "Beta", "Equity risk premium", "Cost of equity (CAPM)", "Pre-tax cost of debt", "After-tax cost of debt",
                                   "Equity weight", "Debt weight", "WACC (calculated)", "WACC (used)"])
    r.tables.append(Table("WACC build-up", wacc_tbl.rename_axis("Component"), fmt={"Value": "pct"}, row_fmt={"Beta": "num"}))

    step = (x.get("sens_step_wacc") or 0.005)
    waccs = [inp.wacc + step * k for k in range(-3, 4)]
    gs = [inp.terminal_growth + (x.get("sens_step_g") or 0.005) * k for k in range(-2, 3)]
    ms = [inp.exit_multiple + (x.get("sens_step_mult") or 1.0) * k for k in range(-2, 3)]
    s1, s2 = sensitivity(inp, waccs, gs, "growth"), sensitivity(inp, waccs, ms, "multiple")
    r.tables.append(Table("Sensitivity: WACC (rows) × terminal growth (columns), value per share", s1.rename_axis("WACC"), fmt={"*": "price"}, currency=cur,
                          heat=True, highlight=(f"{inp.wacc * 100:.1f}%", f"{inp.terminal_growth * 100:.1f}%")))
    r.tables.append(Table("Sensitivity: WACC (rows) × exit multiple (columns), value per share", s2.rename_axis("WACC"), fmt={"*": "price"}, currency=cur,
                          heat=True, highlight=(f"{inp.wacc * 100:.1f}%", f"{inp.exit_multiple:.1f}x")))
    r.charts.append(("Sensitivity heatmap: WACC × terminal growth", charts.heatmap(s1, "Value per share: WACC × terminal growth", ",.2f", center=price,
                                                                                    xtitle="Terminal growth", ytitle="WACC")))
    r.charts.append(("Sensitivity heatmap: WACC × exit multiple", charts.heatmap(s2, "Value per share: WACC × exit multiple", ",.2f", center=price,
                                                                                  xtitle="Exit EV/EBITDA", ytitle="WACC")))
    # scenarios
    sc_rows, sc_vals = [], []
    for nm, gk, mk_, wk, pk in (("Bear", "bear_growth", "bear_margin", "bear_wacc", "p_bear"), ("Base", None, None, None, "p_base"),
                                ("Bull", "bull_growth", "bull_margin", "bull_wacc", "p_bull")):
        si = inp if gk is None else scenario_inputs(inp, x.get(gk) or 0, x.get(mk_) or 0, x.get(wk) or 0)
        sv = value(si)
        sc_rows.append({"Scenario": nm, "Growth (yr 1)": si.growth[0], "EBIT margin (final)": si.ebit_margin[-1], "WACC": si.wacc,
                        "Value per share": sv["per_share"], "Probability": x.get(pk) or 0, "Upside": sv["per_share"] / price - 1 if price else None})
        sc_vals.append(sv["per_share"])
    probs = np.array([row["Probability"] for row in sc_rows], dtype=float)
    if probs.sum() > 0:
        weighted = float(np.dot(probs / probs.sum(), sc_vals))
        sc_rows.append({"Scenario": "Probability-weighted", "Value per share": weighted, "Probability": probs.sum(), "Upside": weighted / price - 1 if price else None})
        r.metric("Probability-weighted value", weighted, "price", sub="bear / base / bull")
        if abs(probs.sum() - 1) > 1e-6:
            r.warnings.append(f"Scenario probabilities add to {probs.sum() * 100:.0f}%, so they were rescaled to 100%.")
    r.tables.append(Table("Scenarios", pd.DataFrame(sc_rows), currency=cur,
                          fmt={"Growth (yr 1)": "pct", "EBIT margin (final)": "pct", "WACC": "pct", "Value per share": "price", "Probability": "pct", "Upside": "pct"}))
    fig = charts.bars(proj.index, {"FCFF": proj["FCFF"].values, "PV of FCFF": proj["PV of FCFF"].values}, "Free cash flow and its present value")
    r.charts.insert(0, ("Free cash flow", fig))
    import plotly.graph_objects as go
    wf = go.Figure(go.Waterfall(x=["PV of FCFF", "PV of terminal value", "Net debt", "Equity value"], measure=["relative", "relative", "relative", "total"],
                                y=[v["pv_fcf"], v["pv_tv"], -inp.net_debt, v["equity"]], connector={"line": {"color": "rgba(128,128,128,.4)"}}))
    r.charts.insert(1, ("From cash flows to equity value", charts.base(wf, "From cash flows to equity value", legend=False)))
    grid, glabel = {"gordon": (s1.values.ravel(), "DCF (WACC × growth)"), "exit": (s2.values.ravel(), "DCF (WACC × exit multiple)"),
                    "average": (np.concatenate([s1.values.ravel(), s2.values.ravel()]), "DCF (both terminal methods)")}[inp.tv_method]
    lo, hi = float(np.nanmin(grid)), float(np.nanmax(grid))
    r.data["football"] = {"label": glabel, "low": float(np.nanpercentile(grid, 25)), "high": float(np.nanpercentile(grid, 75)), "mid": ps}
    r.data["dcf"] = {"per_share": ps, "ev": v["ev"], "wacc": inp.wacc, "g": inp.terminal_growth, "range": (lo, hi)}
    r.excel = lambda: dcf_excel(inp, x, v, h, name, cur, waccs, gs, ms)
    return r


def dcf_excel(inp: DCFInputs, x: dict, v: dict, hist: pd.DataFrame, name: str, cur: str, waccs, gs, ms) -> bytes:
    """A working DCF in Excel: every projection, terminal value, bridge and sensitivity cell is a formula that
    reads the blue input cells, so changing an assumption in Excel recalculates the whole model."""
    from openpyxl import Workbook
    from openpyxl.formatting.rule import ColorScaleRule
    from openpyxl.styles import Font, PatternFill
    from .export import xl_text
    from openpyxl.utils import get_column_letter as L
    from .export import NAVY, number_format, style_header
    money, pct, px = number_format("money", cur), "0.0%", number_format("price", cur)
    blue = Font(color="1F4E9E", bold=True)
    inp_fill = PatternFill("solid", fgColor="FFF7E0")
    wb = Workbook()
    ws = wb.active
    ws.title = "DCF"
    ws["A1"] = xl_text(f"{name} – Discounted cash flow model")
    ws["A1"].font = Font(bold=True, size=14, color=NAVY)
    ws["A2"] = f"Currency {cur}. Blue cells on yellow are inputs; everything else is a formula. {DISCLAIMER}"
    ws["A2"].font = Font(italic=True, color="8A93A3")
    a = {}  # name -> absolute cell ref

    def put(row, label, key, val, fmt):
        ws.cell(row=row, column=1, value=label)
        c = ws.cell(row=row, column=2, value=val)
        c.font, c.fill, c.number_format = blue, inp_fill, fmt
        a[key] = f"$B${row}"
    rows = [("Base-year revenue", "rev0", inp.base_revenue, money), ("Tax rate", "tax", inp.tax_rate, pct), ("D&A % of revenue", "da", inp.da_pct, pct),
            ("Capex % of revenue", "capex", inp.capex_pct, pct), ("NWC % of revenue", "nwc", inp.nwc_pct, pct), ("Risk-free rate", "rf", x["rf"], pct),
            ("Beta", "beta", x["beta"], "0.00"), ("Equity risk premium", "erp", x["erp"], pct), ("Pre-tax cost of debt", "kd", x["kd"], pct),
            ("Equity value (market cap)", "E", x.get("equity_value") or 0, money), ("Debt", "D", x.get("debt_value") or 0, money),
            ("WACC override (blank = calculated)", "wacc_ovr", inp.wacc if x.get("wacc_mode") == "manual" else None, pct),
            ("Terminal growth", "g", inp.terminal_growth, pct), ("Exit EV/EBITDA multiple", "mult", inp.exit_multiple, '0.0"x"'),
            ("Terminal method (1 Gordon, 2 exit, 3 average)", "tvm", {"gordon": 1, "exit": 2, "average": 3}[inp.tv_method], "0"),
            ("Mid-year convention (1 yes, 0 no)", "mid", 1 if inp.mid_year else 0, "0"), ("Net debt", "nd", inp.net_debt, money),
            ("Shares outstanding", "sh", inp.shares, "#,##0"), ("Current price", "px", x.get("price"), px)]
    ws["A4"] = "Assumptions"
    ws["A4"].font = Font(bold=True, color=NAVY, size=12)
    for i, (lab, k, val, f) in enumerate(rows):
        put(5 + i, lab, k, val, f)
    r0 = 5 + len(rows) + 1
    ws.cell(row=r0, column=1, value="Cost of equity (CAPM)")
    ws.cell(row=r0, column=2, value=f"={a['rf']}+{a['beta']}*{a['erp']}").number_format = pct
    a["ke"] = f"$B${r0}"
    ws.cell(row=r0 + 1, column=1, value="WACC")
    ws.cell(row=r0 + 1, column=2, value=f"=IF(ISNUMBER({a['wacc_ovr']}),{a['wacc_ovr']},IF(({a['E']}+{a['D']})>0,{a['E']}/({a['E']}+{a['D']})*{a['ke']}"
                                        f"+{a['D']}/({a['E']}+{a['D']})*{a['kd']}*(1-{a['tax']}),{a['ke']}))").number_format = pct
    ws.cell(row=r0 + 1, column=2).font = Font(bold=True)
    a["wacc"] = f"$B${r0 + 1}"
    # projection block
    pr = r0 + 3
    n = inp.years
    ws.cell(row=pr, column=1, value="Projection").font = Font(bold=True, color=NAVY, size=12)
    hr = pr + 1
    ws.cell(row=hr, column=1, value="")
    for j in range(n):
        ws.cell(row=hr, column=3 + j, value=f"FY{inp.start_year + j}")
    style_header(ws, hr, n + 2)
    ws.cell(row=hr, column=1, value="Item")
    labels = ["Revenue growth (input)", "EBIT margin (input)", "Revenue", "EBIT", "NOPAT", "D&A", "Capex", "Increase in NWC", "FCFF", "Discount period", "Discount factor", "PV of FCFF", "EBITDA"]
    R = {lab: hr + 1 + i for i, lab in enumerate(labels)}
    for lab, rr in R.items():
        ws.cell(row=rr, column=1, value=lab)
    for j in range(n):
        c = L(3 + j)
        prev = a["rev0"] if j == 0 else f"{L(2 + j)}{R['Revenue']}"
        g = ws.cell(row=R["Revenue growth (input)"], column=3 + j, value=inp.growth[j])
        m = ws.cell(row=R["EBIT margin (input)"], column=3 + j, value=inp.ebit_margin[j])
        for cell in (g, m):
            cell.font, cell.fill, cell.number_format = blue, inp_fill, pct
        f = {
            "Revenue": f"={prev}*(1+{c}{R['Revenue growth (input)']})", "EBIT": f"={c}{R['Revenue']}*{c}{R['EBIT margin (input)']}",
            "NOPAT": f"={c}{R['EBIT']}*(1-{a['tax']})", "D&A": f"={c}{R['Revenue']}*{a['da']}", "Capex": f"={c}{R['Revenue']}*{a['capex']}",
            "Increase in NWC": f"=({c}{R['Revenue']}-{prev})*{a['nwc']}",
            "FCFF": f"={c}{R['NOPAT']}+{c}{R['D&A']}-{c}{R['Capex']}-{c}{R['Increase in NWC']}",
            "Discount period": f"={j + 1}-0.5*{a['mid']}", "Discount factor": f"=1/(1+{a['wacc']})^{c}{R['Discount period']}",
            "PV of FCFF": f"={c}{R['FCFF']}*{c}{R['Discount factor']}", "EBITDA": f"={c}{R['EBIT']}+{c}{R['D&A']}",
        }
        for lab, fml in f.items():
            cell = ws.cell(row=R[lab], column=3 + j, value=fml)
            cell.number_format = "0.000" if lab == "Discount factor" else ("0.0" if lab == "Discount period" else money)
    # history
    if not hist.empty:
        hc = hist.reindex(["Revenue", "EBIT", "D&A", "Capex"]).iloc[:, -4:]
        hs = wb.create_sheet("History")
        hs.append(["Item"] + list(hc.columns))
        style_header(hs, 1, len(hc.columns) + 1)
        for k, row in hc.iterrows():
            hs.append([k] + [None if pd.isna(v_) else float(v_) for v_ in row])
        for rr in hs.iter_rows(min_row=2, min_col=2):
            for cell in rr:
                cell.number_format = money
        hs.column_dimensions["A"].width = 22
    # valuation bridge
    last = L(2 + n)
    first = "C"
    br = R["EBITDA"] + 2
    ws.cell(row=br, column=1, value="Valuation").font = Font(bold=True, color=NAVY, size=12)
    fcf_rng, df_rng = f"{first}{R['FCFF']}:{last}{R['FCFF']}", f"{first}{R['Discount factor']}:{last}{R['Discount factor']}"
    gordon = f"{last}{R['FCFF']}*(1+{a['g']})/({a['wacc']}-{a['g']})"
    exitv = f"{last}{R['EBITDA']}*{a['mult']}"
    pvg = f"B{br + 2}/(1+{a['wacc']})^({n}-0.5*{a['mid']})"      # Gordon: N - 0.5 under mid-year
    pve = f"B{br + 3}/(1+{a['wacc']})^{n}"                         # exit multiple: a year-end price
    items = [
        ("Sum of PV of FCFF", f"=SUM({first}{R['PV of FCFF']}:{last}{R['PV of FCFF']})", money),
        ("Terminal value (Gordon)", f"=IF({a['wacc']}>{a['g']},{gordon},NA())", money),
        ("Terminal value (exit multiple)", f"={exitv}", money),
        ("Terminal value used", f"=CHOOSE({a['tvm']},B{br + 2},B{br + 3},AVERAGE(B{br + 2},B{br + 3}))", money),
        ("PV of terminal value", f"=CHOOSE({a['tvm']},{pvg},{pve},AVERAGE({pvg},{pve}))", money),
        ("Enterprise value", f"=B{br + 1}+B{br + 5}", money),
        ("Less: net debt", f"=-{a['nd']}", money),
        ("Equity value", f"=B{br + 6}+B{br + 7}", money),
        ("Value per share", f"=B{br + 8}/{a['sh']}", px),
        ("Upside vs current price", f"=IFERROR(B{br + 9}/{a['px']}-1,\"\")", pct),
        ("Terminal value % of EV", f"=B{br + 5}/B{br + 6}", pct),
    ]
    for i, (lab, fml, fm) in enumerate(items):
        ws.cell(row=br + 1 + i, column=1, value=lab)
        c = ws.cell(row=br + 1 + i, column=2, value=fml)
        c.number_format = fm
        if lab in ("Enterprise value", "Equity value", "Value per share"):
            ws.cell(row=br + 1 + i, column=1).font = c.font = Font(bold=True)
    # sensitivity tables, each cell a self-contained DCF formula
    sr = br + len(items) + 3

    def per_share(wc: str, kind: str, oc: str) -> str:
        pv = f"SUMPRODUCT({fcf_rng},1/(1+{wc})^({first}{R['Discount period']}:{last}{R['Discount period']}))"
        if kind == "g":
            tv = f"{last}{R['FCFF']}*(1+{oc})/({wc}-{oc})"
        else:
            tv = f"{last}{R['EBITDA']}*{oc}"
        npow = f"({n}-0.5*{a['mid']})" if kind == "g" else f"{n}"
        return f"=IFERROR(({pv}+{tv}/(1+{wc})^{npow}-{a['nd']})/{a['sh']},\"\")"
    for title, kind, others, ofmt in (("Value per share: WACC (down) × terminal growth (across)", "g", gs, pct),
                                      ("Value per share: WACC (down) × exit multiple (across)", "m", ms, '0.0"x"')):
        ws.cell(row=sr, column=1, value=title).font = Font(bold=True, color=NAVY)
        for j, o in enumerate(others):
            c = ws.cell(row=sr + 1, column=3 + j, value=o)
            c.number_format, c.font = ofmt, Font(bold=True)
        for i, wv in enumerate(waccs):
            c = ws.cell(row=sr + 2 + i, column=2, value=wv)
            c.number_format, c.font = pct, Font(bold=True)
            for j in range(len(others)):
                cell = ws.cell(row=sr + 2 + i, column=3 + j, value=per_share(f"$B{sr + 2 + i}", kind, f"{L(3 + j)}${sr + 1}"))
                cell.number_format = px
        rng = f"C{sr + 2}:{L(2 + len(others))}{sr + 1 + len(waccs)}"
        ws.conditional_formatting.add(rng, ColorScaleRule(start_type="min", start_color="F8696B", mid_type="percentile", mid_value=50, mid_color="FFEB84",
                                                          end_type="max", end_color="63BE7B"))
        sr += len(waccs) + 4
    ws.column_dimensions["A"].width = 44
    ws.column_dimensions["B"].width = 18
    for j in range(n):
        ws.column_dimensions[L(3 + j)].width = 16
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


PCT_HELP = "Type a percentage, e.g. 8 for 8%."
register(Tool(
    id="dcf", name="DCF valuation", group="Valuation", icon="∑", order=32,
    desc="Discounted cash flow: projections, unlevered free cash flow, WACC (CAPM), Gordon and exit-multiple terminal values, sensitivity heatmaps, bear/base/bull scenarios. Excel export is a live model with formulas.",
    fields=[
        Field("ticker", "Company", "ticker", "AAPL", help="Click 'Load company data' to pre-fill from the latest statements."),
        Field("years", "Forecast years", "int", 5, help="5 to 10 years of explicit projections."),
        Field("start_year", "First forecast year", "int", 2026),
        Field("base_revenue", "Base-year revenue", "number", None, group="Operating assumptions", help="Latest full-year revenue; projections grow from here."),
        Field("growth_mode", "Growth pattern", "select", "step-down", options=["constant", "step-down", "manual"], group="Operating assumptions",
              help="constant: same every year; step-down: straight line from year-1 to final-year growth; manual: your own list."),
        Field("growth_start", "Revenue growth, year 1", "percent", 0.08, group="Operating assumptions", help=PCT_HELP),
        Field("growth_end", "Revenue growth, final year", "percent", 0.04, group="Operating assumptions", help="Used by step-down."),
        Field("growth_manual", "Manual growth by year (%)", "text", "", group="Operating assumptions", help="e.g. 12, 10, 8, 6, 5 (used when the pattern is manual)."),
        Field("margin_mode", "EBIT margin pattern", "select", "constant", options=["constant", "step-down", "manual"], group="Operating assumptions"),
        Field("margin_start", "EBIT margin, year 1", "percent", 0.20, group="Operating assumptions", help="EBIT ÷ revenue."),
        Field("margin_end", "EBIT margin, final year", "percent", 0.20, group="Operating assumptions"),
        Field("margin_manual", "Manual EBIT margin by year (%)", "text", "", group="Operating assumptions"),
        Field("tax_rate", "Tax rate", "percent", 0.25, group="Operating assumptions", help="Cash tax rate on EBIT."),
        Field("da_pct", "D&A % of revenue", "percent", 0.04, group="Operating assumptions", help="Depreciation & amortisation, added back because it is not cash."),
        Field("capex_pct", "Capex % of revenue", "percent", 0.05, group="Operating assumptions", help="Capital expenditure: cash spent on plant and equipment."),
        Field("nwc_pct", "Net working capital % of revenue", "percent", 0.10, group="Operating assumptions",
              help="(Receivables + inventory − payables) ÷ revenue. Growth ties up cash: increase in NWC = this % × revenue increase."),
        Field("wacc_mode", "WACC", "select", "calculate", options=["calculate", "manual"], group="Discount rate (WACC)",
              help="calculate: from CAPM and capital weights below; manual: type your own WACC."),
        Field("wacc_manual", "Manual WACC", "percent", 0.09, group="Discount rate (WACC)"),
        Field("rf", "Risk-free rate", "percent", 0.043, group="Discount rate (WACC)", help="10-year government bond yield. Defaults: US 4.3%, India 6.8%."),
        Field("beta", "Beta", "number", 1.0, group="Discount rate (WACC)", help="Sensitivity of the stock to the market (from Yahoo, or type your own)."),
        Field("erp", "Equity risk premium", "percent", 0.05, group="Discount rate (WACC)", help="Extra return investors want from stocks over bonds. Defaults: US 5%, India 7%."),
        Field("kd", "Pre-tax cost of debt", "percent", 0.06, group="Discount rate (WACC)", help="Interest rate on the company's debt (interest expense ÷ debt)."),
        Field("equity_value", "Equity value for weights (market cap)", "number", None, group="Discount rate (WACC)"),
        Field("debt_value", "Debt for weights", "number", None, group="Discount rate (WACC)"),
        Field("tv_method", "Terminal value method", "select", "Gordon growth", options=["Gordon growth", "Exit multiple", "Average of both"], group="Terminal value"),
        Field("terminal_growth", "Terminal growth rate", "percent", 0.025, group="Terminal value", help="Growth forever after the forecast; keep it at or below long-run GDP growth."),
        Field("exit_multiple", "Exit EV/EBITDA multiple", "number", 10, group="Terminal value", help="Multiple of final-year EBITDA a buyer would pay."),
        Field("mid_year", "Mid-year convention", "bool", False, group="Terminal value", help="Assume cash arrives mid-year rather than at year end (a bit higher value)."),
        Field("net_debt", "Net debt", "number", 0, group="Balance sheet", help="Total debt − cash. Subtracted from EV to get equity value."),
        Field("shares", "Shares outstanding", "number", None, group="Balance sheet"),
        Field("price", "Current share price", "number", None, group="Balance sheet"),
        Field("bear_growth", "Bear: growth change", "percent", -0.03, group="Scenarios", help="Added to every year's growth in the bear case (e.g. −3 points)."),
        Field("bear_margin", "Bear: margin change", "percent", -0.02, group="Scenarios"),
        Field("bear_wacc", "Bear: WACC change", "percent", 0.01, group="Scenarios"),
        Field("bull_growth", "Bull: growth change", "percent", 0.03, group="Scenarios"),
        Field("bull_margin", "Bull: margin change", "percent", 0.02, group="Scenarios"),
        Field("bull_wacc", "Bull: WACC change", "percent", -0.005, group="Scenarios"),
        Field("p_bear", "Bear probability", "percent", 0.25, group="Scenarios"),
        Field("p_base", "Base probability", "percent", 0.50, group="Scenarios"),
        Field("p_bull", "Bull probability", "percent", 0.25, group="Scenarios"),
        Field("sens_step_wacc", "Sensitivity step: WACC", "percent", 0.005, group="Sensitivity"),
        Field("sens_step_g", "Sensitivity step: growth", "percent", 0.005, group="Sensitivity"),
        Field("sens_step_mult", "Sensitivity step: exit multiple", "number", 1.0, group="Sensitivity"),
    ],
    run=run_dcf, prefill=prefill_dcf,
))
