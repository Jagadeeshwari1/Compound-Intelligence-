"""Data Integration: connected datasets, relationship health and batch traceability."""
from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from compound_intelligence.data import integration, reporting
from compound_intelligence.db import repositories

from .. import components as ui

OVERVIEW_LABELS = {
    "batch_id": "Batch", "order_id": "Order", "compound_code": "Compound",
    "formulation_id": "Formulation", "formulation_version": "Version",
    "machine_id": "Machine", "machine_name": "Machine name", "shift": "Shift",
    "start_time": "Start", "end_time": "End", "batch_weight_kg": "Weight (kg)",
    "dump_temperature_c": "Dump temp (°C)", "mix_time_min": "Mix time (min)",
    "energy_kwh": "Energy (kWh)", "batch_status": "Batch status",
    "batch_dq_status": "Data quality", "batch_needs_review": "Needs review",
    "customer_code": "Customer", "order_compound_code": "Order compound", "due_date": "Due",
    "order_status": "Order status", "formulation_status": "Formulation status",
    "polymer_type": "Polymer", "target_hardness_shore_a": "Target hardness (illustr.)",
    "machine_type": "Machine type", "lab_test_count": "Lab tests",
    "lab_tests_missing_result": "Tests without result", "material_records": "Material records",
    "lots_used": "Lots used", "materials_used": "Materials", "material_used_kg": "Material (kg)",
}


def _overview_labels(df):
    out = {}
    for c in df.columns:
        if c in OVERVIEW_LABELS:
            out[c] = OVERVIEW_LABELS[c]
        elif c.startswith("lab_") and c.endswith("_mean"):
            out[c] = c[4:-5].replace("_", " ").title() + " (mean)"
        elif c.startswith("lab_") and c.endswith("_results"):
            out[c] = c[4:-8].replace("_", " ").title() + " (results)"
    return df.rename(columns=out)


@st.cache_data(show_spinner="Loading connected data…", max_entries=8)
def _read(url: str, version: tuple, table: str) -> pd.DataFrame:  # noqa: ARG001 (cache key)
    return ui.get_db().read_df(table)


@st.cache_data(show_spinner=False, max_entries=8)
def _health_table(url: str, version: tuple) -> pd.DataFrame:  # noqa: ARG001 (cache key)
    return integration.relationship_health(ui.get_db())


@st.cache_data(show_spinner=False, max_entries=16)
def _csv(df: pd.DataFrame) -> bytes:
    return reporting.dataframe_csv(df)


SHOW_ROWS = 2000   # rows shown on screen; downloads always contain everything


def _version(db) -> tuple:
    return repositories.data_version(db)


def _shown(df: pd.DataFrame, what: str) -> pd.DataFrame:
    if len(df) > SHOW_ROWS:
        st.caption(f"Showing the first {SHOW_ROWS:,} of {len(df):,} {what}. Narrow the list "
                   "with the filters, or download the full list.")
        return df.head(SHOW_ROWS)
    return df


def _health(db) -> None:
    health = _health_table(db.url, _version(db))
    if health["Records"].sum() == 0:
        st.info("Load data to see how the datasets connect.")
        return
    fig = go.Figure(go.Bar(
        y=health["Measure"], x=health["Linked %"].fillna(0), orientation="h",
        marker_color=ui.SERIES[0], text=health["Linked %"].map(
            lambda v: "—" if v is None or v != v else f"{v:.1f}%"),
        textposition="outside", cliponaxis=False,
        customdata=health[["Linked", "Records"]].values,
        hovertemplate="%{y}<br>%{customdata[0]:,} of %{customdata[1]:,} "
                      "(%{x:.1f}%)<extra></extra>"))
    fig.update_layout(title="How completely the datasets connect", xaxis_title="Linked (%)",
                      xaxis_range=[0, 110])
    fig.update_yaxes(autorange="reversed")
    st.plotly_chart(ui.style_figure(fig, height=360), key="health_chart")
    st.caption("Records whose links could not be found are held for review (or flagged, for "
               "optional links such as lab instruments); they are counted in the last column.")
    ui.show_table(health)


def _overview(db) -> None:
    df = _read(db.url, _version(db), "integrated_batch_overview")
    if df.empty or "compound_code" not in df:
        st.info("No production batches are loaded yet.")
        return
    st.caption("One row per batch. Lab results are averaged per test type and counted, so a "
               "batch with several tests still appears once.")
    c1, c2, c3 = st.columns(3)
    comp = c1.multiselect("Compound", sorted(df["compound_code"].dropna().unique()),
                          key="ov_comp", placeholder="All compounds")
    mach = c2.multiselect("Machine", sorted(df["machine_id"].dropna().unique()),
                          key="ov_mach", placeholder="All machines")
    flag = c3.selectbox("Show", ["All batches", "Batches needing review",
                                 "Batches without lab results"], key="ov_flag")
    view = df
    if comp:
        view = view[view["compound_code"].isin(comp)]
    if mach:
        view = view[view["machine_id"].isin(mach)]
    if flag == "Batches needing review":
        view = view[view["batch_needs_review"] == True]  # noqa: E712
    elif flag == "Batches without lab results":
        view = view[view["lab_test_count"] == 0]
    ui.card_row([("Batches", f"{len(view):,}", ""),
                 ("With lab results", f"{int((view['lab_test_count'] > 0).sum()):,}", ""),
                 ("Lab tests", f"{int(view['lab_test_count'].sum()):,}", ""),
                 ("Material used", f"{view['material_used_kg'].sum():,.0f} kg", "")])
    st.write("")
    ui.show_table(_overview_labels(_shown(view, "batches")), height=460)
    st.download_button("Download batch overview (CSV)", _csv(view),
                       file_name="integrated_batch_overview.csv", mime="text/csv", key="dl_ov")


def _detail(db, table, caption, fname, key):
    df = _read(db.url, _version(db), table)
    if df.empty or len(df.columns) <= 3:
        st.info("Nothing loaded yet.")
        return
    st.caption(caption)
    search = st.text_input("Filter by batch", key=f"{key}_search", placeholder="e.g. B-2025-00012")
    if search:
        df = df[df["batch_id"].fillna("").str.contains(search.strip(), case=False, regex=False)]
    ui.show_table(ui.friendly_columns(_shown(df, "rows")), height=460)
    st.download_button("Download (CSV)", _csv(df), file_name=fname,
                       mime="text/csv", key=f"dl_{key}")


def _lookup(db) -> None:
    st.caption("Enter a batch number to see everything connected to it.")
    c1, _ = st.columns([1, 2])
    batch = c1.text_input("Batch ID", key="trace_batch", placeholder="e.g. B-2025-00012")
    if not batch:
        return
    trace = integration.batch_trace(db, batch)
    if trace["batch"].empty:
        st.warning(f"Batch {batch.strip().upper()} is not in the clean data. It may not have been "
                   "loaded, or it may be held for review (see Data Cleaning).")
        return
    b = trace["batch"].iloc[0]
    st.markdown(f"### {ui.esc(b['batch_id'])}  {ui.status_badge(b['dq_status'])}",
                unsafe_allow_html=True)
    if b["needs_review"]:
        st.warning(f"Flagged for review: {b['dq_notes']}")
    sections = [("Production order", "order", "production_orders"),
                ("Formulation version", "formulation", "formulations"),
                ("Machine", "machine", "equipment"),
                ("Laboratory tests", "lab_tests", "lab_tests"),
                ("Material lots used", "materials", "material_consumption")]
    st.markdown("**Batch record**")
    ui.show_table(ui.friendly_columns(trace["batch"], "production_batches"))
    for title, k, ds in sections:
        st.markdown(f"**{title}**")
        df = trace.get(k)
        if df is None or df.empty:
            st.caption("None found.")
        else:
            ui.show_table(ui.friendly_columns(df, ds))


def render() -> None:
    ui.page_header("Data Integration", "Clean datasets connected through batch, order, "
                   "formulation, machine and material lot identifiers.")
    db = ui.get_db()
    c1, _ = st.columns([1, 3])
    if c1.button("Refresh connected data", key="rebuild"):
        with st.spinner("Connecting datasets"):
            counts = ui.get_pipeline().rebuild_integration()
        _read.clear()
        _health_table.clear()
        st.success("Updated: " + ", ".join(f"{v:,} {k.replace('integrated_', '').replace('_', ' ')}"
                                           f" rows" for k, v in counts.items()))
    tabs = st.tabs(["Relationship health", "Batch overview", "Lab results with batch details",
                    "Material traceability", "Batch lookup"])
    with tabs[0]:
        _health(db)
    with tabs[1]:
        _overview(db)
    with tabs[2]:
        _detail(db, "integrated_lab_detail",
                "One row per laboratory test, with the batch it belongs to.",
                "integrated_lab_detail.csv", "lab")
    with tabs[3]:
        _detail(db, "integrated_material_trace",
                "One row per material consumption record, with lot and batch details.",
                "integrated_material_trace.csv", "mat")
    with tabs[4]:
        _lookup(db)
