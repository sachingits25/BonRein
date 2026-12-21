"""Personal-finance engine for the tracker screens. Pure functions over the Vault; money is integer paise.

Every value carries where it came from and how fresh it is, so the UI can label it Live, Delayed, End of day,
Stale or "Your entry". Prices are passed in as a function so the maths can be tested to the rupee without the
network (see tests/test_ledger.py).

    nw = net_worth(vault, pricer)          # groups, items, totals, freshness
    since_last_looked(vault, nw)           # what moved since the previous visit (and saves this visit)
    goals_view(vault, nw, change)          # months to each goal, and how today's move shifts them
    budget_view(vault, today)              # YNAB-style forward plan for this month
    detect_subscriptions(txns, today)      # repeating charges found in the transactions
    stress_replay(vault, nw, "2008")       # today's portfolio pushed through the real 2008 / 2020 paths
"""
from __future__ import annotations

import json
import math
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from statistics import median
from typing import Callable

ROOT = Path(__file__).resolve().parents[1]
PRICES = ROOT / "data" / "prices"

# ------------------------------------------------------------------ account kinds
LIABILITY_KINDS = {"card", "loan"}
GROUP_OF_KIND = {
    "bank": "Cash & bank", "cash": "Cash & bank",
    "fd": "Deposits & retirement", "ppf": "Deposits & retirement", "epf": "Deposits & retirement",
    "nps": "Deposits & retirement",
    "demat": "Investments", "mf": "Investments", "gold": "Investments",
    "insurance": "Other assets", "other": "Other assets",
    "card": "Cards & loans", "loan": "Cards & loans",
}
GROUP_ORDER = ["Cash & bank", "Investments", "Deposits & retirement", "Other assets", "Cards & loans"]


def migrate(v) -> None:
    """Additive schema changes (safe to run every start)."""
    with v.tx() as c:
        c.execute("create table if not exists snapshots(id integer primary key, at text not null, total_paise integer not null,"
                  " invest_paise integer not null default 0, detail text)")
        cols = {r[1] for r in c.execute("pragma table_info(goals)").fetchall()}
        if "funded_by" not in cols:
            c.execute("alter table goals add column funded_by text")          # 'investments' or null (savings)
        if "return_pct" not in cols:
            c.execute("alter table goals add column return_pct real")
        hcols = {r[1] for r in c.execute("pragma table_info(holdings)").fetchall()}
        if "asset_class" not in hcols:
            c.execute("alter table holdings add column asset_class text")       # equity | debt | gold (MFs)
        if "last_price" not in hcols:   # price printed on the statement (e.g. CAS NAV): used only if no feed answers
            c.execute("alter table holdings add column last_price text")
            c.execute("alter table holdings add column last_price_at text")
        from tracker import insurance
        insurance.migrate(c)


# ------------------------------------------------------------------ prices
@dataclass
class Price:
    value: Decimal                 # rupees per unit
    label: str                     # Live | Delayed | End of day | Stale | No data
    display: str                   # e.g. "Delayed 15 min", "End of day 18 Dec 2026"
    as_of: str | None
    source: str


Pricer = Callable[[str, str], "Price | None"]     # (kind, symbol) -> Price


def no_prices(kind: str, symbol: str) -> Price | None:
    return None


def to_paise(rupees) -> int:
    return int((Decimal(str(rupees)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _own(as_of: str | None) -> dict:
    return {"label": "Your entry", "display": f"Your entry{(' · ' + _nice_date(as_of)) if as_of else ''}", "as_of": as_of}


def _statement(as_of: str | None) -> dict:
    if not as_of:
        return {"label": "Your entry", "display": "Opening balance you entered", "as_of": None}
    return {"label": "End of day", "display": f"Statement to {_nice_date(as_of)}", "as_of": as_of}


def _nice_date(s: str | None) -> str:
    try:
        return date.fromisoformat(str(s)[:10]).strftime("%d %b %Y")
    except Exception:
        return str(s or "")


# ------------------------------------------------------------------ net worth
def net_worth(v, pricer: Pricer = no_prices) -> dict:
    """Every account, holding, asset and liability, valued in paise, grouped, with freshness."""
    items: list[dict] = []
    accts = v.q("select id, kind, name, institution, mask, opening_paise from accounts where archived=0 order by id")
    last = {r["account_id"]: r for r in v.q("select account_id, max(date) d, sum(amount_paise) s, count(*) n"
                                              " from transactions group by account_id")}
    held = defaultdict(list)
    for h in v.q("select id, account_id, kind, symbol, name, isin, units, cost_paise, as_of, asset_class, last_price, last_price_at"
                 " from holdings"):
        held[h["account_id"]].append(h)

    for a in accts:
        t = last.get(a["id"], {})
        if a["kind"] in ("demat", "mf", "gold") and held.get(a["id"]):
            for h in held[a["id"]]:
                items.append(_holding_item(a, h, pricer))
            cash = int(a["opening_paise"] or 0) + int(t.get("s") or 0)
            if cash:
                items.append({"key": f"a{a['id']}", "name": f"{a['name']} (cash)", "group": GROUP_OF_KIND[a["kind"]],
                              "kind": a["kind"], "value_paise": cash, "fresh": _statement(t.get("d"))})
            continue
        bal = int(a["opening_paise"] or 0) + int(t.get("s") or 0)
        if a["kind"] in LIABILITY_KINDS:
            bal = -abs(bal) if bal else 0        # what is owed always counts against you
        items.append({"key": f"a{a['id']}", "name": a["name"] + (f" ••{a['mask'][-4:]}" if a.get("mask") else ""),
                      "group": GROUP_OF_KIND.get(a["kind"], "Other assets"), "kind": a["kind"], "value_paise": bal,
                      "fresh": _statement(t.get("d"))})

    for s in v.q("select id, kind, name, value_paise, as_of, rate_pct, maturity from assets"):
        val, note = _asset_value(s)
        items.append({"key": f"s{s['id']}", "name": s["name"], "group": _asset_group(s["kind"]), "kind": s["kind"],
                      "value_paise": val, "fresh": {**_own(s["as_of"]), **({"note": note} if note else {})}})
    for p in v.q("select id, name, value_paise, value_as_of from policies where value_paise > 0"):
        items.append({"key": f"p{p['id']}", "name": p["name"] + " (cash value)", "group": "Other assets", "kind": "insurance",
                      "value_paise": int(p["value_paise"]), "fresh": _own(p["value_as_of"])})
    for l in v.q("select id, kind, name, outstanding_paise, as_of, rate_pct, emi_paise from liabilities"):
        items.append({"key": f"l{l['id']}", "name": l["name"], "group": "Cards & loans", "kind": l["kind"],
                      "value_paise": -abs(int(l["outstanding_paise"])), "fresh": _own(l["as_of"])})

    groups = []
    for g in GROUP_ORDER:
        its = [i for i in items if i["group"] == g]
        if its:
            groups.append({"group": g, "value_paise": sum(i["value_paise"] for i in its), "items": its})
    assets = sum(i["value_paise"] for i in items if i["value_paise"] > 0)
    debts = sum(i["value_paise"] for i in items if i["value_paise"] < 0)
    invest = sum(i["value_paise"] for i in items if i["group"] == "Investments")
    labels = [i["fresh"]["label"] for i in items]
    return {"total_paise": assets + debts, "assets_paise": assets, "liabilities_paise": debts, "invest_paise": invest,
            "groups": groups, "items": items, "count": len(items),
            "worst_freshness": _worst(labels), "has_unpriced": any(i.get("unpriced") for i in items)}


def _worst(labels):
    for lab in ("No data", "Stale", "End of day", "Delayed", "Live"):
        if lab in labels:
            return lab
    return "Your entry" if labels else None


def _holding_item(a, h, pricer) -> dict:
    units = Decimal(str(h["units"]))
    p = None
    try:
        p = pricer(h["kind"], h["symbol"])
    except Exception:
        p = None
    item = {"key": f"h{h['id']}", "name": h["name"] or h["symbol"], "symbol": h["symbol"], "group": "Investments",
            "kind": h["kind"], "asset_class": _asset_class(h), "units": str(units), "cost_paise": h["cost_paise"]}
    if (p is None or p.value is None) and h.get("last_price") and h.get("last_price_at"):
        p = _statement_price(h)
    if p is None or p.value is None:
        # No price: fall back to what was paid, and say so loudly. Never invent a price.
        item.update(value_paise=int(h["cost_paise"] or 0), unpriced=True,
                    fresh={"label": "No data", "display": "No price · shown at cost", "as_of": None})
    else:
        item.update(value_paise=to_paise(units * Decimal(str(p.value))), price=str(p.value),
                    fresh={"label": p.label, "display": p.display, "as_of": p.as_of, "source": p.source})
    if item.get("cost_paise"):
        item["gain_paise"] = item["value_paise"] - int(item["cost_paise"])
    return item


def _statement_price(h) -> Price:
    """The price printed on the user's own statement, labelled with its date (End of day, then Stale after 4 days)."""
    from .feeds.base import Quote, freshness
    at = datetime.fromisoformat(h["last_price_at"][:10]).replace(hour=23, tzinfo=timezone(timedelta(hours=5, minutes=30)))
    q = Quote(symbol=h["symbol"] or "", value=Decimal(h["last_price"]), currency="INR", as_of=at,
              fetched_at=datetime.now(timezone.utc), source="your statement", kind="eod")
    f = freshness(q, datetime.now(timezone.utc), False)
    return Price(Decimal(h["last_price"]), f["label"], f["display"].replace("End of day", "Statement NAV"), f["as_of"], "your statement")


def _asset_class(h) -> str:
    if h.get("asset_class"):
        return h["asset_class"]
    if h["kind"] == "gold":
        return "gold"
    name = (h.get("name") or "").lower()
    if h["kind"] == "mf" and re.search(r"\b(liquid|debt|gilt|bond|overnight|money market|banking and psu|corporate|duration|credit risk|floater)\b", name):
        return "debt"
    if h["kind"] == "mf" and re.search(r"\bgold\b", name):
        return "gold"
    return "equity"


def _asset_group(kind: str) -> str:
    return {"fd": "Deposits & retirement", "ppf": "Deposits & retirement", "epf": "Deposits & retirement",
            "nps": "Deposits & retirement", "gold": "Investments", "property": "Other assets",
            "vehicle": "Other assets", "insurance": "Other assets"}.get(kind, "Other assets")


def _asset_value(s, today: date | None = None) -> tuple[int, str | None]:
    """FDs grow at their rate (quarterly compounding, the Indian bank convention) from the date entered, capped at maturity."""
    val = int(s["value_paise"])
    if s["kind"] != "fd" or not s.get("rate_pct") or not s.get("as_of"):
        return val, None
    today = today or date.today()
    start = date.fromisoformat(s["as_of"][:10])
    end = min(today, date.fromisoformat(s["maturity"][:10])) if s.get("maturity") else today
    days = max(0, (end - start).days)
    grown = Decimal(val) * (Decimal(1) + Decimal(str(s["rate_pct"])) / Decimal(400)) ** (Decimal(days) / Decimal("91.25"))
    return int(grown.quantize(Decimal("1"), rounding=ROUND_HALF_UP)), f"includes interest at {s['rate_pct']}% since {_nice_date(s['as_of'])}"


# ------------------------------------------------------------------ since you last looked
LOOK_GAP = timedelta(minutes=30)


def since_last_looked(v, nw: dict, now: datetime | None = None, save: bool = True) -> dict | None:
    """Compare with the snapshot from the previous visit (at least 30 minutes ago), then save this visit.

    Returns None on the first visit. Otherwise: change in net worth and investments, and the 3 biggest movers."""
    now = now or datetime.now(timezone.utc)
    cutoff = (now - LOOK_GAP).isoformat(timespec="seconds")
    prev = v.q("select at, total_paise, invest_paise, detail from snapshots where at <= ? order by at desc limit 1", (cutoff,))
    out = None
    if prev:
        p = prev[0]
        before = json.loads(p["detail"] or "{}")
        movers = []
        for i in nw["items"]:
            b = before.get(i["key"])
            if b is not None and b != i["value_paise"]:
                movers.append({"name": i["name"], "change_paise": i["value_paise"] - b, "group": i["group"]})
        for k, b in before.items():
            if k not in {i["key"] for i in nw["items"]} and b:
                movers.append({"name": "Removed item", "change_paise": -b, "group": ""})
        movers.sort(key=lambda m: -abs(m["change_paise"]))
        out = {"since": p["at"], "change_paise": nw["total_paise"] - int(p["total_paise"]),
               "invest_change_paise": nw["invest_paise"] - int(p["invest_paise"] or 0),
               "movers": movers[:3], "moved_count": len(movers)}
    if save:
        recent = v.q("select id from snapshots where at > ? order by at desc limit 1", (cutoff,))
        detail = json.dumps({i["key"]: i["value_paise"] for i in nw["items"]})
        with v.tx() as c:
            if recent:   # same visit: keep refreshing the latest snapshot instead of piling up rows
                c.execute("update snapshots set at=?, total_paise=?, invest_paise=?, detail=? where id=?",
                          (now.isoformat(timespec="seconds"), nw["total_paise"], nw["invest_paise"], detail, recent[0]["id"]))
            else:
                c.execute("insert into snapshots(at, total_paise, invest_paise, detail) values(?,?,?,?)",
                          (now.isoformat(timespec="seconds"), nw["total_paise"], nw["invest_paise"], detail))
    return out


def history(v, days: int = 400) -> list[dict]:
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    return v.q("select at, total_paise, invest_paise from snapshots where at >= ? order by at", (since,))


# ------------------------------------------------------------------ goals
def months_to_goal(target_paise: int, saved_paise: int, monthly_paise: int, annual_return_pct: float = 0.0) -> int | None:
    """Whole months until saved + monthly contributions (+ monthly compounding) reach the target. None if never (within 100 years)."""
    if saved_paise >= target_paise:
        return 0
    r = (annual_return_pct or 0) / 1200.0
    if monthly_paise <= 0 and (r <= 0 or saved_paise <= 0):
        return None
    if r == 0:
        return math.ceil((target_paise - saved_paise) / monthly_paise)
    # FV = S(1+r)^n + M((1+r)^n - 1)/r  >= T   ->   (1+r)^n >= (T + M/r) / (S + M/r)
    a = target_paise + monthly_paise / r
    b = saved_paise + monthly_paise / r
    if b <= 0:
        return None
    n = math.log(a / b) / math.log(1 + r)
    n = math.ceil(n - 1e-9)
    return n if n <= 1200 else None


def _add_months(d: date, n: int) -> date:
    y, m = divmod(d.month - 1 + n, 12)
    return date(d.year + y, m + 1, 1)


DEFAULT_RETURN = {"investments": 10.0, None: 6.5}   # assumed yearly returns, shown on screen and editable per goal


def goals_view(v, nw: dict, change: dict | None, today: date | None = None) -> list[dict]:
    """For each goal: months left, projected date, on track or not, and how today's move in investments shifts it.

    Goals funded by investments own a share of the investment total equal to their saved amount, so a 5% fall in
    investments takes 5% off what they have saved."""
    today = today or date.today()
    out = []
    invest_now = nw.get("invest_paise") or 0
    inv_change = (change or {}).get("invest_change_paise") or 0
    for g in v.q("select id, name, target_paise, target_date, saved_paise, monthly_paise, priority, funded_by, return_pct"
                 " from goals order by priority, id"):
        rate = g["return_pct"] if g["return_pct"] is not None else DEFAULT_RETURN.get(g["funded_by"], 6.5)
        saved = int(g["saved_paise"] or 0)
        n = months_to_goal(int(g["target_paise"]), saved, int(g["monthly_paise"] or 0), rate)
        item = {**g, "rate_pct": rate, "months": n,
                "eta": _add_months(today, n).isoformat() if n is not None else None,
                "progress": min(1.0, saved / g["target_paise"]) if g["target_paise"] else 0}
        if g["target_date"] and n is not None:
            due = date.fromisoformat(g["target_date"][:10])
            item["months_late"] = max(0, (_add_months(today, n).year - due.year) * 12 + _add_months(today, n).month - due.month)
            item["on_track"] = item["months_late"] == 0
        if g["funded_by"] == "investments" and inv_change and invest_now > 0:
            share = saved / invest_now        # saved is today's value, so its share is of today's investments
            moved = round(inv_change * min(1.0, share))
            n_before = months_to_goal(int(g["target_paise"]), saved - moved, int(g["monthly_paise"] or 0), rate)
            if n is not None and n_before is not None and n != n_before:
                item["impact"] = {"change_paise": moved, "months": n - n_before,
                                  "sentence": f"{'This fall' if moved < 0 else 'This rise'} moves your {g['name']} goal "
                                              f"{'later' if n > n_before else 'earlier'} by {abs(n - n_before)} "
                                              f"month{'s' if abs(n - n_before) != 1 else ''}."}
        out.append(item)
    return out


# ------------------------------------------------------------------ subscriptions
_NORM = re.compile(r"[^a-z]+")


def _merchant(desc: str) -> str:
    """'NETFLIX.COM 8823/ref 99' -> 'netflix com ref' (letters only, so changing reference numbers don't split a merchant)."""
    words = [w for w in _NORM.sub(" ", (desc or "").lower()).split() if len(w) > 1 and w not in _NOISE]
    return " ".join(words[:4])


_NOISE = {"upi", "pos", "ach", "nach", "si", "ecs", "debit", "card", "ref", "txn", "vpa", "ybl", "okaxis", "okhdfcbank",
          "oksbi", "okicici", "paytm", "dr", "cr", "to", "by", "from", "neft", "imps", "the", "payment", "autopay",
          "mandate", "recurring", "billdesk", "razorpay", "pvt", "ltd", "india", "com", "www", "in"}


def detect_subscriptions(txns: list[dict], today: date | None = None) -> list[dict]:
    """Repeating charges: same merchant, similar amount (within 10% of the usual), at a steady interval
    (weekly, monthly, quarterly or yearly), at least 3 times (2 for yearly), and still active."""
    today = today or date.today()
    by = defaultdict(list)
    for t in txns:
        if t.get("category") in ("Investment", "Transfer"):
            continue                           # an SIP or a transfer is saving/moving money, not a charge
        if int(t["amount_paise"]) < 0:
            m = _merchant(t.get("description") or "")
            if m:
                by[m].append((date.fromisoformat(str(t["date"])[:10]), -int(t["amount_paise"]), t.get("description") or m))
    found = []
    for m, rows in by.items():
        rows.sort()
        amts = [a for _, a, _ in rows]
        med = median(amts)
        rows = [r for r in rows if abs(r[1] - med) <= 0.10 * med]
        if len(rows) < 2:
            continue
        gaps = [(b[0] - a[0]).days for a, b in zip(rows, rows[1:]) if (b[0] - a[0]).days > 0]
        if not gaps:
            continue
        g = median(gaps)
        for name, lo, hi, need in (("weekly", 6, 8, 3), ("monthly", 26, 35, 3), ("quarterly", 85, 97, 3), ("yearly", 350, 380, 2)):
            if lo <= g <= hi and len(rows) >= need and sum(lo - 3 <= x <= hi + 3 for x in gaps) >= 0.75 * len(gaps):
                last = rows[-1][0]
                if (today - last).days > g * 1.6:
                    break                      # stopped
                found.append({"merchant": rows[-1][2], "key": m, "every": name, "amount_paise": int(median(a for _, a, _ in rows)),
                              "last": last.isoformat(), "next": (last + timedelta(days=round(g))).isoformat(), "count": len(rows),
                              "yearly_paise": int(median(a for _, a, _ in rows)) * {"weekly": 52, "monthly": 12, "quarterly": 4, "yearly": 1}[name]})
                break
    found.sort(key=lambda s: -s["yearly_paise"])
    return found


# ------------------------------------------------------------------ budget (forward plan)
SPEND_SKIP = {"Transfer", "Investment", "Salary", "Interest"}   # moving money is not spending


def _month_start(d: date) -> date:
    return d.replace(day=1)


def budget_view(v, today: date | None = None) -> dict:
    """This month, planned forward: average of the last 3 full months per category, what is already spent,
    what is still likely to go out (including known subscriptions before month end), and money left to give a job."""
    today = today or date.today()
    m0 = _month_start(today)
    start3 = _add_months(m0, -3)
    rows = v.q("select date, amount_paise, description, category from transactions where date >= ? order by date",
               (_add_months(m0, -13).isoformat(),))
    past = defaultdict(int)
    now = defaultdict(int)
    income_past = income_now = 0
    months_seen = {r["date"][:7] for r in rows if start3.isoformat() <= r["date"] < m0.isoformat()}
    nmonths = max(1, len(months_seen))
    for r in rows:
        d, a, cat = r["date"], int(r["amount_paise"]), r["category"] or "Other"
        if start3.isoformat() <= d < m0.isoformat():
            if a < 0 and cat not in SPEND_SKIP:
                past[cat] += -a
            elif a > 0 and cat in ("Salary", "Interest", "Other"):
                income_past += a
        elif d >= m0.isoformat() and d <= today.isoformat():
            if a < 0 and cat not in SPEND_SKIP:
                now[cat] += -a
            elif a > 0 and cat in ("Salary", "Interest", "Other"):
                income_now += a
    cats = sorted(set(past) | set(now), key=lambda c: -(past.get(c, 0)))
    lines = []
    for c in cats:
        usual = round(past.get(c, 0) / nmonths)
        spent = now.get(c, 0)
        lines.append({"category": c, "usual_paise": usual, "spent_paise": spent, "left_paise": max(0, usual - spent),
                      "over": spent > usual and usual > 0})
    end = _add_months(m0, 1) - timedelta(days=1)
    subs = [s for s in detect_subscriptions(rows, today) if today.isoformat() < s["next"] <= end.isoformat()]
    usual_total = sum(l["usual_paise"] for l in lines)
    spent_total = sum(l["spent_paise"] for l in lines)
    expected_income = max(income_now, round(income_past / nmonths))
    from tracker import insurance
    premiums = insurance.due_between(v.q("select * from policies"), today, end)
    premiums_total = sum(p["amount_paise"] for p in premiums)
    return {"month": m0.strftime("%B %Y"), "days_left": (end - today).days, "lines": lines,
            "usual_paise": usual_total, "spent_paise": spent_total,
            "still_to_go_paise": sum(l["left_paise"] for l in lines),
            "upcoming_subscriptions": subs, "expected_income_paise": expected_income,
            "income_so_far_paise": income_now,
            "premiums_due": premiums, "premiums_due_paise": premiums_total,
            "free_paise": expected_income - max(usual_total, spent_total) - premiums_total,
            "months_of_history": len(months_seen)}


# ------------------------------------------------------------------ stress replay
SCENARIOS = {
    "2008": {"title": "2008 crash", "start": "2008-01-01", "end": "2010-12-31",
             "story": "Global financial crisis: Lehman Brothers failed in Sep 2008; the Nifty fell 60% from January to October."},
    "2020": {"title": "2020 Covid crash", "start": "2020-01-01", "end": "2020-12-31",
             "story": "Covid lockdowns: the Nifty fell 38% in ten weeks, then recovered by November."},
}


def _close(path: Path):
    import pandas as pd
    d = pd.read_parquet(path)
    c = d["Close"] if "Close" in d.columns else d.iloc[:, 0]
    c.index = pd.to_datetime(c.index).tz_localize(None) if getattr(c.index, "tz", None) else pd.to_datetime(c.index)
    return c.dropna()


def scenario_paths(name: str):
    """Real daily paths, scaled to 1.0 at the equity peak before the crash: Indian equity (Nifty 50),
    foreign equity (S&P 500 in rupees), gold in rupees (COMEX gold x USD/INR). Debt and cash stay flat."""
    import pandas as pd
    sc = SCENARIOS[name]
    nifty = _close(PRICES / "IDX_NSEI.parquet")[sc["start"]:sc["end"]]
    trough = nifty.idxmin()
    peak = nifty[:trough].idxmax()
    rec = nifty[trough:]
    rec_day = rec[rec >= nifty[peak]].index.min()
    stop = rec_day if rec_day is not None and not pd.isna(rec_day) else rec.index.max()
    win = nifty[peak:stop]
    fx = _close(PRICES / "FX_USDINR.parquet")
    gold = _close(PRICES / "IDX_GOLD_USD.parquet")
    spx = _close(PRICES / "IDX_GSPC.parquet")
    idx = win.index
    fx_a = fx.reindex(fx.index.union(idx)).ffill().reindex(idx)
    gold_inr = (gold.reindex(gold.index.union(idx)).ffill().reindex(idx) * fx_a)
    spx_inr = (spx.reindex(spx.index.union(idx)).ffill().reindex(idx) * fx_a)
    paths = {"equity": win / win.iloc[0], "foreign": spx_inr / spx_inr.iloc[0], "gold": gold_inr / gold_inr.iloc[0]}
    return paths, peak, trough, rec_day


def stress_replay(nw: dict, name: str) -> dict:
    """Push today's holdings through the real path of a past crash. Weekly points for the chart."""
    import pandas as pd
    paths, peak, trough, rec_day = scenario_paths(name)
    buckets = defaultdict(int)
    for i in nw["items"]:
        if i["value_paise"] <= 0:
            continue
        if i["group"] == "Investments":
            cls = i.get("asset_class") or "equity"
            if cls == "equity" and i.get("symbol") and not re.search(r"\.(NS|BO)$", str(i["symbol"])) and i["kind"] == "demat":
                cls = "foreign"
            buckets[cls] += i["value_paise"]
        else:
            buckets["flat"] += i["value_paise"]
    debts = sum(i["value_paise"] for i in nw["items"] if i["value_paise"] < 0)
    idx = paths["equity"].index
    total = pd.Series(float(buckets.get("flat", 0) + buckets.get("debt", 0) + debts), index=idx)
    for cls in ("equity", "foreign", "gold"):
        if buckets.get(cls):
            total = total + buckets[cls] * paths[cls].ffill().fillna(1.0)
    start = float(total.iloc[0])
    low_day = total.idxmin()
    # The investments alone (what moves), so the screen never shows a net-worth % next to an "investments" title.
    moving = pd.Series(float(buckets.get("debt", 0)), index=idx)
    for cls in ("equity", "foreign", "gold"):
        if buckets.get(cls):
            moving = moving + buckets[cls] * paths[cls].ffill().fillna(1.0)
    inv_start = float(moving.iloc[0])
    inv_worst = float(moving.min()) - inv_start
    weekly = total.resample("W-FRI").last().dropna()
    points = [{"date": d.date().isoformat(), "value_paise": int(round(x))} for d, x in weekly.items()]
    if points and points[0]["date"] != idx[0].date().isoformat():
        points.insert(0, {"date": idx[0].date().isoformat(), "value_paise": int(round(start))})
    sc = SCENARIOS[name]
    worst = float(total.min()) - start
    back = total[low_day:]
    recov = back[back >= start].index.min()
    return {"scenario": name, "title": sc["title"], "story": sc["story"],
            "start": idx[0].date().isoformat(), "low_date": low_day.date().isoformat(),
            "worst_paise": int(round(worst)), "worst_pct": (worst / start) if start else 0.0,
            "recovered": None if recov is None or pd.isna(recov) else recov.date().isoformat(),
            "days_to_recover": None if recov is None or pd.isna(recov) else int((recov - idx[0]).days),
            "nifty_fall_pct": float(paths["equity"].min() - 1),
            "invest_start_paise": int(round(inv_start)), "invest_worst_paise": int(round(inv_worst)),
            "invest_worst_pct": (inv_worst / inv_start) if inv_start else 0.0,
            "exposure_paise": {k: int(v) for k, v in buckets.items()}, "points": points,
            "source": "Daily closes: Nifty 50, S&P 500, COMEX gold, USD/INR (Yahoo Finance, cached). Debt, cash, deposits held flat."}


# ------------------------------------------------------------------ decision journal
def score_journal(entries: list[dict], price_on: Callable[[str, date], float | None], today: date | None = None) -> dict:
    """Score your calls next to the model's. A call is 'up' or 'down' for `horizon_days` calendar days.

    For each matured entry: was the price higher after the horizon? You were right if your call matched;
    the model was right if its chance of a rise was on the matching side of 50%. Brier score for the model too."""
    today = today or date.today()
    rows, you, model, brier = [], 0, 0, []
    for e in entries:
        made = date.fromisoformat(str(e["created"])[:10])
        due = made + timedelta(days=int(e["horizon_days"] or 20))
        r = {**e, "due": due.isoformat(), "status": "waiting"}
        if due <= today:
            after = e.get("price_after") or price_on(e["ticker"], due)
            then = e.get("price_then") or price_on(e["ticker"], made)
            if after and then:
                went_up = after > then
                r.update(status="scored", price_after=after, price_then=then, went_up=went_up,
                         move_pct=after / then - 1,
                         you_right=(e["decision"] == "up") == went_up)
                you += r["you_right"]
                if e.get("model_p_up") is not None:
                    r["model_right"] = (e["model_p_up"] > 0.5) == went_up
                    model += r["model_right"]
                    brier.append((e["model_p_up"] - (1.0 if went_up else 0.0)) ** 2)
            else:
                r["status"] = "no price"
        rows.append(r)
    n = sum(r["status"] == "scored" for r in rows)
    nm = len(brier)
    return {"entries": rows, "scored": n, "you_right": you, "model_right": model, "model_scored": nm,
            "you_rate": you / n if n else None, "model_rate": model / nm if nm else None,
            "model_brier": sum(brier) / nm if nm else None}
