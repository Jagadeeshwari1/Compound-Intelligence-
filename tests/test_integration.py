"""Batch-to-laboratory integration and one-to-many join correctness."""
import pandas as pd
import pytest
from conftest import batch, consumption, lab_row, load

from compound_intelligence.data import integration


@pytest.fixture
def integrated(parents_loaded):
    pipe = parents_loaded
    load(pipe, "production_batches", [batch(1), batch(2), batch(3)])
    load(pipe, "lab_tests", [
        lab_row(1, "B-2025-00001", "Hardness", "60"),
        lab_row(2, "B-2025-00001", "Hardness", "62"),
        lab_row(3, "B-2025-00001", "Tensile Strength", "15", "MPa", instrument_id=""),
        lab_row(4, "B-2025-00002", "Hardness", "58"),
        lab_row(5, "B-2025-00002", "Mooney Viscosity", "", "MU", instrument_id=""),
    ])
    load(pipe, "material_consumption", [
        consumption(1, batch_id="B-2025-00001", quantity_used="100"),
        consumption(2, batch_id="B-2025-00001", lot_id="LOT-25-00002",
                    material_code="RM-CB-N330", quantity_used="50000", quantity_unit="g"),
        consumption(3, batch_id="B-2025-00002", quantity_used="90"),
    ])
    return pipe


def test_batch_overview_has_exactly_one_row_per_batch(integrated, db):
    ov = db.read_df("integrated_batch_overview")
    assert len(ov) == db.clean_count("production_batches") == 3
    assert ov["batch_id"].is_unique


def test_lab_results_aggregated_not_duplicated(integrated, db):
    ov = db.read_df("integrated_batch_overview").set_index("batch_id")
    b1 = ov.loc["B-2025-00001"]
    assert b1["lab_test_count"] == 3
    assert b1["lab_hardness_mean"] == pytest.approx(61.0)
    assert b1["lab_hardness_results"] == 2
    assert b1["lab_tensile_strength_mean"] == pytest.approx(15.0)
    b2 = ov.loc["B-2025-00002"]
    assert b2["lab_tests_missing_result"] == 1       # blank result counted, not invented
    assert pd.isna(b2.get("lab_mooney_viscosity_mean"))
    b3 = ov.loc["B-2025-00003"]
    assert b3["lab_test_count"] == 0                 # batch without tests still present once


def test_lab_detail_keeps_test_grain_with_batch_context(integrated, db):
    d = db.read_df("integrated_lab_detail")
    assert len(d) == db.clean_count("lab_tests") == 5
    assert set(d["compound_code"]) == {"CMP-101"}
    assert d.loc[d["test_id"] == "LT-000001", "instrument_name"].iloc[0] == "DUR-01"


def test_production_joined_to_orders_formulations_and_equipment(integrated, db):
    ov = db.read_df("integrated_batch_overview").set_index("batch_id")
    b = ov.loc["B-2025-00001"]
    assert b["customer_code"] == "CUST-001"
    assert b["formulation_version"] == 1
    assert b["machine_type"] == "Internal Mixer"


def test_material_consumption_joined_to_lots(integrated, db):
    t = db.read_df("integrated_material_trace")
    assert len(t) == 3
    row = t[t["consumption_id"] == "MC-000002"].iloc[0]
    assert row["quantity_used"] == pytest.approx(50.0)          # 50,000 g -> 50 kg
    assert row["material_category"] == "Carbon Black"
    ov = db.read_df("integrated_batch_overview").set_index("batch_id")
    assert ov.loc["B-2025-00001", "material_used_kg"] == pytest.approx(150.0)
    assert ov.loc["B-2025-00001", "lots_used"] == 2


def test_parent_join_rejects_duplicate_keys():
    batches = pd.DataFrame({"batch_id": ["B1"], "order_id": ["O1"], "compound_code": ["C"],
                            "formulation_id": ["F"], "machine_id": ["M"], "shift": ["A"],
                            "start_time": [None], "end_time": [None], "batch_weight": [1.0],
                            "dump_temperature": [1.0], "mix_time_min": [1.0],
                            "energy_kwh": [1.0], "batch_status": ["Completed"],
                            "dq_status": ["OK"], "needs_review": [False]})
    orders = pd.DataFrame({"order_id": ["O1", "O1"], "customer_code": ["X", "Y"],
                           "compound_code": ["C", "C"], "due_date": [None, None],
                           "order_status": ["Open", "Open"]})
    empty = pd.DataFrame()
    with pytest.raises(pd.errors.MergeError):
        integration.batch_overview(batches, orders, empty, empty,
                                   pd.DataFrame(columns=["batch_id", "test_type", "result_value"]),
                                   empty)


def test_relationship_health_and_trace(integrated, db):
    h = integration.relationship_health(db).set_index("Measure")
    assert h.loc["Batches with at least one lab test", "Linked"] == 2
    assert h.loc["Batches with at least one lab test", "Records"] == 3
    trace = integration.batch_trace(db, " b-2025-00001 ")
    assert len(trace["batch"]) == 1 and len(trace["lab_tests"]) == 3
    assert len(trace["materials"]) == 2 and trace["order"].iloc[0]["order_id"] == "PO-2025-0001"
