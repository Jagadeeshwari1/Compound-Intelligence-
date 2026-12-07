"""Validation rule engine.

Validation only *reads* data and reports issues; it never modifies records. Each issue has
a severity:

* ``error``   – the record is held in quarantine for human review and not loaded
* ``warning`` – the record is loaded but flagged for review
* ``info``    – an observation or a safe, logged standardization
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta

import pandas as pd

from compound_intelligence.core import units
from compound_intelligence.core.parsing import (
    clean_text,
    normalize_category,
    parse_datetime,
    parse_number,
)
from compound_intelligence.core.reference_context import ReferenceContext  # noqa: F401 (re-export)
from compound_intelligence.core.schemas import (
    ALLOW,
    FLAG,
    LAB_TEST_SPECS,
    LABEL,
    REJECT,
    DatasetSpec,
    FieldSpec,
    get_dataset,
)

ERROR, WARNING, INFO = "error", "warning", "info"
SEVERITY_ORDER = {ERROR: 0, WARNING: 1, INFO: 2}
# Identifiers: letters, digits and - _ . / only. Keeps keys safe to show, link and export.
ID_PATTERN = re.compile(r"^[A-Z0-9][A-Z0-9._/-]{0,63}$")

RULE_DESCRIPTIONS = {
    "ID_FORMAT": "An identifier contains characters that are not allowed (letters, digits and "
                 "- _ . / only).",
    "MISSING_KEY": "Record identifier is blank",
    "MISSING_REQUIRED": "Required value is blank",
    "MISSING_MEASUREMENT": "Measurement is blank (not estimated)",
    "MISSING_VALUE": "Value is blank",
    "MISSING_OPTIONAL": "Optional value is blank",
    "INVALID_TYPE": "Value is not a valid number",
    "INVALID_DATE": "Date could not be understood",
    "DATE_FORMAT": "Date in non-standard format (standardized)",
    "DATE_LOGIC": "Dates are in an impossible order",
    "FUTURE_DATE": "Date is in the future",
    "INVALID_CATEGORY": "Value is not in the list of allowed values",
    "UNIT_UNKNOWN": "Unit not recognized",
    "UNIT_CONVERSION": "Non-standard unit (converted)",
    "OUT_OF_RANGE_HARD": "Physically implausible value",
    "OUT_OF_RANGE_SOFT": "Outside typical range (illustrative)",
    "DUPLICATE_EXACT": "Exact duplicate row",
    "DUPLICATE_KEY_CONFLICT": "Same identifier with different values",
    "ALREADY_LOADED": "Already loaded (identical)",
    "EXISTING_KEY_CONFLICT": "Conflicts with a record already loaded",
    "UNMATCHED_REFERENCE": "Linked record not found",
    "REFERENCE_MISMATCH": "Linked records disagree",
    "REFERENCE_CONSISTENCY": "Linked records may be inconsistent",
    "QUANTITY_LOGIC": "Quantities are inconsistent",
    "DURATION": "Unusual duration",
    "DUPLICATE_NATURAL_KEY": "Another record already uses the same business key",
    "SPEC_LOGIC": "Specification limits are inconsistent",
}


@dataclass
class Issue:
    source_row_number: int | None
    record_key: str | None
    field: str | None
    rule_id: str
    severity: str
    message: str
    observed_value: str | None = None

    def as_dict(self) -> dict:
        return {
            "source_row_number": self.source_row_number,
            "record_key": self.record_key,
            "field": self.field,
            "rule_id": self.rule_id,
            "severity": self.severity,
            "message": self.message,
            "observed_value": self.observed_value,
        }


@dataclass
class ValidationResult:
    issues: list[Issue]
    row_numbers: dict[int, int]                 # frame index -> source row number
    exact_duplicate_of: dict[int, int]          # frame index -> index of first occurrence
    key_conflict_rows: set[int]

    def counts_for(self, idx: int) -> dict[str, int]:
        rn = self.row_numbers[idx]
        c = {ERROR: 0, WARNING: 0, INFO: 0}
        for i in self._by_row.get(rn, []):
            c[i.severity] += 1
        return c

    def __post_init__(self):
        self._by_row: dict[int, list[Issue]] = {}
        for i in self.issues:
            self._by_row.setdefault(i.source_row_number, []).append(i)

    def add(self, issue: Issue) -> None:
        self.issues.append(issue)
        self._by_row.setdefault(issue.source_row_number, []).append(issue)

    def issues_for_row(self, source_row_number: int) -> list[Issue]:
        return self._by_row.get(source_row_number, [])

    def status_for(self, idx: int) -> str:
        c = self.counts_for(idx)
        if c[ERROR]:
            return "Error"
        if c[WARNING]:
            return "Warning"
        return "Valid"

    def summary(self) -> dict[str, int]:
        out = {ERROR: 0, WARNING: 0, INFO: 0}
        for i in self.issues:
            out[i.severity] += 1
        return out


def normalize_id(value) -> str | None:
    text = clean_text(value)
    return text.upper() if text is not None else None


def _fmt(value: float) -> str:
    return f"{value:g}"


def _range_issues(row, key, f_name, label, value, hard_min, hard_max, hard_min_excl,
                  soft_min, soft_max, unit_label="") -> list[Issue]:
    out: list[Issue] = []
    u = f" {units.display(unit_label)}" if units.display(unit_label) else ""
    below_hard = hard_min is not None and (value <= hard_min if hard_min_excl else value < hard_min)
    above_hard = hard_max is not None and value > hard_max
    if below_hard or above_hard:
        bound = (f"greater than {_fmt(hard_min)}" if hard_min_excl else
                 f"at least {_fmt(hard_min)}") if below_hard else f"at most {_fmt(hard_max)}"
        out.append(Issue(row, key, f_name, "OUT_OF_RANGE_HARD", ERROR,
                         f"{label} of {_fmt(value)}{u} is not physically plausible "
                         f"(must be {bound}{u}).", _fmt(value)))
        return out
    if (soft_min is not None and value < soft_min) or (soft_max is not None and value > soft_max):
        out.append(Issue(row, key, f_name, "OUT_OF_RANGE_SOFT", WARNING,
                         f"{label} of {_fmt(value)}{u} is outside the typical range "
                         f"{_fmt(soft_min)}–{_fmt(soft_max)}{u} (illustrative limits). "
                         "Please review.", _fmt(value)))
    return out


def _missing_issue(spec: DatasetSpec, f: FieldSpec, row: int, key: str | None) -> Issue | None:
    if f.name == spec.primary_key:
        return Issue(row, key, f.name, "MISSING_KEY", ERROR,
                     f"{f.label} is blank. Every record needs an identifier.")
    if f.missing_rule == REJECT:
        return Issue(row, key, f.name, "MISSING_REQUIRED", ERROR, f"{f.label} is required but blank.")
    if f.missing_rule == FLAG:
        if f.dtype in ("float", "int"):
            return Issue(row, key, f.name, "MISSING_MEASUREMENT", WARNING,
                         f"{f.label} was not recorded. It is left blank and will not be estimated.")
        return Issue(row, key, f.name, "MISSING_VALUE", WARNING, f"{f.label} was not recorded.")
    if f.missing_rule == LABEL:
        return Issue(row, key, f.name, "MISSING_OPTIONAL", INFO,
                     f"{f.label} was not recorded; it will be shown as 'Not recorded'.")
    if f.missing_rule == ALLOW:
        return Issue(row, key, f.name, "MISSING_OPTIONAL", INFO, f"{f.label} is blank (optional).")
    return None  # IGNORE: blank is expected (e.g. not applicable to this asset type)


def _check_measurement_unit(row, key, label, value, unit_text, kind, field_name):
    """Return (standard_value | None, issues)."""
    issues: list[Issue] = []
    if unit_text is None:
        if kind == "dimensionless":
            return value, issues
        issues.append(Issue(row, key, field_name, "MISSING_REQUIRED", ERROR,
                            f"{label} has a value ({_fmt(value)}) but no unit, so it cannot be "
                            "interpreted.", _fmt(value)))
        return None, issues
    canon = units.recognize_unit(kind, unit_text)
    if canon is None:
        accepted = ", ".join(units.accepted_units(kind))
        issues.append(Issue(row, key, field_name, "UNIT_UNKNOWN", ERROR,
                            f"Unit '{unit_text}' is not recognized for {label}. "
                            f"Accepted units: {accepted}.", unit_text))
        return None, issues
    std_unit = units.standard_unit(kind)
    std_value = units.to_standard(kind, value, canon)
    if canon != std_unit:
        issues.append(Issue(row, key, field_name, "UNIT_CONVERSION", INFO,
                            f"{label} converted from {_fmt(value)} {units.display(canon)} to "
                            f"{_fmt(std_value)} {units.display(std_unit)}.",
                            f"{_fmt(value)} {unit_text}"))
    return std_value, issues


def validate(spec: DatasetSpec, frame: pd.DataFrame, context: ReferenceContext | None = None
             ) -> ValidationResult:
    """Validate a canonical, all-text frame (columns = spec field names)."""
    context = context or ReferenceContext()
    issues: list[Issue] = []
    row_numbers = {idx: int(idx) + 1 for idx in frame.index}
    pk = spec.primary_key
    cm = spec.category_measurement
    future_limit = context.now + timedelta(days=1)

    parsed_rows: dict[int, dict] = {}
    for idx in frame.index:
        row = row_numbers[idx]
        rec = frame.loc[idx]
        key = normalize_id(rec[pk])
        parsed: dict = {}

        for f in spec.fields:
            if f.dtype == "unit":
                continue
            text = clean_text(rec[f.name])
            if text is None:
                issue = _missing_issue(spec, f, row, key)
                if issue:
                    issues.append(issue)
                parsed[f.name] = None
                continue

            if f.dtype == "id":
                value = text.upper()
                parsed[f.name] = value
                if not ID_PATTERN.match(value):
                    issues.append(Issue(
                        row, key, f.name, "ID_FORMAT", ERROR,
                        f"{f.label} '{text[:40]}' contains characters that are not allowed in "
                        "an identifier. Use letters, digits and - _ . / only (up to 64 "
                        "characters).", text[:64]))
                    parsed[f.name] = None
                    continue
                if f.references:
                    ref_ds, _ = f.references
                    if not context.has(ref_ds, value):
                        sev = ERROR if f.reference_required else WARNING
                        ref_label = get_dataset(ref_ds).label
                        if value in context.quarantined_keys.get(ref_ds, set()):
                            msg = (f"{f.label} '{value}' is itself held in quarantine in "
                                   f"{ref_label}, so this record is held too until it is "
                                   "resolved.")
                        else:
                            msg = f"{f.label} '{value}' was not found in {ref_label}."
                        issues.append(Issue(row, key, f.name, "UNMATCHED_REFERENCE", sev, msg,
                                            value))
            elif f.dtype == "text":
                parsed[f.name] = text
            elif f.dtype == "category":
                norm = normalize_category(text, list(f.allowed))
                parsed[f.name] = norm
                if norm is None:
                    sev = ERROR if f.category_strict else WARNING
                    allowed = ", ".join(a for a in f.allowed)
                    issues.append(Issue(row, key, f.name, "INVALID_CATEGORY", sev,
                                        f"{f.label} '{text}' is not an allowed value "
                                        f"({allowed}).", text))
            elif f.dtype in ("int", "float"):
                num = parse_number(text)
                if not num.ok or (f.dtype == "int" and num.value is not None
                                  and num.value != int(num.value)):
                    issues.append(Issue(row, key, f.name, "INVALID_TYPE", ERROR,
                                        f"{f.label} '{text}' is not a valid "
                                        f"{'whole number' if f.dtype == 'int' else 'number'}.",
                                        text))
                    parsed[f.name] = None
                    parsed[f"__invalid__{f.name}"] = True
                    continue
                value = num.value
                if f.unit_field and f.kind:
                    unit_text = clean_text(rec[f.unit_field])
                    std, u_issues = _check_measurement_unit(row, key, f.label, value, unit_text,
                                                            f.kind, f.unit_field)
                    issues.extend(u_issues)
                    if std is None:
                        parsed[f.name] = None
                        continue
                    value = std
                    unit_label = units.standard_unit(f.kind)
                else:
                    unit_label = ""
                parsed[f.name] = value
                issues.extend(_range_issues(row, key, f.name, f.label, value, f.hard_min,
                                            f.hard_max, f.hard_min_exclusive, f.soft_min,
                                            f.soft_max, unit_label))
            elif f.dtype in ("date", "datetime"):
                d = parse_datetime(text)
                if not d.ok:
                    sev = ERROR if f.missing_rule == REJECT else WARNING
                    extra = "" if sev == ERROR else " It will be left blank."
                    issues.append(Issue(row, key, f.name, "INVALID_DATE", sev,
                                        f"{f.label} '{text}' is not a valid date "
                                        f"(use YYYY-MM-DD).{extra}", text))
                    parsed[f.name] = None
                    continue
                parsed[f.name] = d.value
                if not d.is_standard:
                    issues.append(Issue(row, key, f.name, "DATE_FORMAT", INFO,
                                        f"{f.label} '{text}' ({d.format_label}) standardized to "
                                        f"ISO format.", text))
                if not f.future_allowed and d.value > future_limit:
                    issues.append(Issue(row, key, f.name, "FUTURE_DATE", WARNING,
                                        f"{f.label} {d.value:%Y-%m-%d} is in the future.", text))

        # Category-dependent measurement (laboratory results)
        if cm is not None:
            category = parsed.get(cm.category_field)
            value = parsed.get(cm.value_field)
            if category in cm.specs and value is not None:
                kind, hmin, hmax, smin, smax = cm.specs[category]
                unit_text = clean_text(rec[cm.unit_field])
                label = f"{category} result"
                std, u_issues = _check_measurement_unit(row, key, label, value, unit_text, kind,
                                                        cm.unit_field)
                issues.extend(u_issues)
                parsed[cm.value_field] = std
                if std is not None:
                    issues.extend(_range_issues(row, key, cm.value_field, label, std, hmin, hmax,
                                                False, smin, smax, units.standard_unit(kind)))
        parsed_rows[idx] = parsed

    issues.extend(_cross_field_rules(spec, frame, parsed_rows, row_numbers, context))

    # Duplicate detection within the file
    exact_dupe_of: dict[int, int] = {}
    key_conflicts: set[int] = set()
    signature_first: dict[tuple, int] = {}
    key_signatures: dict[str, dict[tuple, int]] = {}
    for idx in frame.index:
        sig = tuple(
            (normalize_id(frame.at[idx, f.name]) if f.dtype == "id" else
             (clean_text(frame.at[idx, f.name]) or "").lower())
            for f in spec.fields
        )
        if sig in signature_first:
            first = signature_first[sig]
            exact_dupe_of[idx] = first
            issues.append(Issue(row_numbers[idx], normalize_id(frame.at[idx, pk]), None,
                                "DUPLICATE_EXACT", WARNING,
                                f"This row is identical to row {row_numbers[first]} (ignoring spaces and "
                                "capitalization). The copy is held in quarantine; the first row "
                                "is kept."))
            continue
        signature_first[sig] = idx
        key = normalize_id(frame.at[idx, pk])
        if key is not None:
            key_signatures.setdefault(key, {})[sig] = idx
    for key, sigs in key_signatures.items():
        if len(sigs) > 1:
            rows = sorted(sigs.values())
            row_list = ", ".join(str(row_numbers[r]) for r in rows)
            for r in rows:
                key_conflicts.add(r)
                issues.append(Issue(row_numbers[r], key, spec.primary_key,
                                    "DUPLICATE_KEY_CONFLICT", ERROR,
                                    f"{spec.get(pk).label} '{key}' appears on rows {row_list} with "
                                    "different values. A person must decide which is correct.",
                                    key))
    # exact copies of a conflicting row also belong to the conflict
    for dup, first in exact_dupe_of.items():
        if first in key_conflicts:
            key_conflicts.add(dup)

    issues.extend(_natural_key_rules(spec, parsed_rows, row_numbers, exact_dupe_of, context))
    return ValidationResult(issues, row_numbers, exact_dupe_of, key_conflicts)


def _natural_key_rules(spec, parsed_rows, row_numbers, exact_dupe_of, ctx) -> list[Issue]:
    """Business keys besides the primary key must be unique (e.g. one version 3 per compound).

    Rows sharing a primary key are handled by the duplicate rules above; here only rows with
    *different* primary keys but the same business key are reported, as errors, because a
    person has to decide which record is right.
    """
    out: list[Issue] = []
    pk = spec.primary_key
    for cols in spec.unique_together:
        labels = " + ".join(spec.get(c).label for c in cols)
        seen: dict[tuple, list[int]] = {}
        loaded = ctx.natural_keys.get(spec.key, {})
        for idx, p in parsed_rows.items():
            if idx in exact_dupe_of:
                continue
            nk = tuple(p.get(c) for c in cols)
            if any(v is None for v in nk) or p.get(pk) is None:
                continue
            nk = tuple(v.date().isoformat() if isinstance(v, datetime) else v for v in nk)
            seen.setdefault(nk, []).append(idx)
            other = loaded.get(nk)
            if other is not None and other != p.get(pk):
                out.append(Issue(row_numbers[idx], p.get(pk), cols[0], "DUPLICATE_NATURAL_KEY",
                                 ERROR, f"{labels} {nk} is already used by {other}, which is "
                                 "loaded. A person must decide which record is correct.",
                                 str(nk)))
        for nk, idxs in seen.items():
            keys = {parsed_rows[i].get(pk) for i in idxs}
            if len(keys) < 2:
                continue
            rows = ", ".join(str(row_numbers[i]) for i in idxs)
            for i in idxs:
                out.append(Issue(row_numbers[i], parsed_rows[i].get(pk), cols[0],
                                 "DUPLICATE_NATURAL_KEY", ERROR,
                                 f"{labels} {nk} appears on rows {rows} under different IDs "
                                 f"({', '.join(sorted(keys))}). A person must decide which is "
                                 "correct.", str(nk)))
    return out


# ---------------------------------------------------------------------------------------
# Cross-field and cross-dataset rules
# ---------------------------------------------------------------------------------------

def _cross_field_rules(spec, frame, parsed_rows, row_numbers, ctx: ReferenceContext) -> list[Issue]:
    out: list[Issue] = []
    for idx, p in parsed_rows.items():
        row = row_numbers[idx]
        key = p.get(spec.primary_key)

        def add(field_name, rule, sev, msg, observed=None, _row=row, _key=key):
            out.append(Issue(_row, _key, field_name, rule, sev, msg, observed))

        if spec.key == "production_orders":
            if p.get("order_date") and p.get("due_date") and p["due_date"] < p["order_date"]:
                add("due_date", "DATE_LOGIC", WARNING,
                    f"Due date {p['due_date']:%Y-%m-%d} is before order date "
                    f"{p['order_date']:%Y-%m-%d}.")

        elif spec.key == "inventory_lots":
            if p.get("received_date") and p.get("expiry_date") and \
                    p["expiry_date"] < p["received_date"]:
                add("expiry_date", "DATE_LOGIC", ERROR,
                    f"Expiry date {p['expiry_date']:%Y-%m-%d} is before the received date "
                    f"{p['received_date']:%Y-%m-%d}.")
            qr, qh = p.get("quantity_received"), p.get("quantity_on_hand")
            if qr is not None and qh is not None and qh > qr + 1e-6:
                add("quantity_on_hand", "QUANTITY_LOGIC", WARNING,
                    f"Quantity on hand ({qh:g} kg) is more than the quantity received ({qr:g} kg).")
            mat = ctx.materials.get(p.get("material_code")) if p.get("material_code") else None
            if mat and p.get("material_category") and mat.get("material_category") and \
                    mat["material_category"] != p["material_category"]:
                add("material_category", "REFERENCE_CONSISTENCY", WARNING,
                    f"Material {p['material_code']} is a {mat['material_category']} in the "
                    f"materials master, but this lot says {p['material_category']}.",
                    p["material_category"])

        elif spec.key == "equipment":
            last, nxt, inst = (p.get("last_maintenance_date"), p.get("next_maintenance_due"),
                               p.get("install_date"))
            if last and nxt and nxt < last:
                add("next_maintenance_due", "DATE_LOGIC", WARNING,
                    "Next maintenance due date is before the last maintenance date.")
            if last and inst and last < inst:
                add("last_maintenance_date", "DATE_LOGIC", WARNING,
                    "Last maintenance date is before the install date.")

        elif spec.key == "production_batches":
            start, end = p.get("start_time"), p.get("end_time")
            if start and end:
                if end < start:
                    add("end_time", "DATE_LOGIC", ERROR,
                        f"End time {end:%Y-%m-%d %H:%M} is before start time "
                        f"{start:%Y-%m-%d %H:%M}.")
                elif (end - start) > timedelta(hours=12):
                    add("end_time", "DURATION", WARNING,
                        f"Batch duration of {(end - start).total_seconds() / 3600:.1f} hours is "
                        "unusually long.")
            fid, comp = p.get("formulation_id"), p.get("compound_code")
            form = ctx.formulations.get(fid) if fid else None
            if form and comp and form.get("compound_code") and form["compound_code"] != comp:
                add("formulation_id", "REFERENCE_MISMATCH", ERROR,
                    f"Formulation {fid} is for compound {form['compound_code']}, but the batch "
                    f"says compound {comp}.", fid)
            if form:
                status = form.get("formulation_status")
                if status == "Draft":
                    add("formulation_id", "REFERENCE_CONSISTENCY", WARNING,
                        f"Formulation {fid} is still a Draft version.", fid)
                eff = form.get("effective_date")
                if eff and start and start < eff:
                    add("formulation_id", "REFERENCE_CONSISTENCY", WARNING,
                        f"Batch started before formulation {fid} became effective "
                        f"({eff:%Y-%m-%d}).", fid)
                if start and form.get("version") is not None:
                    newer = [f_id for f_id, f in ctx.formulations.items()
                             if f.get("compound_code") == form.get("compound_code")
                             and f.get("version") is not None
                             and f["version"] > form["version"]
                             and f.get("formulation_status") in ("Approved", "Superseded")
                             and f.get("effective_date") and f["effective_date"] <= start]
                    if newer:
                        add("formulation_id", "REFERENCE_CONSISTENCY", WARNING,
                            f"A newer formulation version ({', '.join(sorted(newer))}) was "
                            f"already effective when this batch started.", fid)
            oid = p.get("order_id")
            order = ctx.orders.get(oid) if oid else None
            if order and comp and order.get("compound_code") and order["compound_code"] != comp:
                add("compound_code", "REFERENCE_CONSISTENCY", WARNING,
                    f"Order {oid} is for compound {order['compound_code']}, but the batch made "
                    f"{comp}.", comp)

        elif spec.key == "spec_limits":
            out.extend(_spec_limit_rules(p, row, key))

        elif spec.key == "maintenance_events":
            start, end, down = p.get("start_time"), p.get("end_time"), p.get("downtime_hours")
            if start and end and end < start:
                add("end_time", "DATE_LOGIC", ERROR,
                    f"End time {end:%Y-%m-%d %H:%M} is before start time "
                    f"{start:%Y-%m-%d %H:%M}.")
            elif start and end:
                hours = (end - start).total_seconds() / 3600
                if down is not None and down > hours + 0.05:
                    add("downtime_hours", "QUANTITY_LOGIC", WARNING,
                        f"Downtime of {down:g} h is longer than the event itself "
                        f"({hours:.1f} h).", f"{down:g}")
                if hours > 24 * 7:
                    add("end_time", "DURATION", WARNING,
                        f"Event lasted {hours / 24:.1f} days, which is unusually long.")
            mach = ctx.equipment.get(p.get("machine_id")) if p.get("machine_id") else None
            if mach and start and mach.get("install_date") and start < mach["install_date"]:
                add("start_time", "REFERENCE_CONSISTENCY", WARNING,
                    f"Event starts before machine {p['machine_id']} was installed "
                    f"({mach['install_date']:%Y-%m-%d}).")

        elif spec.key == "lab_tests":
            bid, tdate = p.get("batch_id"), p.get("test_date")
            batch = ctx.batches.get(bid) if bid else None
            if batch and tdate and batch.get("start_time") and \
                    tdate.date() < batch["start_time"].date():
                add("test_date", "REFERENCE_CONSISTENCY", WARNING,
                    f"Test date {tdate:%Y-%m-%d} is before batch {bid} was produced "
                    f"({batch['start_time']:%Y-%m-%d}).")

        elif spec.key == "material_consumption":
            lot_id, mat = p.get("lot_id"), p.get("material_code")
            lot = ctx.lots.get(lot_id) if lot_id else None
            if lot:
                if mat and lot.get("material_code") and lot["material_code"] != mat:
                    add("material_code", "REFERENCE_CONSISTENCY", WARNING,
                        f"Lot {lot_id} contains {lot['material_code']}, but the consumption "
                        f"record says {mat}.", mat)
                if lot.get("qc_status") in ("Rejected", "Quarantine"):
                    add("lot_id", "REFERENCE_CONSISTENCY", WARNING,
                        f"Lot {lot_id} has QC status '{lot['qc_status']}'.", lot_id)
            rec_at = p.get("recorded_at")
            if lot and rec_at and lot.get("received_date") and rec_at < lot["received_date"]:
                add("recorded_at", "REFERENCE_CONSISTENCY", WARNING,
                    f"Material was recorded as used before lot {lot_id} was received.")
    return out


def _spec_limit_rules(p: dict, row: int, key: str | None) -> list[Issue]:
    out: list[Issue] = []
    lo, tgt, hi = p.get("lower_limit"), p.get("target"), p.get("upper_limit")
    test, unit = p.get("test_type"), p.get("unit")

    def add(field_name, sev, msg, observed=None):
        out.append(Issue(row, key, field_name, "SPEC_LOGIC", sev, msg, observed))

    if lo is None and hi is None:
        add("lower_limit", ERROR, "A specification needs a lower limit, an upper limit, or both.")
    if lo is not None and hi is not None and lo > hi:
        add("lower_limit", ERROR, f"Lower limit {lo:g} is above upper limit {hi:g}.", f"{lo:g}")
    if tgt is not None and ((lo is not None and tgt < lo) or (hi is not None and tgt > hi)):
        add("target", ERROR, f"Target {tgt:g} is outside its own limits.", f"{tgt:g}")
    if test in LAB_TEST_SPECS:
        kind, hmin, hmax, _, _ = LAB_TEST_SPECS[test]
        std = units.standard_unit(kind)
        if unit is None and kind != "dimensionless":
            add("unit", ERROR, f"{test} limits need a unit ({units.display(std) or std}).")
        elif unit is not None and unit != std:
            add("unit", ERROR, f"{test} limits must be given in {units.display(std) or std}, "
                f"not '{unit}'. Convert the limits before loading.", unit)
        for name, v in (("lower_limit", lo), ("target", tgt), ("upper_limit", hi)):
            if v is not None and not (hmin <= v <= hmax):
                add(name, ERROR, f"{test} limit {v:g} is not physically plausible "
                    f"({hmin:g}–{hmax:g}).", f"{v:g}")
    frm, to = p.get("effective_from"), p.get("effective_to")
    if frm and to and to < frm:
        out.append(Issue(row, key, "effective_to", "DATE_LOGIC", ERROR,
                         f"Effective-to date {to:%Y-%m-%d} is before effective-from "
                         f"{frm:%Y-%m-%d}."))
    return out
