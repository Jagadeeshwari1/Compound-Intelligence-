"""Home: what the application does and a quick start."""
from __future__ import annotations

import streamlit as st

from compound_intelligence.core import config
from compound_intelligence.core.schemas import DATASETS, PROCESSING_ORDER

from .. import components as ui
from .. import navigation as nav


def _go(page: str) -> None:
    ui.go_to(page)


def render() -> None:
    ui.page_header(f"Welcome to {config.APP_NAME}",
                   "Production, laboratory, inventory, equipment and order data in one checked, "
                   "traceable place, with dashboards, predictions and alerts on top.")
    ui.illustrative_notice()
    db = ui.get_db()
    loaded = db.loaded_datasets()
    hist = db.import_history_df()
    pending = db.count_where("quarantine_records", review_status="Pending review")

    ui.card_row([
        ("Datasets loaded", f"{sum(1 for v in loaded.values() if v)} of {len(DATASETS)}",
         "Each dataset can be updated at any time"),
        ("Records in clean data", f"{sum(loaded.values()):,}", "Checked and standardized"),
        ("Files imported", f"{len(hist):,}", "Every original file is preserved"),
        ("Records awaiting review", f"{pending:,}", "Held in quarantine, not loaded"),
    ])
    st.write("")

    st.subheader("What you can do here")
    tiles = [(nav.OVERVIEW, "The whole plant on one page: status per area, what needs "
                            "attention, the records behind every number, a report."),
             (nav.OPERATIONS, "Output, plan, cycle times, mixer downtime and order delivery, "
                              "with filters."),
             (nav.PREDICTIONS, "Estimated hardness, batch quality risk and unusual mixer "
                               "behaviour, with how each model was tested."),
             (nav.ALERTS, "Problems worth a look, why they were raised, what to check, and "
                          "who is on it.")]
    cols = st.columns(4)
    for col, (page, text) in zip(cols, tiles, strict=True):
        with col, st.container(border=True):
            st.markdown(f"**{page.split('  ')[-1]}**")
            st.caption(text)
            st.button("Open →", key=f"home_{page}", on_click=_go, args=(page,),
                      disabled=not any(loaded.values()), width="stretch")
    st.write("")

    left, right = st.columns([3, 2], gap="large")
    with left:
        st.subheader("How data gets in")
        st.markdown(
            "1. **Upload** a CSV file for a dataset (Data Upload).\n"
            "2. The file is **checked**: missing values, duplicates, dates, units, impossible "
            "measurements and links to other data (Data Validation).\n"
            "3. Values are **standardized** — dates to one format, units to kg, °C, MPa and "
            "minutes. Every change is recorded (Data Cleaning).\n"
            "4. Records with problems are **held for review**, never deleted or guessed. "
            "Records with warnings are loaded and flagged.\n"
            "5. Clean data is **connected**: batches with their orders, formulation versions, "
            "machines, lab results and material lots (Data Integration).\n"
            "6. **Monitor** every import and its data quality (Pipeline Monitoring)."
        )
        st.subheader("Recommended loading order")
        st.caption("Some datasets refer to others, so load them in this order.")
        order = " → ".join(DATASETS[k].label for k in PROCESSING_ORDER)
        st.markdown(f"**{order}**")

    with right:
        st.subheader("Try it with sample data")
        st.write("Load the illustrative sample files (about 7,000 records with deliberate "
                 "data-quality problems) to see every feature working.")
        samples_exist = all((config.SAMPLE_DATA_DIR / DATASETS[k].sample_file).exists()
                            for k in DATASETS)
        if not samples_exist:
            st.warning("Sample files were not found. Ask your administrator to run "
                       "`python scripts/generate_sample_data.py`.")
        already = any(loaded.values())
        if already:
            st.caption("Data is already loaded. Loading the samples again will skip files that "
                       "were already imported.")
        if st.button("Load illustrative sample data", type="primary", disabled=not samples_exist,
                     key="load_samples"):
            bar = st.progress(0.0, text="Starting")
            results = ui.get_pipeline().load_directory(
                progress=lambda f, t: bar.progress(min(max(f, 0.0), 1.0), text=t))
            bar.empty()
            for r in results:
                label = DATASETS[r.dataset].label
                if r.succeeded and r.rows_quarantined:
                    st.warning(f"**{label}** — {r.message}")
                elif r.succeeded:
                    st.success(f"**{label}** — {r.message}")
                elif r.status.startswith("Duplicate"):
                    st.info(f"**{label}** — already imported, skipped.")
                else:
                    st.error(f"**{label}** — {r.message}")
            if results and results[-1].import_id:
                st.session_state["last_import_id"] = results[-1].import_id
        st.divider()
        st.button("Upload my own file →", on_click=_go, args=(nav.DATA_UPLOAD,),
                  key="go_upload")
        st.button("See data quality results →", on_click=_go, args=(nav.DATA_VALIDATION,),
                  key="go_validation")
