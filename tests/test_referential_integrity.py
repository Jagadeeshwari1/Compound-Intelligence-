"""Referential integrity across datasets and processing-order protection."""
import pytest
from conftest import batch, consumption, lab_row, load
from sqlalchemy.exc import IntegrityError

from compound_intelligence.data.pipeline import STATUS_WAITING


def issues(db, import_id, rule=None):
    df = db.read_df("validation_issues", where={"import_id": import_id})
    return df[df["rule_id"] == rule] if rule else df


def test_child_dataset_waits_for_parent_data(pipe, db):
    s = load(pipe, "production_batches", [batch()])
    assert s.status == STATUS_WAITING
    assert "Production Orders" in s.message
    assert s.import_id is None and db.clean_count("production_batches") == 0
    audit = db.read_df("audit_log")
    assert "WAITING_FOR_PARENT_DATA" in set(audit["action"])


def test_unmatched_order_machine_formulation_ids_are_quarantined(parents_loaded, db):
    rows = [batch(1), batch(2, order_id="PO-2025-9999"), batch(3, machine_id="MIX-99"),
            batch(4, formulation_id="F-NOPE-V01")]
    s = load(parents_loaded, "production_batches", rows)
    assert s.rows_loaded == 1 and s.rows_quarantined == 3
    un = issues(db, s.import_id, "UNMATCHED_REFERENCE")
    assert set(un["field"]) == {"order_id", "machine_id", "formulation_id"}
    assert set(db.clean_df("production_batches")["batch_id"]) == {"B-2025-00001"}


def test_compound_must_match_formulation(parents_loaded, db):
    s = load(parents_loaded, "production_batches",
             [batch(1, compound_code="CMP-102")])   # formulation is for CMP-101
    assert s.rows_quarantined == 1
    assert len(issues(db, s.import_id, "REFERENCE_MISMATCH")) == 1


def test_order_compound_mismatch_is_warning(parents_loaded, db):
    s = load(parents_loaded, "production_batches",
             [batch(1, order_id="PO-2025-0002")])   # order is for CMP-102
    assert s.rows_loaded == 1 and s.rows_with_warnings == 1


def test_unmatched_batch_ids_in_lab_results(parents_loaded, db):
    load(parents_loaded, "production_batches", [batch(1)])
    s = load(parents_loaded, "lab_tests",
             [lab_row(1), lab_row(2, batch_id="B-2025-09999"),
              lab_row(3, instrument_id="DUR-99")])
    assert s.rows_loaded == 2 and s.rows_quarantined == 1
    un = issues(db, s.import_id, "UNMATCHED_REFERENCE")
    assert set(zip(un["field"], un["severity"], strict=True)) == {("batch_id", "error"),
                                                     ("instrument_id", "warning")}


def test_unmatched_lot_ids_in_consumption(parents_loaded, db):
    load(parents_loaded, "production_batches", [batch(1)])
    s = load(parents_loaded, "material_consumption",
             [consumption(1), consumption(2, lot_id="LOT-99-99999"),
              consumption(3, material_code="RM-CB-N330")])    # lot holds natural rubber
    assert s.rows_loaded == 2 and s.rows_quarantined == 1
    assert len(issues(db, s.import_id, "REFERENCE_CONSISTENCY")) == 1


def test_quarantined_parent_message_explains_cascade(parents_loaded, db):
    load(parents_loaded, "production_batches", [batch(1), batch(2, batch_weight="-1")])
    s = load(parents_loaded, "lab_tests", [lab_row(1, batch_id="B-2025-00002")])
    msg = issues(db, s.import_id, "UNMATCHED_REFERENCE").iloc[0]["message"]
    assert "held in quarantine" in msg


def test_database_enforces_foreign_keys(parents_loaded, db):
    from datetime import datetime
    row = {"test_id": "LT-X", "batch_id": "B-NOT-THERE", "test_type": "Hardness",
           "test_date": datetime(2025, 1, 1), "import_id": 1, "source_row_number": 1,
           "dq_status": "OK", "needs_review": False, "loaded_at": datetime(2025, 1, 1)}
    with pytest.raises(IntegrityError):
        with db.begin() as c:
            db.insert_clean(c, db_spec("lab_tests"), [row])


def db_spec(key):
    from compound_intelligence.core.schemas import DATASETS
    return DATASETS[key]
