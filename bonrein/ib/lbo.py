"""Module 8: leveraged buyout (LBO) model.

A private-equity sponsor buys the company with a lot of borrowed money, uses the company's cash flow to repay debt,
and sells it after a few years. Returns come from EBITDA growth, debt paydown and any change in the multiple.
"""
from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np
import pandas as pd

from . import charts, data
from .core import Field, Result, Table, Tool, register


# ------------------------------------------------------------------ returns maths
def npv(rate: float, cashflows: list[float]) -> float:
    """Net present value of cash flows at t = 0, 1, 2, ..."""
    return float(sum(cf / (1 + rate) ** t for t, cf in enumerate(cashflows)))


def irr(cashflows: list[float], lo: float = -0.99, hi: float = 10.0, tol: float = 1e-10) -> float | None:
    """Internal rate of return: the discount rate where NPV = 0 (bisection; needs one sign change)."""
    cf = list(cashflows)
    if not cf or all(c >= 0 for c in cf) or all(c <= 0 for c in cf):
        return None
    f_lo, f_hi = npv(lo, cf), npv(hi, cf)
    if f_lo * f_hi > 0:
        return None
    for _ in range(300):
        mid = (lo + hi) / 2
        f_mid = npv(mid, cf)
        if abs(f_mid) < tol:
            return mid
        if f_lo * f_mid < 0:
            hi, f_hi = mid, f_mid
        else:
            lo, f_lo = mid, f_mid
    return (lo + hi) / 2


def moic(invested: float, returned: float) -> float | None:
    """Multiple on invested capital = money back ÷ money in."""
    return returned / invested if invested else None


# ------------------------------------------------------------------ model
@dataclass
class LBOInputs:
    ebitda: float                  # entry (LTM) EBITDA
    revenue: float                 # entry revenue
    entry_multiple: float = 10.0   # purchase EV / EBITDA
    exit_multiple: float = 10.0
    exit_year: int = 5
    revenue_growth: float = 0.06
    ebitda_margin: float | None = None  # None: keep the entry margin
    da_pct: float = 0.03           # % of revenue
    capex_pct: float = 0.04
    nwc_pct: float = 0.10          # of the revenue increase
    tax_rate: float = 0.25
    fees_pct: float = 0.02         # transaction fees, % of purchase EV
    min_cash: float = 0.0          # cash left on the balance sheet at close
    senior_x: float = 4.0          # senior debt, × EBITDA
    senior_rate: float = 0.08
    senior_amort: float = 0.05     # mandatory repayment per year, % of original senior debt
    sub_x: float = 1.5             # subordinated debt, × EBITDA
    sub_rate: float = 0.11         # bullet (repaid at exit)
    sweep: float = 1.0             # % of excess cash used to repay debt early (senior first)
    cash_rate: float = 0.0         # interest earned on cash


def sources_uses(i: LBOInputs) -> tuple[pd.DataFrame, pd.DataFrame, float]:
    """Uses = purchase EV + fees + cash to fund the balance sheet; sources = senior + sub debt + sponsor equity (the plug)."""
    ev = i.entry_multiple * i.ebitda
    fees = i.fees_pct * ev
    senior, sub = i.senior_x * i.ebitda, i.sub_x * i.ebitda
    total = ev + fees + i.min_cash
    equity = total - senior - sub
    if equity <= 0:
        raise ValueError("Debt exceeds the purchase price: lower the leverage (× EBITDA) or raise the entry multiple.")
    uses = pd.DataFrame({"Amount": [ev, fees, i.min_cash, total]}, index=["Purchase enterprise value", "Transaction fees", "Cash to balance sheet", "Total uses"])
    src = pd.DataFrame({"Amount": [senior, sub, equity, total]}, index=["Senior debt", "Subordinated debt", "Sponsor equity", "Total sources"])
    src["% of total"] = src["Amount"] / total
    src["× EBITDA"] = src["Amount"] / i.ebitda
    return src, uses, equity


def run_model(i: LBOInputs) -> dict:
    """Year-by-year operating projection and debt schedule. Interest is charged on opening balances (no circularity).
    Free cash flow = EBITDA − interest − tax − capex − increase in NWC. It first pays mandatory senior amortisation;
    the sweep % of what is left repays senior, then subordinated debt; the rest builds cash."""
    src, uses, equity0 = sources_uses(i)
    margin = i.ebitda_margin if i.ebitda_margin is not None else i.ebitda / i.revenue
    senior, sub, cash = src.at["Senior debt", "Amount"], src.at["Subordinated debt", "Amount"], i.min_cash
    senior0 = senior
    rows = []
    rev_prev = i.revenue
    for y in range(1, i.exit_year + 1):
        rev = rev_prev * (1 + i.revenue_growth)
        ebitda = rev * margin
        da = rev * i.da_pct
        ebit = ebitda - da
        int_sen, int_sub = senior * i.senior_rate, sub * i.sub_rate
        int_cash = cash * i.cash_rate
        interest = int_sen + int_sub - int_cash
        tax = max(0.0, (ebit - interest) * i.tax_rate)
        capex = rev * i.capex_pct
        dnwc = (rev - rev_prev) * i.nwc_pct
        fcf = ebitda - interest - tax - capex - dnwc
        mand = min(senior, i.senior_amort * senior0)
        avail = fcf - mand
        sweep_amt = max(0.0, avail) * i.sweep
        rep_sen = min(senior - mand, sweep_amt)
        rep_sub = min(sub, sweep_amt - rep_sen)
        senior -= mand + rep_sen
        sub -= rep_sub
        cash += fcf - mand - rep_sen - rep_sub
        rows.append({"Year": y, "Revenue": rev, "EBITDA": ebitda, "EBITDA margin": margin, "D&A": da, "EBIT": ebit, "Senior interest": int_sen,
                     "Sub interest": int_sub, "Tax": tax, "Capex": capex, "Increase in NWC": dnwc, "Free cash flow": fcf,
                     "Mandatory repayment": mand, "Optional repayment (sweep)": rep_sen + rep_sub, "Senior debt (end)": senior,
                     "Sub debt (end)": sub, "Cash (end)": cash, "Net debt (end)": senior + sub - cash,
                     "Net debt / EBITDA": (senior + sub - cash) / ebitda if ebitda else np.nan})
        rev_prev = rev
    sched = pd.DataFrame(rows).set_index("Year")
    last = sched.iloc[-1]
    exit_ev = i.exit_multiple * last["EBITDA"]
    exit_equity = exit_ev - last["Net debt (end)"]
    flows = [-equity0] + [0.0] * (i.exit_year - 1) + [exit_equity]
    return {"sources": src, "uses": uses, "equity0": equity0, "schedule": sched, "exit_ev": exit_ev, "exit_equity": exit_equity,
            "irr": irr(flows) if exit_equity > 0 else -1.0, "moic": moic(equity0, exit_equity), "flows": flows,
            "shortfall": bool((sched["Cash (end)"] < -1e-6).any())}


def returns_attribution(i: LBOInputs, m: dict) -> pd.DataFrame:
    """Split the equity gain into EBITDA growth, multiple change and debt paydown (cash generation)."""
    last = m["schedule"].iloc[-1]
    growth = (last["EBITDA"] - i.ebitda) * i.entry_multiple
    multiple = (i.exit_multiple - i.entry_multiple) * last["EBITDA"]
    net_debt0 = m["sources"].at["Senior debt", "Amount"] + m["sources"].at["Subordinated debt", "Amount"] - i.min_cash
    deleveraging = net_debt0 - last["Net debt (end)"]
    fees = -(m["uses"].at["Transaction fees", "Amount"])
    total = m["exit_equity"] - m["equity0"]
    df = pd.DataFrame({"Value created": [growth, multiple, deleveraging, fees, total]},
                      index=["EBITDA growth", "Multiple expansion", "Debt paydown & cash", "Fees (lost at entry)", "Total equity gain"])
    df["Share of gain"] = df["Value created"] / total if total else np.nan
    return df


def sensitivity(i: LBOInputs, entries: list[float], exits: list[float]) -> pd.DataFrame:
    out = pd.DataFrame(index=[f"{e:.1f}x" for e in entries], columns=[f"{x:.1f}x" for x in exits], dtype=float)
    for a, e in enumerate(entries):
        for b, x in enumerate(exits):
            try:
                out.iloc[a, b] = run_model(replace(i, entry_multiple=e, exit_multiple=x))["irr"]
            except ValueError:
                out.iloc[a, b] = np.nan
    return out


# ------------------------------------------------------------------ tool
def prefill_lbo(x: dict) -> dict:
    s = data.snapshot(x["ticker"])
    f = data.fundamentals(x["ticker"])
    out = {"_note": "Entry EBITDA and revenue are trailing twelve months. Entry multiple = today's EV/EBITDA."}
    if s.get("ebitda") and s["ebitda"] > 0:
        out["ebitda"] = s["ebitda"]
    if s.get("revenue"):
        out["revenue"] = s["revenue"]
    if s.get("ev_ebitda"):
        m = round(float(np.clip(s["ev_ebitda"] * 1.25, 5, 25)), 1)  # a typical ~25% control premium on EV
        out["entry_multiple"] = m
        out["exit_multiple"] = m
    rev, da, capex = data.latest(f, "revenue"), data.latest(f, "da"), data.latest(f, "capex")
    if rev:
        if da:
            out["da_pct"] = round(da / rev, 4)
        if capex:
            out["capex_pct"] = round(capex / rev, 4)
    if s.get("revenue_growth") is not None:
        out["revenue_growth"] = round(float(np.clip(s["revenue_growth"], -0.05, 0.2)), 4)
    if not out.get("ebitda"):
        out["_warning"] = "No positive EBITDA found: an LBO needs positive cash earnings. Enter EBITDA by hand."
    return out


def run_lbo(x: dict) -> Result:
    if not x.get("ebitda") or x["ebitda"] <= 0 or not x.get("revenue"):
        raise ValueError("Enter a positive entry EBITDA and revenue (or click 'Load company data').")
    i = LBOInputs(ebitda=x["ebitda"], revenue=x["revenue"], entry_multiple=x["entry_multiple"], exit_multiple=x["exit_multiple"],
                  exit_year=int(np.clip(x["exit_year"], 1, 10)), revenue_growth=x["revenue_growth"], ebitda_margin=x.get("ebitda_margin"),
                  da_pct=x["da_pct"], capex_pct=x["capex_pct"], nwc_pct=x["nwc_pct"], tax_rate=x["tax_rate"], fees_pct=x["fees_pct"],
                  min_cash=x.get("min_cash") or 0, senior_x=x["senior_x"], senior_rate=x["senior_rate"], senior_amort=x["senior_amort"],
                  sub_x=x["sub_x"], sub_rate=x["sub_rate"], sweep=x["sweep"])
    m = run_model(i)
    t = x.get("ticker") or ""
    cur = data.currency(t) if t else "USD"
    r = Result(f"{data.info(t).get('longName') or t} · LBO analysis" if t else "LBO analysis", currency=cur, disclaimer=True)
    hurdle = x.get("hurdle") or 0.20
    r.metric("IRR", m["irr"], "pct", tone="up" if (m["irr"] or -1) >= hurdle else "down", help="Annual return on the sponsor's equity.")
    r.metric("MOIC", m["moic"], "x", help="Money back ÷ money in.")
    r.metric("Sponsor equity", m["equity0"], "money")
    r.metric("Exit equity value", m["exit_equity"], "money")
    r.metric("Entry leverage", (i.senior_x + i.sub_x), "x", sub="total debt ÷ EBITDA")
    r.metric("Exit net debt / EBITDA", m["schedule"]["Net debt / EBITDA"].iloc[-1], "x")
    r.notes.append(f"At a {hurdle * 100:.0f}% hurdle rate the deal " + ("clears" if (m["irr"] or -1) >= hurdle else "does not clear") + " the sponsor's target return.")
    if m["shortfall"]:
        r.warnings.append("Cash goes negative in some years: the company cannot service this debt from its cash flow. A revolver would be needed; reduce leverage.")
    r.tables.append(Table("Sources & uses", m["sources"].rename_axis("Sources"), fmt={"Amount": "money", "% of total": "pct", "× EBITDA": "x"}, currency=cur))
    r.tables.append(Table("Uses of funds", m["uses"].rename_axis("Uses"), fmt={"Amount": "money"}, currency=cur))
    sched = m["schedule"].T
    sched.columns = [f"Year {c}" for c in sched.columns]
    r.tables.append(Table("Operating projections and debt schedule", sched.rename_axis("Item"), fmt={"*": "money"}, currency=cur,
                          row_fmt={"EBITDA margin": "pct", "Net debt / EBITDA": "x"}))
    att = returns_attribution(i, m)
    r.tables.append(Table("Where the return comes from", att.rename_axis("Driver"), fmt={"Value created": "money", "Share of gain": "pct"}, currency=cur))
    rt = pd.DataFrame({"Value": [i.entry_multiple * i.ebitda, m["equity0"], m["exit_ev"], m["schedule"]["Net debt (end)"].iloc[-1], m["exit_equity"], m["moic"], m["irr"]]},
                      index=["Entry enterprise value", "Sponsor equity invested", "Exit enterprise value", "Net debt at exit", "Exit equity", "MOIC", "IRR"])
    r.tables.append(Table("Returns", rt.rename_axis("Item"), fmt={"Value": "money"}, currency=cur, row_fmt={"MOIC": "x", "IRR": "pct"}))
    st = x.get("sens_step") or 1.0
    entries = [i.entry_multiple + st * k for k in range(-2, 3)]
    exits = [i.exit_multiple + st * k for k in range(-2, 3)]
    sens = sensitivity(i, entries, exits)
    r.tables.append(Table("IRR sensitivity: entry multiple (rows) × exit multiple (columns)", sens.rename_axis("Entry"), fmt={"*": "pct"}, heat=True,
                          highlight=(f"{i.entry_multiple:.1f}x", f"{i.exit_multiple:.1f}x")))
    r.charts.append(("IRR sensitivity", charts.heatmap(sens * 100, "IRR (%) by entry and exit multiple", ".1f", center=hurdle * 100, xtitle="Exit multiple", ytitle="Entry multiple")))
    s = m["schedule"]
    r.charts.append(("Debt paydown", charts.bars([f"Y{k}" for k in s.index], {"Senior debt": s["Senior debt (end)"].values, "Sub debt": s["Sub debt (end)"].values},
                                                 "Debt outstanding at year end", stacked=True)))
    r.charts.append(("Leverage", charts.line(s["Net debt / EBITDA"].rename("Net debt / EBITDA"), "Net debt / EBITDA")))
    # implied value per share a sponsor could pay for the hurdle return: solve entry multiple where IRR = hurdle
    sh = data.snapshot(t).get("shares") if t else None
    lo_m, hi_m = 1.0, 40.0
    try:
        for _ in range(60):
            mid_m = (lo_m + hi_m) / 2
            try:
                v = run_model(replace(i, entry_multiple=mid_m, exit_multiple=mid_m))["irr"]  # no multiple expansion assumed
            except ValueError:
                v = -1
            if v is None or v < hurdle:
                hi_m = mid_m
            else:
                lo_m = mid_m
        max_multiple = lo_m
        snap = data.snapshot(t) if t else {}
        nd = snap.get("net_debt") or 0
        if sh:
            vals = [(mm * i.ebitda - nd) / sh for mm in (max_multiple - 1, max_multiple, max_multiple + 1)]
            r.metric(f"Max price for a {hurdle * 100:.0f}% IRR", vals[1], "price", tone="gold",
                     sub=f"entry and exit at {max_multiple:.1f}x EBITDA",
                     help="The most a sponsor could pay per share and still earn the hurdle return, assuming it sells at the same multiple it paid (no multiple expansion).")
            r.data["football"] = {"label": f"LBO ({hurdle * 100:.0f}% IRR)", "low": vals[0], "high": vals[2], "mid": vals[1]}
    except Exception:
        pass
    return r


register(Tool(
    id="lbo", name="LBO model", group="Valuation", icon="⛓", order=33,
    desc="Leveraged buyout: sources & uses, senior and subordinated debt with amortisation and cash sweep, exit, IRR and MOIC, value-creation split, and an entry × exit multiple sensitivity.",
    fields=[
        Field("ticker", "Company", "ticker", "AAPL", help="Optional: load EBITDA and revenue from data."),
        Field("ebitda", "Entry EBITDA (LTM)", "number", None, group="Deal", help="Last twelve months EBITDA of the target."),
        Field("revenue", "Entry revenue (LTM)", "number", None, group="Deal"),
        Field("entry_multiple", "Entry multiple (EV/EBITDA)", "number", 10, group="Deal", help="Purchase price as a multiple of EBITDA."),
        Field("exit_multiple", "Exit multiple (EV/EBITDA)", "number", 10, group="Deal", help="Assume no expansion (exit = entry) to be conservative."),
        Field("exit_year", "Exit year", "int", 5, group="Deal", help="Years until the sponsor sells (typically 3-7)."),
        Field("fees_pct", "Transaction fees", "percent", 0.02, group="Deal", help="Advisory and financing fees, % of purchase EV."),
        Field("min_cash", "Cash to balance sheet", "number", 0, group="Deal"),
        Field("hurdle", "Target IRR (hurdle)", "percent", 0.20, group="Deal", help="Private-equity funds usually target 20%+."),
        Field("revenue_growth", "Revenue growth", "percent", 0.06, group="Operations"),
        Field("ebitda_margin", "EBITDA margin (blank = entry margin)", "percent", None, group="Operations"),
        Field("da_pct", "D&A % of revenue", "percent", 0.03, group="Operations"),
        Field("capex_pct", "Capex % of revenue", "percent", 0.04, group="Operations"),
        Field("nwc_pct", "NWC % of revenue increase", "percent", 0.10, group="Operations"),
        Field("tax_rate", "Tax rate", "percent", 0.25, group="Operations"),
        Field("senior_x", "Senior debt (× EBITDA)", "number", 4.0, group="Financing", help="Bank loans: cheaper, amortising, repaid first."),
        Field("senior_rate", "Senior interest rate", "percent", 0.08, group="Financing"),
        Field("senior_amort", "Senior mandatory amortisation / year", "percent", 0.05, group="Financing", help="% of the original senior loan repaid each year."),
        Field("sub_x", "Subordinated debt (× EBITDA)", "number", 1.5, group="Financing", help="High-yield / mezzanine: more expensive, repaid at exit."),
        Field("sub_rate", "Subordinated interest rate", "percent", 0.11, group="Financing"),
        Field("sweep", "Cash sweep", "percent", 1.0, group="Financing", help="Share of spare cash used to repay debt early (100% = all of it)."),
        Field("sens_step", "Sensitivity step (multiple)", "number", 1.0, group="Financing"),
    ],
    run=run_lbo, prefill=prefill_lbo,
))
