"""Module 9: merger model (accretion / dilution).

Does buying the target raise (accretion) or lower (dilution) the acquirer's earnings per share?
Pro-forma net income = acquirer NI + target NI + after-tax synergies − after-tax interest on new debt
− after-tax interest lost on cash spent. Pro-forma shares = acquirer shares + new shares issued to target holders.
"""
from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np
import pandas as pd

from . import charts, data
from .core import Field, Result, Table, Tool, register


@dataclass
class MergerInputs:
    acq_price: float
    acq_shares: float
    acq_net_income: float
    tgt_price: float
    tgt_shares: float
    tgt_net_income: float
    premium: float = 0.30
    pct_cash: float = 0.5
    pct_stock: float = 0.5
    pct_debt: float = 0.0
    synergies: float = 0.0        # annual pre-tax run-rate synergies
    debt_rate: float = 0.07       # interest on new acquisition debt
    cash_yield: float = 0.04      # interest the acquirer's cash was earning
    tax_rate: float = 0.25
    fees: float = 0.0             # one-off transaction fees, paid in cash


def pro_forma(m: MergerInputs) -> dict:
    """Pro-forma EPS and accretion / dilution."""
    if abs(m.pct_cash + m.pct_stock + m.pct_debt - 1) > 1e-6:
        raise ValueError("Cash + stock + debt must add up to 100% of the purchase price.")
    offer = m.tgt_price * (1 + m.premium)
    purchase = offer * m.tgt_shares
    stock = purchase * m.pct_stock
    new_shares = stock / m.acq_price
    cash_used = purchase * m.pct_cash + m.fees
    new_debt = purchase * m.pct_debt
    t = m.tax_rate
    syn_after = m.synergies * (1 - t)
    debt_cost = new_debt * m.debt_rate * (1 - t)
    cash_cost = cash_used * m.cash_yield * (1 - t)
    ni = m.acq_net_income + m.tgt_net_income + syn_after - debt_cost - cash_cost
    shares = m.acq_shares + new_shares
    eps0 = m.acq_net_income / m.acq_shares
    eps1 = ni / shares
    # synergies needed so that pro-forma EPS = standalone EPS
    need = (eps0 * shares - (ni - syn_after)) / (1 - t) if t < 1 else np.nan
    return {"offer_price": offer, "purchase_price": purchase, "stock_issued": stock, "new_shares": new_shares, "cash_used": cash_used, "new_debt": new_debt,
            "after_tax_synergies": syn_after, "after_tax_debt_cost": debt_cost, "after_tax_cash_cost": cash_cost, "pf_net_income": ni, "pf_shares": shares,
            "standalone_eps": eps0, "pf_eps": eps1, "accretion": eps1 / eps0 - 1 if eps0 else np.nan, "breakeven_synergies": max(0.0, need),
            "acq_ownership": m.acq_shares / shares, "offer_pe": purchase / m.tgt_net_income if m.tgt_net_income > 0 else np.nan,
            "acq_pe": m.acq_price * m.acq_shares / m.acq_net_income if m.acq_net_income > 0 else np.nan}


def sensitivity(m: MergerInputs, premiums: list[float], stock_pcts: list[float]) -> pd.DataFrame:
    """Accretion / dilution for each premium (rows) × share of stock in the consideration (columns); the rest is cash
    (keeping the debt share fixed)."""
    out = pd.DataFrame(index=[f"{p * 100:.0f}%" for p in premiums], columns=[f"{s * 100:.0f}% stock" for s in stock_pcts], dtype=float)
    for i, p in enumerate(premiums):
        for j, s in enumerate(stock_pcts):
            cash = 1 - m.pct_debt - s
            if cash < -1e-9:
                continue
            out.iloc[i, j] = pro_forma(replace(m, premium=p, pct_stock=s, pct_cash=max(cash, 0)))["accretion"]
    return out


def prefill_merger(x: dict) -> dict:
    out = {}
    for side, tk in (("acq", x.get("acquirer")), ("tgt", x.get("ticker"))):
        if not tk:
            continue
        s = data.snapshot(tk)
        out[f"{side}_price"] = s.get("price")
        out[f"{side}_shares"] = s.get("shares")
        out[f"{side}_net_income"] = s.get("net_income")
    if not out.get("acq_price"):
        out["_warning"] = "Enter the acquirer's ticker (or its numbers by hand)."
    else:
        out["_note"] = "Prices, share counts and trailing net income loaded. Use forward (next-year) earnings if you have them."
    return out


def run_merger(x: dict) -> Result:
    need = ["acq_price", "acq_shares", "acq_net_income", "tgt_price", "tgt_shares", "tgt_net_income"]
    missing = [k for k in need if not x.get(k)]
    if missing:
        raise ValueError("Missing: " + ", ".join(missing) + ". Click 'Load company data' or type them.")
    acq, tgt = x.get("acquirer") or "Acquirer", x.get("ticker") or "Target"
    cur = data.currency(acq) if x.get("acquirer") else "USD"
    tcur = data.currency(tgt) if x.get("ticker") else cur
    fx = None
    if tcur != cur:
        fx = x.get("fx_rate")
        if not fx and not data.is_offline():
            try:
                fx = data.quote(f"{cur}{tcur}=X").get("price")
            except Exception:
                fx = None
        if not fx or fx <= 0:
            raise ValueError(f"{acq} reports in {cur} and {tgt} in {tcur}. Enter the exchange rate ({tcur} per 1 {cur}) "
                             f"so the target's price and earnings can be converted to {cur}.")
        x = {**x, "tgt_price": x["tgt_price"] / fx, "tgt_net_income": x["tgt_net_income"] / fx}
    m = MergerInputs(**{k: x[k] for k in need}, premium=x["premium"], pct_cash=x["pct_cash"], pct_stock=x["pct_stock"], pct_debt=x["pct_debt"],
                     synergies=x.get("synergies") or 0, debt_rate=x["debt_rate"], cash_yield=x["cash_yield"], tax_rate=x["tax_rate"], fees=x.get("fees") or 0)
    p = pro_forma(m)
    r = Result(f"{acq} acquires {tgt} · Accretion / dilution", currency=cur, disclaimer=True)
    if fx:
        r.notes.append(f"{tgt} reports in {tcur}: its share price and net income were converted to {cur} at {fx:,.4g} {tcur} per {cur}. "
                       "All amounts below are in " + cur + ".")
    acc = p["accretion"]
    r.metric("EPS accretion / (dilution)", acc, "pct", tone="up" if acc >= 0 else "down")
    r.metric("Standalone EPS", p["standalone_eps"], "price")
    r.metric("Pro-forma EPS", p["pf_eps"], "price")
    r.metric("Offer price per share", p["offer_price"], "price", sub=f"{m.premium * 100:.0f}% premium")
    r.metric("Purchase price", p["purchase_price"], "money")
    r.metric("Synergies to break even", p["breakeven_synergies"], "money", help="Pre-tax annual synergies needed for zero dilution.")
    r.metric("Acquirer holders own", p["acq_ownership"], "pct", sub="of the combined company")
    if not np.isnan(p["offer_pe"]) and not np.isnan(p["acq_pe"]) and m.pct_stock > 0:
        r.notes.append(f"Rule of thumb for the stock part: buying at a P/E of {p['offer_pe']:.1f}x with shares valued at {p['acq_pe']:.1f}x is "
                       + ("accretive (target cheaper than acquirer)." if p["offer_pe"] < p["acq_pe"] else "dilutive (target dearer than acquirer)."))
    r.notes.append("Transaction fees are paid in cash (lost interest is included); one-off fee expense is left out of run-rate EPS.")
    rows = [("Acquirer net income", m.acq_net_income), ("Target net income", m.tgt_net_income), ("After-tax synergies", p["after_tax_synergies"]),
            ("After-tax interest on new debt", -p["after_tax_debt_cost"]), ("After-tax interest lost on cash", -p["after_tax_cash_cost"]),
            ("Pro-forma net income", p["pf_net_income"]), ("Acquirer shares", m.acq_shares), ("New shares issued", p["new_shares"]),
            ("Pro-forma shares", p["pf_shares"]), ("Standalone EPS", p["standalone_eps"]), ("Pro-forma EPS", p["pf_eps"]), ("Accretion / (dilution)", acc)]
    r.tables.append(Table("Pro-forma EPS bridge", pd.DataFrame(rows, columns=["Item", "Value"]), fmt={"Value": "money"}, currency=cur,
                          row_fmt={"Acquirer shares": "int", "New shares issued": "int", "Pro-forma shares": "int", "Standalone EPS": "price", "Pro-forma EPS": "price",
                                   "Accretion / (dilution)": "pct"}))
    fund = pd.DataFrame({"Amount": [p["cash_used"] - m.fees, p["stock_issued"], p["new_debt"], m.fees],
                         "Share": [m.pct_cash, m.pct_stock, m.pct_debt, np.nan]}, index=["Cash", "Stock", "New debt", "Fees (cash)"])
    r.tables.append(Table("Consideration", fund.rename_axis("Source"), fmt={"Amount": "money", "Share": "pct"}, currency=cur))
    prem = [m.premium + d for d in (-0.2, -0.1, 0, 0.1, 0.2) if m.premium + d >= 0]
    stocks = [s for s in (0, 0.25, 0.5, 0.75, 1.0) if s <= 1 - m.pct_debt + 1e-9]
    sens = sensitivity(m, prem, stocks)
    r.tables.append(Table("Accretion / dilution: premium (rows) × % paid in stock (columns)", sens.rename_axis("Premium"), fmt={"*": "pct"}, heat=True,
                          note="The rest of the price is paid in cash; the debt share is held fixed."))
    r.charts.append(("Sensitivity heatmap", charts.heatmap(sens * 100, "EPS accretion (%): premium × % stock", ".1f", center=0, xtitle="% stock", ytitle="Premium")))
    syn = np.linspace(0, max(p["breakeven_synergies"] * 2, (x.get("synergies") or 0) * 1.5, 1), 21)
    accs = [pro_forma(replace(m, synergies=s))["accretion"] for s in syn]
    fig = charts.line(pd.Series(accs, index=syn, name="Accretion"), "Accretion as synergies grow", pct_axis=True)
    fig.update_xaxes(title="Pre-tax synergies")
    fig.add_shape(type="line", xref="paper", x0=0, x1=1, y0=0, y1=0, line={"color": charts.RED, "dash": "dot"})
    r.charts.append(("Synergies", fig))
    return r


register(Tool(
    id="merger", name="Merger model (accretion/dilution)", group="Valuation", icon="⊕", order=34,
    desc="Pro-forma EPS for an acquisition paid in cash, stock and/or debt, with synergies, financing costs and fees; break-even synergies and a premium × % stock sensitivity.",
    fields=[
        Field("acquirer", "Acquirer", "ticker", "MSFT", help="The buyer."),
        Field("ticker", "Target", "ticker", "AAPL", help="The company being bought (follows the global company selector)."),
        Field("premium", "Offer premium", "percent", 0.30, group="Offer", help="Offer price above the target's current price (25-40% is typical)."),
        Field("pct_cash", "% paid in cash", "percent", 0.5, group="Offer"),
        Field("pct_stock", "% paid in acquirer stock", "percent", 0.5, group="Offer"),
        Field("pct_debt", "% funded with new debt", "percent", 0.0, group="Offer"),
        Field("synergies", "Annual pre-tax synergies", "number", 0, group="Offer", help="Cost savings and extra profit from combining, at full run-rate."),
        Field("fees", "Transaction fees", "number", 0, group="Offer"),
        Field("debt_rate", "Interest rate on new debt", "percent", 0.07, group="Financing"),
        Field("cash_yield", "Interest earned on cash", "percent", 0.04, group="Financing", help="Spending cash loses this interest income."),
        Field("tax_rate", "Acquirer tax rate", "percent", 0.25, group="Financing"),
        Field("acq_price", "Acquirer share price", "number", None, group="Acquirer data"),
        Field("acq_shares", "Acquirer shares", "number", None, group="Acquirer data"),
        Field("acq_net_income", "Acquirer net income", "number", None, group="Acquirer data", help="Trailing or forward; use the same basis for both companies."),
        Field("tgt_price", "Target share price", "number", None, group="Target data"),
        Field("tgt_shares", "Target shares", "number", None, group="Target data"),
        Field("tgt_net_income", "Target net income", "number", None, group="Target data"),
        Field("fx_rate", "Exchange rate (target currency per 1 acquirer currency)", "number", None, group="Target data",
              help="Only when the two report in different currencies, e.g. 85 for INR per USD. Left blank, today's rate is fetched."),
    ],
    run=run_merger, prefill=prefill_merger,
))
