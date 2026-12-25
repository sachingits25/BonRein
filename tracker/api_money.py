"""/api/me screens: Home, Money, Invest, Plan. All behind an unlocked session except /preview, which reads a file
in memory, stores nothing and returns a summary (the "something useful in 2 minutes, no signup" path)."""
from __future__ import annotations

import threading
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel, ConfigDict, Field, field_validator

from . import ledger as L
from .api import MAX_UPLOAD, csrf, unlocked
from .vault import Vault, paise

router = APIRouter(prefix="/api/me", tags=["me-screens"])
_mlock = threading.Lock()


def ready(v: Vault = Depends(unlocked)) -> Vault:
    with _mlock:
        if not getattr(v, "_ledger_ready", False):
            L.migrate(v)
            v._ledger_ready = True
    return v


def _money(s: str | None, field: str = "amount") -> int:
    try:
        return paise(s or "0")
    except (InvalidOperation, ValueError, ArithmeticError):
        raise HTTPException(400, f"Invalid {field}")


def _pricer(v: Vault, offline: bool):
    from .pricing import build_pricer
    hs = v.q("select kind, symbol from holdings")
    return build_pricer(hs, offline=offline)


# ------------------------------------------------------------------ home
@router.get("/home")
def home(offline: bool = False, v: Vault = Depends(ready)):
    nw = L.net_worth(v, _pricer(v, offline))
    change = L.since_last_looked(v, nw)
    goals = L.goals_view(v, nw, change)
    txns = v.q("select date, amount_paise, description, category from transactions where date >= ?",
               ((date.today() - timedelta(days=400)).isoformat(),))
    subs = L.detect_subscriptions(txns)
    v.log("read", "home")
    return {"net_worth": nw, "since": change, "goals": goals, "history": L.history(v),
            "subscriptions": {"count": len(subs), "yearly_paise": sum(s["yearly_paise"] for s in subs),
                              "next": sorted(subs, key=lambda s: s["next"])[:3]},
            "hide_amounts": v.setting("hide_amounts", False),
            "empty": nw["count"] == 0, "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}


# ------------------------------------------------------------------ money
@router.get("/budget")
def budget(v: Vault = Depends(ready)):
    v.log("read", "budget")
    return L.budget_view(v)


@router.get("/subscriptions")
def subscriptions(v: Vault = Depends(ready)):
    txns = v.q("select date, amount_paise, description, category from transactions where date >= ?",
               ((date.today() - timedelta(days=800)).isoformat(),))
    return L.detect_subscriptions(txns)


class TxnPatch(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    category: str | None = Field(default=None, max_length=40)
    note: str | None = Field(default=None, max_length=200)


@router.patch("/transactions/{tid}")
def patch_txn(tid: int, body: TxnPatch, v: Vault = Depends(ready)):
    if not v.q("select id from transactions where id=?", (tid,)):
        raise HTTPException(404, "No such transaction")
    with v.tx() as c:
        if body.category is not None:
            c.execute("update transactions set category=? where id=?", (body.category, tid))
        if body.note is not None:
            c.execute("update transactions set note=? where id=?", (body.note, tid))
    v.log("edit", "transaction")
    return {"ok": True}


@router.delete("/transactions/{tid}")
def delete_txn(tid: int, v: Vault = Depends(ready)):
    with v.tx() as c:
        n = c.execute("delete from transactions where id=?", (tid,)).rowcount
    if not n:
        raise HTTPException(404, "No such transaction")
    v.log("delete", "transaction")
    return {"ok": True}


@router.get("/categories")
def categories(v: Vault = Depends(ready)):
    from .importers.categories import CATEGORY_RULES, FALLBACK
    used = [r["category"] for r in v.q("select distinct category from transactions where category is not null")]
    return sorted(set(CATEGORY_RULES) | {FALLBACK} | set(used))


# ------------------------------------------------------------------ invest
class HoldingIn(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    account_id: int
    kind: str = Field(pattern="^(demat|mf|gold)$")
    symbol: str = Field(min_length=1, max_length=40, pattern=r"^[A-Za-z0-9.\-^&_ ]+$")   # no "/" (and ".." refused below)
    name: str | None = Field(default=None, max_length=120)
    units: str = Field(max_length=24)
    cost: str | None = Field(default=None, max_length=24)
    asset_class: str | None = Field(default=None, pattern="^(equity|debt|gold)$")

    @field_validator("symbol")
    @classmethod
    def _no_dotdot(cls, v: str) -> str:
        if ".." in v:
            raise ValueError("symbol may not contain '..'")
        return v


@router.get("/holdings")
def holdings(offline: bool = False, v: Vault = Depends(ready)):
    nw = L.net_worth(v, _pricer(v, offline))
    v.log("read", "holdings")
    return [i for i in nw["items"] if i["key"].startswith("h")]


@router.post("/holdings")
def add_holding(body: HoldingIn, v: Vault = Depends(ready)):
    try:
        units = Decimal(body.units.replace(",", ""))
        if units <= 0:
            raise InvalidOperation
    except InvalidOperation:
        raise HTTPException(400, "Units must be a positive number")
    if not v.q("select id from accounts where id=?", (body.account_id,)):
        raise HTTPException(404, "No such account")
    with v.tx() as c:
        c.execute("insert into holdings(account_id, kind, symbol, name, units, cost_paise, as_of, asset_class) values(?,?,?,?,?,?,?,?)"
                  " on conflict(account_id, kind, symbol) do update set units=excluded.units, cost_paise=excluded.cost_paise,"
                  " name=coalesce(excluded.name, holdings.name), asset_class=excluded.asset_class",
                  (body.account_id, body.kind, body.symbol.strip().upper() if body.kind == "demat" else body.symbol.strip(),
                   body.name, str(units), _money(body.cost, "cost") if body.cost else None, date.today().isoformat(), body.asset_class))
    v.log("add", "holding")
    return {"ok": True}


@router.delete("/holdings/{hid}")
def delete_holding(hid: int, v: Vault = Depends(ready)):
    with v.tx() as c:
        n = c.execute("delete from holdings where id=?", (hid,)).rowcount
    if not n:
        raise HTTPException(404, "No such holding")
    v.log("delete", "holding")
    return {"ok": True}


@router.get("/stress/{name}")
def stress(name: str, offline: bool = True, v: Vault = Depends(ready)):
    if name not in L.SCENARIOS:
        raise HTTPException(404, "Scenarios: " + ", ".join(L.SCENARIOS))
    nw = L.net_worth(v, _pricer(v, offline))
    v.log("read", "stress replay")
    return L.stress_replay(nw, name)


# ------------------------------------------------------------------ assets / liabilities / goals
class AssetIn(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    kind: str = Field(pattern="^(fd|ppf|epf|nps|gold|property|vehicle|insurance|other)$")
    name: str = Field(min_length=1, max_length=60)
    value: str = Field(max_length=24)
    as_of: date | None = None
    rate_pct: float | None = Field(default=None, ge=0, le=30)
    maturity: date | None = None


class LiabilityIn(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    kind: str = Field(pattern="^(loan|card|other)$")
    name: str = Field(min_length=1, max_length=60)
    outstanding: str = Field(max_length=24)
    rate_pct: float | None = Field(default=None, ge=0, le=60)
    emi: str | None = Field(default=None, max_length=24)


class GoalIn(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    name: str = Field(min_length=1, max_length=60)
    target: str = Field(max_length=24)
    target_date: date | None = None
    saved: str = "0"
    monthly: str = "0"
    funded_by: str | None = Field(default=None, pattern="^(investments)$")
    return_pct: float | None = Field(default=None, ge=0, le=20)
    priority: int = Field(default=1, ge=1, le=9)


@router.get("/assets")
def list_assets(v: Vault = Depends(ready)):
    # each asset carries the value Home counts (an FD with interest earned since it was entered), so Invest and Home
    # never show two different numbers for the same deposit (Rs 2,07,983 on Home vs Rs 2,00,000 on Invest)
    assets = []
    for a in v.q("select * from assets order by id"):
        now, note = L._asset_value(a)
        assets.append({**a, "now_paise": now, "now_note": note})
    return {"assets": assets, "liabilities": v.q("select * from liabilities order by id")}


@router.post("/assets")
def add_asset(body: AssetIn, v: Vault = Depends(ready)):
    with v.tx() as c:
        c.execute("insert into assets(kind, name, value_paise, as_of, rate_pct, maturity) values(?,?,?,?,?,?)",
                  (body.kind, body.name, _money(body.value, "value"), (body.as_of or date.today()).isoformat(), body.rate_pct,
                   body.maturity.isoformat() if body.maturity else None))
    v.log("add", "asset")
    return {"ok": True}


@router.post("/liabilities")
def add_liability(body: LiabilityIn, v: Vault = Depends(ready)):
    with v.tx() as c:
        c.execute("insert into liabilities(kind, name, outstanding_paise, rate_pct, emi_paise, as_of) values(?,?,?,?,?,?)",
                  (body.kind, body.name, abs(_money(body.outstanding, "amount")), body.rate_pct,
                   _money(body.emi, "EMI") if body.emi else None, date.today().isoformat()))
    v.log("add", "liability")
    return {"ok": True}


@router.delete("/{table}/{rid}")
def delete_row(table: str, rid: int, v: Vault = Depends(ready)):
    t = {"assets": "assets", "liabilities": "liabilities", "goals": "goals", "journal": "journal",
         "policies": "policies"}.get(table)
    if not t:
        raise HTTPException(404, "Not found")
    with v.tx() as c:
        n = c.execute(f"delete from {t} where id=?", (rid,)).rowcount      # t comes from the fixed map above
    if not n:
        raise HTTPException(404, "Not found")
    v.log("delete", t)
    return {"ok": True}


class PolicyIn(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    kind: str = Field(pattern="^(term|life|health|vehicle|home|other)$")
    name: str = Field(min_length=1, max_length=60)
    insurer: str | None = Field(default=None, max_length=60)
    cover: str = Field(max_length=24)
    premium: str = Field(max_length=24)
    every: str = Field(default="year", pattern="^(year|half|quarter|month|single)$")
    next_due: date | None = None
    ends: date | None = None
    value: str | None = Field(default=None, max_length=24)


def _yearly_income(v: Vault, today: date) -> int:
    """Salary + interest over the last 12 full months, scaled up to a year when fewer full months are on file
    (a 6-month statement must not halve the income). Needs at least 3 full months, else 0 (no ratio shown)."""
    m0 = today.replace(day=1)
    start = date(m0.year - 1, m0.month, 1)
    rows = v.q("select substr(date,1,7) m, sum(case when amount_paise > 0 and category in ('Salary','Interest')"
               " then amount_paise else 0 end) s from transactions where date >= ? and date < ? group by m",
               (start.isoformat(), m0.isoformat()))
    first = v.q("select min(date) d from transactions")[0]["d"]
    if not rows or not first:
        return 0
    f = date.fromisoformat(first[:10])
    full_from = f if f.day == 1 else (f.replace(day=1) + timedelta(days=32)).replace(day=1)
    months = [r for r in rows if r["m"] >= full_from.isoformat()[:7]]
    if len(months) < 3:
        return 0
    return round(sum(int(r["s"]) for r in months) * 12 / len(months))


@router.get("/policies")
def policies(v: Vault = Depends(ready)):
    from . import insurance
    today = date.today()
    v.log("read", "policies")
    return insurance.view(v.q("select * from policies order by id"), _yearly_income(v, today) or None, today)


@router.post("/policies")
def add_policy(body: PolicyIn, v: Vault = Depends(ready)):
    cover, premium = abs(_money(body.cover, "cover")), abs(_money(body.premium, "premium"))
    value = abs(_money(body.value, "cash value")) if body.value else None
    if body.every != "single" and not body.next_due:
        raise HTTPException(400, "Add the next premium date (it is on your last premium receipt)")
    if body.ends and body.next_due and body.ends < body.next_due:
        raise HTTPException(400, "The policy ends before the next premium is due")
    with v.tx() as c:
        c.execute("insert into policies(kind, name, insurer, cover_paise, premium_paise, every, next_due, ends, value_paise,"
                  " value_as_of, created) values(?,?,?,?,?,?,?,?,?,?,?)",
                  (body.kind, body.name, body.insurer, cover, premium, body.every,
                   body.next_due.isoformat() if body.next_due else None, body.ends.isoformat() if body.ends else None,
                   value, date.today().isoformat() if value else None, date.today().isoformat()))
    v.log("add", "policy")
    return {"ok": True}


@router.get("/goals")
def goals(offline: bool = True, v: Vault = Depends(ready)):
    nw = L.net_worth(v, _pricer(v, offline))
    return L.goals_view(v, nw, None)


@router.post("/goals")
def add_goal(body: GoalIn, v: Vault = Depends(ready)):
    target = _money(body.target, "target")
    if target <= 0:
        raise HTTPException(400, "Target must be more than zero")
    with v.tx() as c:
        c.execute("insert into goals(name, target_paise, target_date, saved_paise, monthly_paise, priority, funded_by, return_pct)"
                  " values(?,?,?,?,?,?,?,?)",
                  (body.name, target, body.target_date.isoformat() if body.target_date else None, _money(body.saved, "saved"),
                   _money(body.monthly, "monthly"), body.priority, body.funded_by, body.return_pct))
    v.log("add", "goal")
    return {"ok": True}


# ------------------------------------------------------------------ decision journal
class JournalIn(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    ticker: str = Field(min_length=1, max_length=24, pattern=r"^[A-Za-z0-9.\-^&_]+$")
    decision: str = Field(pattern="^(up|down)$")
    reason: str = Field(default="", max_length=400)
    horizon_days: int = Field(default=20, ge=1, le=365)
    model_p_up: float | None = Field(default=None, ge=0, le=1)
    price_then: float | None = Field(default=None, gt=0)


def _price_on(ticker: str, d: date) -> float | None:
    """Close on the first trading day on/after d, from the local cache (journal scoring never needs live data)."""
    from .pricing import PRICES
    p = PRICES / f"{ticker.replace('^', 'IDX_')}.parquet"
    if not p.resolve().is_relative_to(PRICES.resolve()) or not p.exists():
        return None
    import pandas as pd
    c = pd.read_parquet(p)
    c = (c["Close"] if "Close" in c.columns else c.iloc[:, 0]).dropna()
    c.index = pd.to_datetime(c.index)
    after = c[c.index >= pd.Timestamp(d)]
    return float(after.iloc[0]) if len(after) else None


@router.get("/journal")
def journal(v: Vault = Depends(ready)):
    rows = v.q("select id, created, ticker, decision, reason, model_p_up, horizon_days, price_then, price_after from journal order by id desc")
    return L.score_journal(rows, _price_on)


@router.post("/journal")
def add_journal(body: JournalIn, v: Vault = Depends(ready)):
    with v.tx() as c:
        c.execute("insert into journal(created, ticker, decision, reason, model_p_up, horizon_days, price_then) values(?,?,?,?,?,?,?)",
                  (date.today().isoformat(), body.ticker.upper(), body.decision, body.reason, body.model_p_up, body.horizon_days,
                   body.price_then))
    v.log("add", "journal entry")
    return {"ok": True}


# ------------------------------------------------------------------ preview (no sign-in, nothing stored)
@router.post("/preview")
async def preview(request: Request, file: UploadFile = File(...), password: str | None = Form(default=None, max_length=128)):
    """Read one statement in memory and show what it says. Nothing is written to disk or kept after the reply."""
    csrf(request)
    from . import importers
    data = await file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "File is larger than 20 MB")
    try:
        res = importers.parse(data, file.filename or "upload", password=password)
    except importers.ImportFailed as e:  # an empty, broken or unsupported file is the user's to fix, not a server error
        raise HTTPException(400, str(e))
    finally:
        del data
    txns = [{"date": t.date.isoformat(), "amount_paise": t.amount_paise, "description": t.description, "category": t.category}
            for t in res.transactions]
    by_cat: dict[str, int] = {}
    by_month: dict[str, dict] = {}
    for t in txns:
        m = by_month.setdefault(t["date"][:7], {"in": 0, "out": 0})
        if t["amount_paise"] >= 0:
            m["in"] += t["amount_paise"]
        else:
            m["out"] += -t["amount_paise"]
            if t["category"] not in L.SPEND_SKIP:
                by_cat[t["category"]] = by_cat.get(t["category"], 0) - t["amount_paise"]
    subs = L.detect_subscriptions(txns, max((date.fromisoformat(t["date"]) for t in txns), default=date.today()))
    biggest = sorted((t for t in txns if t["amount_paise"] < 0), key=lambda t: t["amount_paise"])[:5]
    return {"source": res.source, "kind": res.kind, "warnings": res.warnings, "count": len(txns),
            "first": min((t["date"] for t in txns), default=None), "last": max((t["date"] for t in txns), default=None),
            "in_paise": res.credits_paise, "out_paise": -res.debits_paise,
            "categories": sorted(({"category": k, "paise": v} for k, v in by_cat.items()), key=lambda x: -x["paise"]),
            "months": [{"month": k, **v} for k, v in sorted(by_month.items())],
            "subscriptions": subs, "biggest": biggest,
            "holdings": [{"scheme": h.scheme, "value_paise": h.value_paise, "units": str(h.units) if h.units is not None else None}
                         for h in res.holdings],
            "stored": False}


# ------------------------------------------------------------------ tax (estimate; amounts go in the body, never the URL)
class TaxIn(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    salary: str | None = Field(default=None, max_length=24)
    other_income: str | None = Field(default=None, max_length=24)
    c80: str | None = Field(default=None, max_length=24)
    d80: str | None = Field(default=None, max_length=24)
    nps: str | None = Field(default=None, max_length=24)


def _fy(today: date | None = None) -> tuple[str, str]:
    t = today or date.today()
    y = t.year if t.month >= 4 else t.year - 1
    return f"{y}-04-01", f"{y + 1}-03-31"


@router.post("/tax")
def tax_estimate(body: TaxIn, v: Vault = Depends(ready)):
    from . import tax as T
    a, b = _fy()
    seen = T.from_vault(v, a, b)
    sal = _money(body.salary, "salary") if body.salary else seen["salary_paise"]
    oth = _money(body.other_income, "other income") if body.other_income else seen["other_income_paise"]
    c80 = _money(body.c80, "80C") if body.c80 else seen["c80_guess_paise"]
    est = T.estimate(sal, c80, _money(body.d80, "80D") if body.d80 else 0, _money(body.nps, "NPS") if body.nps else 0, oth)
    v.log("read", "tax estimate")
    return {**est, "inputs": {"salary_paise": sal, "other_income_paise": oth, "c80_paise": c80}, "from_vault": seen,
            "fy": f"{a[:4]}-{b[2:4]}", "fy_so_far": True}
