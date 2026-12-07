"""Unit standardization and cleaning rules."""
import json

import pandas as pd
import pytest
from conftest import batch, lab_row, load, master_keys, order

from compound_intelligence.core import units
from compound_intelligence.core.schemas import DATASETS, NOT_RECORDED
from compound_intelligence.data.cleaning import clean
from compound_intelligence.data.validation import ReferenceContext, validate


def frame(rows, dataset):
    cols = DATASETS[dataset].field_names
    return pd.DataFrame([{c: r.get(c, "") for c in cols} for r in rows], dtype=str)


def run(rows, dataset, ctx=None):
    spec = DATASETS[dataset]
    f = frame(rows, dataset)
    v = validate(spec, f, ctx or ReferenceContext(keys=master_keys()))
    return v, clean(spec, f, v)


CTX = ReferenceContext(keys={**master_keys(), "production_orders": {"PO-2025-0001"},
                             "formulations": {"F-CMP101-V01"}, "equipment": {"MIX-01", "DUR-01"},
                             "production_batches": {"B-2025-00001"}})


@pytest.mark.parametrize("kind,unit,value,expected", [
    ("temperature", "F", 284, 140.0), ("temperature", "°F", 32, 0.0),
    ("temperature", "K", 373.15, 100.0), ("mass", "lb", 100, 45.3592),
    ("mass", "g", 2500, 2.5), ("mass", "KG", 7, 7), ("stress", "psi", 1000, 6.8948),
    ("stress", "kPa", 15000, 15.0), ("time", "s", 300, 5.0), ("time", "h", 0.5, 30.0),
])
def test_unit_conversions(kind, unit, value, expected):
    canon = units.recognize_unit(kind, unit)
    assert canon is not None
    assert units.to_standard(kind, value, canon) == pytest.approx(expected, abs=1e-3)


def test_unrecognized_units_are_not_guessed():
    assert units.recognize_unit("mass", "bags") is None
    assert units.recognize_unit("stress", "kgf/cm2") is None
    assert units.recognize_unit("time", "m") is None   # ambiguous (metre/minute)


def test_cleaning_converts_units_and_logs_change():
    v, c = run([batch(1, dump_temperature="284", temperature_unit="degF",
                      batch_weight="441", weight_unit="lbs")], "production_batches", CTX)
    rec = c.records[0]
    assert rec["dump_temperature"] == pytest.approx(140.0)
    assert rec["temperature_unit"] == "C"
    assert rec["batch_weight"] == pytest.approx(200.03, abs=0.01)
    assert rec["weight_unit"] == "kg"
    changes = {(t["field"], t["transformation"]) for t in c.transformations}
    assert ("dump_temperature", "Unit conversion °F → °C") in changes
    assert ("batch_weight", "Unit conversion lb → kg") in changes
    assert any(i.rule_id == "UNIT_CONVERSION" and i.severity == "info" for i in v.issues)


def test_range_checked_after_conversion():
    # 356 F = 180 C -> above typical (soft) range; 600 F = 315.6 C -> implausible
    v, _ = run([batch(1, dump_temperature="356", temperature_unit="F"),
                batch(2, dump_temperature="600", temperature_unit="F")],
               "production_batches", CTX)
    assert v.status_for(0) == "Warning"
    assert v.status_for(1) == "Error"


def test_unknown_or_missing_unit_quarantines_record():
    v, c = run([batch(1, weight_unit="bags"), batch(2, weight_unit="")],
               "production_batches", CTX)
    assert {i.rule_id for i in v.issues if i.severity == "error"} == {"UNIT_UNKNOWN",
                                                                      "MISSING_REQUIRED"}
    assert len(c.records) == 0 and len(c.quarantined) == 2


def test_lab_units_depend_on_test_type():
    rows = [lab_row(1, test_type="Tensile Strength", value="2500", unit="psi"),
            lab_row(2, test_type="Cure Time t90", value="480", unit="s"),
            lab_row(3, test_type="Specific Gravity", value="1.21", unit=""),
            lab_row(4, test_type="Tensile Strength", value="15", unit="Shore A")]
    v, c = run(rows, "lab_tests", CTX)
    by_id = {r["test_id"]: r for r in c.records}
    assert by_id["LT-000001"]["result_value"] == pytest.approx(17.237, abs=1e-3)
    assert by_id["LT-000001"]["result_unit"] == "MPa"
    assert by_id["LT-000002"]["result_value"] == pytest.approx(8.0)
    assert by_id["LT-000002"]["result_unit"] == "min"
    assert by_id["LT-000003"]["result_unit"] == "-"
    assert "LT-000004" not in by_id   # wrong unit family -> held


def test_missing_measurements_are_never_invented():
    v, c = run([batch(1, dump_temperature="", temperature_unit=""),
                batch(2, mix_time_min="")], "production_batches", CTX)
    assert c.records[0]["dump_temperature"] is None
    assert c.records[1]["mix_time_min"] is None
    assert all(r["needs_review"] for r in c.records)


def test_descriptive_blank_labeled_not_recorded_and_logged():
    v, c = run([batch(1, shift="")], "production_batches", CTX)
    assert c.records[0]["shift"] == NOT_RECORDED
    assert any(t["field"] == "shift" and t["new_value"] == NOT_RECORDED for t in c.transformations)


def test_standardizes_ids_categories_and_dates():
    v, c = run([order(1, order_id=" po-2025-0001", priority="HIGH ", order_date="03/15/2025",
                      order_status="in progress")], "production_orders")
    r = c.records[0]
    assert r["order_id"] == "PO-2025-0001"
    assert r["priority"] == "High" and r["order_status"] == "In Progress"
    assert str(r["order_date"]) == "2025-03-15"
    kinds = {t["transformation"] for t in c.transformations}
    assert {"Standardized identifier (trim / upper-case)", "Standardized category spelling",
            "Standardized date format"} <= kinds


def test_errors_and_duplicate_copies_are_quarantined_with_original_payload():
    rows = [order(1), order(1), order(2, order_date="bad")]
    v, c = run(rows, "production_orders")
    assert [r["order_id"] for r in c.records] == ["PO-2025-0001"]
    reasons = [q["reason"] for q in c.quarantined]
    assert reasons[0] == "Exact duplicate of row 1"
    assert "not a valid date" in reasons[1]
    assert json.loads(c.quarantined[1]["payload_json"])["order_date"] == "bad"


def test_raw_records_preserved_verbatim_in_database(masters_loaded, pipe, db):
    s = load(pipe, "production_orders", [order(1, priority=" high ", ordered_quantity="1,000")])
    assert s.succeeded
    raw = db.read_df("raw_production_orders")
    payload = json.loads(raw.iloc[0]["raw_payload"])
    assert payload["priority"] == " high " and payload["ordered_quantity"] == "1,000"
    validated = db.read_df("validated_production_orders")
    assert validated.iloc[0]["priority"] == " high "
    cleaned = db.clean_df("production_orders")
    assert cleaned.iloc[0]["priority"] == "High"
    assert cleaned.iloc[0]["ordered_quantity"] == 1000.0
    log = db.read_df("transformation_log", where={"import_id": s.import_id})
    assert len(log) >= 2
