"""Section 5 workspace features: earnings calendar, holders view, scenario manager, analyst note generator,
report scheduler and user profiles."""
from __future__ import annotations

import logging
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from . import charts, data, sample, store
from .core import REGISTRY, Field, Result, Table, Tool, register, run_with_prefill
from .export import result_to_pdf

log = logging.getLogger("bonrein.workspace")
REPORTS = Path(__file__).resolve().parents[2] / "reports"


# ================================================================== earnings calendar
def _calendar(t: str) -> dict:
    if sample.is_demo(t):
        nxt = date.today() + timedelta(days=(sum(map(ord, t)) % 60) + 3)
        return {"Earnings Date": [nxt], "Earnings Average": 1.25, "Revenue Average": 2.1e10, "Ex-Dividend Date": nxt - timedelta(days=20)}
    try:
        c = data.yf_attr(t, "calendar", 12 * 3600)
        return c if isinstance(c, dict) else {}
    except Exception:
        return {}


def _earnings_history(t: str) -> pd.DataFrame:
    if sample.is_demo(t):
        rng = np.random.default_rng(sum(map(ord, t)))
        idx = pd.date_range(end=pd.Timestamp.today().normalize() - pd.Timedelta(days=30), periods=8, freq="91D")
        est = np.linspace(1.0, 1.3, 8)
        rep = est * (1 + rng.normal(0.02, 0.05, 8))
        return pd.DataFrame({"EPS Estimate": est, "Reported EPS": rep, "Surprise(%)": (rep / est - 1) * 100}, index=idx)
    try:
        d = data.yf_attr(t, "earnings_dates", 12 * 3600)
        if d is None or d.empty:
            return pd.DataFrame()
        d = d.copy()
        d.index = pd.to_datetime(d.index).tz_localize(None)
        return d.sort_index()
    except Exception:
        return pd.DataFrame()


def _first_date(v):
    if isinstance(v, (list, tuple)):
        v = v[0] if v else None
    try:
        return pd.Timestamp(v).date() if v is not None else None
    except Exception:
        return None


def run_calendar(x: dict) -> Result:
    tickers = [t for t in (x.get("tickers") or []) if t]
    if not tickers:
        wl = store.list_items("watchlist")
        tickers = wl[-1]["tickers"] if wl else []
    if not tickers:
        raise ValueError("Enter tickers (or save a watchlist on the Market dashboard).")
    with ThreadPoolExecutor(8) as ex:
        cals = dict(zip(tickers, ex.map(_calendar, tickers)))
        hist = dict(zip(tickers, ex.map(_earnings_history, tickers)))
    today = date.today()
    rows = []
    for t in tickers:
        c = cals[t]
        ed = _first_date(c.get("Earnings Date"))
        rows.append({"Ticker": t, "Next earnings": ed, "Days away": (ed - today).days if ed else None, "EPS estimate": c.get("Earnings Average"),
                     "Revenue estimate": c.get("Revenue Average"), "Ex-dividend": _first_date(c.get("Ex-Dividend Date"))})
    df = pd.DataFrame(rows).sort_values("Days away", na_position="last")
    r = Result("Earnings calendar")
    soon = df[(df["Days away"].notna()) & (df["Days away"] >= 0) & (df["Days away"] <= (x.get("days") or 30))]
    r.metric("Reporting in the window", len(soon), "int", sub=f"next {x.get('days') or 30} days")
    if len(soon):
        r.metric("Next to report", f"{soon.iloc[0]['Ticker']} on {soon.iloc[0]['Next earnings']:%d %b}", "text", tone="gold")
    r.tables.append(Table("Upcoming results", df, fmt={"Days away": "int", "EPS estimate": "num", "Revenue estimate": "num0"},
                          note="From Yahoo Finance; dates for Indian companies are often missing until the board meeting is announced."))
    surp = []
    for t, h in hist.items():
        if h.empty or "Reported EPS" not in h:
            continue
        h = h.dropna(subset=["Reported EPS"]).tail(8)
        for d, row in h.iterrows():
            surp.append({"Ticker": t, "Date": d.date(), "EPS estimate": row.get("EPS Estimate"), "Reported EPS": row.get("Reported EPS"),
                         "Surprise": (row.get("Surprise(%)") or np.nan) / 100})
    if surp:
        sdf = pd.DataFrame(surp)
        r.tables.append(Table("Earnings surprise history", sdf, fmt={"EPS estimate": "num", "Reported EPS": "num", "Surprise": "pct"}))
        beat = sdf.groupby("Ticker")["Surprise"].apply(lambda s: float((s > 0).mean()))
        r.charts.append(("Beat rate", charts.bars(list(beat.index), {"Share of quarters beating estimates": beat.values}, "How often each company beat EPS estimates (last 8 quarters)",
                                                  pct_axis=True)))
    dated = df.dropna(subset=["Next earnings"])
    if len(dated):
        import plotly.graph_objects as go
        fig = go.Figure(go.Scatter(x=[str(d) for d in dated["Next earnings"]], y=dated["Ticker"], mode="markers+text", text=[f"{d:%d %b}" for d in dated["Next earnings"]],
                                   textposition="middle right", marker={"size": 14, "color": charts.GOLD, "symbol": "diamond"}))
        fig.add_vline(x=str(today), line={"color": charts.RED, "dash": "dash"})
        r.charts.insert(0, ("Timeline", charts.base(fig, "Results dates (red = today)", 120 + 30 * len(dated), legend=False)))
    return r


# ================================================================== holders
def run_holders(x: dict) -> Result:
    t = x["ticker"]
    s = data.snapshot(t)
    r = Result(f"{s['name']} ({t}) · Shareholders")
    manual = [m for m in (x.get("pattern") or []) if m.get("category") and m.get("percent") is not None]
    if manual:
        pdf = pd.DataFrame(manual)
        pdf["percent"] = pdf["percent"].astype(float)
        r.charts.append(("Shareholding pattern", charts.pie(list(pdf["category"]), list(pdf["percent"]), "Shareholding pattern (entered)")))
        r.tables.append(Table("Shareholding pattern (entered)", pdf.rename(columns={"category": "Category", "percent": "Holding"}), fmt={"Holding": "pct"}))
    mh = data.yf_attr(t, "major_holders") if not sample.is_demo(t) else pd.DataFrame(
        {"Value": [0.12, 0.61, 0.69, 1520]}, index=["insidersPercentHeld", "institutionsPercentHeld", "institutionsFloatPercentHeld", "institutionsCount"])
    if isinstance(mh, pd.DataFrame) and not mh.empty and "Value" in mh:
        v = mh["Value"]
        ins, inst = float(v.get("insidersPercentHeld", np.nan)), float(v.get("institutionsPercentHeld", np.nan))
        if not np.isnan(ins):
            r.metric("Insiders", ins, "pct")
        if not np.isnan(inst):
            r.metric("Institutions", inst, "pct")
            r.metric("Institutions (of free float)", float(v.get("institutionsFloatPercentHeld", np.nan)), "pct")
            r.metric("Number of institutions", v.get("institutionsCount"), "int")
        if not manual and not np.isnan(ins) and not np.isnan(inst):
            other = max(0.0, 1 - ins - inst)
            r.charts.append(("Ownership", charts.pie(["Insiders / promoters", "Institutions", "Public and others"], [ins, inst, other], "Ownership split")))
    for attr, title in (("institutional_holders", "Top institutional holders"), ("mutualfund_holders", "Top mutual fund holders")):
        h = None if sample.is_demo(t) else data.yf_attr(t, attr)
        if isinstance(h, pd.DataFrame) and not h.empty:
            h = h.copy()
            fmt = {c: "pct" for c in h.columns if c.lower().startswith("pct")}
            fmt.update({"Shares": "num0", "Value": "num0"})
            r.tables.append(Table(title, h, fmt=fmt))
            if "pctHeld" in h and "Holder" in h:
                top = h.sort_values("pctHeld").tail(10)
                r.charts.append((title, charts.bars(list(top["Holder"]), {"Holding": top["pctHeld"].values}, title, horizontal=True, pct_axis=True)))
    it = None if sample.is_demo(t) else data.yf_attr(t, "insider_transactions")
    if isinstance(it, pd.DataFrame) and not it.empty:
        cols = [c for c in ("Start Date", "Insider", "Position", "Transaction", "Text", "Shares", "Value") if c in it]
        r.tables.append(Table("Insider transactions", it[cols].head(40), fmt={"Shares": "num0", "Value": "num0"}))
    if not r.tables and not r.charts:
        r.warnings.append("Yahoo has no holder data for this company (common for NSE/BSE stocks). Enter the shareholding pattern from the exchange filing "
                          "(promoters, FIIs, DIIs, public) in the table to chart it.")
    return r


# ================================================================== scenario manager
def tool_names() -> list[str]:
    return sorted({s.get("tool") for s in store.list_items("scenario") if s.get("tool")}) or ["dcf"]


def run_scenarios(x: dict) -> Result:
    tid = x.get("tool") or "dcf"
    if tid not in REGISTRY:
        raise ValueError(f"Unknown tool {tid}.")
    if x.get("scenarios") is not None:
        old = {s["id"]: s for s in store.list_items("scenario", {"tool": tid})}
        rows = [{**old[s["id"]], "name": s.get("name") or old[s["id"]]["name"]} for s in x["scenarios"] if s.get("id") in old]
        store.replace_all("scenario", rows, {"tool": tid})
    scns = [s for s in store.list_items("scenario") if s.get("tool") == tid]
    t = REGISTRY[tid]
    r = Result(f"Scenario comparison · {t.name}", refill={"scenarios": [{"id": s["id"], "name": s["name"], "ticker": (s.get("inputs") or {}).get("ticker", "")} for s in scns]})
    if not scns:
        r.notes.append(f"No saved scenarios for {t.name} yet. Open the tool, set the inputs, and click '☆ Save scenario' in its toolbar.")
        return r
    results, diffs = {}, {}
    for s in scns:
        try:
            results[s["name"]] = t.run(t.inputs(s.get("inputs") or {}))
        except Exception as e:
            r.warnings.append(f"{s['name']}: {e}")
    if not results:
        return r
    labels = []
    for res in results.values():
        for m in res.metrics:
            if m["label"] not in labels and isinstance(m["value"], (int, float)) and m["value"] is not None:
                labels.append(m["label"])
    comp = pd.DataFrame({n: {m["label"]: m["value"] for m in res.metrics if m["label"] in labels} for n, res in results.items()}).reindex(labels)
    fmts = {}
    for res in results.values():
        for m in res.metrics:
            fmts.setdefault(m["label"], m.get("fmt", "num"))
    # One table per currency: a table carries one currency, and an INR scenario under the first (USD) one's
    # format read "$1,450.00" and "$1.7T" for Rs 1,450 and Rs 1.74 lakh crore.
    by_cur: dict[str, list[str]] = {}
    for n, res in results.items():
        by_cur.setdefault(res.currency, []).append(n)
    for c, names in by_cur.items():
        title = "Key outputs by scenario" + (f" ({c})" if len(by_cur) > 1 else "")
        r.tables.append(Table(title, comp[names].rename_axis("Output"), fmt={"*": "num"}, row_fmt=fmts, currency=c))
    if len(by_cur) > 1:
        r.notes.append("These scenarios are in different currencies, so each currency has its own table; money values across them aren't comparable.")
    comp = comp[next(iter(by_cur.values()))]          # chart and range: the first currency's scenarios only
    for s in scns:
        for k, v in (s.get("inputs") or {}).items():
            if not k.startswith("_") and not isinstance(v, (list, dict)):
                diffs.setdefault(k, {})[s["name"]] = v
    inp = pd.DataFrame(diffs).T
    inp = inp[inp.astype(str).nunique(axis=1) > 1] if len(scns) > 1 else inp
    if not inp.empty:
        r.tables.append(Table("Inputs that differ", inp.rename_axis("Input")))
    first = labels[0] if labels else None
    if first:
        r.charts.append((first, charts.bars(list(comp.columns), {first: comp.loc[first].values}, f"{first} by scenario")))
        r.metric(f"Range of {first}", f"{np.nanmin(comp.loc[first].astype(float)):,.2f} – {np.nanmax(comp.loc[first].astype(float)):,.2f}", "text", tone="gold")
    r.metric("Scenarios", len(results), "int")
    return r


# ================================================================== analyst note
def recommendation(upside: float | None, buy: float = 0.15, sell: float = -0.10) -> str:
    """Rule-based call from the blended upside: Buy above +15%, Sell below −10%, Hold in between."""
    if upside is None or np.isnan(upside):
        return "Not rated"
    return "Buy" if upside > buy else "Sell" if upside < sell else "Hold"


def run_note(x: dict) -> Result:
    from .pitchbook import gather
    t = x["ticker"]
    s = data.snapshot(t)
    cur = s["currency"]
    res, errors = gather(t, ["dcf", "comps", "diligence", "risk"])
    price = s.get("price")
    vals = {k: res[k].data.get("football", {}) for k in ("dcf", "comps") if k in res}
    mids = {k: v.get("mid") if v.get("mid") is not None else (np.mean([v["low"], v["high"]]) if v.get("low") is not None else None) for k, v in vals.items()}
    mids = {k: v for k, v in mids.items() if v is not None and np.isfinite(v)}
    w = {"dcf": x.get("w_dcf", 0.5), "comps": 1 - x.get("w_dcf", 0.5)}
    target = sum(mids[k] * w[k] for k in mids) / sum(w[k] for k in mids) if mids else None
    up = target / price - 1 if target and price else None
    call = recommendation(up, x.get("buy", 0.15), x.get("sell", -0.10))
    from .fmt import money
    fp = lambda v: f"{'₹' if cur == 'INR' else '$'}{v:,.2f}" if v is not None else "n/a"  # noqa: E731
    flags = next((b["items"] for b in res["diligence"].blocks if b["type"] == "rag"), []) if "diligence" in res else []
    reds = [f["name"] for f in flags if f["status"] == "red"]
    ambers = [f["name"] for f in flags if f["status"] == "amber"]
    rk = res["risk"].data.get("risk", {}) if "risk" in res else {}
    paras = [
        f"{s['name']} ({t}): {call.upper()}, target price {fp(target)} ({up:+.0%} vs {fp(price)})." if up is not None else f"{s['name']} ({t}): not rated (insufficient valuation data).",
        f"Business. {s['name']} operates in {s.get('industry') or 'its industry'} ({s.get('sector') or 'n/a'}), with a market value of {money(s.get('market_cap'), cur)}, "
        f"revenue of {money(s.get('revenue'), cur)}, an EBITDA margin of {(s.get('ebitda_margin') or 0):.0%} and a net margin of {(s.get('net_margin') or 0):.0%}. "
        f"Revenue grew {(s.get('revenue_growth') or 0):+.0%} in the latest year.",
        "Valuation. " + "; ".join(f"{'DCF' if k == 'dcf' else 'Trading comparables'} {fp(vals[k].get('low'))}–{fp(vals[k].get('high'))} (mid {fp(mids[k])})" for k in mids)
        + f". Weighting DCF {w['dcf']:.0%} and comps {w['comps']:.0%} gives {fp(target)}. The stock trades at {s.get('pe') or float('nan'):.1f}x earnings and "
          f"{s.get('ev_ebitda') or float('nan'):.1f}x EV/EBITDA.",
        "Risks. " + (f"Red flags: {', '.join(reds)}. " if reds else "No red flags in the due-diligence scan. ")
        + (f"Watch: {', '.join(ambers)}. " if ambers else "")
        + (f"Volatility is {rk['vol']:.0%} a year, beta {rk['beta']:.2f}, and the deepest fall from a peak was {rk['max_dd']:.0%}." if rk.get("vol") else ""),
        f"Method. Rule-based call: Buy if the blended target is more than {x.get('buy', 0.15):.0%} above the price, Sell if more than {abs(x.get('sell', -0.10)):.0%} below, "
        "otherwise Hold. Default model assumptions with live data; refine them on each tool's page.",
    ]
    if x.get("thesis"):
        paras.insert(2, "Analyst view. " + x["thesis"])
    r = Result(f"{s['name']} ({t}) · Analyst note", currency=cur, disclaimer=True)
    r.warnings += errors
    r.metric("Recommendation", call, "text", tone={"Buy": "up", "Sell": "down"}.get(call, "gold"))
    r.metric("Target price", target, "price")
    r.metric("Current price", price, "price")
    r.metric("Upside", up, "pct")
    r.blocks.append({"type": "text", "title": "Note" + (f" · {x['author']}" if x.get("author") else ""), "text": "\n\n".join(paras)})
    if "dcf" in res or "comps" in res:
        rows = [{"label": {"dcf": "DCF", "comps": "Trading comps"}[k], "low": vals[k]["low"], "high": vals[k]["high"], "mid": mids[k]} for k in mids]
        if rows:
            r.charts.append(("Valuation", charts.ranges(rows, "Valuation ranges vs price", price, xtitle=f"Value per share ({cur})")))
    pdf_res = Result(r.title, metrics=r.metrics, notes=paras + ([f"Prepared by {x['author']}."] if x.get("author") else []), charts=r.charts, currency=cur)
    r.data["pdf"] = result_to_pdf(pdf_res)
    r.tables.append(Table("Note text", pd.DataFrame({"Paragraph": paras})))
    return r


# ================================================================== report scheduler
FREQS = ["Daily", "Weekdays", "Weekly (Monday)", "Monthly (1st)"]


def latest_slot(freq: str, hhmm: str, now: datetime) -> datetime | None:
    """Most recent scheduled run time at or before `now`."""
    try:
        h, m = (int(p) for p in (hhmm or "08:00").split(":")[:2])
    except ValueError:
        h, m = 8, 0
    for back in range(0, 40):
        d = (now - timedelta(days=back)).date()
        slot = datetime(d.year, d.month, d.day, h, m)
        if slot > now:
            continue
        ok = {"Daily": True, "Weekdays": d.weekday() < 5, "Weekly (Monday)": d.weekday() == 0, "Monthly (1st)": d.day == 1}.get(freq, True)
        if ok:
            return slot
    return None


def is_due(sch: dict, now: datetime) -> bool:
    if sch.get("active") is False or not sch.get("tool"):
        return False
    slot = latest_slot(sch.get("frequency") or "Daily", sch.get("time") or "08:00", now)
    if slot is None:
        return False
    last = pd.Timestamp(sch["last_run"]).to_pydatetime() if sch.get("last_run") else None
    created = pd.Timestamp(sch["created_at"]).to_pydatetime() if sch.get("created_at") else None
    if last is None:
        return created is None or slot >= created
    return last < slot


def produce_report(sch: dict, folder: Path = REPORTS) -> Path:
    from . import export as ex
    t = REGISTRY[sch["tool"]]
    res = run_with_prefill(t.id, sch.get("ticker") or None)
    fmt = sch.get("format") or "pdf"
    content = res.excel if fmt == "xlsx" and res.excel else (res.to_excel() if fmt == "xlsx" else res.data.get(fmt) or (ex.result_to_pdf(res) if fmt == "pdf" else ex.result_to_pptx(res)))
    folder.mkdir(parents=True, exist_ok=True)
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", f"{datetime.now():%Y-%m-%d_%H%M}_{sch.get('name') or t.id}_{sch.get('ticker') or ''}").strip("_")
    p = folder / f"{name}.{fmt}"
    p.write_bytes(content)
    return p


def run_due(now: datetime | None = None, folder: Path = REPORTS, force: bool = False) -> list[str]:
    now = now or datetime.now()
    done = []
    for sch in store.list_items("schedule"):
        if force and sch.get("active") is not False and sch.get("tool") or (not force and is_due(sch, now)):
            try:
                p = produce_report(sch, folder)
                done.append(p.name)
                store.save("schedule", {**sch, "last_run": now.isoformat(timespec="seconds"), "last_file": p.name, "last_error": ""})
            except Exception as e:
                log.warning("scheduled report %s failed: %s", sch.get("name"), e)
                store.save("schedule", {**sch, "last_run": now.isoformat(timespec="seconds"), "last_error": str(e)[:200]})
    return done


_started = False


def ensure_scheduler() -> None:
    """Start the background thread once per server process (checks every minute)."""
    global _started
    if _started or os.environ.get("BONREIN_NO_SCHEDULER"):
        return
    _started = True

    def loop():
        while True:
            try:
                run_due()
            except Exception:
                log.exception("scheduler")
            time.sleep(60)
    threading.Thread(target=loop, name="bonrein-scheduler", daemon=True).start()


def run_scheduler(x: dict) -> Result:
    if x.get("schedules") is not None:
        old = {s["id"]: s for s in store.list_items("schedule")}
        rows = []
        for s in x["schedules"]:
            prev = old.get(s.get("id"), {})
            rows.append({**{k: prev.get(k) for k in ("last_run", "last_file", "last_error")},
                         "created_at": prev.get("created_at") or datetime.now().isoformat(timespec="seconds"), **s})
        store.replace_all("schedule", rows)
    r = Result("Report scheduler")
    if x.get("run_now"):
        made = run_due(force=True)
        r.notes.append(f"Created {len(made)} report(s) now." if made else "No active schedules to run.")
    sch = store.list_items("schedule")
    r.refill = {"schedules": [{k: s.get(k) for k in ("id", "name", "tool", "ticker", "format", "frequency", "time", "active")} for s in sch], "run_now": False}
    r.metric("Schedules", len(sch), "int")
    r.metric("Active", sum(1 for s in sch if s.get("active") is not False), "int")
    if sch:
        r.tables.append(Table("Status", pd.DataFrame([{"Name": s.get("name"), "Tool": s.get("tool"), "Ticker": s.get("ticker"), "Next run": _next_run(s),
                                                       "Last run": s.get("last_run"), "Last file": s.get("last_file"), "Error": s.get("last_error")} for s in sch])))
    files = sorted(REPORTS.glob("*.*"), key=lambda p: p.stat().st_mtime, reverse=True)[:30] if REPORTS.exists() else []
    if files:
        r.blocks.append({"type": "news", "title": f"Saved reports (folder: {REPORTS})",
                         "items": [{"title": p.name, "date": datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d %H:%M"), "link": f"/api/ib/reports/{p.name}",
                                    "publisher": f"{p.stat().st_size / 1024:,.0f} KB"} for p in files]})
    r.notes.append("Reports run while the Bonrein server is running (it checks every minute) and are saved to the reports folder. Nothing is emailed or uploaded.")
    return r


def _next_run(s: dict) -> str:
    now = datetime.now()
    for d in range(0, 40):
        slot = latest_slot(s.get("frequency") or "Daily", s.get("time") or "08:00", now + timedelta(days=d))
        if slot and slot > now:
            return slot.strftime("%a %d %b %H:%M")
    return ""


# ================================================================== profiles
PROFILE_COLS = [{"name": "name", "label": "Profile"}, {"name": "banker", "label": "Your name (on reports)"},
                {"name": "ticker", "label": "Default company"}, {"name": "watchlist", "label": "Watchlist (comma-separated)"},
                {"name": "rf", "label": "Risk-free rate", "type": "percent"}, {"name": "erp", "label": "Equity risk premium", "type": "percent"},
                {"name": "theme", "label": "Theme", "type": "select", "options": ["dark", "light"]}, {"name": "inr_crore", "label": "₹ in crore", "type": "bool", "default": True},
                {"name": "active", "label": "Active", "type": "bool"}]


def active_profile() -> dict | None:
    ps = store.list_items("user_profile")
    return next((p for p in ps if p.get("active")), None)


def run_profiles(x: dict) -> Result:
    if x.get("profiles") is not None:
        ps = x["profiles"]
        act = [i for i, p in enumerate(ps) if p.get("active")]
        for i, p in enumerate(ps):  # only one active profile
            p["active"] = bool(act) and i == act[-1]
        store.replace_all("user_profile", ps)
    if not store.list_items("user_profile"):
        store.save("user_profile", {"name": "Default", "banker": "", "ticker": "RELIANCE.NS", "watchlist": "", "rf": None, "erp": None, "theme": "dark", "inr_crore": True,
                               "active": True})
    ps = store.list_items("user_profile")
    a = active_profile()
    r = Result("User profiles", refill={"profiles": ps}, data={"profile": a})
    r.metric("Active profile", (a or {}).get("name") or "none", "text", tone="gold")
    r.notes.append("The active profile fills empty inputs on every page: your name on pitch books and notes, the default company, risk-free rate and premium, "
                   "the dashboard watchlist, theme and ₹ crore display. Reload the page after switching profile.")
    return r


register(Tool(
    id="calendar", name="Earnings calendar", group="Markets", icon="▦", order=44,
    desc="Next results dates, EPS and revenue estimates and ex-dividend dates for your watchlist, with each company's record of beating or missing estimates.",
    fields=[Field("tickers", "Companies", "tickers", [], help="Blank = your dashboard watchlist."), Field("days", "Window (days)", "int", 30)],
    run=run_calendar,
))
register(Tool(
    id="holders", name="Shareholders", group="Company", icon="◑", order=13,
    desc="Insider and institutional ownership, top institutional and mutual fund holders, insider transactions, and an editable shareholding pattern (promoters, FIIs, DIIs, public) for Indian companies.",
    fields=[Field("ticker", "Company", "ticker", "AAPL"),
            Field("pattern", "Shareholding pattern (optional)", "grid", [], columns=[{"name": "category", "label": "Category"}, {"name": "percent", "label": "Holding", "type": "percent"}],
                  help="From the latest exchange filing, e.g. Promoters 50.3%, FIIs 22.1%, DIIs 16.4%, Public 11.2%.")],
    run=run_holders,
))
register(Tool(
    id="scenarios", name="Scenario manager", group="Tools", icon="☆", order=90,
    desc="Compare saved input sets for any tool side by side (base, bull, bear…). Save scenarios with '☆ Save scenario' on any tool's toolbar.",
    fields=[Field("tool", "Tool", "select", "dcf", options=lambda: sorted(REGISTRY)),
            Field("scenarios", "Saved scenarios (rename or delete rows; saved when you run)", "grid", None, persist=False,
                  columns=[{"name": "name", "label": "Scenario"}, {"name": "ticker", "label": "Company (read only)"}])],
    run=run_scenarios,
))
register(Tool(
    id="note", name="Analyst note generator", group="Deals", icon="✎", order=53,
    desc="A one-page research note from the DCF, comps, due-diligence scan and risk statistics: rule-based recommendation, blended target price, business, valuation and risk paragraphs, as a PDF.",
    fields=[Field("ticker", "Company", "ticker", "AAPL"), Field("author", "Author", "text", ""),
            Field("thesis", "Your view (optional)", "textarea", "", help="Added to the note as the analyst view."),
            Field("w_dcf", "Weight on DCF (rest on comps)", "percent", 0.5, group="Rules"),
            Field("buy", "Buy above upside of", "percent", 0.15, group="Rules"), Field("sell", "Sell below upside of", "percent", -0.10, group="Rules")],
    run=run_note, autorun=False, exports=("pdf", "xlsx"),
))
register(Tool(
    id="scheduler", name="Report scheduler", group="Tools", icon="⏲", order=91,
    desc="Produce any tool's report (PDF, Excel or PowerPoint) daily, on weekdays, weekly or monthly into the local reports folder while the server runs.",
    fields=[Field("schedules", "Schedules", "grid", None, persist=False,
                  columns=[{"name": "name", "label": "Name"}, {"name": "tool", "label": "Tool id", "type": "select", "options": sorted(REGISTRY) or ["tearsheet"]},
                           {"name": "ticker", "label": "Company"}, {"name": "format", "label": "Format", "type": "select", "options": ["pdf", "xlsx", "pptx"]},
                           {"name": "frequency", "label": "When", "type": "select", "options": FREQS}, {"name": "time", "label": "Time (HH:MM)"},
                           {"name": "active", "label": "Active", "type": "bool", "default": True}],
                  help="e.g. Morning tearsheet | tearsheet | RELIANCE.NS | pdf | Weekdays | 08:30"),
            Field("run_now", "Run every active schedule now", "bool", False)],
    run=run_scheduler,
))
register(Tool(
    id="profiles", name="User profiles", group="Tools", icon="☺", order=92,
    desc="Save your defaults (name on reports, default company, market assumptions, watchlist, theme) in profiles and switch between them.",
    fields=[Field("profiles", "Profiles", "grid", None, persist=False, columns=PROFILE_COLS)],
    run=run_profiles,
))
