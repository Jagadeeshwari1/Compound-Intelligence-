"""Read helpers that return DataFrames from the clean tables.

The interface and the services never write SQL; every query they need lives here, one named
function per question.
"""
from __future__ import annotations

import pandas as pd
from sqlalchemy import func, select

from compound_intelligence.db.database import Database

_DATETIME_COLS = ("start_time", "end_time", "order_date", "due_date", "next_maintenance_due",
                  "last_maintenance_date", "install_date", "loaded_at", "test_date",
                  "effective_from", "effective_to", "effective_date")


def _typed(df: pd.DataFrame) -> pd.DataFrame:
    for col in _DATETIME_COLS:
        if col in df.columns:
            df[col] = pd.to_datetime(df[col], errors="coerce")
    return df


def production_batches(db: Database) -> pd.DataFrame:
    """Clean batches with the compound name and machine name attached."""
    b = db.clean["production_batches"]
    c = db.clean["compounds"]
    e = db.clean["equipment"]
    stmt = (select(b.c.batch_id, b.c.order_id, b.c.compound_code, c.c.compound_name,
                   b.c.formulation_id, b.c.machine_id, e.c.machine_name, b.c.shift,
                   b.c.operator_id, b.c.start_time, b.c.end_time, b.c.batch_weight,
                   b.c.dump_temperature, b.c.mix_time_min, b.c.energy_kwh, b.c.batch_status,
                   b.c.needs_review)
            .select_from(b.outerjoin(c, b.c.compound_code == c.c.compound_code)
                         .outerjoin(e, b.c.machine_id == e.c.machine_id)))
    with db.connect() as conn:
        return _typed(pd.read_sql(stmt, conn))


def production_orders(db: Database) -> pd.DataFrame:
    o = db.clean["production_orders"]
    c = db.clean["customers"]
    stmt = (select(o.c.order_id, o.c.customer_code, c.c.customer_name, o.c.compound_code,
                   o.c.ordered_quantity, o.c.order_date, o.c.due_date, o.c.priority,
                   o.c.order_status)
            .select_from(o.outerjoin(c, o.c.customer_code == c.c.customer_code)))
    with db.connect() as conn:
        return _typed(pd.read_sql(stmt, conn))


def maintenance_events(db: Database) -> pd.DataFrame:
    t = db.clean["maintenance_events"]
    stmt = select(t.c.event_id, t.c.machine_id, t.c.event_type, t.c.start_time, t.c.end_time,
                  t.c.downtime_hours, t.c.failure_category, t.c.description)
    with db.connect() as conn:
        return _typed(pd.read_sql(stmt, conn))


def equipment(db: Database, machine_type: str | None = None) -> pd.DataFrame:
    t = db.clean["equipment"]
    stmt = select(t.c.machine_id, t.c.machine_name, t.c.machine_type, t.c.area,
                  t.c.equipment_status, t.c.last_maintenance_date, t.c.next_maintenance_due,
                  t.c.rated_capacity_kg)
    if machine_type:
        stmt = stmt.where(t.c.machine_type == machine_type)
    with db.connect() as conn:
        return _typed(pd.read_sql(stmt.order_by(t.c.machine_id), conn))


def compounds(db: Database) -> pd.DataFrame:
    t = db.clean["compounds"]
    with db.connect() as conn:
        return pd.read_sql(select(t.c.compound_code, t.c.compound_name)
                           .order_by(t.c.compound_code), conn)


def data_version(db: Database) -> tuple[int, str]:
    """Changes whenever a file is processed; used to refresh cached dashboard data."""
    ih = db.import_history
    with db.connect() as conn:
        n, last = conn.execute(select(func.count(), func.max(ih.c.processed_at))).one()
    return int(n), str(last)


# ------------------------------------------------------------------- predictive models

def batch_process(db: Database) -> pd.DataFrame:
    """Every clean batch with all of its recorded process conditions (one row per batch)."""
    b = db.clean["production_batches"]
    stmt = select(b.c.batch_id, b.c.order_id, b.c.compound_code, b.c.formulation_id,
                  b.c.machine_id, b.c.shift, b.c.start_time, b.c.end_time, b.c.batch_weight,
                  b.c.dump_temperature, b.c.mix_time_min, b.c.rotor_speed_rpm,
                  b.c.ram_pressure_bar, b.c.energy_kwh, b.c.batch_status, b.c.needs_review)
    with db.connect() as conn:
        return _typed(pd.read_sql(stmt.order_by(b.c.start_time, b.c.batch_id), conn))


def formulations(db: Database) -> pd.DataFrame:
    t = db.clean["formulations"]
    cols = [c for c in t.c if c.name not in ("import_id", "source_row_number", "dq_status",
                                             "needs_review", "dq_notes", "loaded_at")]
    with db.connect() as conn:
        return _typed(pd.read_sql(select(*cols).order_by(t.c.formulation_id), conn))


def lab_results(db: Database, test_types: tuple[str, ...] | None = None) -> pd.DataFrame:
    """Clean lab results, oldest first. ``needs_review`` marks results with a data warning."""
    t = db.clean["lab_tests"]
    stmt = select(t.c.test_id, t.c.batch_id, t.c.test_type, t.c.test_date, t.c.result_value,
                  t.c.result_unit, t.c.needs_review)
    if test_types:
        stmt = stmt.where(t.c.test_type.in_(test_types))
    with db.connect() as conn:
        return _typed(pd.read_sql(stmt.order_by(t.c.test_date, t.c.test_id), conn))


def spec_limits(db: Database) -> pd.DataFrame:
    t = db.clean["spec_limits"]
    stmt = select(t.c.spec_id, t.c.compound_code, t.c.test_type, t.c.lower_limit, t.c.target,
                  t.c.upper_limit, t.c.unit, t.c.effective_from, t.c.effective_to)
    with db.connect() as conn:
        return _typed(pd.read_sql(stmt, conn))


# ------------------------------------------------------------------------- inventory

def materials(db: Database) -> pd.DataFrame:
    t = db.clean["materials"]
    stmt = select(t.c.material_code, t.c.material_name, t.c.material_category,
                  t.c.reorder_point_kg, t.c.lead_time_days, t.c.shelf_life_days)
    with db.connect() as conn:
        return pd.read_sql(stmt.order_by(t.c.material_code), conn)


def inventory_lots(db: Database) -> pd.DataFrame:
    t = db.clean["inventory_lots"]
    stmt = select(t.c.lot_id, t.c.material_code, t.c.material_name, t.c.material_category,
                  t.c.supplier_code, t.c.received_date, t.c.expiry_date,
                  t.c.quantity_received, t.c.quantity_on_hand, t.c.storage_location,
                  t.c.qc_status, t.c.needs_review)
    with db.connect() as conn:
        df = pd.read_sql(stmt, conn)
    for col in ("received_date", "expiry_date"):
        df[col] = pd.to_datetime(df[col], errors="coerce")
    return df


def material_consumption(db: Database) -> pd.DataFrame:
    t = db.clean["material_consumption"]
    stmt = select(t.c.consumption_id, t.c.batch_id, t.c.lot_id, t.c.material_code,
                  t.c.quantity_used, t.c.recorded_at)
    with db.connect() as conn:
        df = pd.read_sql(stmt, conn)
    df["recorded_at"] = pd.to_datetime(df["recorded_at"], errors="coerce")
    return df
