"""Compound Intelligence (Streamlit entry point).

Run with:  streamlit run app.py
"""
from __future__ import annotations

import streamlit as st

from compound_intelligence.core import config
from compound_intelligence.db import snapshot
from compound_intelligence.db.database import DatabaseError
from compound_intelligence.ui import components as ui
from compound_intelligence.ui import global_filters
from compound_intelligence.ui import navigation as nav
from compound_intelligence.ui.pages import (
    alerts,
    audit_admin,
    data_cleaning,
    data_integration,
    data_sources,
    data_upload,
    data_validation,
    home,
    kpi_definitions,
    operations,
    overview,
    pipeline_monitoring,
    predictions,
)

st.set_page_config(page_title=config.APP_NAME, page_icon="🧪",
                   layout="wide", initial_sidebar_state="auto")
ui.inject_css()

@st.cache_resource(show_spinner=False)
def _prepare_demo_data() -> tuple[dict | None, str | None]:
    """First start on a fresh server (e.g. after the host restarts the app): unpack the
    synthetic demo snapshot if there is no data yet. Runs once per server process."""
    try:
        with st.spinner("Preparing the synthetic demo data (first start only, a few "
                        "seconds)…"):
            return snapshot.ensure_installed(), None
    except snapshot.SnapshotError as exc:
        return None, str(exc)


_installed, _snapshot_problem = _prepare_demo_data()

PAGES = {
    nav.OVERVIEW: overview, nav.OPERATIONS: operations, nav.PREDICTIONS: predictions,
    nav.ALERTS: alerts, nav.KPI_DEFINITIONS: kpi_definitions,
    nav.HOME: home, nav.DATA_SOURCES: data_sources, nav.DATA_UPLOAD: data_upload,
    nav.DATA_VALIDATION: data_validation, nav.DATA_CLEANING: data_cleaning,
    nav.DATA_INTEGRATION: data_integration, nav.PIPELINE: pipeline_monitoring,
    nav.AUDIT: audit_admin,
}


def _picked(key: str) -> None:
    if st.session_state.get(key):
        st.session_state["page"] = st.session_state[key]


def _default_page() -> str:
    try:
        has_data = ui.get_db().clean_count("production_batches") > 0
    except DatabaseError:
        has_data = False
    return nav.OVERVIEW if has_data else nav.HOME


if st.session_state.get("page") not in PAGES:
    st.session_state["page"] = _default_page()
page = st.session_state["page"]
# one menu in two groups: exactly one page is selected across both
st.session_state["nav_main"] = page if page in nav.DECISIONS else None
st.session_state["nav_data"] = page if page in nav.DATA else None

with st.sidebar:
    st.markdown(f'<div class="ci-brand">{config.APP_NAME}</div>'
                f'<div class="ci-brand-sub">{config.APP_SUBTITLE}</div>', unsafe_allow_html=True)
    st.radio("Decisions", nav.DECISIONS, key="nav_main", on_change=_picked,
             args=("nav_main",))
    st.radio("Data & setup", nav.DATA, key="nav_data", on_change=_picked,
             args=("nav_data",))
    st.divider()
    if page in nav.USES_GLOBAL_FILTERS:
        try:
            global_filters.sidebar(ui.get_db())
        except DatabaseError:
            pass
        st.divider()
    st.caption(f"**{config.DISCLAIMER_TITLE}.** Not affiliated with or connected to TCM's "
               "systems. All data is invented for demonstration.")
    st.caption("Decision support only: this tool never approves or rejects batches or changes "
               "production. Records flagged here need review by an authorized person.")

ui.illustrative_notice()        # the synthetic-data disclaimer, on every page
if _snapshot_problem:
    st.warning(f"The demo data could not be prepared automatically: {_snapshot_problem} "
               "You can still load the small sample from the Home page.")
try:
    PAGES[page].render()
except DatabaseError as exc:
    ui.database_problem(exc)
