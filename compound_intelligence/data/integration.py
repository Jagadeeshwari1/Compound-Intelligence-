"""Relational integration of the clean datasets.

One-to-many rule: laboratory tests and material consumption are aggregated to batch level
*before* joining to production, so ``integrated_batch_overview`` always has exactly one row
per batch. Test-level and consumption-level detail are published as separate datasets.
Every parent join uses ``validate="many_to_one"`` so pandas raises if a key were duplicated.
"""
from __future__ import annotations

import re

import pandas as pd

from compound_intelligence.core.schemas import LAB_TEST_SPECS

LAB_SUFFIX = {t: re.sub(r"[^a-z0-9]+", "_", t.lower()).strip("_") for t in LAB_TEST_SPECS}


def _empty(columns: list[str]) -> pd.DataFrame:
    return pd.DataFrame({c: pd.Series(dtype="object") for c in columns})


def lab_summary_by_batch(lab: pd.DataFrame) -> pd.DataFrame:
    """Pivot test-level results to one row per batch (mean result and count per test type)."""
    if lab.empty:
        return pd.DataFrame(columns=["batch_id", "lab_test_count"])
    total = lab.groupby("batch_id").size().rename("lab_test_count")
    agg = (lab.dropna(subset=["test_type"])
              .groupby(["batch_id", "test_type"])["result_value"]
              .agg(mean="mean", n="count"))
    pieces = [total]
    if not agg.empty:
        means = agg["mean"].unstack("test_type")
        counts = agg["n"].unstack("test_type")
        means.columns = [f"lab_{LAB_SUFFIX.get(c, c)}_mean" for c in means.columns]
        counts.columns = [f"lab_{LAB_SUFFIX.get(c, c)}_results" for c in counts.columns]
        pieces += [means.round(3), counts]
    out = pd.concat(pieces, axis=1).reset_index()
    pending = lab[lab["result_value"].isna()].groupby("batch_id").size().rename(
        "lab_tests_missing_result")
    out = out.merge(pending.reset_index(), on="batch_id", how="left", validate="one_to_one")
    out["lab_tests_missing_result"] = out["lab_tests_missing_result"].fillna(0).astype(int)
    return out


def consumption_summary_by_batch(cons: pd.DataFrame) -> pd.DataFrame:
    if cons.empty:
        return pd.DataFrame(columns=["batch_id", "material_records", "lots_used",
                                     "materials_used", "material_used_kg"])
    g = cons.groupby("batch_id")
    return pd.DataFrame({
        "material_records": g.size(),
        "lots_used": g["lot_id"].nunique(),
        "materials_used": g["material_code"].nunique(),
        "material_used_kg": g["quantity_used"].sum(min_count=1).round(3),
    }).reset_index()


def batch_overview(batches, orders, formulations, equipment, lab, cons) -> pd.DataFrame:
    if batches.empty:
        return _empty(["batch_id"])
    b = batches[["batch_id", "order_id", "compound_code", "formulation_id", "machine_id",
                 "shift", "start_time", "end_time", "batch_weight", "dump_temperature",
                 "mix_time_min", "energy_kwh", "batch_status", "dq_status", "needs_review"]].copy()
    b = b.rename(columns={"batch_weight": "batch_weight_kg",
                          "dump_temperature": "dump_temperature_c",
                          "dq_status": "batch_dq_status", "needs_review": "batch_needs_review"})
    if not orders.empty:
        o = orders[["order_id", "customer_code", "compound_code", "due_date", "order_status"]]
        b = b.merge(o.rename(columns={"compound_code": "order_compound_code"}),
                    on="order_id", how="left", validate="many_to_one")
    if not formulations.empty:
        f = formulations[["formulation_id", "version", "formulation_status", "polymer_type",
                          "target_hardness_shore_a"]]
        b = b.merge(f.rename(columns={"version": "formulation_version"}),
                    on="formulation_id", how="left", validate="many_to_one")
    if not equipment.empty:
        e = equipment[["machine_id", "machine_name", "machine_type"]]
        b = b.merge(e, on="machine_id", how="left", validate="many_to_one")
    b = b.merge(lab_summary_by_batch(lab), on="batch_id", how="left", validate="one_to_one")
    b = b.merge(consumption_summary_by_batch(cons), on="batch_id", how="left",
                validate="one_to_one")
    for c in ("lab_test_count", "material_records", "lots_used", "materials_used",
              "lab_tests_missing_result"):
        if c in b:
            b[c] = b[c].fillna(0).astype(int)
    return b


def lab_detail(lab, batches, equipment) -> pd.DataFrame:
    if lab.empty:
        return _empty(["test_id", "batch_id"])
    cols = ["test_id", "batch_id", "test_type", "test_date", "result_value", "result_unit",
            "instrument_id", "technician_id", "dq_status", "needs_review"]
    d = lab[cols].rename(columns={"dq_status": "test_dq_status",
                                  "needs_review": "test_needs_review"})
    if not batches.empty:
        d = d.merge(batches[["batch_id", "compound_code", "formulation_id", "machine_id",
                             "start_time", "batch_status"]].rename(
                                 columns={"start_time": "batch_start_time"}),
                    on="batch_id", how="left", validate="many_to_one")
    if not equipment.empty:
        d = d.merge(equipment[["machine_id", "machine_name"]].rename(
            columns={"machine_id": "instrument_id", "machine_name": "instrument_name"}),
            on="instrument_id", how="left", validate="many_to_one")
    return d


def material_trace(cons, lots, batches) -> pd.DataFrame:
    if cons.empty:
        return _empty(["consumption_id", "batch_id", "lot_id"])
    d = cons[["consumption_id", "batch_id", "lot_id", "material_code", "quantity_used",
              "quantity_unit", "recorded_at", "dq_status"]].rename(
                  columns={"dq_status": "consumption_dq_status"})
    if not lots.empty:
        d = d.merge(lots[["lot_id", "material_code", "material_name", "material_category",
                          "supplier_code", "received_date", "expiry_date", "qc_status"]].rename(
                              columns={"material_code": "lot_material_code"}),
                    on="lot_id", how="left", validate="many_to_one")
    if not batches.empty:
        d = d.merge(batches[["batch_id", "order_id", "compound_code", "start_time"]].rename(
            columns={"start_time": "batch_start_time"}),
            on="batch_id", how="left", validate="many_to_one")
    return d


def build_all(db) -> dict[str, pd.DataFrame]:
    batches = db.clean_df("production_batches")
    orders = db.clean_df("production_orders")
    formulations = db.clean_df("formulations")
    equipment = db.clean_df("equipment")
    lab = db.clean_df("lab_tests")
    cons = db.clean_df("material_consumption")
    lots = db.clean_df("inventory_lots")
    return {
        "integrated_batch_overview": batch_overview(batches, orders, formulations, equipment,
                                                    lab, cons),
        "integrated_lab_detail": lab_detail(lab, batches, equipment),
        "integrated_material_trace": material_trace(cons, lots, batches),
    }


def relationship_health(db) -> pd.DataFrame:
    """Coverage of each relationship in the clean data, plus references held for review."""
    batches = db.clean_df("production_batches")
    lab = db.clean_df("lab_tests")
    cons = db.clean_df("material_consumption")
    orders = db.clean_df("production_orders")
    lots = db.clean_df("inventory_lots")
    equipment = db.clean_df("equipment")
    issues = db.read_df("validation_issues", where={"rule_id": "UNMATCHED_REFERENCE"})

    def unmatched(dataset, field):
        if issues.empty:
            return 0
        return int(((issues["dataset"] == dataset) & (issues["field"] == field)).sum())

    def pct(a, b):
        return round(100.0 * a / b, 1) if b else None

    nb = len(batches)
    rows = []
    with_lab = batches["batch_id"].isin(lab["batch_id"]).sum() if nb and not lab.empty else 0
    rows.append(("Production ↔ Laboratory", "Batches with at least one lab test", nb, with_lab,
                 unmatched("lab_tests", "batch_id")))
    no = len(orders)
    with_batches = orders["order_id"].isin(batches["order_id"]).sum() if no and nb else 0
    rows.append(("Production ↔ Orders", "Orders with at least one batch", no, with_batches,
                 unmatched("production_batches", "order_id")))
    rows.append(("Production ↔ Formulations", "Batches linked to a formulation version", nb,
                 batches["formulation_id"].notna().sum() if nb else 0,
                 unmatched("production_batches", "formulation_id")))
    rows.append(("Production ↔ Equipment", "Batches linked to a machine", nb,
                 batches["machine_id"].notna().sum() if nb else 0,
                 unmatched("production_batches", "machine_id")))
    with_cons = batches["batch_id"].isin(cons["batch_id"]).sum() if nb and not cons.empty else 0
    rows.append(("Production ↔ Material consumption", "Batches with material consumption", nb,
                 with_cons, unmatched("material_consumption", "batch_id")))
    nl = len(lots)
    used = lots["lot_id"].isin(cons["lot_id"]).sum() if nl and not cons.empty else 0
    rows.append(("Consumption ↔ Inventory lots", "Lots used in at least one batch", nl, used,
                 unmatched("material_consumption", "lot_id")))
    ne = len(equipment)
    instr = 0
    if not lab.empty and ne:
        instr = lab["instrument_id"].dropna().isin(equipment["machine_id"]).sum()
    rows.append(("Laboratory ↔ Equipment", "Lab tests linked to a known instrument",
                 len(lab), instr, unmatched("lab_tests", "instrument_id")))
    df = pd.DataFrame(rows, columns=["Relationship", "Measure", "Records", "Linked",
                                     "References not found (held or flagged)"])
    df["Linked %"] = [pct(int(a), int(b)) for a, b in zip(df["Linked"], df["Records"])]
    df["Records"] = df["Records"].astype(int)
    df["Linked"] = df["Linked"].astype(int)
    return df


def batch_trace(db, batch_id: str) -> dict[str, pd.DataFrame]:
    """Everything connected to one batch, for the traceability lookup."""
    batch_id = (batch_id or "").strip().upper()
    batches = db.read_df("clean_production_batches", where={"batch_id": batch_id})
    out = {"batch": batches}
    if batches.empty:
        return out
    b = batches.iloc[0]
    out["order"] = db.read_df("clean_production_orders", where={"order_id": b["order_id"]})
    out["formulation"] = db.read_df("clean_formulations",
                                    where={"formulation_id": b["formulation_id"]})
    out["machine"] = db.read_df("clean_equipment", where={"machine_id": b["machine_id"]})
    out["lab_tests"] = db.read_df("clean_lab_tests", where={"batch_id": batch_id})
    cons = db.read_df("clean_material_consumption", where={"batch_id": batch_id})
    if not cons.empty:
        lots = db.clean_df("inventory_lots")
        cons = cons.merge(lots[["lot_id", "material_name", "supplier_code", "qc_status"]],
                          on="lot_id", how="left", validate="many_to_one")
    out["materials"] = cons
    return out
