"""Pipeline Monitoring: processing volumes, status and data quality by dataset."""
from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from compound_intelligence.core.schemas import DATASETS, PROCESSING_ORDER
from compound_intelligence.data import reporting
from compound_intelligence.data.pipeline import STATUS_FAILED, STATUS_REJECTED

from .. import components as ui


def render() -> None:
    ui.page_header("Pipeline Monitoring", "How much data has been processed, its quality, and "
                   "the status of every import.")
    ui.illustrative_notice()
    db = ui.get_db()
    hist = db.import_history_df()
    if hist.empty:
        st.info("No files have been imported yet.")
        return
    done = hist[~hist["status"].isin([STATUS_FAILED, STATUS_REJECTED, "Received"])]
    last = hist.iloc[0]
    last_time = pd.to_datetime(hist["processed_at"].dropna()).max() if \
        hist["processed_at"].notna().any() else None

    ui.card_row([
        ("Records uploaded", f"{int(hist['rows_uploaded'].fillna(0).sum()):,}",
         f"in {len(hist):,} files"),
        ("Records processed", f"{int(done['rows_uploaded'].fillna(0).sum()):,}",
         f"{len(done):,} files completed"),
        ("Valid records", f"{int(done['rows_valid'].fillna(0).sum()):,}", "loaded, no warnings"),
        ("Loaded with warnings", f"{int(done['rows_with_warnings'].fillna(0).sum()):,}",
         "flagged for review"),
    ])
    st.write("")
    ui.card_row([
        ("Held for review", f"{int(done['rows_quarantined'].fillna(0).sum()):,}",
         "rejected / quarantined"),
        ("Warnings raised", f"{int(hist['warning_count'].fillna(0).sum()):,}", "all imports"),
        ("Last processed", last_time.strftime("%Y-%m-%d %H:%M") if last_time is not None else "—",
         f"import #{last['import_id']}"),
        ("Latest status", ui.status_badge(last["status"]), ui.dataset_label(last["dataset"])),
    ])
    failed = hist[hist["status"].isin([STATUS_FAILED, STATUS_REJECTED])]
    if len(failed):
        st.warning(f"{len(failed)} import(s) were rejected or failed. See the import history "
                   "below for the reason.")
    st.write("")

    st.subheader("Data quality by dataset")
    pending = db.read_df("quarantine_records", where={"review_status": "Pending review"})
    rows = []
    for key in PROCESSING_ORDER:
        h = done[done["dataset"] == key]
        hh = hist[hist["dataset"] == key]
        clean = db.clean_df(key)
        flagged = int(clean["needs_review"].sum()) if not clean.empty else 0
        n_pend = int((pending["dataset"] == key).sum()) if not pending.empty else 0
        total = len(clean) + n_pend
        rows.append({
            "Dataset": DATASETS[key].label,
            "Status": hh.iloc[0]["status"] if len(hh) else "Not loaded",
            "Last processed": pd.to_datetime(hh.iloc[0]["processed_at"]).strftime(
                "%Y-%m-%d %H:%M") if len(hh) and pd.notna(hh.iloc[0]["processed_at"]) else "—",
            "Uploaded": int(hh["rows_uploaded"].fillna(0).sum()),
            "In clean data": len(clean),
            "Clean, no flags": len(clean) - flagged,
            "Flagged for review": flagged,
            "Held for review": n_pend,
            "Errors": int(h["error_count"].fillna(0).sum()),
            "Warnings": int(h["warning_count"].fillna(0).sum()),
            "Clean without flags %": round(100 * (len(clean) - flagged) / total, 1) if total else None,
        })
    q = pd.DataFrame(rows)
    fig = go.Figure()
    for col, color in (("Clean, no flags", ui.COLOR_GOOD), ("Flagged for review", ui.COLOR_WARNING),
                       ("Held for review", ui.COLOR_CRITICAL)):
        fig.add_bar(x=q["Dataset"], y=q[col], name=col, marker_color=color,
                    hovertemplate="%{x}<br>" + col + ": %{y:,}<extra></extra>")
    fig.update_layout(barmode="stack", title="Records by data-quality outcome",
                      yaxis_title="Records")
    st.plotly_chart(ui.style_figure(fig, height=380), key="mon_chart")
    ui.show_table(q, column_config={"Clean without flags %": st.column_config.ProgressColumn(
        min_value=0, max_value=100, format="%.1f%%")})

    st.subheader("Import history")
    show = hist[["import_id", "dataset", "original_filename", "uploaded_by", "uploaded_at",
                 "processed_at", "status", "is_reimport", "rows_uploaded", "rows_loaded",
                 "rows_with_warnings", "rows_quarantined", "rows_already_loaded",
                 "error_count", "warning_count", "info_count", "message"]].copy()
    show["dataset"] = show["dataset"].map(ui.dataset_label)
    show = show.rename(columns={
        "import_id": "Import #", "dataset": "Dataset", "original_filename": "File",
        "uploaded_by": "Uploaded by", "uploaded_at": "Uploaded", "processed_at": "Processed",
        "status": "Status", "is_reimport": "Re-import", "rows_uploaded": "Rows",
        "rows_loaded": "Loaded", "rows_with_warnings": "Flagged",
        "rows_quarantined": "Held", "rows_already_loaded": "Skipped (already loaded)",
        "error_count": "Errors", "warning_count": "Warnings", "info_count": "Info",
        "message": "Summary"})
    ui.show_table(show, height=360, column_config={
        "Summary": st.column_config.TextColumn(width="large")})
    st.download_button("Download import history (CSV)", reporting.dataframe_csv(show),
                       file_name="import_history.csv", mime="text/csv", key="dl_hist")
