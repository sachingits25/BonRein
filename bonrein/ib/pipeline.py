"""Module 14: deal pipeline and workflow optimiser.

Deals and tasks live in SQLite. The board (Kanban), timeline (Gantt) and analytics are computed from them:
time spent per stage, deals stuck longer than usual, workload per banker, overdue tasks and a
probability-weighted fee pipeline. Simple rules turn those into suggestions.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd
import plotly.graph_objects as go

from . import charts, store
from .core import Field, Result, Table, Tool, register
from .fmt import money

STAGES = ["Pitch", "Mandate", "Due Diligence", "Valuation", "Marketing/Roadshow", "Negotiation", "Closing", "Closed", "Lost"]
STAGE_PROB = {"Pitch": 0.10, "Mandate": 0.25, "Due Diligence": 0.40, "Valuation": 0.50, "Marketing/Roadshow": 0.60, "Negotiation": 0.75,
              "Closing": 0.90, "Closed": 1.0, "Lost": 0.0}
DEAL_TYPES = ["M&A sell-side", "M&A buy-side", "IPO", "Debt raise", "Restructuring"]
PRIORITIES = ["High", "Medium", "Low"]
TASK_STATUS = ["To do", "In progress", "Done"]
TEMPLATES = {
    "M&A sell-side": [("Pitch book", "Pitch"), ("Engagement letter", "Mandate"), ("Information memorandum (CIM)", "Due Diligence"), ("Data room set-up", "Due Diligence"),
                      ("Valuation (DCF, comps, precedents)", "Valuation"), ("Buyer list and teasers", "Marketing/Roadshow"), ("Management presentations", "Marketing/Roadshow"),
                      ("Bid evaluation", "Negotiation"), ("SPA negotiation", "Negotiation"), ("Signing and closing checklist", "Closing")],
    "M&A buy-side": [("Target screening", "Pitch"), ("Engagement letter", "Mandate"), ("Financial and legal due diligence", "Due Diligence"),
                     ("Valuation and synergy model", "Valuation"), ("Accretion/dilution analysis", "Valuation"), ("Financing plan", "Negotiation"),
                     ("Offer letter and negotiation", "Negotiation"), ("Regulatory approvals", "Closing")],
    "IPO": [("Pitch and syndicate", "Pitch"), ("Mandate letter", "Mandate"), ("Due diligence and DRHP / S-1 drafting", "Due Diligence"), ("Valuation and price band", "Valuation"),
            ("Analyst presentation", "Marketing/Roadshow"), ("Roadshow and book-building", "Marketing/Roadshow"), ("Pricing and allocation", "Negotiation"), ("Listing", "Closing")],
    "Debt raise": [("Credit pitch", "Pitch"), ("Mandate", "Mandate"), ("Credit analysis and model", "Due Diligence"), ("Term sheet", "Valuation"),
                   ("Investor marketing", "Marketing/Roadshow"), ("Pricing", "Negotiation"), ("Documentation and settlement", "Closing")],
    "Restructuring": [("Liquidity analysis (13-week cash flow)", "Pitch"), ("Engagement", "Mandate"), ("Business review", "Due Diligence"), ("Restructuring options and valuation", "Valuation"),
                      ("Creditor negotiations", "Negotiation"), ("Plan implementation", "Closing")],
}
SAMPLE = [  # fictional demonstration deals
    {"name": "Project Falcon (sample)", "client": "Sample Steel Ltd", "type": "M&A sell-side", "size": 2.5e10, "currency": "INR", "fee_pct": 0.01, "stage": "Due Diligence",
     "team": "Asha, Rohan", "priority": "High", "start": -120, "deadline": 60},
    {"name": "Project Atlas (sample)", "client": "Sample Logistics Inc", "type": "M&A buy-side", "size": 8e8, "currency": "USD", "fee_pct": 0.012, "stage": "Valuation",
     "team": "Rohan, Meera", "priority": "Medium", "start": -90, "deadline": 45},
    {"name": "Project Nova IPO (sample)", "client": "Sample Fintech Pvt Ltd", "type": "IPO", "size": 1.2e10, "currency": "INR", "fee_pct": 0.025, "stage": "Marketing/Roadshow",
     "team": "Asha, Vikram, Meera", "priority": "High", "start": -200, "deadline": 10},
    {"name": "Project Harbor (sample)", "client": "Sample Shipping Co", "type": "Debt raise", "size": 3e8, "currency": "USD", "fee_pct": 0.015, "stage": "Pitch",
     "team": "Vikram", "priority": "Low", "start": -20, "deadline": 120},
    {"name": "Project Phoenix (sample)", "client": "Sample Textiles Ltd", "type": "Restructuring", "size": 5e9, "currency": "INR", "fee_pct": 0.02, "stage": "Negotiation",
     "team": "Meera", "priority": "Medium", "start": -150, "deadline": -5},
]


# ------------------------------------------------------------------ stage history (runs on every save, also Kanban drags)
def _stage_hook(old: dict | None, new: dict) -> dict:
    today = date.today().isoformat()
    hist = list((old or {}).get("history") or new.get("history") or [])
    stage = new.get("stage") or "Pitch"
    if not hist or hist[-1].get("stage") != stage:
        hist.append({"stage": stage, "date": new.get("stage_since") if (not old and new.get("stage_since")) else today})
    new["history"] = hist
    new["stage_since"] = hist[-1]["date"]
    return new


store.HOOKS["deal"] = _stage_hook


def _d(v) -> date | None:
    try:
        return pd.Timestamp(v).date() if v not in (None, "") else None
    except Exception:
        return None


def seed_sample() -> None:
    if store.list_items("deal"):
        return
    today = date.today()
    for s in SAMPLE:
        start = today + timedelta(days=s["start"])
        # build a plausible stage history leading to the current stage
        k = STAGES.index(s["stage"])
        span = max(1, -s["start"])
        hist = [{"stage": STAGES[i], "date": (start + timedelta(days=int(span * i / (k + 1)))).isoformat()} for i in range(k + 1)]
        d = {**{kk: v for kk, v in s.items() if kk not in ("start", "deadline")}, "start": start.isoformat(),
             "deadline": (today + timedelta(days=s["deadline"])).isoformat(), "history": hist, "stage_since": hist[-1]["date"], "sample": True}
        saved = store.save("deal", d)
        apply_template(saved, done_before_stage=True)


def apply_template(deal: dict, done_before_stage: bool = False) -> int:
    """Create the standard task list for the deal type (skipped if the deal already has tasks)."""
    if any(t.get("deal") == deal["name"] for t in store.list_items("task")):
        return 0
    tpl = TEMPLATES.get(deal.get("type"), [])
    start, end = _d(deal.get("start")) or date.today(), _d(deal.get("deadline")) or date.today() + timedelta(days=90)
    span = max(7, (end - start).days)
    owners = [p.strip() for p in str(deal.get("team") or "").split(",") if p.strip()] or [""]
    cur = STAGES.index(deal["stage"]) if deal.get("stage") in STAGES else 0
    for i, (name, stage) in enumerate(tpl):
        due = start + timedelta(days=int(span * (i + 1) / len(tpl)))
        done = done_before_stage and STAGES.index(stage) < cur
        store.save("task", {"deal": deal["name"], "name": name, "stage": stage, "owner": owners[i % len(owners)], "due": due.isoformat(),
                            "status": "Done" if done else ("In progress" if STAGES.index(stage) == cur else "To do")})
    return len(tpl)


# ------------------------------------------------------------------ analytics (pure functions)
def stage_durations(deals: list[dict], today: date | None = None) -> pd.DataFrame:
    """Days spent in each stage, from each deal's stage history. The current stage counts up to today."""
    today = today or date.today()
    rows = []
    for d in deals:
        h = d.get("history") or []
        for i, e in enumerate(h):
            start = _d(e.get("date"))
            end = _d(h[i + 1]["date"]) if i + 1 < len(h) else (today if d.get("stage") not in ("Closed", "Lost") else start)
            if start and end:
                rows.append({"deal": d["name"], "stage": e["stage"], "days": max(0, (end - start).days), "current": i == len(h) - 1})
    return pd.DataFrame(rows, columns=["deal", "stage", "days", "current"])


def bottlenecks(deals: list[dict], factor: float = 1.25, min_days: int = 21, today: date | None = None) -> pd.DataFrame:
    """Active deals that have been in their current stage longer than `factor` × the average time deals spend in that
    stage (completed stays only), or longer than `min_days` when there is no history for the stage."""
    dur = stage_durations(deals, today)
    if dur.empty:
        return pd.DataFrame(columns=["deal", "stage", "days", "typical"])
    done = dur[~dur["current"]]
    avg = done.groupby("stage")["days"].mean()
    cur = dur[dur["current"] & ~dur["stage"].isin(["Closed", "Lost"])].copy()
    cur["typical"] = cur["stage"].map(avg)
    stuck = cur[(cur["typical"].notna() & (cur["days"] > factor * cur["typical"])) | (cur["typical"].isna() & (cur["days"] > min_days))]
    return stuck[["deal", "stage", "days", "typical"]]


def expected_fees(deals: list[dict]) -> pd.DataFrame:
    """Fee = deal size × fee %; expected fee = fee × probability of closing for the current stage."""
    rows = []
    for d in deals:
        fee = (d.get("size") or 0) * (d.get("fee_pct") or 0)
        p = STAGE_PROB.get(d.get("stage"), 0)
        rows.append({"Deal": d["name"], "Stage": d.get("stage"), "Currency": d.get("currency") or "USD", "Fee if closed": fee, "Probability": p, "Expected fee": fee * p})
    return pd.DataFrame(rows)


def workload(deals: list[dict], tasks: list[dict], today: date | None = None) -> pd.DataFrame:
    today = today or date.today()
    people: dict[str, dict] = {}
    for d in deals:
        if d.get("stage") in ("Closed", "Lost"):
            continue
        for p in [x.strip() for x in str(d.get("team") or "").split(",") if x.strip()]:
            people.setdefault(p, {"Active deals": 0, "Open tasks": 0, "Overdue tasks": 0, "Due in 7 days": 0})["Active deals"] += 1
    for t in tasks:
        p = (t.get("owner") or "").strip()
        if not p or t.get("status") == "Done":
            continue
        w = people.setdefault(p, {"Active deals": 0, "Open tasks": 0, "Overdue tasks": 0, "Due in 7 days": 0})
        w["Open tasks"] += 1
        due = _d(t.get("due"))
        if due and due < today:
            w["Overdue tasks"] += 1
        elif due and due <= today + timedelta(days=7):
            w["Due in 7 days"] += 1
    return pd.DataFrame.from_dict(people, orient="index").rename_axis("Person").sort_values("Open tasks", ascending=False) if people else pd.DataFrame()


def suggestions(deals: list[dict], tasks: list[dict], max_tasks: int = 6, max_deals: int = 3, today: date | None = None) -> list[str]:
    today = today or date.today()
    out = []
    wl = workload(deals, tasks, today)
    for p, row in wl.iterrows():
        if row["Open tasks"] > max_tasks or row["Active deals"] > max_deals:
            light = wl[(wl["Open tasks"] <= max_tasks / 2) & (wl.index != p)].index.tolist()
            out.append(f"{p} is overloaded ({int(row['Active deals'])} deals, {int(row['Open tasks'])} open tasks)."
                       + (f" Consider moving work to {', '.join(light[:2])}." if light else ""))
        if row["Overdue tasks"]:
            out.append(f"{p} has {int(row['Overdue tasks'])} overdue task(s).")
    for _, s in bottlenecks(deals, today=today).iterrows():
        typ = f"vs a typical {s['typical']:.0f}" if pd.notna(s["typical"]) else "with no history to compare"
        out.append(f"{s['deal']} has been in {s['stage']} for {s['days']} days ({typ}). Check what is blocking it.")
    for d in deals:
        dl = _d(d.get("deadline"))
        if dl and d.get("stage") not in ("Closed", "Lost"):
            left = (dl - today).days
            if left < 0:
                out.append(f"{d['name']} is past its deadline ({-left} days). Reset the timeline with the client.")
            elif left <= 14:
                out.append(f"{d['name']} deadline in {left} days, still at {d.get('stage')}.")
    return out


# ------------------------------------------------------------------ tool
DEAL_COLS = [{"name": "name", "label": "Deal name"}, {"name": "client", "label": "Client"}, {"name": "type", "label": "Type", "type": "select", "options": DEAL_TYPES},
             {"name": "size", "label": "Deal size", "type": "number"}, {"name": "currency", "label": "Ccy", "type": "select", "options": ["USD", "INR"]},
             {"name": "fee_pct", "label": "Fee %", "type": "percent"}, {"name": "stage", "label": "Stage", "type": "select", "options": STAGES},
             {"name": "team", "label": "Team (comma-separated)"}, {"name": "priority", "label": "Priority", "type": "select", "options": PRIORITIES},
             {"name": "start", "label": "Start", "type": "date"}, {"name": "deadline", "label": "Deadline", "type": "date"}]
TASK_COLS = [{"name": "deal", "label": "Deal name"}, {"name": "name", "label": "Task"}, {"name": "stage", "label": "Stage", "type": "select", "options": STAGES},
             {"name": "owner", "label": "Owner"}, {"name": "due", "label": "Due", "type": "date"}, {"name": "status", "label": "Status", "type": "select", "options": TASK_STATUS}]


def run_pipeline(x: dict) -> Result:
    seed_sample()
    if x.get("deals") is not None:
        old = {d["id"]: d for d in store.list_items("deal")}
        for d in x["deals"]:  # keep stage history the grid doesn't show
            if d.get("id") in old:
                d["history"] = old[d["id"]].get("history")
                d["sample"] = old[d["id"]].get("sample")
        store.replace_all("deal", x["deals"])
    if x.get("tasks") is not None:
        store.replace_all("task", x["tasks"])
    deals = store.list_items("deal")
    created = 0
    if x.get("apply_templates"):
        for d in deals:
            created += apply_template(d)
    tasks = store.list_items("task")
    today = date.today()
    r = Result("Deal pipeline", refill={"deals": deals, "tasks": tasks, "apply_templates": False})
    if created:
        r.notes.append(f"Created {created} standard tasks from the deal-type templates.")
    if any(d.get("sample") for d in deals):
        r.notes.append("Deals marked '(sample)' are fictional demonstration data; delete their rows to remove them.")
    active = [d for d in deals if d.get("stage") not in ("Closed", "Lost")]
    fees = expected_fees(deals)
    stuck = bottlenecks(deals, x.get("stuck_factor") or 1.25, today=today)
    stuck_names = set(stuck["deal"])
    r.metric("Active deals", len(active), "int")
    for c in sorted(fees["Currency"].unique()) if not fees.empty else []:
        sub = fees[(fees["Currency"] == c) & ~fees["Stage"].isin(["Closed", "Lost"])]
        r.metric(f"Expected fees ({c})", money(float(sub["Expected fee"].sum()), c), "text",
                 sub=f"of {money(float(sub['Fee if closed'].sum()), c)} if all close")
    overdue = [t for t in tasks if t.get("status") != "Done" and _d(t.get("due")) and _d(t.get("due")) < today]
    r.metric("Overdue tasks", len(overdue), "int", tone="down" if overdue else "up")
    r.metric("Stuck deals", len(stuck), "int", tone="amber" if len(stuck) else "")
    tips = suggestions(deals, tasks, x.get("max_tasks") or 6, x.get("max_deals") or 3, today)
    if tips:
        r.blocks.append({"type": "text", "title": "Suggestions", "text": "\n".join("• " + s for s in tips)})
    cols = []
    for st in STAGES:
        cards = []
        for d in deals:
            if d.get("stage") != st:
                continue
            fee = (d.get("size") or 0) * (d.get("fee_pct") or 0)
            days = (today - (_d(d.get("stage_since")) or today)).days
            cards.append({"id": d["id"], "title": d["name"], "priority": d.get("priority"), "stuck": d["name"] in stuck_names,
                          "sub": f"{d.get('client') or ''} · {d.get('type') or ''} · {days}d in stage", "tip": f"Team: {d.get('team') or '-'} · deadline {d.get('deadline') or '-'} · fee {fee:,.0f}"})
        cols.append({"name": st, "cards": cards})
    r.blocks.insert(0, {"type": "kanban", "title": "Pipeline board", "columns": cols, "kind": "deal", "items": deals})
    # Gantt: deals and their tasks
    gantt = []
    for d in deals:
        s0, e0 = _d(d.get("start")), _d(d.get("deadline"))
        if s0 and e0:
            gantt.append({"Item": d["name"], "Start": s0, "End": max(e0, s0 + timedelta(days=1)), "Kind": d.get("stage")})
    if x.get("gantt_tasks"):
        for t in tasks:
            due = _d(t.get("due"))
            if due:
                gantt.append({"Item": f"  {t.get('deal')}: {t.get('name')}", "Start": due - timedelta(days=7), "End": due, "Kind": t.get("status")})
    if gantt:
        g = pd.DataFrame(gantt)
        fig = go.Figure()
        for k, (kind, sub) in enumerate(g.groupby("Kind", sort=False)):
            fig.add_trace(go.Bar(y=sub["Item"], x=[(e - s).days * 86400000 for s, e in zip(sub["Start"], sub["End"])], base=[str(s) for s in sub["Start"]],
                                 orientation="h", name=str(kind), marker_color=charts.PALETTE[k % len(charts.PALETTE)]))
        fig.add_shape(type="line", x0=str(today), x1=str(today), xref="x", yref="paper", y0=0, y1=1, line={"color": charts.RED, "dash": "dash"})
        charts.base(fig, "Timeline (red line = today)", height=180 + 26 * len(g))
        fig.update_layout(barmode="overlay", xaxis={"type": "date"}, yaxis={"autorange": "reversed"})
        r.charts.append(("Gantt timeline", fig))
    dur = stage_durations(deals, today)
    if not dur.empty:
        avg = dur[~dur["current"]].groupby("stage")["days"].mean().reindex(STAGES).dropna()
        if len(avg):
            r.charts.append(("Average days per stage", charts.bars(list(avg.index), {"Average days": avg.values}, "Average days per stage (completed stages)")))
    if not fees.empty:
        r.tables.append(Table("Fee pipeline (probability-weighted by stage)", fees, fmt={"Fee if closed": "num0", "Probability": "pct", "Expected fee": "num0"},
                              note="Probabilities: " + ", ".join(f"{k} {v:.0%}" for k, v in STAGE_PROB.items())))
        by_stage = fees.groupby("Stage")["Expected fee"].sum().reindex(STAGES).dropna()
        r.charts.append(("Expected fees by stage", charts.bars(list(by_stage.index), {"Expected fee": by_stage.values}, "Expected fees by stage (all currencies added)")))
    if not stuck.empty:
        r.tables.append(Table("Bottlenecks: deals stuck longer than usual", stuck.rename(columns={"deal": "Deal", "stage": "Stage", "days": "Days in stage", "typical": "Typical days"}),
                              fmt={"Days in stage": "int", "Typical days": "num0"}))
    wl = workload(deals, tasks, today)
    if not wl.empty:
        r.tables.append(Table("Workload by team member", wl, fmt={"*": "int"}))
        r.charts.append(("Workload", charts.bars(list(wl.index), {"Open tasks": wl["Open tasks"].values, "Overdue": wl["Overdue tasks"].values}, "Open and overdue tasks by person")))
    show = [c["name"] for c in DEAL_COLS]
    r.tables.append(Table("All deals", pd.DataFrame(deals).reindex(columns=show + ["stage_since"]).rename(columns={c["name"]: c["label"] for c in DEAL_COLS}),
                          fmt={"Deal size": "num0", "Fee %": "pct"}))
    r.tables.append(Table("All tasks", pd.DataFrame(tasks).reindex(columns=[c["name"] for c in TASK_COLS]).rename(columns={c["name"]: c["label"] for c in TASK_COLS})))
    if overdue:
        r.tables.append(Table("Overdue tasks", pd.DataFrame([{"Deal": t.get("deal"), "Task": t.get("name"), "Owner": t.get("owner"), "Due": t.get("due"),
                                                              "Days late": (today - _d(t["due"])).days} for t in overdue]), fmt={"Days late": "int"}))
    return r


def prefill_pipeline(x: dict) -> dict:
    seed_sample()
    return {"deals": store.list_items("deal"), "tasks": store.list_items("task"), "_note": "Edit deals and tasks in the tables, then Run to save. Drag cards on the board to change stage."}


register(Tool(
    id="pipeline", name="Deal pipeline", group="Deals", icon="▥", order=50,
    desc="Track mandates from pitch to closing: Kanban board, Gantt timeline, task lists from standard templates, time per stage, bottlenecks, workload, overdue tasks and a probability-weighted fee pipeline.",
    fields=[
        Field("deals", "Deals", "grid", None, columns=DEAL_COLS, persist=False, help="Add, edit or delete deals; saved when you click Run."),
        Field("tasks", "Tasks", "grid", None, group="Tasks", columns=TASK_COLS, persist=False),
        Field("apply_templates", "Create standard tasks for deals that have none", "bool", False, group="Tasks",
              help="Uses a checklist per deal type (M&A sell-side, buy-side, IPO, debt raise, restructuring)."),
        Field("gantt_tasks", "Show tasks on the timeline", "bool", False, group="Settings"),
        Field("stuck_factor", "Stuck if longer than × typical time in stage", "number", 1.25, group="Settings"),
        Field("max_tasks", "Overloaded above this many open tasks", "int", 6, group="Settings"),
        Field("max_deals", "Overloaded above this many active deals", "int", 3, group="Settings"),
    ],
    run=run_pipeline, prefill=prefill_pipeline, exports=("xlsx", "pdf"),
))
