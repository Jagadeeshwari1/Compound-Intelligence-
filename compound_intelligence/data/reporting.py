"""Downloadable reports (CSV and Excel). Cell values are neutralized against spreadsheet
formula injection before export."""
from __future__ import annotations

import io

import pandas as pd

from compound_intelligence.core import config
from compound_intelligence.core.schemas import DATASETS
from compound_intelligence.data.validation import RULE_DESCRIPTIONS

ISSUE_COLUMNS = {
    "source_row_number": "Row in file",
    "record_key": "Record",
    "field": "Field",
    "severity": "Severity",
    "rule_id": "Rule",
    "rule_name": "Check",
    "message": "What was found",
    "observed_value": "Value in file",
}


def _safe(value):
    if isinstance(value, str) and value[:1] in ("=", "+", "@", "\t", "\r"):
        return "'" + value
    if isinstance(value, str) and value[:1] == "-" and len(value) > 1 and \
            not value[1:2].isdigit() and value[1:2] != ".":
        return "'" + value
    return value


def sanitize(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    for c in out.columns:
        if out[c].dtype == object or str(out[c].dtype).startswith("str"):
            out[c] = out[c].map(_safe)
    return out


def field_label(dataset, field):
    if field is None or (isinstance(field, float) and field != field):
        return ""
    spec = DATASETS.get(dataset) if dataset else None
    if spec:
        try:
            return spec.get(field).label
        except KeyError:
            pass
    return field


def friendly_issues(issues: pd.DataFrame, include_rule_id: bool = True) -> pd.DataFrame:
    if issues.empty:
        return pd.DataFrame(columns=[v for k, v in ISSUE_COLUMNS.items()
                                     if include_rule_id or k != "rule_id"])
    df = issues.copy()
    df["field"] = [field_label(d, f) for d, f in zip(df.get("dataset", [None] * len(df)),
                                                    df["field"])]
    df["rule_name"] = df["rule_id"].map(lambda r: RULE_DESCRIPTIONS.get(r, r.replace("_", " ")
                                                                        .capitalize()))
    df["severity"] = df["severity"].str.capitalize()
    order = {"Error": 0, "Warning": 1, "Info": 2}
    df["_o"] = df["severity"].map(order)
    df = df.sort_values(["_o", "source_row_number"], na_position="first")
    df["source_row_number"] = df["source_row_number"].map(
        lambda v: "File" if pd.isna(v) else int(v))
    cols = [c for c in ISSUE_COLUMNS if include_rule_id or c != "rule_id"]
    return df[cols].rename(columns=ISSUE_COLUMNS)


def issues_csv(issues: pd.DataFrame) -> bytes:
    return sanitize(friendly_issues(issues)).to_csv(index=False).encode("utf-8-sig")


def import_report_xlsx(db, import_id: int) -> bytes:
    imp = db.get_import(import_id) or {}
    dataset = DATASETS.get(imp.get("dataset", ""), None)
    issues = db.read_df("validation_issues", where={"import_id": import_id})
    quarantine = db.read_df("quarantine_records", where={"import_id": import_id})
    transforms = db.read_df("transformation_log", where={"import_id": import_id})
    summary = pd.DataFrame([
        ("Report", "Validation report"),
        ("Notice", f"{config.DISCLAIMER_TITLE}. {config.DISCLAIMER}"),
        ("Import number", import_id),
        ("Dataset", dataset.label if dataset else imp.get("dataset")),
        ("File", imp.get("original_filename")),
        ("Uploaded by", imp.get("uploaded_by") or "-"),
        ("Uploaded at", str(imp.get("uploaded_at"))),
        ("Processed at", str(imp.get("processed_at"))),
        ("Status", imp.get("status")),
        ("Rows received", imp.get("rows_uploaded")),
        ("Rows loaded", imp.get("rows_loaded")),
        ("…of which flagged for review", imp.get("rows_with_warnings")),
        ("Rows held in quarantine", imp.get("rows_quarantined")),
        ("Rows already loaded (skipped)", imp.get("rows_already_loaded")),
        ("Errors", imp.get("error_count")),
        ("Warnings", imp.get("warning_count")),
        ("Information notes", imp.get("info_count")),
        ("Summary", imp.get("message")),
    ], columns=["Item", "Value"])
    q = quarantine[["source_row_number", "record_key", "reason", "review_status",
                    "review_notes"]].rename(columns={
                        "source_row_number": "Row in file", "record_key": "Record",
                        "reason": "Why it is held", "review_status": "Review status",
                        "review_notes": "Review notes"}) if not quarantine.empty else \
        pd.DataFrame(columns=["Row in file", "Record", "Why it is held"])
    if not transforms.empty:
        transforms["field"] = [field_label(d, f) for d, f in
                               zip(transforms["dataset"], transforms["field"])]
    t = transforms[["source_row_number", "record_key", "field", "transformation",
                    "original_value", "new_value"]].rename(columns={
                        "source_row_number": "Row in file", "record_key": "Record",
                        "field": "Field", "transformation": "Change",
                        "original_value": "Original value", "new_value": "New value"}) \
        if not transforms.empty else pd.DataFrame(columns=["Row in file", "Change"])
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xw:
        sanitize(summary).to_excel(xw, sheet_name="Summary", index=False)
        sanitize(friendly_issues(issues)).to_excel(xw, sheet_name="Issues", index=False)
        sanitize(q).to_excel(xw, sheet_name="Quarantine", index=False)
        sanitize(t).to_excel(xw, sheet_name="Changes made", index=False)
        for ws in xw.book.worksheets:
            for col in ws.columns:
                width = max((len(str(c.value)) for c in col[:200] if c.value is not None),
                            default=8)
                ws.column_dimensions[col[0].column_letter].width = min(max(10, width + 2), 80)
    return buf.getvalue()


def dataframe_csv(df: pd.DataFrame) -> bytes:
    return sanitize(df).to_csv(index=False).encode("utf-8-sig")
