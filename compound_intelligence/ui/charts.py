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
