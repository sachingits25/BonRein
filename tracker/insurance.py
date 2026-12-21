"""Insurance policies: cover, premiums, renewals.

Plain facts only, from what the user typed: how much cover there is, what it costs a year, what is due next.
A policy's cash (surrender / fund) value, if entered, counts in net worth; cover never does, because nobody
can spend cover while alive.
"""
from __future__ import annotations

from datetime import date, timedelta

KINDS = {"term": "Term life", "life": "Life (endowment / money-back / ULIP)", "health": "Health",
         "vehicle": "Vehicle", "home": "Home", "other": "Other"}
PER_YEAR = {"year": 1, "half": 2, "quarter": 4, "month": 12, "single": 0}
STEP_MONTHS = {"year": 12, "half": 6, "quarter": 3, "month": 1}


def migrate(c) -> None:
    c.execute("create table if not exists policies(id integer primary key, kind text not null, name text not null,"
              " insurer text, cover_paise integer not null default 0, premium_paise integer not null default 0,"
              " every text not null default 'year', next_due text, ends text, value_paise integer, value_as_of text,"
              " created text)")


def _add_months(d: date, n: int) -> date:
    y, m = divmod(d.month - 1 + n, 12)
    y, m = d.year + y, m + 1
    last = (date(y + (m // 12), m % 12 + 1, 1) - timedelta(days=1)).day
    return date(y, m, min(d.day, last))


def next_due(p: dict, today: date) -> date | None:
    """Roll a stored due date forward by the premium frequency until it is today or later (the user may not
    have updated it after paying). Stops at the policy's end date."""
    if not p.get("next_due") or p.get("every") not in STEP_MONTHS:
        return None
    d = date.fromisoformat(p["next_due"][:10])
    ends = date.fromisoformat(p["ends"][:10]) if p.get("ends") else None
    k = 0
    while d < today and k < 1200:
        k += 1
        d = _add_months(date.fromisoformat(p["next_due"][:10]), STEP_MONTHS[p["every"]] * k)
    if ends and d > ends:
        return None
    return d


def yearly_premium(p: dict, today: date) -> int:
    ends = date.fromisoformat(p["ends"][:10]) if p.get("ends") else None
    if ends and ends < today:
        return 0
    return int(p.get("premium_paise") or 0) * PER_YEAR.get(p.get("every") or "year", 1)


def view(policies: list[dict], yearly_income_paise: int | None, today: date | None = None, soon_days: int = 45) -> dict:
    today = today or date.today()
    rows, due = [], []
    for p in policies:
        nd = next_due(p, today)
        ended = bool(p.get("ends")) and date.fromisoformat(p["ends"][:10]) < today
        row = {**p, "kind_name": KINDS.get(p["kind"], p["kind"]), "due": nd.isoformat() if nd else None,
               "days_to_due": (nd - today).days if nd else None, "ended": ended,
               "yearly_premium_paise": yearly_premium(p, today)}
        rows.append(row)
        if nd and (nd - today).days <= soon_days and not ended:
            due.append(row)
    live = [r for r in rows if not r["ended"]]
    life = sum(int(r["cover_paise"] or 0) for r in live if r["kind"] in ("term", "life"))
    health = sum(int(r["cover_paise"] or 0) for r in live if r["kind"] == "health")
    yearly = sum(r["yearly_premium_paise"] for r in live)
    facts = []
    if yearly_income_paise and yearly_income_paise > 0:
        if life:
            facts.append(f"Your life cover is {life / yearly_income_paise:.1f} times your income over the last 12 months."
                         " A common planners' rule of thumb is 10 to 15 times, more if others depend on you or you have loans.")
        else:
            facts.append("No life cover entered. That only matters if someone depends on your income or shares your loans.")
        facts.append(f"Premiums take {yearly / yearly_income_paise * 100:.1f}% of that income.")
    if not health and live:
        facts.append("No health cover entered. A cover through your employer usually ends when you leave the job.")
    return {"policies": sorted(rows, key=lambda r: (r["ended"], r["due"] or "9999")),
            "due_soon": sorted(due, key=lambda r: r["due"]),
            "life_cover_paise": life, "health_cover_paise": health, "yearly_premium_paise": yearly,
            "yearly_income_paise": yearly_income_paise, "facts": facts,
            "source": "Policies you entered. Due dates roll forward by the premium frequency until you update them."}


def due_between(policies: list[dict], start: date, end: date) -> list[dict]:
    """Premiums falling due in (start, end], for the forward budget. Monthly premiums are left out: they are
    already in the usual monthly spending."""
    out = []
    for p in policies:
        if p.get("every") == "month":
            continue
        nd = next_due(p, start + timedelta(days=1))
        if nd and start < nd <= end:
            out.append({"name": p["name"], "date": nd.isoformat(), "amount_paise": int(p["premium_paise"] or 0)})
    return out
