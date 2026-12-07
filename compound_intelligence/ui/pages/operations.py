"""Operations: production output, plan, cycle time, mixer downtime and order delivery.

Every figure comes from services.operations, calculated from the clean database tables.
"""
from __future__ import annotations

from datetime import timedelta

import pandas as pd
import streamlit as st

from compound_intelligence.core import config
from compound_intelligence.core.kpi_definitions import ACT, NO_DATA, ON_TRACK, WATCH
from compound_intelligence.data import reporting
from compound_intelligence.db import repositories
from compound_intelligence.services import operations as ops
from compound_intelligence.services.filters import Filters

from .. import charts
from .. import components as ui

PRESETS = {"Last 7 days": 7, "Last 30 days": 30, "Last 90 days": 90, "All data": None,
           "Custom range": "custom"}
BATCH_STATUSES = ["Completed", "On Hold", "Rework", "Scrapped"]
BADGE = {ON_TRACK: "good", WATCH: "warn", ACT: "bad", NO_DATA: "neutral"}
ICON = {ON_TRACK: "●", WATCH: "▲", ACT: "■", NO_DATA: "○"}
FILTER_KEYS = ("ops_period", "ops_range", "ops_machines", "ops_compounds", "ops_shifts",
               "ops_statuses", "ops_freq")


@st.cache_data(show_spinner="Loading production data…")
def _load(url: str, version: tuple) -> ops.OperationsData:  # noqa: ARG001 (cache key)
    return ops.load_operations_data(ui.get_db())


def _reset_filters() -> None:
    for k in FILTER_KEYS:
        st.session_state.pop(k, None)


def badge(status: str) -> str:
    return f'<span class="ci-badge {BADGE.get(status, "neutral")}">{ICON.get(status, "")} ' \
           f'{status}</span>'


# ------------------------------------------------------------------------------- filters

def filter_bar(data: ops.OperationsData) -> tuple[Filters, str]:
    first, last = data.first_day, data.last_day
    mixers = list(data.mixers["machine_id"])
    compounds = sorted(data.batches["compound_code"].dropna().unique())
    shifts = [s for s in ops.SHIFT_ORDER if s in set(data.batches["shift"])]
    with st.container(border=True):
        c1, c2, c3, c4 = st.columns([1.2, 1.8, 1, 0.8])
        preset = c1.selectbox("Period", list(PRESETS), index=1, key="ops_period",
                              help="Dates are the day a batch started, the day an order is "
                                   "due and the day a maintenance event started.")
        days = PRESETS[preset]
        if days == "custom":
            picked = c2.date_input("Dates", value=(max(first, last - timedelta(days=29)), last),
                                   min_value=first, max_value=last, key="ops_range",
                                   format="DD/MM/YYYY")
            if isinstance(picked, (tuple, list)) and len(picked) == 2:
                start, end = picked
            else:  # the user has picked only the first date so far
                start = picked[0] if isinstance(picked, (tuple, list)) and picked else first
                end = last
        else:
            end = last
            start = first if days is None else max(first, last - timedelta(days=days - 1))
            c2.text_input("Dates", f"{start:%d %b %Y} – {end:%d %b %Y}", disabled=True,
                          help="Ends on the latest day with production data.")
        span = (end - start).days + 1
        freq_default = 0 if span <= 31 else 1 if span <= 200 else 2
        freq_label = c3.selectbox("Show trends by", list(ops.FREQ), index=freq_default,
                                  key="ops_freq")
        c4.write("")
        c4.button("Reset filters", on_click=_reset_filters, width="stretch")

        d1, d2, d3, d4 = st.columns(4)
        sel_m = d1.multiselect("Mixers", mixers, key="ops_machines", placeholder="All mixers")
        sel_c = d2.multiselect("Compounds", compounds, key="ops_compounds",
                               placeholder="All compounds")
        sel_s = d3.multiselect("Shifts", shifts, key="ops_shifts", placeholder="All shifts")
        sel_st = d4.multiselect("Batch status", BATCH_STATUSES, key="ops_statuses",
                                placeholder="All statuses")
    f = Filters(start=start, end=end, machines=tuple(sel_m), compounds=tuple(sel_c),
                shifts=tuple(sel_s), statuses=tuple(sel_st))
    return f, ops.FREQ[freq_label]


# ------------------------------------------------------------------------------- sections

def kpi_cards(results: list[ops.KpiResult]) -> None:
    for row in (results[:4], results[4:]):
        cols = st.columns(len(row))
        for col, k in zip(cols, row, strict=True):
            sub = k.change_text if k.value is not None else (k.note or "No data")
            note = f'<div class="sub" style="margin-top:.25rem">{k.note}</div>' \
                if k.note and k.value is not None else ""
            col.markdown(
                f'<div class="ci-card"><div class="lbl">{k.label}</div>'
                f'<div class="val">{k.value_text}</div>'
                f'<div style="margin:.2rem 0">{badge(k.status)}</div>'
                f'<div class="sub">{sub}</div>{note}</div>',
                unsafe_allow_html=True, help=f"**{k.label}.** {k.definition}\n\n"
                                             f"*How it is calculated:* {k.formula}")
        st.write("")


def insight_panel(items: list[ops.Insight]) -> None:
    with st.container(border=True):
        st.markdown("#### What the numbers say")
        if not items:
            st.caption("Not enough data in this selection to say anything reliable.")
            return
        for it in items[:6]:
            st.markdown(f"{badge(it.level)} &nbsp;**{it.topic}.** {it.text}",
                        unsafe_allow_html=True)
        if len(items) > 6:
            with st.expander(f"{len(items) - 6} more"):
                for it in items[6:]:
                    st.markdown(f"{badge(it.level)} &nbsp;**{it.topic}.** {it.text}",
                                unsafe_allow_html=True)
        st.caption("Every statement is calculated from the data in the current selection. "
                   "Status: ■ act now · ▲ watch · ● on track.")


def dash(df: pd.DataFrame, columns: dict[str, str]) -> pd.DataFrame:
    """Show blank values as a dash instead of 'None' (columns: name -> format string)."""
    df = df.copy()
    for col, fmt in columns.items():
        if col in df:
            df[col] = df[col].map(lambda v, f=fmt: f.format(v) if pd.notna(v) else "—")
    return df


def table(df: pd.DataFrame, config: dict, filename: str, key: str,
          height: int | str = "auto", dashed: dict[str, str] | None = None) -> None:
    if df.empty:
        st.info("No rows for this selection.")
        return
    shown = dash(df, dashed) if dashed else df
    if isinstance(height, int) and len(df) < 8:
        height = "auto"     # short tables fit their rows instead of showing empty ones
    if dashed:  # a dashed column is text now: keep its label, drop the number format
        numeric = {k for k in dashed if pd.api.types.is_numeric_dtype(df[k]) or
                   pd.api.types.is_datetime64_any_dtype(df[k])}
        config = {k: st.column_config.TextColumn(
            v.get("label") if isinstance(v, dict) else v,
            alignment="right" if k in numeric else "left")
            if k in dashed else v for k, v in config.items()}
    st.dataframe(shown, hide_index=True, width="stretch", height=height, column_config=config)
    st.download_button("Download table (CSV)", reporting.dataframe_csv(df), filename,
                       "text/csv", key=key)


def _num(label, fmt="%.1f", **kw):
    return st.column_config.NumberColumn(label, format=fmt, **kw)


def tab_plan(data, f, freq) -> None:
    freq = "W" if freq == "D" else freq   # orders and output rarely fall on the same day
    pva = ops.planned_vs_actual(data, f, freq)
    if f.splits_plan:
        st.info("Plans are per order, so the mixer, shift and batch-status filters are not "
                "applied to the ordered quantity. Clear them to compare plan and output.")
    if pva.empty or (pva["planned_kg"].sum() == 0 and pva["actual_kg"].sum() == 0):
        st.info("No orders due and no output in this selection.")
        return
    total_p, total_a = pva["planned_kg"].sum(), pva["actual_kg"].sum()
    title = (f"Good output covered {total_a / total_p * 100:.0f}% of the quantity due"
             if total_p else "Good output made (no orders due in this period)")
    st.plotly_chart(charts.plan_vs_actual(pva, freq, title), width="stretch")
    st.caption("Ordered quantity is counted in the period the order is due; good output in "
               "the period the batch started. Early production can make a period look ahead "
               "and the next one behind.")
    show = pva.assign(planned_t=pva["planned_kg"] / 1000, actual_t=pva["actual_kg"] / 1000)
    table(show[["period", "planned_t", "actual_t", "attainment_pct"]],
          {"period": st.column_config.DateColumn("Period starting", format="DD MMM YYYY"),
           "planned_t": _num("Ordered quantity due (t)"),
           "actual_t": _num("Good output made (t)"),
           "attainment_pct": _num("Attainment (%)", "%.0f")},
          "plan_vs_actual.csv", "dl_plan", dashed={"attainment_pct": "{:.0f}"})


def tab_output(data, f, freq) -> None:
    trend = ops.output_trend(data, f, freq)
    if trend.empty:
        st.info("No batches in this selection.")
        return
    ss = ops.shift_summary(data, f)
    top = ss.dropna(subset=["share_pct"])
    title = "Good output by shift"
    if len(top):
        best = top.loc[top["share_pct"].idxmax()]
        title = f"Shift {best['shift']} made the most good output ({best['share_pct']:.0f}%)"
    st.plotly_chart(charts.output_by_shift(trend, freq, title), width="stretch")
    st.markdown("**By shift**")
    show = ss.assign(good_t=ss["good_kg"] / 1000)
    table(show[["shift", "batches", "good_t", "share_pct", "avg_cycle_min", "rework_scrap_pct"]],
          {"shift": "Shift", "batches": _num("Batches", "%d"),
           "good_t": _num("Good output (t)"), "share_pct": _num("Share of output (%)", "%.0f"),
           "avg_cycle_min": _num("Average cycle (min)"),
           "rework_scrap_pct": _num("Rework and scrap (%)")},
          "output_by_shift.csv", "dl_shift")


def tab_mixers(data, f) -> None:
    mc = ops.machine_comparison(data, f)
    if mc.empty or mc["batches"].sum() == 0:
        st.info("No batches on the selected mixers in this period.")
        return
    slow_list = ops.slow_mixers(data, f, mc)
    slow = {m for m, _, _ in slow_list}
    left, right = st.columns(2)
    best = mc.loc[mc["good_kg"].idxmax()]
    left.plotly_chart(charts.machine_bars(
        mc.assign(good_t=mc["good_kg"] / 1000), "good_t",
        f"{best['machine_id']} made the most good output", "tonnes of good output",
        "{:,.1f} t"), width="stretch")
    if slow_list:
        m_id, own, others = slow_list[0]
        title = (f"A typical {m_id} batch takes {(own / others - 1) * 100:.0f}% longer than on "
                 f"the other mixers" if len(slow) == 1 else
                 f"{', '.join(sorted(slow))} are at least 10% slower than the other mixers")
    else:
        title = "No mixer is more than 10% slower than the others"
    right.plotly_chart(charts.machine_bars(
        mc, "median_cycle_min", title, "typical (median) cycle time, minutes", "{:.0f} min",
        highlight=slow), width="stretch")
    st.markdown("**Mixer comparison**")
    show = mc.assign(good_t=mc["good_kg"] / 1000)
    table(show[["machine_id", "batches", "good_t", "share_pct", "median_cycle_min",
                "avg_cycle_min", "rework_scrap_pct", "running_h", "downtime_h", "availability_pct",
                "utilization_pct", "next_maintenance_due", "maintenance_overdue_days"]],
          {"machine_id": "Mixer", "batches": _num("Batches", "%d"),
           "good_t": _num("Good output (t)"), "share_pct": _num("Share (%)", "%.0f"),
           "median_cycle_min": _num("Typical cycle (min)",
                                    help="Median: half of the batches were quicker."),
           "avg_cycle_min": _num("Average cycle (min)"),
           "rework_scrap_pct": _num("Rework and scrap (%)"),
           "running_h": _num("Running (h)"), "downtime_h": _num("Downtime (h)"),
           "availability_pct": _num("Availability (%)"),
           "utilization_pct": _num("Utilization (%)",
                                   help="Running time ÷ (planned time − downtime)."),
           "next_maintenance_due": st.column_config.DateColumn("Maintenance due",
                                                               format="DD MMM YYYY"),
           "maintenance_overdue_days": _num("Days overdue", "%d")},
          "mixer_comparison.csv", "dl_mixers",
          dashed={"avg_cycle_min": "{:.1f}", "median_cycle_min": "{:.1f}",
                  "rework_scrap_pct": "{:.1f}",
                  "utilization_pct": "{:.1f}", "next_maintenance_due": "{:%d %b %Y}",
                  "maintenance_overdue_days": "{:.0f}"})


def tab_cycle(data, f) -> None:
    cyc = ops.cycle_times(data, f)
    m = ops.period_metrics(data, f)
    if cyc.empty:
        st.info("No batches with a usable start and end time in this selection.")
        return
    a, b, c, d = st.columns(4)
    a.metric("Average", f"{m['cycle_mean']:.1f} min")
    b.metric("Median (typical batch)", f"{m['cycle_median']:.0f} min")
    c.metric("90% of batches within", f"{m['cycle_p90']:.0f} min")
    d.metric("Batches measured", f"{m['cycle_n']:,}",
             f"{m['cycle_missing']} left out" if m["cycle_missing"] else None,
             delta_color="off")
    left, right = st.columns(2)
    left.plotly_chart(charts.cycle_histogram(
        cyc, m["cycle_median"], m["cycle_p90"],
        f"Most batches take {cyc['cycle_min'].quantile(.25):.0f}–"
        f"{cyc['cycle_min'].quantile(.75):.0f} min"), width="stretch")
    slow = {m for m, _, _ in ops.slow_mixers(data, f)}
    right.plotly_chart(charts.cycle_box_by_machine(
        cyc, "Cycle time spread per mixer (line = median, dashed = average)", slow),
        width="stretch")
    st.caption("Cycle time = end time − start time on the mixer, including waiting. The box "
               "covers the middle half of batches; dots are unusually long batches.")
    with st.expander("Longest batches in this selection"):
        longest = cyc.sort_values("cycle_min", ascending=False).head(25)
        table(longest, {"batch_id": "Batch", "machine_id": "Mixer", "shift": "Shift",
                        "compound_code": "Compound",
                        "start_time": st.column_config.DatetimeColumn(
                            "Started", format="DD MMM YYYY HH:mm"),
                        "cycle_min": _num("Cycle (min)", "%.0f"),
                        "mix_time_min": _num("Mix time (min)")},
              "longest_batches.csv", "dl_cycle")


def tab_downtime(data, f) -> None:
    mc = ops.machine_comparison(data, f)
    ev = ops.downtime_events(data, f)
    m = ops.period_metrics(data, f)
    vals = ops.kpi_values(m)
    a, b, c, d = st.columns(4)
    a.metric("Downtime", f"{m['downtime_h']:.1f} h")
    b.metric("Unplanned", f"{m['unplanned_h']:.1f} h", f"{m['breakdowns']} breakdowns",
             delta_color="off")
    c.metric("Availability", ops.format_value(vals["availability"], "%"),
             help="Share of planned production time the mixers were not down. Planned "
                  f"time: {config.PRODUCTION_WEEK_TEXT}.")
    d.metric("Utilization", ops.format_value(vals["utilization"], "%"),
             help="Share of available planned time the mixers were running batches.")
    if mc.empty or m["downtime_h"] == 0:
        st.info("No maintenance or breakdowns on the selected mixers in this period.")
    else:
        top = mc.loc[mc["downtime_h"].idxmax()]
        st.plotly_chart(charts.downtime_by_machine(
            mc, f"{top['machine_id']} was down longest ({top['downtime_h']:.1f} h)"),
            width="stretch")
    overdue = mc.dropna(subset=["maintenance_overdue_days"])
    for _, r in overdue.iterrows():
        st.warning(f"**{r['machine_id']}**: preventive maintenance is "
                   f"{int(r['maintenance_overdue_days'])} days overdue (due "
                   f"{r['next_maintenance_due']:%d %b %Y}).", icon="⚠️")
    st.markdown("**Maintenance and breakdown events**")
    table(ev, {"event_id": "Event", "machine_id": "Mixer", "event_type": "Type",
               "kind": "Planned?", "start_time": st.column_config.DatetimeColumn(
                   "Started", format="DD MMM YYYY HH:mm"),
               "end_time": st.column_config.DatetimeColumn("Ended", format="DD MMM YYYY HH:mm"),
               "downtime_h": _num("Downtime (h)"), "failure_category": "Cause",
               "description": "Notes"}, "downtime_events.csv", "dl_down", height=320,
          dashed={"failure_category": "{}", "end_time": "{:%d %b %Y %H:%M}",
                  "downtime_h": "{:.1f}"})


def tab_orders(data, f) -> None:
    status = ops.order_status(data, f)
    if f.compounds:
        st.caption("Orders are filtered by compound and due date only.")
    elif f.splits_plan:
        st.caption("Orders are filtered by due date only: mixer, shift and batch-status "
                   "filters do not apply to orders.")
    if status.empty:
        st.info("No orders are due in this selection.")
        return
    counts = ops.order_state_counts(status)
    problems = status["delivery_state"].isin(["Overdue", "At risk", "Delivered late"]).sum()
    title = (f"{problems} order{'s need' if problems != 1 else ' needs'} attention"
             if problems else "Every order in this period is on time")
    left, right = st.columns([1, 1.4])
    left.plotly_chart(charts.order_states(counts, title), width="stretch")
    with right:
        st.markdown("**What the states mean**")
        st.markdown(
            "- **Overdue**: not finished and past its due date\n"
            f"- **At risk**: due within {ops.AT_RISK_DAYS} days and less than 80% made\n"
            "- **Delivered late**: last good batch made after the due date\n"
            "- **In progress / Not started**: due later, with or without batches\n"
            f"- Dates are judged as of **{data.last_day:%d %b %Y}**, the latest production "
            "day in the data")
    show = status.assign(ordered_t=status["ordered_quantity"] / 1000,
                         produced_t=status["produced_kg"] / 1000,
                         progress=status["progress_pct"].clip(upper=100))
    attention = show[show["delivery_state"].isin(["Overdue", "At risk", "Delivered late"])]
    cfg = {"order_id": "Order", "customer_name": "Customer", "compound_code": "Compound",
           "due_date": st.column_config.DateColumn("Due", format="DD MMM YYYY"),
           "delivery_state": "State", "delay_days": _num("Days late", "%d"),
           "ordered_t": _num("Ordered (t)", "%.2f"), "produced_t": _num("Made (t)", "%.2f"),
           "progress": st.column_config.ProgressColumn("Progress", format="%.0f%%",
                                                       min_value=0, max_value=100),
           "batches": _num("Batches", "%d"), "priority": "Priority"}
    cols = list(cfg)
    st.markdown("**Orders that need attention**")
    dashed = {"delay_days": "{:.0f}", "customer_name": "{}", "priority": "{}"}
    table(attention[cols], cfg, "orders_attention.csv", "dl_att", dashed=dashed)
    with st.expander(f"All {len(show)} orders in this selection"):
        table(show[cols], cfg, "orders_all.csv", "dl_orders", height=380, dashed=dashed)


# ------------------------------------------------------------------------------- page

def render() -> None:
    ui.page_header("Operations", "Are we producing what was ordered, on time? Where are the "
                   "delays, slow mixers and downtime?")
    ui.illustrative_notice()
    db = ui.get_db()
    data = _load(db.url, repositories.data_version(db))
    if data.empty:
        st.info("There is no production data yet. Load the illustrative sample data from the "
                "**Home** page, or upload files on **Data Upload**.")
        return

    f, freq = filter_bar(data)
    st.caption(f"Showing {f.describe()}. Production data runs from {data.first_day:%d %b %Y} "
               f"to {data.last_day:%d %b %Y}.")
    if f.start > f.end:
        st.warning("The start date is after the end date. Please pick the dates again.")
        return
    if f.batches(data.batches).empty:
        st.warning("No batches match these filters. Try a longer period or fewer filters, "
                   "or press **Reset filters**.")
        return

    kpi_cards(ops.kpis(data, f))
    insight_panel(ops.insights(data, f))
    st.write("")
    tabs = st.tabs(["Plan vs actual", "Output by shift", "Mixers", "Cycle time", "Downtime",
                    "Orders"])
    with tabs[0]:
        tab_plan(data, f, freq)
    with tabs[1]:
        tab_output(data, f, freq)
    with tabs[2]:
        tab_mixers(data, f)
    with tabs[3]:
        tab_cycle(data, f)
    with tabs[4]:
        tab_downtime(data, f)
    with tabs[5]:
        tab_orders(data, f)
