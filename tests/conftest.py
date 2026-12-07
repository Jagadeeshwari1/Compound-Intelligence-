"""Shared fixtures. Every test gets an isolated SQLite database and storage folder."""
from __future__ import annotations

import csv
import io
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
# Tests start from empty databases; the demo snapshot is only unpacked where a test asks.
os.environ["CI_AUTO_DEMO"] = "0"

from compound_intelligence.core.schemas import DATASETS  # noqa: E402
from compound_intelligence.data.pipeline import Pipeline  # noqa: E402
from compound_intelligence.db.database import Database  # noqa: E402


def to_csv(rows: list[dict], columns: list[str] | None = None) -> bytes:
    columns = columns or list(rows[0].keys())
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=columns, extrasaction="ignore")
    w.writeheader()
    for r in rows:
        w.writerow({c: r.get(c, "") for c in columns})
    return buf.getvalue().encode("utf-8")


@pytest.fixture
def storage(tmp_path, monkeypatch):
    monkeypatch.setenv("CI_STORAGE_DIR", str(tmp_path / "storage"))
    return tmp_path / "storage"


@pytest.fixture
def db(storage):
    return Database(f"sqlite:///{storage}/test.db")


@pytest.fixture
def pipe(db):
    return Pipeline(db)


# ---------------------------------------------------------------- minimal valid datasets

def compound(code="CMP-101", **kw):
    r = {"compound_code": code, "compound_name": f"Test compound {code}",
         "polymer_family": "NR", "application": "Seals", "compound_status": "Active"}
    r.update(kw)
    return r


def customer(code="CUST-001", **kw):
    r = {"customer_code": code, "customer_name": "Test Customer", "region": "North",
         "segment": "Industrial"}
    r.update(kw)
    return r


def material(code="RM-NR-SMR20", category="Polymer", **kw):
    r = {"material_code": code, "material_name": code, "material_category": category,
         "reorder_point_kg": "1000", "lead_time_days": "14", "shelf_life_days": "730"}
    r.update(kw)
    return r


def spec_limit(i=1, **kw):
    r = {"spec_id": f"SPEC-{i:04d}", "compound_code": "CMP-101", "test_type": "Hardness",
         "lower_limit": "55", "target": "60", "upper_limit": "65", "unit": "Shore A",
         "effective_from": "2024-01-01", "effective_to": ""}
    r.update(kw)
    return r


def event(i=1, **kw):
    r = {"event_id": f"ME-{i:06d}", "machine_id": "MIX-01", "event_type": "Preventive",
         "start_time": "2025-01-05 06:00", "end_time": "2025-01-05 10:00",
         "downtime_hours": "4", "failure_category": "", "technician_id": "TECH-01",
         "description": "Planned service"}
    r.update(kw)
    return r


def order(i=1, **kw):
    r = {"order_id": f"PO-2025-{i:04d}", "customer_code": "CUST-001", "compound_code": "CMP-101",
         "ordered_quantity": "1000", "quantity_unit": "kg", "order_date": "2025-01-05",
         "due_date": "2025-02-05", "priority": "Normal", "order_status": "Open"}
    r.update(kw)
    return r


def formulation(fid="F-CMP101-V01", **kw):
    r = {"formulation_id": fid, "compound_code": "CMP-101", "version": "1",
         "formulation_status": "Approved", "effective_date": "2024-01-01", "polymer_type": "NR",
         "polymer_phr": "100", "carbon_black_phr": "50", "filler_phr": "20",
         "plasticizer_oil_phr": "10", "zinc_oxide_phr": "4", "stearic_acid_phr": "1.5",
         "sulfur_phr": "2", "accelerator_phr": "1.2", "antioxidant_phr": "1.5",
         "target_hardness_shore_a": "60", "target_cure_temp_c": "160"}
    r.update(kw)
    return r


def machine(mid="MIX-01", mtype="Internal Mixer", area="Mixing", **kw):
    r = {"machine_id": mid, "machine_name": mid, "machine_type": mtype, "area": area,
         "manufacturer": "Acme", "install_date": "2015-05-01", "equipment_status": "Active",
         "last_maintenance_date": "2025-01-01", "next_maintenance_due": "2025-04-01",
         "last_maintenance_type": "Preventive", "downtime_hours_ytd": "10",
         "rated_capacity_kg": "250"}
    r.update(kw)
    return r


def lot(i=1, **kw):
    r = {"lot_id": f"LOT-25-{i:05d}", "material_code": "RM-NR-SMR20",
         "material_name": "Natural rubber", "material_category": "Polymer",
         "supplier_code": "SUP-001", "received_date": "2024-12-01", "expiry_date": "2026-12-01",
         "quantity_received": "5000", "quantity_on_hand": "4000", "quantity_unit": "kg",
         "storage_location": "WH-A01", "qc_status": "Released"}
    r.update(kw)
    return r


def batch(i=1, **kw):
    r = {"batch_id": f"B-2025-{i:05d}", "order_id": "PO-2025-0001", "compound_code": "CMP-101",
         "formulation_id": "F-CMP101-V01", "machine_id": "MIX-01", "shift": "A",
         "operator_id": "OP-001", "start_time": "2025-01-10 08:00", "end_time": "2025-01-10 08:45",
         "batch_weight": "200", "weight_unit": "kg", "dump_temperature": "140",
         "temperature_unit": "C", "mix_time_min": "5", "rotor_speed_rpm": "40",
         "ram_pressure_bar": "6", "energy_kwh": "50", "batch_status": "Completed"}
    r.update(kw)
    return r


def lab_row(i=1, batch_id="B-2025-00001", test_type="Hardness", value="60", unit="Shore A",
             **kw):
    r = {"test_id": f"LT-{i:06d}", "batch_id": batch_id, "test_type": test_type,
         "test_date": "2025-01-11 09:00", "result_value": value, "result_unit": unit,
         "instrument_id": "DUR-01", "technician_id": "TECH-01"}
    r.update(kw)
    return r


def consumption(i=1, **kw):
    r = {"consumption_id": f"MC-{i:06d}", "batch_id": "B-2025-00001", "lot_id": "LOT-25-00001",
         "material_code": "RM-NR-SMR20", "quantity_used": "120", "quantity_unit": "kg",
         "recorded_at": "2025-01-10 08:05"}
    r.update(kw)
    return r


def issues(db, import_id, rule=None):
    """Validation issues of one import, optionally only those of one rule."""
    df = db.read_df("validation_issues", where={"import_id": import_id})
    return df[df["rule_id"] == rule] if rule else df


def load(pipe, dataset, rows, filename=None, **kw):
    cols = DATASETS[dataset].field_names
    return pipe.process(dataset, filename or f"{dataset}.csv", to_csv(rows, cols), **kw)


def master_keys() -> dict[str, set[str]]:
    """Primary keys of the test masters, for validation-only tests (no database)."""
    return {"compounds": {"CMP-101", "CMP-102"}, "customers": {"CUST-001"},
            "materials": {"RM-NR-SMR20", "RM-CB-N330"}}


def load_masters(pipe):
    """Compounds, customers and materials that the minimal datasets below refer to."""
    assert load(pipe, "compounds", [compound(), compound("CMP-102")]).succeeded
    assert load(pipe, "customers", [customer()]).succeeded
    assert load(pipe, "materials", [material(), material("RM-CB-N330", "Carbon Black")]
                ).succeeded


@pytest.fixture
def masters_loaded(pipe):
    load_masters(pipe)
    return pipe


@pytest.fixture
def parents_loaded(pipe):
    """Masters, orders, formulations, equipment (incl. a durometer) and lots loaded cleanly."""
    load_masters(pipe)
    assert load(pipe, "production_orders", [order(1), order(2, compound_code="CMP-102")]).succeeded
    assert load(pipe, "formulations", [formulation(),
                                       formulation("F-CMP102-V01", compound_code="CMP-102")]
                ).succeeded
    assert load(pipe, "equipment", [machine(), machine("MIX-02"),
                                    machine("DUR-01", "Durometer", "Laboratory",
                                            rated_capacity_kg="")]).succeeded
    assert load(pipe, "inventory_lots", [lot(1), lot(2, material_code="RM-CB-N330",
                                                     material_category="Carbon Black")]).succeeded
    return pipe
