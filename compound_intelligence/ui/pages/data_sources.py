"""Data Sources: the datasets, what they contain, and their upload status."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from compound_intelligence.core import config, units
from compound_intelligence.core.schemas import (
    DATASETS,
    FLAG,
    IGNORE,
    LABEL,
    PROCESSING_ORDER,
    REJECT,
)
from compound_intelligence.data import ingestion

from .. import components as ui

RULE_TEXT = {REJECT: "Required", FLAG: "Expected (blank is flagged, never estimated)",
             LABEL: "Optional (blank shown as 'Not recorded')", IGNORE: "Optional",
             "allow": "Optional"}
TYPE_TEXT = {"id": "Identifier", "text": "Text", "category": "Choice from list",
             "int": "Whole number", "float": "Number", "date": "Date", "datetime": "Date and time",
             "unit": "Unit"}


def _field_table(spec) -> pd.DataFrame:
    rows = []
    for f in spec.fields:
        extra = ""
        if f.allowed:
            extra = "Allowed: " + ", ".join(f.allowed)
        if f.kind:
            extra = (f"Standard unit {units.display(units.standard_unit(f.kind))}; accepts "
                     + ", ".join(units.display(u) for u in units.accepted_units(f.kind)))
        if f.hard_min is not None or f.hard_max is not None:
            rng = f"Plausible {f.hard_min:g}–{f.hard_max:g}"
            if f.soft_min is not None:
                rng += f"; typical {f.soft_min:g}–{f.soft_max:g} (illustrative)"
            extra = f"{extra}. {rng}" if extra else rng
        if f.references:
            extra = f"Must match {DATASETS[f.references[0]].label}" + (
                "" if f.reference_required else " (checked, optional)")
        rows.append({"Column name": f.name, "Meaning": f.label, "Type": TYPE_TEXT[f.dtype],
                     "Column in file": "Required" if f.required_column else "Optional",
                     "Value": RULE_TEXT.get(f.missing_rule, "Optional") if f.dtype != "unit"
                     else "Required when a value is given",
                     "Notes": extra or f.description})
    return pd.DataFrame(rows)


def _go_upload(key: str) -> None:
    st.session_state["upload_dataset"] = key
    st.session_state["upload_dataset_select"] = key
    st.session_state["nav"] = "⬆️  Data Upload"


def render() -> None:
    ui.page_header("Data Sources", "The datasets this platform brings together, and where "
                   "each one stands.")
    ui.illustrative_notice()
    db = ui.get_db()
    loaded = db.loaded_datasets()
    hist = db.import_history_df()

    rows = []
    for key in PROCESSING_ORDER:
        spec = DATASETS[key]
        h = hist[hist["dataset"] == key] if not hist.empty else hist
        last = h.iloc[0] if len(h) else None
        rows.append({
            "Dataset": spec.label,
            "What it contains": spec.description,
            "Provided by": spec.owner,
            "Load after": ", ".join(DATASETS[d].label for d in spec.depends_on) or "—",
            "Records loaded": loaded.get(key, 0),
            "Files imported": len(h),
            "Last import": pd.to_datetime(last["uploaded_at"]).strftime("%Y-%m-%d %H:%M")
            if last is not None else "—",
            "Upload status": last["status"] if last is not None else "Not loaded yet",
        })
    ui.show_table(pd.DataFrame(rows), column_config={
        "Records loaded": st.column_config.NumberColumn(format="%d"),
        "What it contains": st.column_config.TextColumn(width="large")})

    st.subheader("Dataset details and templates")
    st.caption("Open a dataset to see the columns it needs. Column names are matched flexibly "
               "(for example 'Batch ID' is recognized as batch_id).")
    for key in PROCESSING_ORDER:
        spec = DATASETS[key]
        with st.expander(f"{spec.label}  ·  {loaded.get(key, 0):,} records loaded"):
            st.markdown(f"{spec.description}  \n**Identifier:** `{spec.primary_key}` · "
                        f"**Typical size:** about {spec.approx_rows:,} records")
            ui.show_table(_field_table(spec))
            c0, c1, c2, _ = st.columns([1, 1, 1, 1])
            c0.button("Upload a file for this dataset", type="primary", key=f"up_{key}",
                      on_click=_go_upload, args=(key,))
            c1.download_button("Download empty template", ingestion.template_csv(spec),
                               file_name=f"template_{spec.sample_file}", mime="text/csv",
                               key=f"tmpl_{key}")
            sample = config.SAMPLE_DATA_DIR / spec.sample_file
            if sample.exists():
                c2.download_button("Download sample file", sample.read_bytes(),
                                   file_name=spec.sample_file, mime="text/csv",
                                   key=f"sample_{key}")
