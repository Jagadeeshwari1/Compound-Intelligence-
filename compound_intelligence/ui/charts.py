"""Plotly chart builders for the dashboards.

Colour rules (validated categorical palette, see the dataviz guidance):
* one series -> blue; a bar that needs attention -> orange, always named in the title or label
* shifts and mixers use fixed palette slots, so a colour always means the same thing
* delivery states use the reserved status colours, always next to their text label
* every chart has a hover tooltip, and every chart is followed by its data table
"""
from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go

from compound_intelligence.ui.components import (
    COLOR_CRITICAL,
    COLOR_GOOD,
    COLOR_WARNING,
    SERIES,
    style_figure,
)

BLUE, ORANGE = SERIES[0], SERIES[1]
NEUTRAL = "#9aa5b1"
REFERENCE = "#5b6876"
SHIFT_COLORS = {"A": SERIES[0], "B": SERIES[1], "C": SERIES[2], "Not recorded": NEUTRAL}
STATE_COLORS = {"Overdue": COLOR_CRITICAL, "At risk": COLOR_WARNING,
                "Delivered late": COLOR_WARNING, "Delivered on time": COLOR_GOOD,
                "In progress": BLUE, "Not started": NEUTRAL,
                "Delivered (no due date)": NEUTRAL, "Cancelled": NEUTRAL}


def _tonnes(kg: pd.Series) -> pd.Series:
    return kg.astype(float) / 1000


def _period_label(freq: str) -> str:
    return {"D": "Day", "W": "Week starting", "M": "Month"}[freq]


def plan_vs_actual(df: pd.DataFrame, freq: str, title: str) -> go.Figure:
    fig = go.Figure()
    fig.add_bar(x=df["period"], y=_tonnes(df["planned_kg"]), name="Ordered quantity due",
                marker_color=NEUTRAL,
                hovertemplate="%{x|%d %b %Y}<br>Ordered due: %{y:,.1f} t<extra></extra>")
    fig.add_bar(x=df["period"], y=_tonnes(df["actual_kg"]), name="Good output made",
                marker_color=BLUE,
                hovertemplate="%{x|%d %b %Y}<br>Good output: %{y:,.1f} t<extra></extra>")
    fig.update_layout(title=title, barmode="group", bargap=0.25, bargroupgap=0.08)
    fig.update_yaxes(title="tonnes")
    fig.update_xaxes(title=_period_label(freq))
    return style_figure(fig, 380)


def output_by_shift(df: pd.DataFrame, freq: str, title: str) -> go.Figure:
    fig = go.Figure()
    for shift in [s for s in SHIFT_COLORS if s in set(df["shift"])]:
        part = df[df["shift"] == shift]
        name = f"Shift {shift}" if shift != "Not recorded" else "Shift not recorded"
        fig.add_bar(x=part["period"], y=_tonnes(part["good_kg"]), name=name,
                    marker_color=SHIFT_COLORS[shift], customdata=part["batches"],
                    hovertemplate=f"%{{x|%d %b %Y}}<br>{name}: %{{y:,.1f}} t "
                                  "(%{customdata} batches)<extra></extra>")
    fig.update_layout(title=title, barmode="stack", bargap=0.3, legend_traceorder="normal")
    fig.update_yaxes(title="tonnes of good output")
    fig.update_xaxes(title=_period_label(freq))
    return style_figure(fig, 380)


def machine_bars(mc: pd.DataFrame, value: str, title: str, axis: str, fmt: str,
                 highlight: set[str] | None = None) -> go.Figure:
    data = mc.sort_values("machine_id", ascending=False)
    highlight = highlight or set()
    colors = [ORANGE if m in highlight else BLUE for m in data["machine_id"]]
    fig = go.Figure(go.Bar(
        x=data[value], y=data["machine_id"], orientation="h", marker_color=colors,
        text=[fmt.format(v) if pd.notna(v) else "no data" for v in data[value]],
        textposition="outside", cliponaxis=False,
        hovertemplate="%{y}: %{text}<extra></extra>"))
    top = data[value].max()
    fig.update_layout(title=title, bargap=0.35)
    fig.update_xaxes(title=axis, showgrid=True, gridcolor="#eef1f4",
                     range=[0, top * 1.2 if pd.notna(top) and top > 0 else 1])
    fig.update_yaxes(title=None)
    return style_figure(fig, 60 + 38 * len(data) + 60)


def cycle_histogram(cycles: pd.DataFrame, median: float, p90: float, title: str) -> go.Figure:
    fig = go.Figure(go.Histogram(
        x=cycles["cycle_min"], xbins=dict(size=2), marker_color=BLUE,
        hovertemplate="%{x} min: %{y} batches<extra></extra>"))
    for value, label, side in ((median, f"median {median:.0f} min", "top left"),
                               (p90, f"90% within {p90:.0f} min", "top right")):
        fig.add_vline(x=value, line_dash="dash", line_color=REFERENCE, line_width=1.5,
                      annotation_text=label, annotation_position=side,
                      annotation_font_color=REFERENCE)
    fig.update_layout(title=title, bargap=0.05)
    fig.update_xaxes(title="cycle time (minutes)")
    fig.update_yaxes(title="batches")
    return style_figure(fig, 360)


def cycle_box_by_machine(cycles: pd.DataFrame, title: str,
                         highlight: set[str] | None = None) -> go.Figure:
    highlight = highlight or set()
    fig = go.Figure()
    for m in sorted(cycles["machine_id"].unique()):
        part = cycles[cycles["machine_id"] == m]
        color = ORANGE if m in highlight else BLUE
        fig.add_box(y=part["cycle_min"], name=m, marker_color=color, line_color=color,
                    boxmean=True, customdata=part["batch_id"],
                    hovertemplate=f"{m}<br>%{{customdata}}: %{{y:.0f}} min<extra></extra>")
    fig.update_layout(title=title, showlegend=False)
    fig.update_yaxes(title="cycle time (minutes)")
    return style_figure(fig, 380)


def downtime_by_machine(mc: pd.DataFrame, title: str) -> go.Figure:
    data = mc.sort_values("machine_id", ascending=False)
    fig = go.Figure()
    fig.add_bar(x=data["planned_down_h"], y=data["machine_id"], orientation="h",
                name="Planned (maintenance, calibration)", marker_color=BLUE,
                hovertemplate="%{y} planned: %{x:.1f} h<extra></extra>")
    fig.add_bar(x=data["unplanned_down_h"], y=data["machine_id"], orientation="h",
                name="Unplanned (breakdowns, repairs)", marker_color=ORANGE,
                hovertemplate="%{y} unplanned: %{x:.1f} h<extra></extra>")
    fig.update_layout(title=title, barmode="stack", bargap=0.35, legend_traceorder="normal")
    fig.update_xaxes(title="hours down", showgrid=True, gridcolor="#eef1f4")
    return style_figure(fig, 60 + 38 * len(data) + 90)


def order_states(counts: pd.DataFrame, title: str) -> go.Figure:
    data = counts.iloc[::-1]
    fig = go.Figure(go.Bar(
        x=data["orders"], y=data["delivery_state"], orientation="h",
        marker_color=[STATE_COLORS.get(s, NEUTRAL) for s in data["delivery_state"]],
        text=data["orders"], textposition="outside", cliponaxis=False,
        hovertemplate="%{y}: %{x} orders<extra></extra>"))
    fig.update_layout(title=title, bargap=0.35)
    fig.update_xaxes(title="orders", showgrid=True, gridcolor="#eef1f4",
                     range=[0, max(1, data["orders"].max()) * 1.15])
    return style_figure(fig, 60 + 40 * len(data) + 60)


# ------------------------------------------------------------------------ predictions

INK = "#1d2733"
BAND = "rgba(154,165,177,0.18)"


def prediction_range(pred: float, low: float, high: float, actual: float | None,
                     lower: float | None, upper: float | None, unit: str,
                     title: str) -> go.Figure:
    """One batch: the estimate and its range, the actual result and the spec limits."""
    fig = go.Figure()
    xs = [v for v in (low, high, actual, lower, upper) if v is not None and pd.notna(v)]
    lo_x, hi_x = min(xs), max(xs)
    pad = max(1.0, (hi_x - lo_x) * 0.25)
    if lower is not None and pd.notna(lower) or upper is not None and pd.notna(upper):
        a = lower if lower is not None and pd.notna(lower) else lo_x - pad
        b = upper if upper is not None and pd.notna(upper) else hi_x + pad
        fig.add_shape(type="rect", x0=a, x1=b, y0=-0.5, y1=2.5, fillcolor=BAND, line_width=0,
                      layer="below")
        for v, side in ((lower, "Lower spec limit"), (upper, "Upper spec limit")):
            if v is not None and pd.notna(v):
                fig.add_vline(x=v, line_color=REFERENCE, line_width=1, line_dash="dot",
                              annotation_text=f"{side} {v:g}",
                              annotation_position="bottom left" if side.startswith("Lower")
                              else "bottom right",
                              annotation_font_color=REFERENCE, annotation_font_size=12)
    fig.add_trace(go.Scatter(
        x=[low, high], y=[1, 1], mode="lines", line=dict(color=BLUE, width=12),
        name="Estimate range", hovertemplate=f"Range %{{x:.1f}} {unit}<extra></extra>"))
    fig.add_trace(go.Scatter(
        x=[pred], y=[1], mode="markers", name="Estimate",
        marker=dict(color="#ffffff", size=14, line=dict(color=BLUE, width=3)),
        hovertemplate=f"Estimate %{{x:.1f}} {unit}<extra></extra>"))
    if actual is not None and pd.notna(actual):
        fig.add_trace(go.Scatter(
            x=[actual], y=[0], mode="markers+text", name="Actual first result",
            marker=dict(color=INK, size=13, symbol="diamond", line=dict(color="#fff", width=2)),
            text=[f"actual {actual:.1f}"], textposition="middle right",
            textfont=dict(color=INK), hovertemplate=f"Actual %{{x:.1f}} {unit}<extra></extra>"))
    fig.update_layout(title=title, showlegend=True)
    fig.update_yaxes(visible=False, range=[-0.7, 2.6])
    fig.update_xaxes(title=unit, range=[lo_x - pad, hi_x + pad], showgrid=True,
                     gridcolor="#eef1f4")
    fig = style_figure(fig, 260)
    fig.update_layout(showlegend=True, margin=dict(t=86))
    return fig


def residual_trend(df: pd.DataFrame, half: float, unit: str, title: str) -> go.Figure:
    """Actual minus estimate for tested batches over time, with the expected-error band."""
    fig = go.Figure()
    fig.add_hrect(y0=-half, y1=half, fillcolor=BAND, line_width=0, layer="below")
    fig.add_hline(y=0, line_color=REFERENCE, line_width=1)
    inside, outside = df[~df["outside"]], df[df["outside"]]
    fig.add_trace(go.Scatter(
        x=inside["start_time"], y=inside["residual"], mode="markers",
        name="Within the expected range", marker=dict(color=BLUE, size=8, opacity=0.7),
        customdata=inside["batch_id"],
        hovertemplate="%{customdata}<br>%{x|%d %b %Y}<br>actual − estimate: %{y:+.1f} "
                      f"{unit}<extra></extra>"))
    fig.add_trace(go.Scatter(
        x=outside["start_time"], y=outside["residual"], mode="markers",
        name="Outside the expected range",
        marker=dict(color=ORANGE, size=9, line=dict(color="#fff", width=1)),
        customdata=outside["batch_id"],
        hovertemplate="%{customdata}<br>%{x|%d %b %Y}<br>actual − estimate: %{y:+.1f} "
                      f"{unit}<extra></extra>"))
    fig.update_layout(title=title)
    fig.update_yaxes(title=f"actual − estimate ({unit})")
    fig.update_xaxes(title="batch start")
    fig = style_figure(fig, 360)
    fig.update_layout(showlegend=True, margin=dict(t=86))
    return fig


def anomaly_timeline(df: pd.DataFrame, label: str, unit: str, usual: float, lo: float,
                     hi: float, title: str) -> go.Figure:
    """One mixer reading over time: the usual range, normal batches and flagged batches."""
    fig = go.Figure()
    fig.add_hrect(y0=lo, y1=hi, fillcolor=BAND, line_width=0, layer="below")
    fig.add_hline(y=usual, line_color=REFERENCE, line_width=1, line_dash="dash")
    normal, flagged = df[~df["flagged"]], df[df["flagged"]]
    fig.add_trace(go.Scatter(
        x=normal["start_time"], y=normal["value"], mode="markers", name="Batch",
        marker=dict(color=BLUE, size=8, opacity=0.6), customdata=normal["batch_id"],
        hovertemplate=f"%{{customdata}}<br>%{{x|%d %b %Y %H:%M}}<br>{label}: %{{y}} {unit}"
                      "<extra></extra>"))
    fig.add_trace(go.Scatter(
        x=flagged["start_time"], y=flagged["value"], mode="markers",
        name="Flagged as unusual", marker=dict(color=ORANGE, size=10,
                                               line=dict(color="#fff", width=1)),
        customdata=flagged[["batch_id", "reason"]],
        hovertemplate=f"%{{customdata[0]}}<br>%{{x|%d %b %Y %H:%M}}<br>{label}: %{{y}} {unit}"
                      "<br>%{customdata[1]}<extra></extra>"))
    fig.update_layout(title=title)
    fig.update_yaxes(title=f"{label} ({unit})")
    fig.update_xaxes(title="batch start")
    fig = style_figure(fig, 380)
    fig.update_layout(showlegend=True, margin=dict(t=86))
    return fig


def importance_bars(imp: pd.DataFrame, title: str, axis: str) -> go.Figure:
    data = imp.iloc[::-1]
    fig = go.Figure(go.Bar(
        x=data["drop"], y=data["label"], orientation="h", marker_color=BLUE,
        hovertemplate="%{y}: %{x:.3f}<extra></extra>"))
    fig.update_layout(title=title, bargap=0.35)
    fig.update_xaxes(title=axis, showgrid=True, gridcolor="#eef1f4", rangemode="tozero")
    return style_figure(fig, 60 + 32 * len(data) + 60)


def actual_vs_estimate(daily: pd.DataFrame, unit: str, title: str) -> go.Figure:
    fig = go.Figure()
    fig.add_trace(go.Scatter(
        x=daily["day"], y=daily["actual"], mode="lines", name="Actual (daily average)",
        line=dict(color=BLUE, width=2),
        hovertemplate=f"%{{x|%d %b %Y}}<br>Actual: %{{y:.1f}} {unit}<extra></extra>"))
    fig.add_trace(go.Scatter(
        x=daily["day"], y=daily["predicted"], mode="lines", name="Estimate (daily average)",
        line=dict(color=NEUTRAL, width=2, dash="dash"),
        hovertemplate=f"%{{x|%d %b %Y}}<br>Estimate: %{{y:.1f}} {unit}<extra></extra>"))
    fig.update_layout(title=title)
    fig.update_yaxes(title=unit)
    fig.update_xaxes(title="batch start (recent weeks the model was tested on)")
    return style_figure(fig, 340)


MIXER_COLORS = {"MIX-01": SERIES[0], "MIX-02": SERIES[1], "MIX-03": SERIES[2],
                "MIX-04": SERIES[3]}


def residual_by_mixer(daily: pd.DataFrame, half: float, unit: str, title: str) -> go.Figure:
    """Daily average of actual minus estimate, one line per mixer (fixed colour per mixer)."""
    fig = go.Figure()
    fig.add_hrect(y0=-half, y1=half, fillcolor=BAND, line_width=0, layer="below")
    fig.add_hline(y=0, line_color=REFERENCE, line_width=1)
    others = iter(SERIES[4:] + [NEUTRAL] * 20)
    for m in sorted(daily["machine_id"].unique()):
        part = daily[daily["machine_id"] == m]
        color = MIXER_COLORS.get(m) or next(others)
        fig.add_trace(go.Scatter(
            x=part["day"], y=part["residual"], mode="lines", name=m,
            line=dict(color=color, width=2), customdata=part["batches"],
            hovertemplate=f"{m}<br>%{{x|%d %b %Y}}<br>average actual − estimate: "
                          f"%{{y:+.1f}} {unit} (%{{customdata}} batches)<extra></extra>"))
    fig.update_layout(title=title, legend_traceorder="normal")
    fig.update_yaxes(title=f"actual − estimate ({unit}), daily average")
    fig.update_xaxes(title="batch start")
    fig = style_figure(fig, 360)
    fig.update_layout(showlegend=True, margin=dict(t=86))
    return fig


# ---------------------------------------------------------------------- executive overview

def output_bars(df: pd.DataFrame, freq: str, title: str) -> go.Figure:
    fig = go.Figure(go.Bar(
        x=df["period"], y=_tonnes(df["good_kg"].fillna(0)), marker_color=BLUE,
        hovertemplate="%{x|%d %b %Y}<br>Good output: %{y:,.1f} t<extra></extra>"))
    fig.update_layout(title=title, bargap=0.3)
    fig.update_yaxes(title="tonnes of good output")
    fig.update_xaxes(title=_period_label(freq))
    return style_figure(fig, 300)


def fpy_line(df: pd.DataFrame, freq: str, target: float, title: str) -> go.Figure:
    d = df.dropna(subset=["fpy"])
    fig = go.Figure(go.Scatter(
        x=d["period"], y=d["fpy"], mode="lines+markers", line=dict(color=BLUE, width=2),
        marker=dict(size=8, color=BLUE), customdata=d["judged"],
        hovertemplate="%{x|%d %b %Y}<br>First-pass yield: %{y:.1f}% "
                      "(%{customdata:.0f} batches)<extra></extra>"))
    fig.add_hline(y=target, line_dash="dash", line_color=REFERENCE, line_width=1.5,
                  annotation_text=f"on track at {target:g}%", annotation_position="bottom left",
                  annotation_font_color=REFERENCE)
    low = min(d["fpy"].min() if len(d) else target, target)
    fig.update_layout(title=title)
    fig.update_yaxes(title="% passed first time", range=[max(0, low - 5), 100.5])
    fig.update_xaxes(title=_period_label(freq))
    return style_figure(fig, 300)
