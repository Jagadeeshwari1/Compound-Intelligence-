"""Data Validation: what was found in each imported file."""
from __future__ import annotations

import plotly.graph_objects as go
import streamlit as st

from compound_intelligence.core.schemas import DATASETS
from compound_intelligence.data import reporting

from .. import components as ui


def render() -> None:
    ui.page_header("Data Validation", "What the checks found in each file. Errors are held for "
                   "review, warnings are loaded and flagged, information notes need no action.")
    ui.illustrative_notice()
    db = ui.get_db()
    import_id = ui.select_import(db, key="val_import")
    if import_id is None:
        return
    imp = db.get_import(import_id)
    spec = DATASETS.get(imp["dataset"])

    st.markdown(f"**Status:** {ui.status_badge(imp['status'])}  &nbsp; {imp.get('message') or ''}",
                unsafe_allow_html=True)
    ui.card_row([
        ("Rows received", f"{imp['rows_uploaded'] or 0:,}", imp["original_filename"]),
        ("Loaded", f"{imp['rows_loaded'] or 0:,}",
         f"{imp['rows_with_warnings'] or 0:,} flagged for review"),
        ("Held for review", f"{imp['rows_quarantined'] or 0:,}", "in quarantine"),
        ("Already loaded", f"{imp['rows_already_loaded'] or 0:,}", "identical, skipped"),
    ])
    st.write("")
    ui.card_row([
        ("Errors", f"{imp['error_count'] or 0:,}", "record held for review"),
        ("Warnings", f"{imp['warning_count'] or 0:,}", "record loaded, please review"),
        ("Information", f"{imp['info_count'] or 0:,}", "standardizations and notes"),
    ])
    st.write("")

    issues = db.read_df("validation_issues", where={"import_id": import_id})
    friendly = reporting.friendly_issues(issues, include_rule_id=False)

    d1, d2, _ = st.columns([1, 1, 2])
    d1.download_button("Download report (Excel)", reporting.import_report_xlsx(db, import_id),
                       file_name=f"validation_report_import_{import_id}.xlsx",
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                       type="primary", key="dl_xlsx")
    d2.download_button("Download issues (CSV)", reporting.issues_csv(issues),
                       file_name=f"validation_issues_import_{import_id}.csv", mime="text/csv",
                       key="dl_csv")

    if friendly.empty:
        st.success("No issues were found in this file.")
        return

    tab_issues, tab_chart, tab_records = st.tabs(["Issues found", "Summary chart",
                                                  "Records and their status"])
    with tab_issues:
        f1, f2, f3 = st.columns([1, 2, 1])
        sev = f1.multiselect("Severity", ["Error", "Warning", "Info"],
                             default=["Error", "Warning"], key="val_sev")
        checks = sorted(friendly["Check"].unique())
        chk = f2.multiselect("Check", checks, key="val_check", placeholder="All checks")
        search = f3.text_input("Find a record", key="val_search", placeholder="e.g. B-2025-00012")
        view = friendly[friendly["Severity"].isin(sev)] if sev else friendly
        if chk:
            view = view[view["Check"].isin(chk)]
        if search:
            view = view[view["Record"].fillna("").str.contains(search.strip(), case=False,
                                                                 regex=False)]
        st.caption(f"Showing {len(view):,} of {len(friendly):,} issues. 'Row in file' counts data "
                   "rows, not the header.")
        ui.show_table(view, height=460, column_config={
            "What was found": st.column_config.TextColumn(width="large")})

    with tab_chart:
        counts = friendly.groupby(["Check", "Severity"]).size().reset_index(name="Issues")
        order = counts.groupby("Check")["Issues"].sum().sort_values().index.tolist()
        fig = go.Figure()
        for s in ("Error", "Warning", "Info"):
            part = counts[counts["Severity"] == s].set_index("Check").reindex(order).fillna(0)
            fig.add_bar(y=order, x=part["Issues"], name=s, orientation="h",
                        marker_color=ui.SEVERITY_COLORS[s],
                        hovertemplate="%{y}<br>" + s + ": %{x:,}<extra></extra>")
        fig.update_layout(barmode="stack", title="Issues by check and severity",
                          xaxis_title="Number of issues")
        st.plotly_chart(ui.style_figure(fig, height=max(320, 34 * len(order) + 120)),
                        key="val_chart")

    with tab_records:
        if spec is None:
            return
        recs = db.read_df(spec.validated_table, where={"import_id": import_id},
                          order_by="source_row_number")
        if recs.empty:
            st.info("No records were stored for this import.")
            return
        status = st.radio("Show", ["All", "Error", "Warning", "Valid"], horizontal=True,
                          key="val_rec_status")
        if status != "All":
            recs = recs[recs["validation_status"] == status]
        cols = ["source_row_number", "validation_status", "error_count", "warning_count"] + \
            spec.field_names
        st.caption("Values are shown exactly as received (column names standardized).")
        ui.show_table(ui.friendly_columns(recs[cols].rename(columns={
            "validation_status": "Result", "error_count": "Errors",
            "warning_count": "Warnings"}), spec.key), height=460)
        st.download_button("Download these records (CSV)",
                           reporting.dataframe_csv(recs[cols]),
                           file_name=f"records_import_{import_id}_{status.lower()}.csv",
                           mime="text/csv", key="dl_records")
