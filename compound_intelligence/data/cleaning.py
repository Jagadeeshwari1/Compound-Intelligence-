"""Cleaning and standardization.

Cleaning works on a *copy* of the validated data; the raw and validated layers are never
changed. Every value change is written to the transformation log. Rules:

* column names are mapped to canonical names (done at ingestion, logged by the pipeline)
* identifiers: trimmed and upper-cased
* categories: matched case-insensitively to the allowed spelling
* dates: converted to ISO 8601
* measurements: converted to standard units (kg, °C, MPa, min) only when the unit is recognized
* blank engineering measurements stay blank — they are never estimated
* descriptive categories with the "label" rule are filled with "Not recorded"
* records with any error, and exact duplicate copies, go to quarantine for human review
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field

import pandas as pd

from compound_intelligence.core import units
from compound_intelligence.core.parsing import clean_text, format_date, format_datetime, is_missing, normalize_category, \
    parse_datetime, parse_number
from compound_intelligence.core.schemas import LABEL, NOT_RECORDED, DatasetSpec
from compound_intelligence.data.validation import ERROR, WARNING, ValidationResult, normalize_id


@dataclass
class CleanResult:
    records: list[dict] = field(default_factory=list)          # typed rows for clean table
    quarantined: list[dict] = field(default_factory=list)
    transformations: list[dict] = field(default_factory=list)

    @property
    def frame(self) -> pd.DataFrame:
        return pd.DataFrame(self.records)


def _log(log: list, row: int, key, field_name, transformation, original, new):
    log.append({
        "source_row_number": row,
        "record_key": key,
        "field": field_name,
        "transformation": transformation,
        "original_value": None if original is None else str(original),
        "new_value": None if new is None else str(new),
    })


def _fmt(v: float) -> str:
    return f"{v:g}"


def payload_of(frame: pd.DataFrame, idx) -> str:
    return json.dumps({c: frame.at[idx, c] for c in frame.columns}, ensure_ascii=False)


def clean(spec: DatasetSpec, frame: pd.DataFrame, vresult: ValidationResult) -> CleanResult:
    result = CleanResult()
    pk = spec.primary_key
    cm = spec.category_measurement

    for idx in frame.index:
        row = vresult.row_numbers[idx]
        rec = frame.loc[idx]
        key = normalize_id(rec[pk])
        row_issues = vresult.issues_for_row(row)
        errors = [i for i in row_issues if i.severity == ERROR]
        warnings = [i for i in row_issues if i.severity == WARNING]

        if idx in vresult.exact_duplicate_of and idx not in vresult.key_conflict_rows:
            first_row = vresult.row_numbers[vresult.exact_duplicate_of[idx]]
            result.quarantined.append({
                "source_row_number": row, "record_key": key,
                "reason": f"Exact duplicate of row {first_row}",
                "payload_json": payload_of(frame, idx),
            })
            continue
        if errors:
            reason = " | ".join(dict.fromkeys(i.message for i in errors))
            result.quarantined.append({
                "source_row_number": row, "record_key": key,
                "reason": reason[:2000],
                "payload_json": payload_of(frame, idx),
            })
            continue

        log = result.transformations
        out: dict = {}
        for f in spec.fields:
            raw = rec[f.name]
            text = clean_text(raw)
            raw_str = "" if raw is None else str(raw)
            if text is None and raw_str.strip() != "":
                _log(log, row, key, f.name, "Treated placeholder as blank", raw_str, None)

            if f.dtype == "unit":
                continue  # handled with its measurement below

            if text is None:
                if f.dtype == "category" and f.missing_rule == LABEL:
                    out[f.name] = NOT_RECORDED
                    _log(log, row, key, f.name, f"Blank filled with '{NOT_RECORDED}'", None,
                         NOT_RECORDED)
                else:
                    out[f.name] = None
                continue

            if f.dtype == "id":
                value = text.upper()
                if value != raw_str:
                    _log(log, row, key, f.name, "Standardized identifier (trim / upper-case)",
                         raw_str, value)
                out[f.name] = value
            elif f.dtype == "text":
                if text != raw_str:
                    _log(log, row, key, f.name, "Trimmed extra spaces", raw_str, text)
                out[f.name] = text
            elif f.dtype == "category":
                norm = normalize_category(text, list(f.allowed))
                if norm is None:
                    out[f.name] = text  # flagged by validation, kept as recorded
                    if text != raw_str:
                        _log(log, row, key, f.name, "Trimmed extra spaces", raw_str, text)
                else:
                    if norm != raw_str:
                        _log(log, row, key, f.name, "Standardized category spelling",
                             raw_str, norm)
                    out[f.name] = norm
            elif f.dtype in ("int", "float"):
                num = parse_number(text)
                value = num.value
                if "," in text:
                    _log(log, row, key, f.name, "Removed thousands separator", raw_str, _fmt(value))
                if f.unit_field and f.kind:
                    unit_text = clean_text(rec[f.unit_field])
                    canon = units.recognize_unit(f.kind, unit_text)
                    std_unit = units.standard_unit(f.kind)
                    if canon != std_unit:
                        new = units.to_standard(f.kind, value, canon)
                        _log(log, row, key, f.name,
                             f"Unit conversion {units.display(canon)} → {units.display(std_unit)}",
                             f"{_fmt(value)} {unit_text}", f"{_fmt(new)} {units.display(std_unit)}")
                        value = new
                out[f.name] = int(value) if f.dtype == "int" else value
            elif f.dtype in ("date", "datetime"):
                d = parse_datetime(text)
                if d.value is None:  # invalid optional date (warning): left blank
                    out[f.name] = None
                    _log(log, row, key, f.name, "Invalid date left blank", raw_str, None)
                    continue
                value = d.value.date() if f.dtype == "date" else d.value
                iso = format_date(d.value) if f.dtype == "date" else format_datetime(d.value)
                if iso != raw_str and not (f.dtype == "datetime" and raw_str == iso[:16]):
                    _log(log, row, key, f.name, "Standardized date format", raw_str, iso)
                out[f.name] = value

        # Unit columns: record the standard unit actually used
        for f in spec.fields:
            if f.dtype != "unit":
                continue
            raw_unit = rec[f.name]
            dependents = [d for d in spec.fields if d.unit_field == f.name and d.kind]
            new_unit = None
            if dependents:
                kind = dependents[0].kind
                if units.recognize_unit(kind, clean_text(raw_unit)) is not None:
                    new_unit = units.standard_unit(kind)
            elif cm is not None and f.name == cm.unit_field:
                category = out.get(cm.category_field)
                if category in cm.specs:
                    kind = cm.specs[category][0]
                    if out.get(cm.value_field) is not None or \
                            units.recognize_unit(kind, clean_text(raw_unit)) is not None:
                        new_unit = units.standard_unit(kind)
            out[f.name] = new_unit
            if not is_missing(raw_unit) and new_unit is not None and str(raw_unit) != new_unit:
                _log(log, row, key, f.name, "Standardized unit", str(raw_unit), new_unit)

        # Category-dependent measurement conversion (lab results)
        if cm is not None:
            category = out.get(cm.category_field)
            value = out.get(cm.value_field)
            if category in cm.specs and value is not None:
                kind = cm.specs[category][0]
                unit_text = clean_text(rec[cm.unit_field])
                canon = units.recognize_unit(kind, unit_text) if unit_text else units.standard_unit(kind)
                std_unit = units.standard_unit(kind)
                if canon != std_unit:
                    new = units.to_standard(kind, value, canon)
                    _log(log, row, key, cm.value_field,
                         f"Unit conversion {units.display(canon)} → {units.display(std_unit)}",
                         f"{_fmt(value)} {unit_text}", f"{_fmt(new)} {units.display(std_unit)}")
                    out[cm.value_field] = new

        out["source_row_number"] = row
        out["dq_status"] = "Warning" if warnings else "OK"
        out["needs_review"] = bool(warnings)
        notes = " | ".join(dict.fromkeys(i.message for i in warnings))
        out["dq_notes"] = notes[:2000] if notes else None
        result.records.append(out)
    return result
