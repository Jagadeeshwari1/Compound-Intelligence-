"""Executive Overview: how the plant is doing, in one page a manager can read in 30 seconds.

Order of reading: one headline sentence → what needs attention → one tile per area → the
records behind any number → trends → the downloadable report. Every figure is calculated by
compound_intelligence.overview from the database; nothing on this page is typed in.
"""
from __future__ import annotations

import pandas as pd
import streamlit as st

from compound_intelligence.alerts.data import load_plant_data
from compound_intelligence.core.kpi_definitions import ACT, KPIS, SNAPSHOT, WATCH
from compound_intelligence.data import reporting
from compound_intelligence.db import alert_store, model_registry, repositories
from compound_intelligence.db.app_tables import OPEN_STATUSES
from compound_intelligence.overview import executive as ex
from compound_intelligence.overview import reports
from compound_intelligence.services import operations as ops

from .. import charts, global_filters
from .. import components as ui
from .. import navigation as nav

PRIMARY = {"Production": "good_output", "Quality": "first_pass_yield",
           "Efficiency": "availability", "Inventory": "materials_short",
           "Equipment": "downtime_hours", "Predictive": "anomaly_share",
           "Alerts": "high_open_alerts"}
ICONS = {"Production": "🏭", "Quality": "🧪", "Efficiency": "⚙️", "Inventory": "📦",
         "Equipment": "🔧", "Predictive": "🔮", "Alerts": "🚨"}
TILE_CSS = """
<style>
.ci-tile { border:1px solid var(--ci-line); border-radius:10px; padding:.8rem .95rem .6rem;
  background:#fff; min-height:250px; height:100%; }
.ci-tile.act { border-top:4px solid #dc3c3d; } .ci-tile.watch { border-top:4px solid #fbb315; }
.ci-tile.good { border-top:4px solid #0aac23; } .ci-tile.none { border-top:4px solid #c9d2dc; }
.ci-tile .area { font-weight:650; color:var(--ci-ink); font-size:1rem; }
.ci-tile .val { font-size:1.45rem; font-weight:650; color:var(--ci-ink); margin-top:.35rem; }
.ci-tile .lbl { color:var(--ci-muted); font-size:.78rem; text-transform:uppercase;
  letter-spacing:.04em; }
.ci-tile .txt { color:#33475b; font-size:.84rem; margin-top:.35rem; line-height:1.35; }
.ci-headline { font-size:1.25rem; font-weight:600; color:var(--ci-ink); margin:.1rem 0 .3rem; }
</style>
"""
TILE_CLASS = {"Act now": "act", "Watch": "watch", "On track": "good", "No data": "none"}


@st.cache_data(show_spinner="Loading the plant data…")
def _data(url: str, version: tuple, models: tuple):  # noqa: ARG001 (cache key)
    db = ui.get_db()
    return ops.load_operations_data(db), load_plant_data(db)


@st.cache_data(show_spinner=False, max_entries=32)
def _build(url: str, version: tuple, models: tuple, f, alerts: pd.DataFrame):  # noqa: ARG001
    od, plant = _data(url, version, models)
    return ex.build(od, plant, alerts, f)


def _open_area(area: str) -> None:
    st.session_state["ov_area"] = area


def tile(area: ex.Area) -> str:
    k = next(r for r in area.kpis if r.key == PRIMARY[area.name])
    driver = ""
    if area.status in (ACT, WATCH) and k.status != area.status:
        d = next((r for r in area.kpis if r.status == area.status), None)
        if d:
            driver = (f"<div class='txt'><b>Driven by</b> {ui.esc(d.label.lower())}: "
                      f"{ui.esc(d.value_text)}</div>")
    return (f"<div class='ci-tile {TILE_CLASS.get(area.status, 'none')}'>"
            f"<div class='area'>{ICONS[area.name]} {area.name}</div>"
            f"<div style='margin:.3rem 0'>{ui.badge(area.status)}</div>"
            f"<div class='lbl'>{ui.esc(k.label)}</div><div class='val'>{ui.esc(k.value_text)}"
            f"</div>{driver}<div class='txt'>{ui.esc(area.sentence)}</div></div>")


def tiles(ov: ex.Overview) -> None:
    rows = [ov.areas[:4], ov.areas[4:]]
    for row in rows:
        cols = st.columns(4)
        for col, area in zip(cols, row, strict=False):
            with col:
                st.markdown(tile(area), unsafe_allow_html=True)
                st.button("Details", key=f"ov_btn_{area.name}", on_click=_open_area,
                          args=(area.name,), width="stretch")
        st.write("")


def headline(ov: ex.Overview) -> None:
    left, right = st.columns([1.15, 1], gap="large")
    with left:
        worst = ACT if ov.needs_action else WATCH if any(a.status == WATCH for a in ov.areas) \
            else "On track"
        st.markdown(f"{ui.badge(worst)}<div class='ci-headline'>{ui.esc(ov.headline)}</div>",
                    unsafe_allow_html=True)
        st.caption(f"Period: {global_filters.describe(ov.filters)}. Data up to "
                   f"{ov.as_of:%d %b %Y %H:%M}. Inventory, overdue maintenance and alerts "
                   "show the situation now. Change the period and compounds in the sidebar.")
    with right, st.container(border=True):
        st.markdown("**Needs attention first**")
        if not ov.attention:
            st.markdown("Nothing needs immediate action.")
        for status, area, text in ov.attention[:6]:
            st.markdown(f"{ui.badge(status)} &nbsp;**{ui.esc(area)}.** {ui.esc(text)}",
                        unsafe_allow_html=True)
        if len(ov.attention) > 6:
            st.caption(f"{len(ov.attention) - 6} more in the report below.")


def drill(ov: ex.Overview, od, plant, alerts) -> None:
    names = [a.name for a in ov.areas]
    if st.session_state.get("ov_area") not in names:
        st.session_state["ov_area"] = (ov.needs_action[0].name if ov.needs_action
                                       else names[0])
    with st.container(border=True):
        c1, c2 = st.columns([1, 2.4])
        name = c1.selectbox("Look behind the numbers for", names, key="ov_area")
        area = ov.area[name]
        c2.markdown(f"<div style='padding-top:1.9rem'>{ui.badge(area.status)} &nbsp;"
                    f"{ui.esc(area.scope)}</div>", unsafe_allow_html=True)
        ui.kpi_cards(area.kpis, per_row=4, snapshot_keys=SNAPSHOT)
        for i, (title, df) in enumerate(ex.records(name, od, plant, alerts, ov.filters)):
            st.markdown(f"**{title}** ({len(df):,})")
            if df.empty:
                st.caption("No records.")
                continue
            st.dataframe(df, hide_index=True, width="stretch",
                         height="auto" if len(df) < 8 else 300)
            st.download_button(f"Download {title.lower()} (CSV)", reporting.dataframe_csv(df),
                               f"{name.lower()}_{i + 1}.csv", "text/csv",
                               key=f"ov_dl_{name}_{i}")
        target = nav.AREA_PAGE[area.page]
        state = {}
        if name in ex.AREA_ALERT_CATEGORY:
            state = {"af_cat": [ex.AREA_ALERT_CATEGORY[name]],
                     "af_status": list(OPEN_STATUSES)}
        elif name == "Alerts":
            state = {"af_cat": [], "af_status": list(OPEN_STATUSES)}
        st.button(f"Open {target.split('  ')[-1]} →", key=f"ov_open_{name}",
                  on_click=ui.go_to, args=(target,), kwargs=state, type="primary")


def trends(ov: ex.Overview, od, plant) -> None:
    span = (ov.filters.end - ov.filters.start).days + 1
    freq = "D" if span <= 31 else "W" if span <= 200 else "M"
    t = ex.weekly_trends(od, plant, ov.filters, freq)
    if t.empty:
        return
    left, right = st.columns(2)
    total = t["good_kg"].fillna(0).sum() / 1000
    left.plotly_chart(charts.output_bars(t, freq, f"Good output: {total:,.1f} t in the period"),
                      width="stretch")
    fp = t.dropna(subset=["fpy"])
    if len(fp):
        title = (f"First-pass yield: {fp['fpy'].iloc[-1]:.0f}% in the latest "
                 f"{'day' if freq == 'D' else 'week' if freq == 'W' else 'month'}")
        right.plotly_chart(charts.fpy_line(t, freq, KPIS["first_pass_yield"].watch, title),
                           width="stretch")
    with st.expander("Chart data"):
        st.dataframe(t.assign(good_t=(t["good_kg"] / 1000).round(1),
                              fpy=t["fpy"].round(1))[["period", "good_t", "fpy", "judged"]]
                     .rename(columns={"period": "Period starting", "good_t": "Good output (t)",
                                      "fpy": "First-pass yield (%)",
                                      "judged": "Batches judged"}),
                     hide_index=True, width="stretch")


def report(ov: ex.Overview, od, plant, alerts) -> None:
    with st.container(border=True):
        st.markdown("**Reports**")
        c1, c2, c3 = st.columns([1.2, 1, 2])
        if c1.button("Prepare the executive report", key="ov_prepare"):
            recs = {a.name: ex.records(a.name, od, plant, alerts, ov.filters)
                    for a in ov.areas}
            st.session_state["ov_report"] = (reports.executive_workbook(ov, recs),
                                             reports.filters_text(ov))
        prepared = st.session_state.get("ov_report")
        if prepared and prepared[1] == reports.filters_text(ov):
            c2.download_button("Download (Excel)", prepared[0],
                               f"executive_overview_{ov.filters.end:%Y%m%d}.xlsx",
                               "application/vnd.openxmlformats-officedocument."
                               "spreadsheetml.sheet", key="ov_dl_xlsx", type="primary")
        c3.download_button("Download KPI summary (CSV)",
                           reporting.dataframe_csv(reports.summary_table(ov)),
                           "kpi_summary.csv", "text/csv", key="ov_dl_summary")
        st.caption("The Excel report has every KPI with its status and definition, the "
                   "attention list and the records behind each area, for the period and "
                   "compounds selected.")


def render() -> None:
    st.markdown(TILE_CSS, unsafe_allow_html=True)
    ui.page_header("Executive overview", "How the plant is doing: production, quality, "
                   "efficiency, inventory, equipment, predictions and open alerts.")
    db = ui.get_db()
    if db.clean_count("production_batches") == 0:
        st.info("There is no production data yet. Load the illustrative sample data from the "
                "**Home** page (Data & setup) to see the overview.")
        st.button("Go to Home →", on_click=ui.go_to, args=(nav.HOME,), key="ov_home")
        return
    version = repositories.data_version(db)
    models = tuple(model_registry.list_models(db)[["model_id", "status"]]
                   .itertuples(index=False, name=None))
    od, plant = _data(db.url, version, models)
    first, last, _ = global_filters.bounds(db)
    f = global_filters.current(first, last)
    if f.compounds and od.batches[od.batches["compound_code"].isin(f.compounds)].empty:
        st.warning("No batches for the selected compounds. Clear the compound filter.")
        return
    alerts = alert_store.list_alerts(db)
    ov = _build(db.url, version, models, f, alerts)
    headline(ov)
    st.write("")
    tiles(ov)
    drill(ov, od, plant, alerts)
    st.write("")
    trends(ov, od, plant)
    report(ov, od, plant, alerts)
    if alerts.empty or not alerts["status"].isin(OPEN_STATUSES).any():
        st.caption("No open alerts. Alert checks run on the Alerts page.")
