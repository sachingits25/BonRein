"""Module 17: pitch book generator.

Runs the other tools for one company and assembles their output into a navy / white / gold PowerPoint deck,
a combined PDF and one Excel workbook. Every section is optional; a section that fails is skipped with a note.
"""
from __future__ import annotations

import io
from concurrent.futures import ThreadPoolExecutor

import pandas as pd
from openpyxl import load_workbook

from . import data
from .core import REGISTRY, Field, Result, Table, Tool, register, run_with_prefill
from .export import Deck, result_to_pdf

SECTIONS = {"tearsheet": "Company overview", "statements": "Financial summary", "comps": "Trading comparables", "precedents": "Precedent transactions",
            "dcf": "DCF valuation", "lbo": "LBO analysis", "football": "Valuation summary (football field)", "risk": "Share price and risk"}
DEFAULT_ON = {"tearsheet", "statements", "comps", "dcf", "football", "risk"}


def run_section(tool_id: str, ticker: str) -> Result:
    """Run a tool with its defaults, plus its data prefill, for one ticker."""
    return run_with_prefill(tool_id, ticker)


def gather(ticker: str, sections: list[str]) -> tuple[dict[str, Result], list[str]]:
    out, errors = {}, []
    ids = [s for s in sections if s in REGISTRY]
    with ThreadPoolExecutor(4) as ex:
        futs = {s: ex.submit(run_section, s, ticker) for s in ids}
        for s, f in futs.items():
            try:
                out[s] = f.result()
            except Exception as e:  # one broken section must not stop the book
                errors.append(f"{SECTIONS.get(s, s)} skipped: {e}")
    return {s: out[s] for s in ids if s in out}, errors


def _pick(res: Result, words: tuple[str, ...], n: int = 1, kind: str = "chart") -> list:
    items = res.charts if kind == "chart" else res.tables
    name = (lambda c: c[0]) if kind == "chart" else (lambda t: t.name)
    hit = [c for c in items if any(w.lower() in name(c).lower() for w in words)]
    return (hit or items)[:n]


KEY_COLS = ["Ticker", "Company", "Target", "Acquirer", "Date", "Market cap", "EV", "Deal value", "EV/EBITDA", "EV/Revenue", "P/E", "P/B",
            "EBITDA margin", "Revenue growth"]


def slide_columns(t: Table, limit: int = 9) -> Table:
    """A slide fits about nine columns: keep names and the valuation multiples rather than the first nine columns."""
    cols = [c for c in KEY_COLS if c in t.df.columns][:limit]
    if len(cols) < 4 or len(t.df.columns) <= limit:
        return t
    return Table(t.name, t.df[cols], fmt=t.fmt, currency=t.currency, note=t.note, row_fmt=t.row_fmt)


def build_deck(ticker: str, results: dict[str, Result], s: dict, banker: str = "", template: str | None = None) -> bytes:
    cur = s.get("currency", "USD")
    d = Deck(template)
    d.title_slide(s.get("name") or ticker, f"{ticker} · Discussion materials" + (f" · prepared by {banker}" if banker else ""))
    d.bullets("Contents", [SECTIONS[k] for k in results] + ["Disclaimer"])
    for k, res in results.items():
        title = SECTIONS[k]
        if k == "tearsheet":
            if s.get("description"):
                d.bullets(title, [s["description"][:900]], f"{s.get('sector') or ''} · {s.get('industry') or ''}")
            d.metrics("Key figures", res.metrics, cur)
            for name, fig in _pick(res, ("price",)):
                d.chart("Share price", fig)
        elif k == "statements":
            for t in _pick(res, ("income", "summary"), 1, "table"):
                d.table(title, t, max_rows=14)
            for name, fig in _pick(res, ("revenue", "margin"), 2):
                d.chart(f"{title}: {name}", fig)
        elif k in ("comps", "precedents"):
            d.metrics(title, res.metrics[:8], res.currency)
            for t in _pick(res, ("comparable", "multiples", "deals", "transactions"), 1, "table"):
                d.table(title, slide_columns(t), max_rows=12)
            for name, fig in _pick(res, ("ev/ebitda", "multiple"), 1):
                d.chart(f"{title}: {name}", fig)
        elif k == "dcf":
            d.metrics(title, res.metrics[:12], res.currency)
            for t in _pick(res, ("projection", "free cash"), 1, "table"):
                d.table(f"{title}: projections", t, max_rows=14)
            for t in _pick(res, ("sensitivity",), 1, "table"):
                d.table(f"{title}: sensitivity", t, max_rows=12)
        elif k == "lbo":
            d.metrics(title, res.metrics[:8], res.currency)
            for t in _pick(res, ("sensitivity", "returns"), 1, "table"):
                d.table(f"{title}: returns", t, max_rows=12)
        elif k == "football":
            for name, fig in _pick(res, ("football",)):
                d.chart(title, fig, "Value per share by method; the dashed line is the current share price")
            for t in res.tables[:1]:
                d.table(f"{title}: ranges", t)
        elif k == "risk":
            d.metrics(title, res.metrics, res.currency)
            for name, fig in _pick(res, ("drawdown",)):
                d.chart(f"{title}: drawdown", fig)
    caveats = section_warnings(results)
    if caveats:
        d.bullets("Caveats", caveats[:8], "Data and model warnings raised while building this book")
    d.bullets("Disclaimer", ["For educational and analytical use only. Not investment advice.",
                             "Figures come from Yahoo Finance (may be delayed or incomplete) and from the assumptions shown; check them before use.",
                             "Prepared with Bonrein IB Suite."])
    return d.save()


def section_warnings(results: dict[str, Result]) -> list[str]:
    out = []
    for k, res in results.items():
        for w in res.warnings:
            line = f"{SECTIONS[k]}: {w}"
            if line not in out:
                out.append(line)
    return out


def build_workbook(results: dict[str, Result]) -> bytes:
    """Every section's tables in one workbook, one sheet per table, prefixed with the section."""
    from openpyxl import Workbook
    out = Workbook()
    out.remove(out.active)
    used: set[str] = set()
    for k, res in results.items():
        wb = load_workbook(io.BytesIO(res.to_excel()))
        for ws in wb.worksheets:
            name = f"{k[:6]}-{ws.title}"[:31]
            i = 2
            while name in used:
                name = f"{k[:5]}{i}-{ws.title}"[:31]
                i += 1
            used.add(name)
            new = out.create_sheet(name)
            for row in ws.iter_rows():
                for c in row:
                    nc = new.cell(row=c.row, column=c.column, value=c.value)
                    if c.has_style:
                        nc.font, nc.fill, nc.number_format, nc.alignment, nc.border = c.font.copy(), c.fill.copy(), c.number_format, c.alignment.copy(), c.border.copy()
            for col, dim in ws.column_dimensions.items():
                new.column_dimensions[col].width = dim.width
    buf = io.BytesIO()
    out.save(buf)
    return buf.getvalue()


def run_pitchbook(x: dict) -> Result:
    t = x["ticker"]
    chosen = [k for k in SECTIONS if x.get(f"sec_{k}", k in DEFAULT_ON)]
    if not chosen:
        raise ValueError("Tick at least one section.")
    s = data.snapshot(t)
    results, errors = gather(t, chosen)
    r = Result(f"{s.get('name') or t} ({t}) · Pitch book", currency=s.get("currency", "USD"), disclaimer=True)
    r.warnings += errors + section_warnings(results)
    tpl = None
    if x.get("template"):
        from .api import upload_path
        tpl = str(upload_path(x["template"]))
    r.data["pptx"] = build_deck(t, results, s, x.get("banker") or "", tpl)
    first, rest = (list(results.values())[0], list(results.values())[1:]) if results else (r, [])
    r.data["pdf"] = result_to_pdf(first, rest)
    r.excel = build_workbook(results) if results else None
    from pptx import Presentation
    n = len(Presentation(io.BytesIO(r.data["pptx"])).slides)
    r.metric("Sections", len(results), "int")
    r.metric("Slides", n, "int", tone="gold")
    for k, res in results.items():
        for m in res.metrics[:2]:
            r.metrics.append({**m, "label": f"{SECTIONS[k].split(' (')[0]}: {m['label']}"})
    r.tables.append(Table("Contents", pd.DataFrame({"Section": [SECTIONS[k] for k in results],
                                                    "Charts": [len(v.charts) for v in results.values()],
                                                    "Tables": [len(v.tables) for v in results.values()]})))
    if "football" in results:
        r.charts += results["football"].charts[:1]
    r.notes.append("Use the PowerPoint, PDF or Excel buttons to download the pitch book. Each tool's own page lets you change assumptions first; "
                   "the book uses each tool's defaults plus live data.")
    return r


register(Tool(
    id="pitchbook", name="Pitch book generator", group="Deals", icon="▤", order=52,
    desc="One click: a branded PowerPoint deck (overview, financials, comps, precedents, DCF, LBO, football field, risk), the same as a PDF, and all tables in one Excel workbook.",
    fields=[
        Field("ticker", "Company", "ticker", "AAPL"),
        Field("banker", "Prepared by", "text", "", help="Shown on the title slide."),
        *[Field(f"sec_{k}", v, "bool", k in DEFAULT_ON, group="Sections") for k, v in SECTIONS.items()],
        Field("template", "PowerPoint template (optional)", "file", None, group="Template", help="Upload a .pptx to use its slide size and theme.", accept=".pptx"),
    ],
    run=run_pitchbook, autorun=False, exports=("pptx", "pdf", "xlsx"),
))
