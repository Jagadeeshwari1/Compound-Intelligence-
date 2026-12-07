"""KPI definitions: what every number in the application means and how it is calculated.

Read straight from core.kpi_definitions, the same registry the cards and reports use, so this
page cannot drift from the numbers.
"""
from __future__ import annotations

import pandas as pd
import streamlit as st

from compound_intelligence.core.kpi_definitions import KPI_AREAS, KPIS, SNAPSHOT
from compound_intelligence.data import reporting
from compound_intelligence.overview.executive import target_text
from compound_intelligence.overview.reports import definitions_table

from .. import components as ui
from .. import navigation as nav


def render() -> None:
    ui.page_header("KPI definitions", "What every number means, how it is calculated and "
                   "when it needs attention. The same definitions are used on every page and "
                   "in every report.")
    ui.illustrative_notice()
    st.markdown(f"{ui.badge('On track')} &nbsp; {ui.badge('Watch')} &nbsp; "
                f"{ui.badge('Act now')} &nbsp; Status thresholds are illustrative. "
                "**Period** KPIs follow the date and compound filters and are compared with "
                "the previous period of the same length; **Now** KPIs describe the situation "
                "at the latest data.", unsafe_allow_html=True)
    for area, keys in KPI_AREAS.items():
        st.subheader(area)
        rows = [{"KPI": KPIS[k].label, "What it means": KPIS[k].definition,
                 "How it is calculated": KPIS[k].formula, "Status": target_text(k),
                 "Scope": "Now" if k in SNAPSHOT else "Period"} for k in keys]
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch",
                     column_config={"What it means": st.column_config.TextColumn(width="large"),
                                    "How it is calculated": st.column_config.TextColumn(
                                        width="large")})
    st.download_button("Download all definitions (CSV)",
                       reporting.dataframe_csv(definitions_table()), "kpi_definitions.csv",
                       "text/csv", key="kpi_dl")
    st.caption("Alert rules have their own rule book on the Alerts page (Rules tab).")
    st.button("Open the alert rules →", on_click=ui.go_to, args=(nav.ALERTS,),
              key="kpi_to_alerts")
