"""Data Upload: choose a dataset, preview a CSV, check its columns and process it."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from compound_intelligence.core.schemas import DATASETS, PROCESSING_ORDER
from compound_intelligence.data.ingestion import IngestionError

from .. import components as ui


def _go(page: str) -> None:
    st.session_state["nav"] = page


def render() -> None:
    ui.page_header("Data Upload", "Add a CSV file. You will see a preview and a column check "
                   "before anything is processed.")
    ui.illustrative_notice()
    pipe = ui.get_pipeline()

    keys = PROCESSING_ORDER
    default = keys.index(st.session_state.get("upload_dataset", keys[0])) \
        if st.session_state.get("upload_dataset") in keys else 0
    c1, c2 = st.columns([2, 1])
    key = c1.selectbox("1 · Which data are you uploading?", keys, index=default,
                       format_func=lambda k: DATASETS[k].label, key="upload_dataset_select")
    who = c2.text_input("Your name (optional, recorded in the audit trail)", key="upload_who",
                        max_chars=100)
    spec = DATASETS[key]
    st.caption(f"{spec.description}  Typically provided by: {spec.owner}.")

    missing = pipe.missing_parents(spec)
    if missing:
        names = ", ".join(DATASETS[m].label for m in missing)
        st.warning(f"**Load {names} first.** {spec.label} refers to {names}; those records are "
                   "needed to check the links. You can still preview your file.")

    upload = st.file_uploader("2 · Choose a CSV file", type=["csv"], key=f"uploader_{key}",
                              help="Export from Excel with File → Save As → CSV UTF-8.")
    if upload is None:
        st.info("Need the right layout? Download a template on the **Data Sources** page.")
        return

    data = upload.getvalue()
    try:
        prev = pipe.preview(key, upload.name, data)
    except IngestionError as exc:
        st.error(f"**This file can't be used.** {exc}")
        return

    st.subheader("3 · Check the file")
    ui.card_row([("Rows", f"{len(prev.frame):,}", "data rows found"),
                 ("Columns", f"{len(prev.frame.columns)}", "in the file"),
                 ("Recognized columns", f"{len(prev.headers.mapping)} of {len(spec.fields)}",
                  "matched to this dataset"),
                 ("File size", f"{len(data) / 1024:,.1f} KB", prev.encoding.upper())])
    st.write("")
    for note in prev.notes:
        st.info(note)

    cols = []
    for col in prev.frame.columns:
        target = prev.headers.mapping.get(col)
        cols.append({"Column in your file": col,
                     "Recognized as": spec.get(target).label if target else "—",
                     "Result": ("✓ Matched" if target == col else "✓ Matched (renamed)")
                     if target else "Not used (kept in the original record)"})
    for name in prev.headers.missing_required:
        cols.append({"Column in your file": "(missing)", "Recognized as": spec.get(name).label,
                     "Result": "✗ Required column missing"})
    for name in prev.headers.missing_optional:
        cols.append({"Column in your file": "(missing)", "Recognized as": spec.get(name).label,
                     "Result": "Optional column missing"})
    with st.expander("Column check", expanded=not prev.headers.ok):
        ui.show_table(pd.DataFrame(cols))

    if prev.header_problem:
        st.error(f"**The columns don't match {spec.label}.** {prev.header_problem}")
        return
    st.success("All required columns are present.")
    if prev.headers.missing_optional:
        st.warning("Some optional columns are missing; those values will be blank.")

    st.markdown("**Preview (first 20 rows, exactly as in your file)**")
    ui.show_table(prev.frame.head(20))

    reimport = False
    if prev.previous_imports:
        ids = ", ".join(f"#{p['import_id']}" for p in prev.previous_imports)
        st.warning(f"**This exact file was already imported** (import {ids}). Importing it again "
                   "will not create duplicates — records already loaded are skipped — but it is "
                   "usually not needed.")
        reimport = st.checkbox("Import again anyway (for example, after related data was fixed)",
                               key=f"reimport_{key}")

    st.subheader("4 · Process")
    disabled = bool(missing) or (bool(prev.previous_imports) and not reimport)
    if st.button("Check and load this file", type="primary", disabled=disabled,
                 key=f"process_{key}"):
        bar = st.progress(0.0, text="Starting")
        summary = pipe.process(key, upload.name, data, uploaded_by=who, allow_reimport=reimport,
                               progress=lambda f, t: bar.progress(min(max(f, 0.0), 1.0), text=t))
        bar.empty()
        st.session_state["last_import_id"] = summary.import_id
        if summary.import_id:
            st.session_state["last_import_message"] = summary.message
        if not summary.succeeded:
            st.error(f"**{summary.status}.** {summary.message}")
            return
        if summary.rows_quarantined:
            st.warning(f"**Processed — some records need review.** {summary.message}")
        elif summary.warnings:
            st.success(f"**Processed.** {summary.message} Some records are flagged for review.")
        else:
            st.success(f"**Processed.** {summary.message}")
        for n in summary.notes:
            st.info(n)
        ui.card_row([("Loaded", f"{summary.rows_loaded:,}", "now in clean data"),
                     ("Flagged for review", f"{summary.rows_with_warnings:,}", "loaded with warnings"),
                     ("Held for review", f"{summary.rows_quarantined:,}", "in quarantine"),
                     ("Already loaded", f"{summary.rows_already_loaded:,}", "identical, skipped")])
        st.write("")
        b1, b2, _ = st.columns([1, 1, 2])
        b1.button("See the validation report →", on_click=_go, args=("✅  Data Validation",),
                  key="to_validation")
        b2.button("See records held for review →", on_click=_go, args=("🧹  Data Cleaning",),
                  key="to_cleaning")
    elif disabled and missing:
        st.caption("Processing is available once the related datasets are loaded.")
