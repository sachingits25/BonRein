"""The tool contract every Bonrein IB tool follows.

A tool declares its inputs (`Field`) and a `run(inputs) -> Result`. The web page draws the form from the fields and
draws the result generically, and the same `Result` exports to Excel, PDF and PowerPoint.
"""
from __future__ import annotations

import io
import math
from dataclasses import dataclass, field
from typing import Any, Callable

import numpy as np
import pandas as pd

DISCLAIMER = "For educational and analytical use only. Not investment advice."


@dataclass
class Field:
    """One input of a tool.

    type: number | percent | int | text | ticker | tickers | select | bool | date | file | grid | textarea
    percent fields are stored as decimals (0.08 = 8%) and shown as percentages.
    grid fields take a list of row dicts with the given columns (each column: {name, label, type}).
    """
    name: str
    label: str
    type: str = "number"
    default: Any = None
    help: str = ""
    options: list | None = None
    columns: list[dict] | None = None
    group: str = ""
    step: float | None = None
    accept: str | None = None  # file fields: allowed extensions, e.g. ".pptx"
    persist: bool | None = None  # False: don't remember this input in the browser (e.g. grids loaded from the database)

    def to_json(self) -> dict:
        d = {k: v for k, v in self.__dict__.items() if v is not None and v != ""}
        if callable(self.options):  # options read from saved data each time the page loads
            try:
                d["options"] = list(self.options())
            except Exception:
                d["options"] = []
        return d


@dataclass
class Table:
    """A table to show and export. fmt maps column -> money | price | pct | x | num | int | text | date."""
    name: str
    df: pd.DataFrame
    fmt: dict[str, str] = field(default_factory=dict)
    currency: str = "USD"
    note: str = ""
    heat: bool = False  # colour cells by value (sensitivity tables)
    highlight: Any = None  # (row label, column label) of the base case
    row_fmt: dict[str, str] = field(default_factory=dict)  # first-column label -> format, overrides fmt for that row

    def to_json(self) -> dict:
        df = self.df.copy()
        if not isinstance(df.index, pd.RangeIndex) or df.index.name:
            df = df.reset_index()
        df.columns = [str(c) for c in df.columns]
        return {"name": self.name, "columns": list(df.columns), "rows": [[jsonable(v) for v in r] for r in df.itertuples(index=False)],
                "fmt": self.fmt, "currency": self.currency, "note": self.note, "heat": self.heat,
                "highlight": [str(h) for h in self.highlight] if self.highlight else None, "row_fmt": self.row_fmt}


@dataclass
class Result:
    """Everything a tool produces."""
    title: str
    metrics: list[dict] = field(default_factory=list)  # {label, value, fmt, sub, tone, help}
    tables: list[Table] = field(default_factory=list)
    charts: list[tuple[str, Any]] = field(default_factory=list)  # (name, plotly Figure)
    notes: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    blocks: list[dict] = field(default_factory=list)  # special views: kanban, checklist, cards, text
    currency: str = "USD"
    disclaimer: bool = False
    excel: Callable[[], bytes] | None = None  # custom workbook (e.g. a DCF with live formulas)
    data: dict = field(default_factory=dict)  # raw numbers other tools reuse (football field, pitch book)
    refill: dict = field(default_factory=dict)  # input values to push back into the form (e.g. a grid saved to the database)

    def metric(self, label: str, value: Any, fmt: str = "num", sub: str = "", tone: str = "", help: str = "") -> None:
        self.metrics.append({"label": label, "value": jsonable(value), "fmt": fmt, "sub": sub, "tone": tone, "help": help})

    def to_json(self) -> dict:
        import plotly.io as pio
        import json
        return {
            "title": self.title, "metrics": self.metrics, "tables": [t.to_json() for t in self.tables],
            "charts": [{"name": n, "fig": json.loads(pio.to_json(f, validate=False))} for n, f in self.charts],
            "notes": self.notes, "warnings": self.warnings, "blocks": jsonable(self.blocks), "currency": self.currency,
            "disclaimer": DISCLAIMER if self.disclaimer else "", "refill": jsonable(self.refill),
        }

    def to_excel(self) -> bytes:
        if self.excel:
            return self.excel()
        from .export import tables_to_excel
        return tables_to_excel(self)


@dataclass
class Tool:
    id: str
    name: str
    group: str
    desc: str
    fields: list[Field]
    run: Callable[[dict], Result]
    prefill: Callable[[dict], dict] | None = None
    icon: str = ""
    order: int = 100
    autorun: bool = True  # run as soon as the tool opens
    exports: tuple = ("xlsx", "pdf", "pptx")

    def to_json(self) -> dict:
        return {"id": self.id, "name": self.name, "group": self.group, "desc": self.desc, "icon": self.icon,
                "fields": [f.to_json() for f in self.fields], "prefill": self.prefill is not None,
                "autorun": self.autorun, "exports": list(self.exports)}

    def inputs(self, given: dict) -> dict:
        """Fill missing inputs with defaults and coerce numbers, so a tool never sees a blank."""
        out = {}
        for f in self.fields:
            v = given.get(f.name, f.default)
            if f.type in ("number", "percent"):
                v = to_float(v, f.default)
            elif f.type == "int":
                fv = to_float(v, f.default)
                v = int(fv) if fv is not None else None
            elif f.type == "bool":
                v = v in (True, "true", "1", 1, "on", "yes")
            elif f.type == "ticker":
                v = (str(v or f.default or "")).strip().upper()
            elif f.type == "tickers":
                if isinstance(v, str):
                    v = [s.strip().upper() for s in v.replace(";", ",").replace("\n", ",").split(",") if s.strip()]
                v = list(v or [])
            elif f.type == "grid":
                v = list(v) if v is not None else None  # None = not sent (database-backed grids keep their rows)
            out[f.name] = v
        for k, v in given.items():  # pass through extras (e.g. ids)
            out.setdefault(k, v)
        return out


REGISTRY: dict[str, Tool] = {}


def register(tool: Tool) -> Tool:
    REGISTRY[tool.id] = tool
    return tool


def run_with_prefill(tool_id: str, ticker: str | None = None, extra: dict | None = None) -> Result:
    """Run a tool the way its page does: defaults, then live-data prefill for the ticker, then `extra` overrides.
    Used by the football field, pitch book, analyst note and report scheduler."""
    t = REGISTRY[tool_id]
    fixed = {**({"ticker": ticker} if ticker else {}), **(extra or {})}
    x = t.inputs(fixed)
    if t.prefill:
        pre = {k: v for k, v in (t.prefill(x) or {}).items() if not k.startswith("_")}
        x = t.inputs({**x, **pre, **fixed})
    return t.run(x)


# ------------------------------------------------------------------ helpers
def to_float(v: Any, default: Any = None) -> float | None:
    """Parse numbers typed by people: '1,234', '₹ 5', '12%', '(300)' -> -300. Blank -> default."""
    if v is None:
        return default
    if isinstance(v, bool):
        return float(v)
    if isinstance(v, (int, float, np.integer, np.floating)):
        return default if (isinstance(v, float) and math.isnan(v)) else float(v)
    s = str(v).strip().replace(",", "").replace("₹", "").replace("$", "").replace(" ", "")
    if not s or s.upper() in ("N/A", "NA", "NONE", "-", "–", "NAN"):
        return default
    neg = s.startswith("(") and s.endswith(")")
    s = s.strip("()")
    pct = s.endswith("%")
    s = s.rstrip("%")
    try:
        x = float(s)
    except ValueError:
        return default
    x = -x if neg else x
    return x / 100 if pct else x


def jsonable(x: Any) -> Any:
    """Make numpy/pandas values JSON-safe (NaN/inf -> None)."""
    if isinstance(x, dict):
        return {str(k): jsonable(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [jsonable(v) for v in x]
    if isinstance(x, (np.bool_,)):
        return bool(x)
    if isinstance(x, (np.integer,)):
        return int(x)
    if isinstance(x, (float, np.floating)):
        return None if (math.isnan(x) or math.isinf(x)) else float(x)
    if isinstance(x, (pd.Timestamp,)):
        return None if pd.isna(x) else x.strftime("%Y-%m-%d")
    if x is pd.NaT:
        return None
    if hasattr(x, "isoformat") and not isinstance(x, str):
        return x.isoformat()
    return x


def safe_div(a: Any, b: Any) -> float | None:
    """a / b, or None when either is missing or b is zero."""
    try:
        if a is None or b is None:
            return None
        a, b = float(a), float(b)
        if math.isnan(a) or math.isnan(b) or b == 0:
            return None
        return a / b
    except (TypeError, ValueError):
        return None


def bytes_io() -> io.BytesIO:
    return io.BytesIO()
