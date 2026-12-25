"""Turn any Result into files: a formatted Excel workbook, a PDF report, or PowerPoint slides.

Charts are redrawn with matplotlib from the plotly figure data (lines, bars, heatmaps, pies), so no browser or
kaleido install is needed on the server.
"""
from __future__ import annotations

import io
import math
import re
from datetime import date
from typing import Any, Iterable

import numpy as np
import pandas as pd

NAVY, GOLD, INK, GREY, LIGHT = "0B1F3A", "C9A227", "1A1A1A", "8A93A3", "EEF1F6"
PALETTE = ["#0B1F3A", "#C9A227", "#3D7DD8", "#2E9E6A", "#D9534F", "#8E6BBF", "#5BC0BE", "#E58E26"]


def _sheet_name(name: str, used: set) -> str:
    s = re.sub(r"[\[\]\*\?/\\:]", " ", name)[:31].strip() or "Sheet"
    base, k = s, 2
    while s.lower() in used:
        s = f"{base[:28]} {k}"
        k += 1
    used.add(s.lower())
    return s


def xl_text(v):
    """Text going into a spreadsheet cell never starts a formula. openpyxl stores any string beginning with '=' as a
    live formula, so a cell '=WEBSERVICE("http://..."&A1)' in an uploaded sheet came back out as one, and fired when the
    export was opened. Text starting with = + - @ (or tab / CR) gets a leading apostrophe, which Excel shows as text.
    Numbers, dates and the workbook's own formulas (written directly by dcf.py and comps.py) are untouched."""
    if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + v
    return v


def number_format(fmt: str, cur: str = "USD") -> str:
    from .fmt import symbol
    sym = symbol(cur).replace('"', "")
    return {
        "money": f'"{sym}"#,##0;[Red]-"{sym}"#,##0', "price": f'"{sym}"#,##0.00', "pct": "0.0%", "x": '0.0"x"',
        "num": "#,##0.00", "int": "#,##0", "num0": "#,##0", "date": "yyyy-mm-dd",
    }.get(fmt, "General")


def style_header(ws, row: int, ncols: int, col0: int = 1) -> None:
    from openpyxl.styles import Alignment, Font, PatternFill
    for c in range(col0, col0 + ncols):
        cell = ws.cell(row=row, column=c)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor=NAVY)
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)


def write_table(ws, table, start_row: int = 1) -> int:
    """Write one Table with a navy header row and number formats. Returns the next free row."""
    from openpyxl.styles import Font, PatternFill
    df = table.df.copy()
    if not isinstance(df.index, pd.RangeIndex) or df.index.name:
        df = df.reset_index()
    r = start_row
    ws.cell(row=r, column=1, value=xl_text(table.name)).font = Font(bold=True, size=12, color=NAVY)
    r += 1
    if table.note:
        ws.cell(row=r, column=1, value=xl_text(table.note)).font = Font(italic=True, color=GREY)
        r += 1
    for j, c in enumerate(df.columns, 1):
        ws.cell(row=r, column=j, value=xl_text(str(c)))
    style_header(ws, r, len(df.columns))
    r += 1
    for row in df.itertuples(index=False):
        for j, v in enumerate(row, 1):
            col = str(df.columns[j - 1])
            if isinstance(v, (np.floating, float)) and (math.isnan(v) or math.isinf(v)):
                v = None
            elif isinstance(v, np.generic):
                v = v.item()
            elif isinstance(v, pd.Timestamp):
                v = v.to_pydatetime()
            elif isinstance(v, (list, dict)):
                v = str(v)
            cell = ws.cell(row=r, column=j, value=xl_text(v))
            f = table.row_fmt.get(str(row[0])) if j > 1 and table.row_fmt else None
            f = f or table.fmt.get(col) or table.fmt.get("*")
            if f and isinstance(v, (int, float)) and not isinstance(v, bool):
                cell.number_format = number_format(f, table.currency)
        if r % 2 == 0:
            for j in range(1, len(df.columns) + 1):
                ws.cell(row=r, column=j).fill = PatternFill("solid", fgColor=LIGHT)
        r += 1
    for j, c in enumerate(df.columns, 1):
        width = max([len(str(c))] + [len(f"{x:,.2f}") if isinstance(x, (int, float)) and not pd.isna(x) else len(str(x)) for x in df.iloc[:200, j - 1]])
        ws.column_dimensions[ws.cell(row=1, column=j).column_letter].width = min(max(10, width + 2), 60)
    return r + 1


def tables_to_excel(result, only: str | None = None) -> bytes:
    """One sheet per table (plus a summary sheet with the metric tiles and notes)."""
    from openpyxl import Workbook
    from openpyxl.styles import Font
    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    ws["A1"] = xl_text(result.title)
    ws["A1"].font = Font(bold=True, size=14, color=NAVY)
    ws["A2"] = f"Bonrein IB Suite · generated {date.today().isoformat()}"
    ws["A2"].font = Font(color=GREY)
    r = 4
    for m in result.metrics:
        ws.cell(row=r, column=1, value=xl_text(m["label"])).font = Font(bold=True)
        cell = ws.cell(row=r, column=2, value=xl_text(m["value"]))
        if isinstance(m["value"], (int, float)):
            cell.number_format = number_format(m.get("fmt", "num"), result.currency)
        if m.get("sub"):
            ws.cell(row=r, column=3, value=xl_text(m["sub"])).font = Font(color=GREY)
        r += 1
    for n in result.notes + result.warnings:
        r += 1
        ws.cell(row=r, column=1, value=xl_text(n))
    if result.disclaimer:
        ws.cell(row=r + 2, column=1, value="For educational and analytical use only. Not investment advice.").font = Font(italic=True, color=GREY)
    ws.column_dimensions["A"].width = 34
    ws.column_dimensions["B"].width = 20
    used = {"summary"}
    for t in result.tables:
        if only and t.name != only:
            continue
        write_table(wb.create_sheet(_sheet_name(t.name, used)), t)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ------------------------------------------------------------------ plotly -> matplotlib PNG
def _arr(v: Any) -> list:
    if v is None:
        return []
    if isinstance(v, dict) and "bdata" in v:  # plotly's binary array encoding
        import base64
        return list(np.frombuffer(base64.b64decode(v["bdata"]), dtype=np.dtype(v["dtype"])))
    return list(v)


def _dates(x: list) -> list:
    if x and isinstance(x[0], str) and re.match(r"\d{4}-\d{2}-\d{2}", x[0]):
        return list(pd.to_datetime(x))
    return x


def fig_to_png(fig, width: float = 10, height: float = 5.2, dpi: int = 150) -> bytes | None:
    """Redraw a plotly figure with matplotlib. Supports scatter/line (with fills), bar (h/v, base, stacked),
    heatmap, pie, candlestick (as a close line) and simple line shapes. Returns PNG bytes, or None if empty."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    d = fig.to_plotly_json() if hasattr(fig, "to_plotly_json") else fig
    data, lay = d.get("data", []), d.get("layout", {})
    if not data:
        return None
    pies = [t for t in data if t.get("type") == "pie"]
    figm, ax = plt.subplots(figsize=(width, height), dpi=dpi)
    plt.rcParams.update({"font.size": 9})
    k = 0
    if pies:
        p = pies[0]
        ax.pie(_arr(p.get("values")), labels=_arr(p.get("labels")), autopct="%1.0f%%", colors=PALETTE * 4,
               wedgeprops={"width": 0.45} if p.get("hole") else None, textprops={"fontsize": 8})
        ax.axis("equal")
    for t in data:
        typ = t.get("type", "scatter")
        col = (t.get("line") or {}).get("color") or (t.get("marker") or {}).get("color")
        col = col if isinstance(col, str) and not col.startswith("rgba(0,0,0,0") else PALETTE[k % len(PALETTE)]
        name = t.get("name")
        try:
            if typ in ("scatter", "scattergl"):
                x, y = _dates(_arr(t.get("x"))), _arr(t.get("y"))
                if not y:
                    continue
                x = x or list(range(len(y)))
                mode = t.get("mode", "lines")
                if t.get("fill") in ("tonexty", "toself") and k > 0:
                    prev = ax.lines[-1] if ax.lines else None
                    if prev is not None and len(prev.get_ydata()) == len(y):
                        ax.fill_between(x, prev.get_ydata(), y, color=col if "rgba" not in str(col) else PALETTE[2], alpha=0.18, linewidth=0)
                        if (t.get("line") or {}).get("width", 1) == 0:
                            k += 1
                            continue
                if "lines" in mode:
                    ax.plot(x, y, color=col, label=name, linewidth=(t.get("line") or {}).get("width", 1.6) or 0.01,
                            linestyle="--" if (t.get("line") or {}).get("dash") in ("dash", "dot") else "-")
                if "markers" in mode:
                    ax.scatter(x, y, color=col, s=14, label=name if "lines" not in mode else None)
            elif typ == "bar":
                x, y = _dates(_arr(t.get("x"))), _arr(t.get("y"))
                base = t.get("base")
                if t.get("orientation") == "h":
                    ax.barh([str(v) for v in y], x, left=_arr(base) if isinstance(base, (list, dict)) else base, color=col, label=name)
                else:
                    ax.bar([str(v) for v in x] if not (x and isinstance(x[0], pd.Timestamp)) else x, y, color=col, label=name, alpha=0.9)
            elif typ == "candlestick":
                x, y = _dates(_arr(t.get("x"))), _arr(t.get("close"))
                ax.plot(x, y, color=PALETTE[0], label=name or "Close", linewidth=1.2)
            elif typ == "heatmap":
                z = np.array([_arr(r) for r in t.get("z")], dtype=float)
                im = ax.imshow(z, cmap="RdYlGn", aspect="auto")
                xs, ys = _arr(t.get("x")), _arr(t.get("y"))
                ax.set_xticks(range(len(xs)), [str(v) for v in xs], rotation=45, ha="right", fontsize=7)
                ax.set_yticks(range(len(ys)), [str(v) for v in ys], fontsize=7)
                if z.size <= 120:
                    for i in range(z.shape[0]):
                        for j in range(z.shape[1]):
                            if not np.isnan(z[i, j]):
                                ax.text(j, i, f"{z[i, j]:.2f}" if abs(z[i, j]) < 100 else f"{z[i, j]:,.0f}", ha="center", va="center", fontsize=6)
                figm.colorbar(im, ax=ax, fraction=0.03)
        except Exception:
            pass
        k += 1
    for s in lay.get("shapes", []) or []:
        if s.get("type") == "line":
            if s.get("xref") == "x" and s.get("x0") == s.get("x1"):
                x0 = s["x0"]
                ax.axvline(pd.to_datetime(x0) if isinstance(x0, str) and re.match(r"\d{4}-", x0) else x0, color="#D9534F", linestyle="--", linewidth=1)
            elif s.get("yref") == "y" and s.get("y0") == s.get("y1"):
                ax.axhline(s["y0"], color="#D9534F", linestyle="--", linewidth=1)
    title = (lay.get("title") or {}).get("text") if isinstance(lay.get("title"), dict) else lay.get("title")
    if title:
        ax.set_title(re.sub("<[^>]+>", "", str(title)), fontsize=11, color="#" + NAVY, loc="left", fontweight="bold")
    for axis, setter in (("xaxis", ax.set_xlabel), ("yaxis", ax.set_ylabel)):
        tt = (lay.get(axis) or {}).get("title")
        tt = tt.get("text") if isinstance(tt, dict) else tt
        if tt:
            setter(str(tt))
    if not pies:
        ax.grid(alpha=0.25)
        for sp in ("top", "right"):
            ax.spines[sp].set_visible(False)
        if ax.get_legend_handles_labels()[1] and len(ax.get_legend_handles_labels()[1]) <= 12:
            ax.legend(fontsize=7, frameon=False)
    figm.tight_layout()
    buf = io.BytesIO()
    figm.savefig(buf, format="png")
    plt.close(figm)
    return buf.getvalue()


# ------------------------------------------------------------------ text formatting for PDF / PPT tables
def fmt_value(v: Any, f: str, cur: str = "USD") -> str:
    from .fmt import money, mult, pct
    if v is None or (isinstance(v, float) and (math.isnan(v) or math.isinf(v))):
        return "N/A"
    if isinstance(v, str):
        return v
    if isinstance(v, pd.Timestamp):
        return v.strftime("%Y-%m-%d")
    try:
        v = float(v)
    except (TypeError, ValueError):
        return str(v)
    if f == "money":
        return money(v, cur)
    if f == "price":
        return ("₹" if cur == "INR" else "$") + f"{v:,.2f}"
    if f == "pct":
        return pct(v)
    if f == "x":
        return mult(v)
    if f in ("int", "num0"):
        return f"{v:,.0f}"
    return f"{v:,.2f}"


def table_rows(table, max_rows: int = 30, max_cols: int = 9) -> list[list[str]]:
    df = table.df
    if not isinstance(df.index, pd.RangeIndex) or df.index.name:
        df = df.reset_index()
    df = df.iloc[:max_rows, :max_cols]
    rows = [[str(c) for c in df.columns]]
    for r in df.itertuples(index=False):
        rf = table.row_fmt.get(str(r[0])) if table.row_fmt else None
        rows.append([fmt_value(v, (rf if j and rf else None) or table.fmt.get(str(c)) or table.fmt.get("*", "num"), table.currency)
                     for j, (v, c) in enumerate(zip(r, df.columns))])
    return rows


# ------------------------------------------------------------------ PDF
def result_to_pdf(result, results: Iterable | None = None) -> bytes:
    """A landscape A4 report: title, metric tiles, every chart, every table (first 30 rows), disclaimer.
    Pass several results to make one combined report."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.platypus import Image, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table as RLTable, TableStyle

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=1.4 * cm, rightMargin=1.4 * cm, topMargin=1.2 * cm, bottomMargin=1.2 * cm,
                            title=result.title, author="Bonrein IB Suite")
    font = _pdf_font()
    ss = getSampleStyleSheet()
    for st in ss.byName.values():
        if hasattr(st, "fontName"):
            st.fontName = font
    h1 = ss["Title"].clone("h1", textColor=colors.HexColor("#" + NAVY), alignment=0, fontSize=20)
    h2 = ss["Heading2"].clone("h2", textColor=colors.HexColor("#" + NAVY))
    body = ss["BodyText"].clone("b", fontSize=9, leading=12)
    small = ss["BodyText"].clone("s", fontSize=8, textColor=colors.HexColor("#" + GREY))
    story: list = []
    for n, res in enumerate([result] + list(results or [])):
        if n:
            story.append(PageBreak())
        story += [Paragraph(_esc(res.title), h1), Paragraph(f"Bonrein IB Suite · {date.today().isoformat()}", small), Spacer(1, 8)]
        if res.metrics:
            cells = [[Paragraph(f"<font size=7 color='#{GREY}'>{_esc(m['label'])}</font><br/><b>{_esc(fmt_value(m['value'], m.get('fmt', 'num'), res.currency))}</b>"
                                f"{'<br/><font size=7>' + _esc(m['sub']) + '</font>' if m.get('sub') else ''}", body) for m in res.metrics]]
            per = 5
            grid = [cells[0][i:i + per] + [""] * (per - len(cells[0][i:i + per])) for i in range(0, len(cells[0]), per)]
            t = RLTable(grid, colWidths=[(doc.width) / per] * per)
            t.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.4, colors.HexColor("#D0D5DD")), ("INNERGRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#D0D5DD")),
                                   ("VALIGN", (0, 0), (-1, -1), "TOP"), ("FONTNAME", (0, 0), (-1, -1), font)]))
            story += [t, Spacer(1, 8)]
        for txt in res.notes:
            story.append(Paragraph(_esc(txt), body))
        for txt in res.warnings:
            story.append(Paragraph("Note: " + _esc(txt), body))
        for name, fig in res.charts:
            png = fig_to_png(fig, 10.5, 4.6)
            if png:
                story += [Spacer(1, 6), Paragraph(_esc(name), h2), Image(io.BytesIO(png), width=24 * cm, height=10.5 * cm)]
        for tb in res.tables:
            rows = table_rows(tb)
            story += [Spacer(1, 6), Paragraph(_esc(tb.name), h2)]
            cst = ss["BodyText"].clone("c", fontSize=7, leading=8, fontName=font)
            hst = cst.clone("hc", textColor=colors.white)
            data = [[Paragraph(_esc(c), hst if i == 0 else cst) for c in r] for i, r in enumerate(rows)]
            t = RLTable(data, repeatRows=1)
            t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#" + NAVY)), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                                   ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#" + LIGHT)]),
                                   ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#D0D5DD"))]))
            story.append(t)
            if len(tb.df) > 30:
                story.append(Paragraph(f"First 30 of {len(tb.df)} rows; the Excel export has all of them.", small))
        story += [Spacer(1, 10), Paragraph("For educational and analytical use only. Not investment advice.", small)]
    doc.build(story)
    return buf.getvalue()


def _esc(s: Any) -> str:
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


_FONT = {}


def _pdf_font() -> str:
    """Use a TrueType font that has the ₹ sign when one is installed (Windows: Nirmala UI / Segoe UI / Arial)."""
    if "name" in _FONT:
        return _FONT["name"]
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    import os
    for path in (r"C:\Windows\Fonts\segoeui.ttf", r"C:\Windows\Fonts\Nirmala.ttc", r"C:\Windows\Fonts\arial.ttf",
                 "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/Library/Fonts/Arial Unicode.ttf"):
        if os.path.exists(path) and path.endswith(".ttf"):
            try:
                pdfmetrics.registerFont(TTFont("BonreinSans", path))
                from reportlab.lib.fonts import addMapping
                addMapping("BonreinSans", 0, 0, "BonreinSans")
                addMapping("BonreinSans", 1, 0, "BonreinSans")
                addMapping("BonreinSans", 0, 1, "BonreinSans")
                addMapping("BonreinSans", 1, 1, "BonreinSans")
                _FONT["name"] = "BonreinSans"
                return "BonreinSans"
            except Exception:
                continue
    _FONT["name"] = "Helvetica"
    return "Helvetica"




# ------------------------------------------------------------------ PowerPoint
class Deck:
    """A small python-pptx helper with the Bonrein navy / white / gold theme (16:9)."""

    def __init__(self, template: str | None = None):
        from pptx import Presentation
        from pptx.util import Inches
        self.prs = Presentation(template) if template else Presentation()
        if not template:
            self.prs.slide_width, self.prs.slide_height = Inches(13.333), Inches(7.5)
        self.n = 0

    def _blank(self):
        lays = self.prs.slide_layouts
        for lay in lays:
            if lay.name.lower() == "blank":
                return lay
        return lays[6] if len(lays) > 6 else min(lays, key=lambda l: len(l.placeholders))

    def _base(self, title: str, subtitle: str = ""):
        from pptx.dml.color import RGBColor
        from pptx.enum.shapes import MSO_SHAPE
        from pptx.util import Inches, Pt
        s = self.prs.slides.add_slide(self._blank())
        self.n += 1
        bar = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, self.prs.slide_width, Inches(0.95))
        bar.fill.solid()
        bar.fill.fore_color.rgb = RGBColor.from_string(NAVY)
        bar.line.fill.background()
        gold = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, Inches(0.95), self.prs.slide_width, Inches(0.05))
        gold.fill.solid()
        gold.fill.fore_color.rgb = RGBColor.from_string(GOLD)
        gold.line.fill.background()
        tb = s.shapes.add_textbox(Inches(0.5), Inches(0.15), Inches(11.5), Inches(0.7)).text_frame
        tb.text = title
        p = tb.paragraphs[0]
        p.font.size, p.font.bold, p.font.color.rgb = Pt(24), True, RGBColor(255, 255, 255)
        if subtitle:
            st = s.shapes.add_textbox(Inches(0.5), Inches(1.05), Inches(12), Inches(0.4)).text_frame
            st.text = subtitle
            st.paragraphs[0].font.size, st.paragraphs[0].font.color.rgb = Pt(12), RGBColor.from_string(GREY)
        ft = s.shapes.add_textbox(Inches(0.5), Inches(7.05), Inches(12.3), Inches(0.3)).text_frame
        ft.text = f"Bonrein · For educational and analytical use only. Not investment advice.   {self.n}"
        ft.paragraphs[0].font.size, ft.paragraphs[0].font.color.rgb = Pt(9), RGBColor.from_string(GREY)
        return s

    def title_slide(self, title: str, subtitle: str = "", date_text: str = "") -> None:
        from pptx.dml.color import RGBColor
        from pptx.enum.shapes import MSO_SHAPE
        from pptx.util import Inches, Pt
        s = self.prs.slides.add_slide(self._blank())
        self.n += 1
        bg = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, self.prs.slide_width, self.prs.slide_height)
        bg.fill.solid()
        bg.fill.fore_color.rgb = RGBColor.from_string(NAVY)
        bg.line.fill.background()
        ln = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.8), Inches(3.55), Inches(2.5), Inches(0.06))
        ln.fill.solid()
        ln.fill.fore_color.rgb = RGBColor.from_string(GOLD)
        ln.line.fill.background()
        for top, text, size, color, bold in ((1.0, "BONREIN", 16, GOLD, True), (2.2, title, 40, "FFFFFF", True),
                                             (3.8, subtitle, 18, "D0D5DD", False), (6.3, date_text or date.today().strftime("%B %Y"), 12, "D0D5DD", False)):
            tf = s.shapes.add_textbox(Inches(0.8), Inches(top), Inches(11.5), Inches(1.2)).text_frame
            tf.word_wrap = True
            tf.text = text
            p = tf.paragraphs[0]
            p.font.size, p.font.bold, p.font.color.rgb = Pt(size), bold, RGBColor.from_string(color)

    def bullets(self, title: str, items: list[str], subtitle: str = "") -> None:
        from pptx.util import Inches, Pt
        s = self._base(title, subtitle)
        tf = s.shapes.add_textbox(Inches(0.7), Inches(1.6), Inches(12), Inches(5.2)).text_frame
        tf.word_wrap = True
        for i, it in enumerate(items):
            p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
            p.text = "▪  " + it
            p.font.size = Pt(16)
            p.space_after = Pt(10)

    def metrics(self, title: str, metrics: list[dict], cur: str = "USD", subtitle: str = "") -> None:
        from pptx.dml.color import RGBColor
        from pptx.util import Inches, Pt
        s = self._base(title, subtitle)
        per_row, w, h = 4, 2.95, 1.25
        for i, m in enumerate(metrics[:16]):
            x, y = 0.6 + (i % per_row) * (w + 0.12), 1.6 + (i // per_row) * (h + 0.12)
            box = s.shapes.add_shape(1, Inches(x), Inches(y), Inches(w), Inches(h))
            box.fill.solid()
            box.fill.fore_color.rgb = RGBColor.from_string(LIGHT)
            box.line.color.rgb = RGBColor.from_string("D0D5DD")
            tf = box.text_frame
            tf.text = m["label"]
            tf.paragraphs[0].font.size, tf.paragraphs[0].font.color.rgb = Pt(11), RGBColor.from_string(GREY)
            p = tf.add_paragraph()
            p.text = fmt_value(m["value"], m.get("fmt", "num"), cur)
            p.font.size, p.font.bold, p.font.color.rgb = Pt(22), True, RGBColor.from_string(NAVY)

    def chart(self, title: str, fig, subtitle: str = "", png: bytes | None = None) -> None:
        from pptx.util import Inches
        png = png or fig_to_png(fig, 12, 5.3)
        if not png:
            return
        s = self._base(title, subtitle)
        s.shapes.add_picture(io.BytesIO(png), Inches(0.6), Inches(1.5), width=Inches(12.1))

    def table(self, title: str, table, subtitle: str = "", max_rows: int = 14, max_cols: int = 9) -> None:
        from pptx.dml.color import RGBColor
        from pptx.util import Inches, Pt
        rows = table_rows(table, max_rows, max_cols)
        s = self._base(title, subtitle or table.note)
        nr, nc = len(rows), len(rows[0])
        shape = s.shapes.add_table(nr, nc, Inches(0.5), Inches(1.55), Inches(12.3), Inches(0.36 * nr))
        for i, r in enumerate(rows):
            for j, v in enumerate(r):
                c = shape.table.cell(i, j)
                c.text = v
                para = c.text_frame.paragraphs[0]
                para.font.size = Pt(10 if nc <= 7 else 9)
                if i == 0:
                    c.fill.solid()
                    c.fill.fore_color.rgb = RGBColor.from_string(NAVY)
                    para.font.color.rgb, para.font.bold = RGBColor(255, 255, 255), True
                else:
                    c.fill.solid()
                    c.fill.fore_color.rgb = RGBColor.from_string(LIGHT if i % 2 else "FFFFFF")

    def save(self) -> bytes:
        buf = io.BytesIO()
        self.prs.save(buf)
        return buf.getvalue()


def result_to_pptx(result) -> bytes:
    d = Deck()
    d.title_slide(result.title, "Bonrein IB Suite")
    if result.metrics:
        d.metrics("Key figures", result.metrics, result.currency)
    for name, fig in result.charts:
        d.chart(name, fig)
    for t in result.tables:
        d.table(t.name, t)
    if result.notes:
        d.bullets("Notes", result.notes[:8])
    return d.save()
