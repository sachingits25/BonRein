"""Indian income tax estimate: new regime vs old regime, for a salaried person. An estimate, not a filing.

Rules are FY 2025-26 (Budget 2025), kept in one table so a later Budget is a one-line edit. The screen shows the year.
  New regime: slabs 0-4L nil, 4-8L 5%, 8-12L 10%, 12-16L 15%, 16-20L 20%, 20-24L 25%, above 30%; standard deduction
              Rs 75,000; rebate u/s 87A makes tax nil up to Rs 12 lakh taxable income (with marginal relief just above).
  Old regime: slabs 0-2.5L nil, 2.5-5L 5%, 5-10L 20%, above 30%; standard deduction Rs 50,000; 80C up to Rs 1.5 lakh,
              80D (health insurance) up to Rs 25,000, 80CCD(1B) NPS up to Rs 50,000; rebate makes tax nil up to Rs 5 lakh.
  Both: 4% health and education cess. Surcharge (incomes above Rs 50 lakh) is not modelled and the screen says so.
All amounts in paise.
"""
from __future__ import annotations

from datetime import date

from .vault import rupees

L = 100_000 * 100          # one lakh rupees, in paise

RULES = {
    "year": "FY 2025-26",
    "new": {"slabs": [(4 * L, 0), (8 * L, 5), (12 * L, 10), (16 * L, 15), (20 * L, 20), (24 * L, 25), (None, 30)],
            "std": 75_000 * 100, "rebate_upto": 12 * L},
    "old": {"slabs": [(int(2.5 * L), 0), (5 * L, 5), (10 * L, 20), (None, 30)], "std": 50_000 * 100, "rebate_upto": 5 * L,
            "c80": int(1.5 * L), "d80": 25_000 * 100, "nps": 50_000 * 100},
    "cess_pct": 4,
    "surcharge_from": 50 * L,
}


def _day(iso: str) -> str:
    """'2026-04-01' -> '1 Apr 2026', the way the rest of the screen writes dates."""
    d = date.fromisoformat(iso)
    return f"{d.day} {d.strftime('%b %Y')}"


def slab_tax(taxable: int, slabs) -> int:
    tax, lower = 0, 0
    for upper, pct in slabs:
        top = taxable if upper is None else min(taxable, upper)
        if top > lower:
            tax += (top - lower) * pct // 100
        if upper is None or taxable <= upper:
            break
        lower = upper
    return tax


def regime_tax(gross: int, regime: str, deductions: int = 0) -> dict:
    r = RULES[regime]
    taxable = max(0, gross - r["std"] - deductions)
    base = slab_tax(taxable, r["slabs"])
    if taxable <= r["rebate_upto"]:
        base = 0
    elif regime == "new":
        base = min(base, taxable - r["rebate_upto"])     # marginal relief: tax can't exceed income above the limit
    cess = base * RULES["cess_pct"] // 100
    return {"regime": regime, "gross_paise": gross, "deductions_paise": r["std"] + deductions, "taxable_paise": taxable,
            "tax_paise": base + cess, "cess_paise": cess}


def estimate(salary_paise: int, c80_paise: int = 0, d80_paise: int = 0, nps_paise: int = 0, other_income_paise: int = 0) -> dict:
    """Both regimes side by side and which is lower. Inputs are yearly amounts in paise."""
    r = RULES["old"]
    gross = salary_paise + other_income_paise
    used = {"80C": min(c80_paise, r["c80"]), "80D": min(d80_paise, r["d80"]), "80CCD(1B)": min(nps_paise, r["nps"])}
    new = regime_tax(gross, "new")
    old = regime_tax(gross, "old", sum(used.values()))
    best = "new" if new["tax_paise"] <= old["tax_paise"] else "old"
    return {"year": RULES["year"], "new": new, "old": old, "lower": best,
            "saving_paise": abs(new["tax_paise"] - old["tax_paise"]), "deductions_used": used,
            "c80_room_paise": max(0, r["c80"] - c80_paise),
            "notes": ["Estimate for a salaried person; surcharge above ₹50 lakh, capital gains and HRA are not included."]
            + (["Surcharge applies at this income and is not included."] if gross > RULES["surcharge_from"] else [])}


def from_vault(v, year_start: str, year_end: str, today=None) -> dict:
    """Pull the year's salary and interest credits and 80C-type payments from transactions; the user can override.

    Mid-year, the salary seen so far is only part of the year: a tax estimate on 9 months of salary is wrong in a
    way a beginner would believe. So salary (and interest) are projected to 12 months from the average month that
    had a salary credit, and the screen says so. 80C payments are lump sums and are not projected."""
    from datetime import date
    today = today or date.today()
    rows = v.q("select category, sum(amount_paise) s from transactions where date >= ? and date <= ? group by category",
               (year_start, year_end))
    by = {r["category"]: int(r["s"] or 0) for r in rows}
    months = v.q("select count(distinct substr(date,1,7)) n from transactions where category='Salary' and amount_paise > 0"
                 " and date >= ? and date <= ?", (year_start, year_end))[0]["n"] or 0
    salary_seen = max(0, by.get("Salary", 0))
    interest_seen = max(0, by.get("Interest", 0))
    invest_out = max(0, -by.get("Investment", 0))
    insurance_out = max(0, -by.get("Insurance", 0))
    year_over = today.isoformat() > year_end
    projected = (not year_over) and 0 < months < 12
    salary = round(salary_seen / months * 12) if projected else salary_seen
    interest = round(interest_seen / months * 12) if projected else interest_seen
    if projected:
        source = (f"Salary projected for the full year: {months} month{'s' if months != 1 else ''} of salary credits seen "
                  f"({rupees(salary_seen).split('.')[0]}), averaged and multiplied by 12. Interest projected the same way. "
                  f"80C payments: what you have paid so far this year, {_day(year_start)} to {_day(year_end)}")
    else:
        source = ("Salary, interest, investment and insurance transactions in your vault for "
                  f"{_day(year_start)} to {_day(year_end)}")
    return {"salary_paise": salary, "salary_seen_paise": salary_seen, "salary_months": months, "projected": projected,
            "other_income_paise": interest, "c80_guess_paise": invest_out + insurance_out, "source": source}
