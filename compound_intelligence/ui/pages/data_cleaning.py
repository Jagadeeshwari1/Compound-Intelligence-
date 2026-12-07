"""Data Cleaning: changes made, records held for review, clean data and the cleaning rules."""
from __future__ import annotations

import json

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from compound_intelligence.core import units
from compound_intelligence.core.schemas import DATASETS, PROCESSING_ORDER
from compound_intelligence.data import reporting

from .. import components as ui

REVIEW_STATUSES = ["Pending review", "Under review", "Resolved – corrected file will be uploaded",
                   "Resolved – record not needed", "Kept on hold"]


def _changes_tab(db) -> None:
    import_id = ui.select_import(db, key="clean_import", label="Import")
    if import_id is None:
        return
    t = db.read_df("transformation_log", where={"import_id": import_id})
    if t.empty:
        st.success("No values needed to be changed in this file.")
        return
    summary = t.groupby("transformation").size().sort_values().reset_index(name="Changes")
    fig = go.Figure(go.Bar(y=summary["transformation"], x=summary["Changes"], orientation="h",
                           marker_color=ui.SERIES[0],
                           hovertemplate="%{y}: %{x:,}<extra></extra>"))
    fig.update_layout(title="Changes made, by type", xaxis_title="Number of values changed")
    st.plotly_chart(ui.style_figure(fig, height=max(260, 34 * len(summary) + 110)),
                    key="clean_chart")
    kinds = st.multiselect("Type of change", sorted(t["transformation"].unique()),
                           key="clean_kind", placeholder="All types")
    view = (t[t["transformation"].isin(kinds)] if kinds else t).copy()
    view["field"] = [reporting.field_label(d, f) for d, f in zip(view["dataset"], view["field"], strict=True)]
    view = view[["source_row_number", "record_key", "field", "transformation", "original_value",
                 "new_value"]].rename(columns={
                     "source_row_number": "Row in file", "record_key": "Record",
                     "field": "Field", "transformation": "Change",
                     "original_value": "Original value", "new_value": "New value"})
    view["Row in file"] = view["Row in file"].map(lambda v: "File" if pd.isna(v) else int(v))
    st.caption("The original values are always kept in the raw records and the preserved file.")
    ui.show_table(view, height=420)
    st.download_button("Download change log (CSV)", reporting.dataframe_csv(view),
                       file_name=f"change_log_import_{import_id}.csv", mime="text/csv",
                       key="dl_changes")


def _quarantine_tab(db) -> None:
    q = db.read_df("quarantine_records", order_by="-quarantine_id")
    if q.empty:
        st.success("No records are held for review.")
        return
    c1, c2, c3 = st.columns([1, 1, 1])
    ds = c1.selectbox("Dataset", ["All"] + PROCESSING_ORDER, key="q_ds",
                      format_func=lambda k: "All datasets" if k == "All" else DATASETS[k].label)
    st_filter = c2.selectbox("Review status", ["All"] + REVIEW_STATUSES, index=1, key="q_status")
    search = c3.text_input("Find a record", key="q_search")
    view = q
    if ds != "All":
        view = view[view["dataset"] == ds]
    if st_filter != "All":
        view = view[view["review_status"] == st_filter]
    if search:
        view = view[view["record_key"].fillna("").str.contains(search.strip(), case=False,
                                                                regex=False)]
    st.caption(f"{len(view):,} records. These were **not** loaded into the clean data. Nothing "
               "has been deleted: the original rows are preserved.")
    table = view[["quarantine_id", "dataset", "import_id", "source_row_number", "record_key",
                  "reason", "review_status", "reviewed_by"]].copy()
    table["dataset"] = table["dataset"].map(ui.dataset_label)
    table = table.rename(columns={"quarantine_id": "Hold #", "dataset": "Dataset",
                                  "import_id": "Import #", "source_row_number": "Row in file",
                                  "record_key": "Record", "reason": "Why it is held",
                                  "review_status": "Review status", "reviewed_by": "Reviewed by"})
    ui.show_table(table, height=380, column_config={
        "Why it is held": st.column_config.TextColumn(width="large")})
    st.download_button("Download held records (CSV)", reporting.dataframe_csv(table),
                       file_name="records_held_for_review.csv", mime="text/csv", key="dl_q")

    st.markdown("#### Review a held record")
    st.caption("Recording a review does not change or release the record. To load a corrected "
               "record, fix it in the source file and upload the file again.")
    ids = view["quarantine_id"].tolist()
    if not ids:
        return
    labels = {int(r.quarantine_id): f"#{r.quarantine_id} · {ui.dataset_label(r.dataset)} · "
              f"{r.record_key or 'no identifier'}" for r in view.itertuples()}
    qid = st.selectbox("Record", list(labels), format_func=labels.get, key="q_pick")
    rec = q[q["quarantine_id"] == qid].iloc[0]
    left, right = st.columns([3, 2], gap="large")
    with left:
        st.markdown(f"**Why it is held:** {rec['reason']}")
        payload = json.loads(rec["payload_json"])
        ui.show_table(pd.DataFrame({"Field": list(payload), "Value in file": [
            str(v) for v in payload.values()]}), height=300)
    with right:
        with st.form(f"review_{qid}"):
            status = st.selectbox("Review status", REVIEW_STATUSES,
                                  index=REVIEW_STATUSES.index(rec["review_status"])
                                  if rec["review_status"] in REVIEW_STATUSES else 0)
            who = st.text_input("Reviewed by", value=rec["reviewed_by"] or "", max_chars=100)
            notes = st.text_area("Notes", value=rec["review_notes"] or "", max_chars=1000)
            if st.form_submit_button("Save review", type="primary"):
                if not who.strip():
                    st.error("Please enter your name.")
                else:
                    db.review_quarantine(int(qid), status, who.strip(), notes.strip())
                    st.success("Review saved and recorded in the audit trail.")
                    st.rerun()


def _clean_data_tab(db) -> None:
    key = st.selectbox("Dataset", PROCESSING_ORDER, format_func=lambda k: DATASETS[k].label,
                       key="cd_ds")
    df = db.clean_df(key)
    if df.empty:
        st.info("This dataset has not been loaded yet.")
        return
    only = st.checkbox("Only records flagged for review", key="cd_flag")
    if only:
        df = df[df["needs_review"] == True]  # noqa: E712
    st.caption(f"{len(df):,} records · values in standard units · dates in ISO format.")
    shown = ui.friendly_columns(df, key)
    ui.show_table(shown, height=460)
    st.download_button("Download clean data (CSV)", reporting.dataframe_csv(df),
                       file_name=f"clean_{key}.csv", mime="text/csv", key="dl_clean")


def _rules_tab() -> None:
    st.markdown("""
**What cleaning does — and doesn't do**

- **Column names** are matched to the standard names (for example *Batch ID* → `batch_id`).
- **Identifiers** have extra spaces removed and are upper-cased (`b-2025-00012 ` → `B-2025-00012`).
- **Choices** are matched to the allowed spelling (`completed` → `Completed`).
- **Dates** are converted to one format, YYYY-MM-DD (slash dates are read as MM/DD/YYYY).
- **Units** are converted to the standard unit only when the unit is recognized.
- **Blank measurements stay blank.** Missing engineering values are never estimated or filled in.
- **Blank descriptive choices** such as shift or priority are shown as *Not recorded*.
- **Exact duplicate rows**: the first is kept, copies are held for review.
- **Records with an error** are held for review (quarantine) and not loaded.
- **Records with a warning** are loaded and flagged *Needs review*.
- **Data already loaded is never overwritten.** A different version of a loaded record is held
  for review.
- **Every change is logged** and the original file and rows are always kept.
""")
    rows = []
    for kind in ("mass", "temperature", "stress", "time"):
        rows.append({"Quantity": kind.capitalize(),
                     "Standard unit": units.display(units.standard_unit(kind)),
                     "Also accepted (converted)": ", ".join(
                         units.display(u) for u in units.accepted_units(kind)
                         if u != units.standard_unit(kind))})
    st.markdown("**Unit standards**")
    ui.show_table(pd.DataFrame(rows))


def render() -> None:
    ui.page_header("Data Cleaning", "How values were standardized, which records are held for "
                   "review, and the resulting clean data.")
    ui.illustrative_notice()
    db = ui.get_db()
    pending = db.count_where("quarantine_records", review_status="Pending review")
    tabs = st.tabs(["Changes made", f"Held for review ({pending:,} pending)", "Clean data",
                    "Cleaning rules"])
    with tabs[0]:
        _changes_tab(db)
    with tabs[1]:
        _quarantine_tab(db)
    with tabs[2]:
        _clean_data_tab(db)
    with tabs[3]:
        _rules_tab()
