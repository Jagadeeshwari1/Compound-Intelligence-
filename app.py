"""Compound Intelligence (Streamlit entry point).

Run with:  streamlit run app.py
"""
from __future__ import annotations

import streamlit as st

from compound_intelligence.core import config
from compound_intelligence.db.database import DatabaseError
from compound_intelligence.ui import components as ui
from compound_intelligence.ui.pages import (
    alerts,
    audit_admin,
    data_cleaning,
    data_integration,
    data_sources,
    data_upload,
    data_validation,
    home,
    operations,
    pipeline_monitoring,
    predictions,
)

st.set_page_config(page_title=config.APP_NAME, page_icon="🧪",
                   layout="wide", initial_sidebar_state="expanded")
ui.inject_css()

PAGES = {
    "🏠  Home": home,
    "🏭  Operations": operations,
    "🔮  Predictions": predictions,
    "🚨  Alerts": alerts,
    "🗂️  Data Sources": data_sources,
    "⬆️  Data Upload": data_upload,
    "✅  Data Validation": data_validation,
    "🧹  Data Cleaning": data_cleaning,
    "🔗  Data Integration": data_integration,
    "📈  Pipeline Monitoring": pipeline_monitoring,
    "📜  Audit Trail & Admin": audit_admin,
}

with st.sidebar:
    st.markdown(f'<div class="ci-brand">{config.APP_NAME}</div>'
                f'<div class="ci-brand-sub">{config.APP_SUBTITLE}</div>', unsafe_allow_html=True)
    if "nav" in st.session_state and st.session_state["nav"] not in PAGES:
        del st.session_state["nav"]
    choice = st.radio("Go to", list(PAGES), key="nav", label_visibility="collapsed")
    st.divider()
    st.caption(config.ILLUSTRATIVE_NOTICE)
    st.caption("Decision support only: this tool never approves or rejects batches or changes "
               "production. Records flagged here need review by an authorized person.")

try:
    PAGES[choice].render()
except DatabaseError as exc:
    st.error(f"The database could not be reached: {exc}. Please contact your administrator.")
