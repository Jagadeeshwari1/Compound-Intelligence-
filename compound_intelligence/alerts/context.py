"""Batch, machine, lot and material context shown next to an alert.

Each builder returns a list of sections: ``(heading, "facts", [(label, value), ...])`` or
``(heading, "table", DataFrame)``. Values are plain text so the page can show them as is.
"""
from __future__ import annotations

import pandas as pd

from compound_intelligence.alerts.data import PlantData
from compound_intelligence.alerts.rules import _d, _f, _limits, stock_table


def _batch_facts(b: pd.Series) -> list[tuple[str, str]]:
    facts = [("Compound", str(b["compound_code"])), ("Recipe", str(b["formulation_id"])),
             ("Mixer", str(b["machine_id"])), ("Shift", str(b["shift"])),
             ("Started", _d(b["start_time"])), ("Batch weight", _f(b["batch_weight"], 1, "kg")),
             ("Dump temperature", _f(b["dump_temperature"], 1, "°C")),
             ("Mix time", _f(b["mix_time_min"], 1, "min")),
             ("Rotor speed", _f(b["rotor_speed_rpm"], 0, "rpm")),
             ("Ram pressure", _f(b["ram_pressure_bar"], 1, "bar")),
             ("Mixing energy", _f(b["energy_kwh"], 1, "kWh")),
             ("Status recorded in the batch file", str(b["batch_status"]))]
    if "flag_forest" in b and pd.notna(b.get("anomaly_score")):
        facts.append(("Anomaly detector", ("flagged: " + b["reason"]) if b["flag_forest"]
                      else "not flagged"))
    if "h_pred" in b and pd.notna(b.get("h_pred")):
        facts.append(("Hardness estimate", f"{b['h_pred']:.1f} Shore A "
                                           f"(range {b['h_low']:.1f}–{b['h_high']:.1f})"))
    return facts


def batch_context(p: PlantData, batch_id: str) -> list:
    hit = p.batches[p.batches["batch_id"] == batch_id]
    if hit.empty:
        return [("Batch", "facts", [("Batch", f"{batch_id} is not in the clean data")])]
    b = hit.iloc[0]
    out = [(f"Batch {batch_id}", "facts", _batch_facts(b))]
    lab = p.model.lab[p.model.lab["batch_id"] == batch_id]
    if len(lab):
        out.append(("First lab results", "table", pd.DataFrame({
            "Test": lab["test_type"], "Result": lab["result_value"].map(lambda v: _f(v, 2)),
            "Spec in force": [_limits(lo, hi) for lo, hi in
                              zip(lab["lower_limit"], lab["upper_limit"], strict=True)],
            "In spec": lab["out_of_spec"].map({0: "yes", 1: "no"}).fillna("no spec"),
            "Tested": lab["test_date"].map(_d)})))
    else:
        out.append(("First lab results", "facts", [("Lab", "no lab result yet")]))
    used = p.consumption[p.consumption["batch_id"] == batch_id].merge(
        p.lots[["lot_id", "supplier_code", "qc_status"]], on="lot_id", how="left")
    if len(used):
        out.append(("Material lots used", "table", pd.DataFrame({
            "Lot": used["lot_id"], "Material": used["material_code"],
            "Quantity": pd.to_numeric(used["quantity_used"], errors="coerce").map(
                lambda v: _f(v, 1, "kg")),
            "Supplier": used["supplier_code"], "Lot QC status": used["qc_status"]})))
    return out


def machine_context(p: PlantData, machine_id: str) -> list:
    e = p.equipment[p.equipment["machine_id"] == machine_id]
    out = []
    if len(e):
        r = e.iloc[0]
        out.append((f"Machine {machine_id}", "facts", [
            ("Name", str(r["machine_name"])), ("Type", str(r["machine_type"])),
            ("Area", str(r["area"])), ("Status", str(r["equipment_status"])),
            ("Last maintenance (any kind, incl. repairs)",
             _d(r["last_maintenance_date"])[:11]),
            ("Next maintenance due", _d(r["next_maintenance_due"])[:11])]))
    b = p.batches[(p.batches["machine_id"] == machine_id) &
                  (p.batches["start_time"] > p.as_of - pd.Timedelta(days=30))]
    if len(b):
        lab = p.model.lab
        failed = lab[(lab["batch_id"].isin(b["batch_id"])) & (lab["out_of_spec"] == 1)]
        facts = [("Batches", f"{len(b):,}"),
                 ("Median dump temperature", _f(b["dump_temperature"].median(), 1, "°C")),
                 ("Median mix time", _f(b["mix_time_min"].median(), 1, "min")),
                 ("Batches with an out-of-spec first result",
                  f"{failed['batch_id'].nunique():,}")]
        if "flag_forest" in b:
            facts.append(("Batches flagged as unusual", f"{int(b['flag_forest'].sum()):,}"))
        out.append(("Last 30 days of production", "facts", facts))
    ev = p.events[(p.events["machine_id"] == machine_id) &
                  (p.events["start_time"] > p.as_of - pd.Timedelta(days=90))]
    if len(ev):
        ev = ev.sort_values("start_time", ascending=False)
        out.append(("Maintenance events, last 90 days", "table", pd.DataFrame({
            "Event": ev["event_id"], "Type": ev["event_type"], "Started": ev["start_time"].map(_d),
            "Downtime": pd.to_numeric(ev["downtime_hours"], errors="coerce").map(
                lambda v: _f(v, 1, "h")),
            "Failure category": ev["failure_category"].fillna("—"),
            "Description": ev["description"].fillna("")})))
    return out or [("Machine", "facts", [("Machine", f"{machine_id} is not in the register")])]


def lot_context(p: PlantData, lot_id: str) -> list:
    lot = p.lots[p.lots["lot_id"] == lot_id]
    out = []
    if len(lot):
        r = lot.iloc[0]
        out.append((f"Lot {lot_id}", "facts", [
            ("Material", f"{r['material_code']} ({r['material_name']})"),
            ("Supplier", str(r["supplier_code"])), ("Received", _d(r["received_date"])[:11]),
            ("Expiry", _d(r["expiry_date"])[:11]), ("QC status", str(r["qc_status"])),
            ("Received quantity", _f(pd.to_numeric(r["quantity_received"], errors="coerce"),
                                     0, "kg")),
            ("On hand", _f(pd.to_numeric(r["quantity_on_hand"], errors="coerce"), 0, "kg")),
            ("Location", str(r["storage_location"]))]))
    used = p.consumption[p.consumption["lot_id"] == lot_id][["batch_id"]].drop_duplicates()
    if len(used):
        b = used.merge(p.batches[["batch_id", "compound_code", "machine_id", "start_time",
                                  "failed_tests"]], on="batch_id", how="left")
        b = b.sort_values("start_time")
        out.append((f"Batches that used this lot ({len(b)})", "table", pd.DataFrame({
            "Batch": b["batch_id"], "Compound": b["compound_code"], "Mixer": b["machine_id"],
            "Started": b["start_time"].map(_d),
            "Failed first tests": b["failed_tests"].fillna("").replace("", "none")})))
    return out or [("Lot", "facts", [("Lot", f"{lot_id} is not in the clean data")])]


def material_context(p: PlantData, code: str) -> list:
    st = stock_table(p)
    row = st[st["material_code"] == code]
    out = []
    if len(row):
        r = row.iloc[0]
        out.append((f"Material {code}", "facts", [
            ("Name", str(r["material_name"])), ("Category", str(r["material_category"])),
            ("Usable stock", _f(r["usable_kg"], 0, "kg")),
            ("Use per day (last 30 days)", _f(r["use_per_day_kg"], 0, "kg")),
            ("Days of cover", _f(r["days_of_cover"], 1, "days")),
            ("Lead time", _f(r["lead_time_days"], 0, "days")),
            ("Reorder point", _f(r["reorder_point_kg"], 0, "kg")),
            ("In quarantine", _f(r["quarantine_kg"], 0, "kg"))]))
    lots = p.lots[(p.lots["material_code"] == code)].copy()
    lots["quantity_on_hand"] = pd.to_numeric(lots["quantity_on_hand"], errors="coerce")
    lots = lots[lots["quantity_on_hand"] > 0].sort_values("received_date", ascending=False)
    if len(lots):
        out.append(("Lots with stock", "table", pd.DataFrame({
            "Lot": lots["lot_id"], "Received": lots["received_date"].map(lambda t: _d(t)[:11]),
            "Expiry": lots["expiry_date"].map(lambda t: _d(t)[:11]),
            "On hand": lots["quantity_on_hand"].map(lambda v: _f(v, 0, "kg")),
            "QC status": lots["qc_status"],
            "Arrived by the data date": (lots["received_date"] <= p.as_of).map(
                {True: "yes", False: "not yet"})})))
    return out or [("Material", "facts", [("Material", f"{code} is not in the master")])]


def context_for(p: PlantData, alert: dict) -> list:
    et, eid = alert["entity_type"], alert["entity_id"]
    if et == "batch":
        return batch_context(p, eid)
    if et == "machine":
        return machine_context(p, eid)
    if et == "lot":
        return lot_context(p, eid)
    if et == "material":
        return material_context(p, eid)
    return []
