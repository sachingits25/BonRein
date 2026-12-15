"""Plotly chart builders with one consistent Bonrein palette. The page restyles fonts and grid for light/dark."""
from __future__ import annotations

from typing import Sequence

import numpy as np
import pandas as pd
import plotly.graph_objects as go

NAVY, GOLD, BLUE, GREEN, RED, PURPLE, TEAL, ORANGE = "#1F3B66", "#C9A227", "#3D7DD8", "#2E9E6A", "#D9534F", "#8E6BBF", "#5BC0BE", "#E58E26"
PALETTE = [BLUE, GOLD, GREEN, RED, PURPLE, TEAL, ORANGE, "#7F8C8D", "#B5651D", "#E377C2"]


def base(fig: go.Figure, title: str = "", height: int = 420, ytitle: str = "", xtitle: str = "", legend: bool = True) -> go.Figure:
    fig.update_layout(
        title={"text": title, "x": 0.01, "font": {"size": 15}}, height=height, colorway=PALETTE,
        margin={"l": 60, "r": 20, "t": 50 if title else 20, "b": 45}, hovermode="x unified" if legend else "closest",
        showlegend=legend, legend={"orientation": "h", "y": -0.15},
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        xaxis={"title": xtitle, "gridcolor": "rgba(128,128,128,0.15)"}, yaxis={"title": ytitle, "gridcolor": "rgba(128,128,128,0.15)"},
    )
    return fig


def line(df: pd.DataFrame | pd.Series, title: str = "", ytitle: str = "", height: int = 420, pct_axis: bool = False) -> go.Figure:
    """One line per column, x = index."""
    if isinstance(df, pd.Series):
        df = df.to_frame(df.name or "value")
    fig = go.Figure()
    for c in df.columns:
        s = df[c].dropna()
        fig.add_trace(go.Scatter(x=s.index, y=s.values, name=str(c), mode="lines"))
    base(fig, title, height, ytitle)
    if pct_axis:
        fig.update_yaxes(tickformat=".1~%")
    return fig


def bars(x: Sequence, ys: dict[str, Sequence], title: str = "", ytitle: str = "", height: int = 400, horizontal: bool = False,
         stacked: bool = False, pct_axis: bool = False) -> go.Figure:
    fig = go.Figure()
    for name, y in ys.items():
        if horizontal:
            fig.add_trace(go.Bar(y=list(map(str, x)), x=list(y), name=name, orientation="h"))
        else:
            fig.add_trace(go.Bar(x=list(map(str, x)), y=list(y), name=name))
    base(fig, title, height, ytitle, legend=len(ys) > 1)
    fig.update_layout(barmode="stack" if stacked else "group", hovermode="closest")
    if pct_axis:
        (fig.update_xaxes if horizontal else fig.update_yaxes)(tickformat=".1~%")
    return fig


def heatmap(df: pd.DataFrame, title: str = "", fmt: str = ".2f", height: int = 420, center: float | None = None,
            colorscale: str = "RdYlGn", xtitle: str = "", ytitle: str = "") -> go.Figure:
    z = df.to_numpy(dtype=float)
    text = [[("" if np.isnan(v) else format(v, fmt)) for v in row] for row in z]
    fig = go.Figure(go.Heatmap(z=z, x=[str(c) for c in df.columns], y=[str(i) for i in df.index], text=text, texttemplate="%{text}",
                               colorscale=colorscale, zmid=center, hoverongaps=False, showscale=False))
    base(fig, title, height, ytitle, xtitle, legend=False)
    fig.update_yaxes(autorange="reversed")
    return fig


def candles(px: pd.DataFrame, title: str = "", mas: Sequence[int] = (50, 200), height: int = 480, volume: bool = True) -> go.Figure:
    """Candlestick (or a line when there are too many days) with moving averages and volume on a second axis."""
    from plotly.subplots import make_subplots
    fig = make_subplots(rows=2 if volume else 1, cols=1, shared_xaxes=True, row_heights=[0.78, 0.22] if volume else [1], vertical_spacing=0.03)
    if len(px) <= 400:
        fig.add_trace(go.Candlestick(x=px.index, open=px["Open"], high=px["High"], low=px["Low"], close=px["Close"], name="Price",
                                     increasing_line_color=GREEN, decreasing_line_color=RED), row=1, col=1)
    else:
        fig.add_trace(go.Scatter(x=px.index, y=px["Close"], name="Close", line={"color": BLUE, "width": 1.5}), row=1, col=1)
    for i, n in enumerate(mas):
        if len(px) > n:
            fig.add_trace(go.Scatter(x=px.index, y=px["Close"].rolling(n).mean(), name=f"{n}-day avg",
                                     line={"width": 1.2, "color": [GOLD, PURPLE, TEAL][i % 3]}), row=1, col=1)
    if volume and "Volume" in px:
        fig.add_trace(go.Bar(x=px.index, y=px["Volume"], name="Volume", marker_color="rgba(128,128,128,0.45)"), row=2, col=1)
    base(fig, title, height)
    fig.update_layout(xaxis_rangeslider_visible=False)
    return fig


def pie(labels: Sequence, values: Sequence, title: str = "", hole: float = 0.45, height: int = 380) -> go.Figure:
    fig = go.Figure(go.Pie(labels=list(map(str, labels)), values=list(values), hole=hole, sort=False))
    return base(fig, title, height, legend=True)


def ranges(rows: list[dict], title: str = "", current: float | None = None, height: int | None = None, xtitle: str = "") -> go.Figure:
    """Horizontal floating bars low..high per row (football field). rows: {label, low, high, mid?}."""
    rows = [r for r in rows if r.get("low") is not None and r.get("high") is not None]
    fig = go.Figure()
    labels = [r["label"] for r in rows][::-1]
    lows = [min(r["low"], r["high"]) for r in rows][::-1]
    highs = [max(r["low"], r["high"]) for r in rows][::-1]
    fig.add_trace(go.Bar(y=labels, x=[h - lo for lo, h in zip(lows, highs)], base=lows, orientation="h", name="Range",
                         marker_color=[PALETTE[i % len(PALETTE)] for i in range(len(rows))][::-1],
                         text=[f"{lo:,.2f} – {h:,.2f}" for lo, h in zip(lows, highs)], textposition="inside", insidetextanchor="middle",
                         hovertemplate="%{y}: %{base:,.2f} to %{customdata:,.2f}<extra></extra>", customdata=highs))
    mids = [(r["label"], r["mid"]) for r in rows if r.get("mid") is not None]
    if mids:
        fig.add_trace(go.Scatter(y=[m[0] for m in mids], x=[m[1] for m in mids], mode="markers", name="Mid-point",
                                 marker={"symbol": "line-ns-open", "size": 18, "color": "#111", "line": {"width": 2}}))
    base(fig, title, height or 110 + 48 * len(rows), xtitle=xtitle, legend=False)
    if current is not None:
        fig.add_shape(type="line", xref="x", yref="paper", x0=current, x1=current, y0=0, y1=1, line={"color": RED, "dash": "dash", "width": 2})
        fig.add_annotation(x=current, y=1.02, yref="paper", text=f"Current {current:,.2f}", showarrow=False, font={"color": RED})
    return fig


def fan(dates, pcts: dict[str, np.ndarray], history: pd.Series | None = None, title: str = "", target: float | None = None) -> go.Figure:
    """Monte Carlo fan chart: shaded 5-95 band, 25-75 band, median line, plus recent history."""
    fig = go.Figure()
    if history is not None:
        fig.add_trace(go.Scatter(x=history.index, y=history.values, name="History", line={"color": NAVY, "width": 1.5}))
    for lo, hi, a in (("p5", "p95", 0.15), ("p25", "p75", 0.3)):
        if lo in pcts and hi in pcts:
            fig.add_trace(go.Scatter(x=dates, y=pcts[lo], line={"width": 0}, showlegend=False, hoverinfo="skip"))
            fig.add_trace(go.Scatter(x=dates, y=pcts[hi], fill="tonexty", fillcolor=f"rgba(61,125,216,{a})", line={"width": 0},
                                     name=f"{lo[1:]}th–{hi[1:]}th percentile"))
    if "p50" in pcts:
        fig.add_trace(go.Scatter(x=dates, y=pcts["p50"], name="Median", line={"color": GOLD, "width": 2}))
    if target:
        fig.add_shape(type="line", xref="paper", x0=0, x1=1, yref="y", y0=target, y1=target, line={"color": RED, "dash": "dot"})
    return base(fig, title, 460)
