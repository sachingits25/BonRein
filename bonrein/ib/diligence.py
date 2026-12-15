"""Module 15: due diligence: red-flag scanner and a per-deal checklist.

Scores (all from the annual statements):
- Altman Z-score: bankruptcy risk.            - Piotroski F-score: 0-9 financial strength.
- Beneish M-score: chance earnings are being manipulated.
plus simple checks: interest cover, cash conversion, receivables vs sales growth, rising debt, falling margins.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import data, store
from .core import Field, Result, Table, Tool, register, safe_div
from .statements import load_fundamentals

FINANCIAL_SECTORS = {"Financial Services", "Banks", "Financial", "Insurance"}


def _v(f: pd.DataFrame, item: str, k: int = -1) -> float | None:
    """Value of item in the k-th period from the end (k=-1 latest, -2 previous)."""
    if item not in f.index or f.shape[1] < abs(k):
        return None
    v = f.loc[item].iloc[k]
    return None if pd.isna(v) else float(v)


def altman_z(f: pd.DataFrame, market_cap: float | None, manufacturer: bool = True) -> dict:
    """Altman Z (public manufacturers): 1.2·WC/TA + 1.4·RE/TA + 3.3·EBIT/TA + 0.6·MVE/TL + 1.0·Sales/TA.
    Safe > 2.99, grey 1.81-2.99, distress < 1.81.
    Z'' (non-manufacturers, no sales term): 6.56·WC/TA + 3.26·RE/TA + 6.72·EBIT/TA + 1.05·BookEquity/TL. Safe > 2.6, distress < 1.1."""
    ta, tl = _v(f, "total_assets"), _v(f, "total_liabilities")
    ca, cl = _v(f, "current_assets"), _v(f, "current_liabilities")
    re, ebit, sales, eq = _v(f, "retained_earnings"), _v(f, "ebit"), _v(f, "revenue"), _v(f, "equity")
    if not ta or ta <= 0 or tl is None or ebit is None:
        return {"z": None, "zone": "N/A", "parts": {}}
    wc = (ca - cl) if ca is not None and cl is not None else 0.0
    x = {"WC/TA": wc / ta, "RE/TA": (re or 0) / ta, "EBIT/TA": ebit / ta}
    if manufacturer:
        if not market_cap or not sales:
            return {"z": None, "zone": "N/A", "parts": x}
        x.update({"MVE/TL": market_cap / tl if tl else 0, "Sales/TA": sales / ta})
        z = 1.2 * x["WC/TA"] + 1.4 * x["RE/TA"] + 3.3 * x["EBIT/TA"] + 0.6 * x["MVE/TL"] + 1.0 * x["Sales/TA"]
        zone = "Safe" if z > 2.99 else "Grey" if z >= 1.81 else "Distress"
    else:
        x["BVE/TL"] = (eq or 0) / tl if tl else 0
        z = 6.56 * x["WC/TA"] + 3.26 * x["RE/TA"] + 6.72 * x["EBIT/TA"] + 1.05 * x["BVE/TL"]
        zone = "Safe" if z > 2.6 else "Grey" if z >= 1.1 else "Distress"
    return {"z": z, "zone": zone, "parts": x}


def piotroski_f(f: pd.DataFrame) -> dict:
    """Nine pass/fail tests comparing the latest year with the previous one (1 point each):
    profitability: ROA > 0, CFO > 0, ROA up, CFO > net income;  funding: long-term debt/assets down, current ratio up,
    no new shares;  efficiency: gross margin up, asset turnover up."""
    if f.shape[1] < 2:
        return {"f": None, "tests": {}}
    g = lambda item, k=-1: _v(f, item, k)  # noqa: E731
    ta1, ta0 = g("total_assets"), g("total_assets", -2)
    ni1, ni0, cfo = g("net_income"), g("net_income", -2), g("cfo")
    roa1, roa0 = safe_div(ni1, ta1), safe_div(ni0, ta0)
    lev1 = safe_div(g("long_term_debt") if g("long_term_debt") is not None else g("total_debt"), ta1)
    lev0 = safe_div(g("long_term_debt", -2) if g("long_term_debt", -2) is not None else g("total_debt", -2), ta0)
    cr1, cr0 = safe_div(g("current_assets"), g("current_liabilities")), safe_div(g("current_assets", -2), g("current_liabilities", -2))
    sh1, sh0 = g("shares"), g("shares", -2)
    gm1, gm0 = safe_div(g("gross_profit"), g("revenue")), safe_div(g("gross_profit", -2), g("revenue", -2))
    at1, at0 = safe_div(g("revenue"), ta1), safe_div(g("revenue", -2), ta0)
    cmp = lambda a, b, op: None if a is None or b is None else bool(op(a, b))  # noqa: E731
    tests = {
        "Positive ROA": None if roa1 is None else roa1 > 0,
        "Positive operating cash flow": None if cfo is None else cfo > 0,
        "ROA improved": cmp(roa1, roa0, lambda a, b: a > b),
        "Cash flow > net income (quality)": cmp(cfo, ni1, lambda a, b: a > b),
        "Lower long-term leverage": cmp(lev1, lev0, lambda a, b: a <= b),
        "Higher current ratio": cmp(cr1, cr0, lambda a, b: a > b),
        "No new shares issued": cmp(sh1, sh0, lambda a, b: a <= b * 1.001),
        "Higher gross margin": cmp(gm1, gm0, lambda a, b: a > b),
        "Higher asset turnover": cmp(at1, at0, lambda a, b: a > b),
    }
    known = [v for v in tests.values() if v is not None]
    return {"f": int(sum(known)) if known else None, "tests": tests, "available": len(known)}


BENEISH_W = {"DSRI": 0.920, "GMI": 0.528, "AQI": 0.404, "SGI": 0.892, "DEPI": 0.115, "SGAI": -0.172, "TATA": 4.679, "LVGI": -0.327}


def beneish_m(f: pd.DataFrame) -> dict:
    """Beneish M = −4.84 + 0.920·DSRI + 0.528·GMI + 0.404·AQI + 0.892·SGI + 0.115·DEPI − 0.172·SGAI + 4.679·TATA − 0.327·LVGI.
    Above −1.78 suggests a higher chance of earnings manipulation. Missing inputs are set to the neutral value (1, or 0 for TATA)."""
    if f.shape[1] < 2:
        return {"m": None, "parts": {}, "missing": list(BENEISH_W)}
    g = lambda item, k=-1: _v(f, item, k)  # noqa: E731
    s1, s0 = g("revenue"), g("revenue", -2)
    parts, missing = {}, []

    def ratio(a, b):
        return a / b if a is not None and b not in (None, 0) else None
    parts["DSRI"] = ratio(ratio(g("receivables"), s1), ratio(g("receivables", -2), s0))
    gm1, gm0 = ratio((s1 or 0) - (g("cogs") or np.nan), s1), ratio((s0 or 0) - (g("cogs", -2) or np.nan), s0)
    parts["GMI"] = ratio(gm0, gm1) if gm1 and not np.isnan(gm1) and gm0 is not None and not np.isnan(gm0) else None

    def aq(k):
        ta, ca, ppe = g("total_assets", k), g("current_assets", k), g("ppe", k)
        return 1 - (ca + ppe) / ta if None not in (ta, ca, ppe) and ta else None
    parts["AQI"] = ratio(aq(-1), aq(-2))
    parts["SGI"] = ratio(s1, s0)

    def dep(k):
        d, p = g("da", k), g("ppe", k)
        return d / (d + p) if None not in (d, p) and (d + p) else None
    parts["DEPI"] = ratio(dep(-2), dep(-1))
    parts["SGAI"] = ratio(ratio(g("sga"), s1), ratio(g("sga", -2), s0))

    def lev(k):
        ta, cl, ltd = g("total_assets", k), g("current_liabilities", k), g("long_term_debt", k)
        return ((cl or 0) + (ltd or 0)) / ta if ta and (cl is not None or ltd is not None) else None
    parts["LVGI"] = ratio(lev(-1), lev(-2))
    ni, cfo, ta = g("net_income"), g("cfo"), g("total_assets")
    parts["TATA"] = (ni - cfo) / ta if None not in (ni, cfo, ta) and ta else None
    for k in BENEISH_W:
        if parts[k] is None or (isinstance(parts[k], float) and np.isnan(parts[k])):
            missing.append(k)
            parts[k] = 0.0 if k == "TATA" else 1.0
    m = -4.84 + sum(BENEISH_W[k] * parts[k] for k in BENEISH_W)
    return {"m": m, "parts": parts, "missing": missing}


def growth(f: pd.DataFrame, item: str) -> float | None:
    a, b = _v(f, item), _v(f, item, -2)
    return a / b - 1 if a is not None and b not in (None, 0) and b > 0 else None


def red_flags(f: pd.DataFrame, market_cap: float | None, sector: str | None = None) -> list[dict]:
    """Red / amber / green checks with plain-English explanations."""
    items = []

    def add(name, status, value, explain):
        items.append({"name": name, "status": status, "value": value, "explain": explain})
    fin = (sector or "") in FINANCIAL_SECTORS
    if fin:
        add("Sector note", "grey", sector, "Banks and insurers have different balance sheets: Altman, Piotroski and working-capital checks are less meaningful.")
    z = altman_z(f, market_cap, manufacturer=True)
    if z["z"] is None:
        z = altman_z(f, market_cap, manufacturer=False)
    if z["z"] is not None:
        add("Altman Z-score", {"Safe": "green", "Grey": "amber", "Distress": "red"}[z["zone"]], f"{z['z']:.2f} ({z['zone']})",
            "Bankruptcy-risk score from liquidity, retained profits, operating profit, market value and sales relative to assets.")
    else:
        add("Altman Z-score", "grey", "N/A", "Not enough balance-sheet data.")
    p = piotroski_f(f)
    if p["f"] is not None:
        add("Piotroski F-score", "green" if p["f"] >= 7 else "amber" if p["f"] >= 4 else "red", f"{p['f']} / {p['available']}",
            "Nine yes/no tests of profitability, funding and efficiency; 7+ is strong, 3 or less is weak.")
    b = beneish_m(f)
    if b["m"] is not None:
        st = "red" if b["m"] > -1.78 else "green"
        if len(b["missing"]) > 3:
            st = "grey"
        add("Beneish M-score", st, f"{b['m']:.2f}", "Above −1.78 suggests a higher chance that earnings are being manipulated (red flag, not proof)."
            + (f" Missing inputs set to neutral: {', '.join(b['missing'])}." if b["missing"] else ""))
    ic = safe_div(_v(f, "ebit"), _v(f, "interest_expense"))
    if ic is not None:
        add("Interest coverage", "red" if ic < 1.5 else "amber" if ic < 3 else "green", f"{ic:.1f}x", "EBIT ÷ interest. Below 1.5x the company struggles to pay its interest.")
    cc = safe_div(_v(f, "cfo"), _v(f, "net_income"))
    ni = _v(f, "net_income")
    if cc is not None and ni and ni > 0:
        add("Cash conversion (CFO ÷ net income)", "red" if cc < 0.5 else "amber" if cc < 0.8 else "green", f"{cc:.2f}x",
            "Profits should turn into cash. Persistently below 1 can mean aggressive revenue or cost accounting.")
    elif ni is not None and ni <= 0:
        add("Profitability", "red", f"net loss {ni:,.0f}", "The company lost money in the latest year.")
    rg, arg = growth(f, "revenue"), growth(f, "receivables")
    if rg is not None and arg is not None:
        gap = arg - rg
        add("Receivables vs revenue growth", "red" if gap > 0.10 else "amber" if gap > 0.05 else "green", f"{arg * 100:+.0f}% vs {rg * 100:+.0f}%",
            "Receivables growing much faster than sales can mean customers aren't paying, or sales booked early.")
    dg, eg = growth(f, "total_debt"), growth(f, "ebitda")
    if dg is not None:
        add("Debt growth", "red" if dg > 0.3 and (eg is None or dg > eg + 0.2) else "amber" if dg > 0.15 and (eg is None or dg > eg) else "green",
            f"{dg * 100:+.0f}%" + (f" vs EBITDA {eg * 100:+.0f}%" if eg is not None else ""), "Debt rising faster than earnings weakens the balance sheet.")
    m1, m0 = safe_div(_v(f, "ebitda"), _v(f, "revenue")), safe_div(_v(f, "ebitda", -2), _v(f, "revenue", -2))
    if m1 is not None and m0 is not None:
        ch = m1 - m0
        add("EBITDA margin trend", "red" if ch < -0.05 else "amber" if ch < -0.02 else "green", f"{m1 * 100:.1f}% ({ch * 100:+.1f} pts)",
            "Falling margins can signal pricing pressure or rising costs.")
    nd_e = safe_div((_v(f, "total_debt") or 0) - (_v(f, "cash") or 0), _v(f, "ebitda"))
    if nd_e is not None and (_v(f, "ebitda") or 0) > 0 and not fin:
        add("Net debt / EBITDA", "red" if nd_e > 4.5 else "amber" if nd_e > 3 else "green", f"{nd_e:.1f}x", "Years of EBITDA needed to repay net debt; above 3-4x is high.")
    cr = safe_div(_v(f, "current_assets"), _v(f, "current_liabilities"))
    if cr is not None and not fin:
        add("Current ratio", "amber" if cr < 1 else "green", f"{cr:.2f}x", "Current assets ÷ current liabilities; below 1 means short-term bills exceed short-term assets.")
    eq = _v(f, "equity")
    if eq is not None and eq < 0:
        add("Negative equity", "red", f"{eq:,.0f}", "Liabilities exceed assets (can also come from large buybacks).")
    return items


DD_CHECKLIST = {
    "Financial": ["Audited financial statements (3-5 years)", "Quality of earnings report", "Monthly management accounts", "Revenue by customer, product and region",
                  "Working capital analysis", "Debt and off-balance-sheet obligations", "Capex history and plan", "Budget and forecast assumptions"],
    "Legal": ["Corporate structure and shareholding", "Material contracts and change-of-control clauses", "Litigation and disputes", "Intellectual property",
              "Regulatory licences and permits", "Board minutes (3 years)"],
    "Operational": ["Key customers and supplier concentration", "Production capacity and utilisation", "Supply chain risks", "Insurance coverage", "ESG and environmental compliance"],
    "Tax": ["Tax returns and assessments", "Open tax disputes", "Transfer pricing", "Indirect tax (GST / VAT / sales tax) compliance", "Tax losses carried forward"],
    "HR": ["Organisation chart and key management", "Employment contracts and incentives", "Pension and gratuity obligations", "Labour disputes and unions", "Attrition data"],
    "IT": ["IT systems and architecture", "Cybersecurity and data protection (GDPR / DPDP Act)", "Software licences", "Disaster recovery and backups"],
}


def deal_names() -> list[str]:
    return ["(none)"] + [d["name"] for d in store.list_items("deal")]


def get_checklist(deal: str) -> dict:
    for c in store.list_items("checklist"):
        if c.get("deal") == deal:
            return c
    return store.save("checklist", {"deal": deal, "sections": [{"name": k, "items": [{"text": t, "done": False} for t in v]} for k, v in DD_CHECKLIST.items()]})


def run_diligence(x: dict) -> Result:
    f, label, cur = load_fundamentals({**x, "freq": "annual"})
    s = data.snapshot(x["ticker"]) if not x.get("file") else {"market_cap": x.get("market_cap"), "sector": None, "name": label}
    mc = x.get("market_cap") or s.get("market_cap")
    r = Result(f"{s.get('name') or label} · Due diligence red flags", currency=cur, disclaimer=True)
    if f.empty or f.shape[1] < 2:
        r.warnings.append("Need at least two years of statements for most checks. Upload statements if live data is missing.")
    flags = red_flags(f, mc, s.get("sector")) if not f.empty else []
    counts = {c: sum(1 for i in flags if i["status"] == c) for c in ("red", "amber", "green")}
    r.metric("Red flags", counts["red"], "int", tone="down" if counts["red"] else "")
    r.metric("Amber flags", counts["amber"], "int", tone="amber" if counts["amber"] else "")
    r.metric("Green checks", counts["green"], "int", tone="up")
    z, p, b = altman_z(f, mc), piotroski_f(f), beneish_m(f)
    if z["z"] is None:
        z = altman_z(f, mc, manufacturer=False)
    r.metric("Altman Z", z["z"], "num", sub=z["zone"])
    r.metric("Piotroski F", p["f"], "int", sub="out of 9")
    r.metric("Beneish M", b["m"], "num", sub="> −1.78 = caution")
    r.blocks.append({"type": "rag", "title": "Red / amber / green checklist", "items": flags})
    if p["tests"]:
        r.tables.append(Table("Piotroski F-score tests", pd.DataFrame({"Test": list(p["tests"]), "Pass": ["Yes" if v else ("No" if v is False else "N/A") for v in p["tests"].values()]})))
    if b["parts"]:
        r.tables.append(Table("Beneish M-score components", pd.DataFrame({"Index": list(b["parts"]), "Value": list(b["parts"].values()),
                                                                          "Weight": [BENEISH_W[k] for k in b["parts"]],
                                                                          "Neutral (missing)": ["Yes" if k in b["missing"] else "" for k in b["parts"]]}),
                              fmt={"Value": "num", "Weight": "num"}))
    if z["parts"]:
        r.tables.append(Table("Altman Z-score components", pd.DataFrame({"Ratio": list(z["parts"]), "Value": list(z["parts"].values())}), fmt={"Value": "num"}))
    r.tables.append(Table("Checks", pd.DataFrame(flags).rename(columns={"name": "Check", "status": "Status", "value": "Value", "explain": "What it means"})
                          if flags else pd.DataFrame({"Check": []})))
    deal = x.get("deal") or "(none)"
    if deal != "(none)":
        cl = get_checklist(deal)
        r.blocks.append({"type": "checklist", "title": f"Due diligence checklist · {deal}", "sections": cl["sections"], "kind": "checklist", "item": cl})
        rows = [{"Area": sec["name"], "Item": it["text"], "Done": "Yes" if it["done"] else ""} for sec in cl["sections"] for it in sec["items"]]
        r.tables.append(Table(f"DD checklist · {deal}", pd.DataFrame(rows), note="Tick items on the page; progress is saved per deal."))
    else:
        r.notes.append("Choose a deal (from the Deal pipeline) to open its due diligence checklist.")
    return r


register(Tool(
    id="diligence", name="Due diligence & red flags", group="Deals", icon="⚐", order=51,
    desc="Automatic Altman Z, Piotroski F and Beneish M scores plus cash-conversion, receivables, debt and margin checks as a red/amber/green list, and a financial/legal/operational/tax/HR/IT checklist saved per deal.",
    fields=[
        Field("ticker", "Company", "ticker", "AAPL"),
        Field("deal", "Deal checklist", "select", "(none)", options=deal_names, help="Checklists are saved per deal from the Deal pipeline."),
        Field("market_cap", "Market cap override", "number", None, group="Manual data", help="Used by the Altman Z-score (market value of equity)."),
        Field("file", "Or upload statements", "file", None, group="Manual data", help="First column = line items, other columns = years."),
        Field("sheet", "Sheet", "select", "", options=[""], group="Manual data"),
        Field("currency", "Currency of uploaded data", "select", "USD", options=["USD", "INR"], group="Manual data"),
    ],
    run=run_diligence,
))
