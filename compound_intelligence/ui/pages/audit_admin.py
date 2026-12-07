"""Audit trail of every processing operation, plus a guarded demo reset."""
from __future__ import annotations

import streamlit as st

from compound_intelligence.core import config
from compound_intelligence.data import reporting

from .. import components as ui

ACTION_LABELS = {
    "FILE_RECEIVED": "File received", "FILE_REJECTED": "File rejected",
    "DUPLICATE_FILE_BLOCKED": "Duplicate file blocked",
    "WAITING_FOR_PARENT_DATA": "Waiting for related data",
    "PROCESSING_COMPLETED": "Processing completed", "PROCESSING_FAILED": "Processing failed",
    "INTEGRATION_REBUILT": "Connected data refreshed",
    "QUARANTINE_REVIEWED": "Held record reviewed", "DATABASE_RESET": "Database reset",
}


def render() -> None:
    ui.page_header("Audit Trail & Admin", "A permanent record of every file received, check run, "
                   "review and change.")
    ui.illustrative_notice()
    db = ui.get_db()
    log = db.read_df("audit_log", order_by="-audit_id")
    if log.empty:
        st.info("No activity yet.")
    else:
        log["action"] = log["action"].map(lambda a: ACTION_LABELS.get(a, a))
        log["dataset"] = log["dataset"].map(lambda d: ui.dataset_label(d) if d else "—")
        c1, c2 = st.columns([2, 1])
        acts = c1.multiselect("Activity", sorted(log["action"].unique()), key="aud_act",
                              placeholder="All activity")
        who = c2.text_input("Person", key="aud_who")
        view = log[log["action"].isin(acts)] if acts else log
        if who:
            view = view[view["actor"].fillna("").str.contains(who, case=False, regex=False)]
        view = view.rename(columns={"audit_id": "#", "timestamp": "When", "import_id": "Import #",
                                    "dataset": "Dataset", "action": "Activity",
                                    "details": "Details", "actor": "By"})
        ui.show_table(view, height=460, column_config={
            "Details": st.column_config.TextColumn(width="large")})
        st.download_button("Download audit trail (CSV)", reporting.dataframe_csv(view),
                           file_name="audit_trail.csv", mime="text/csv", key="dl_audit")

    st.divider()
    preserved = sum(1 for p in config.raw_files_dir().rglob("*") if p.is_file())
    st.caption(f"Original uploaded files preserved: {preserved:,}.")
    with st.expander("Administration (demo environment)"):
        st.warning("Resetting clears every table, including import history, so the demo can "
                   "start again. Preserved original files are not deleted. This cannot be undone.")
        with st.form("reset_form"):
            who = st.text_input("Your name")
            confirm = st.text_input("Type RESET to confirm")
            if st.form_submit_button("Reset database"):
                if confirm.strip() != "RESET" or not who.strip():
                    st.error("Enter your name and type RESET to confirm.")
                else:
                    db.reset(actor=who.strip())
                    st.session_state.pop("last_import_id", None)
                    st.success("The database was reset.")
