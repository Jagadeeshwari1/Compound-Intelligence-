"""Step 2: master datasets, spec limits, maintenance events, natural keys, app tables and the
schema version check."""
from datetime import datetime

import pytest
from conftest import (
    event,
    formulation,
    issues,
    load,
    lot,
    machine,
    order,
    spec_limit,
)
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from compound_intelligence.data.pipeline import STATUS_WAITING
from compound_intelligence.db import migrations
from compound_intelligence.db.database import Database, DatabaseError


def fk_targets(db, table):
    return {(tuple(fk["constrained_columns"]), fk["referred_table"])
            for fk in inspect(db.engine).get_foreign_keys(table)}


# ---------------------------------------------------------------- schema

def test_new_foreign_keys_exist(db):
    assert {(("customer_code",), "clean_customers"),
            (("compound_code",), "clean_compounds")} <= fk_targets(db, "clean_production_orders")
    assert (("compound_code",), "clean_compounds") in fk_targets(db, "clean_formulations")
    assert (("compound_code",), "clean_compounds") in fk_targets(db, "clean_production_batches")
    assert (("material_code",), "clean_materials") in fk_targets(db, "clean_inventory_lots")
    assert (("material_code",), "clean_materials") in fk_targets(db,
                                                                 "clean_material_consumption")
    assert (("compound_code",), "clean_compounds") in fk_targets(db, "clean_spec_limits")
    assert (("machine_id",), "clean_equipment") in fk_targets(db, "clean_maintenance_events")


def test_natural_key_unique_constraints(db):
    insp = inspect(db.engine)
    uq = {tuple(u["column_names"]) for u in insp.get_unique_constraints("clean_formulations")}
    assert ("compound_code", "version") in uq
    uq = {tuple(u["column_names"]) for u in insp.get_unique_constraints("clean_spec_limits")}
    assert ("compound_code", "test_type", "effective_from") in uq


def test_app_tables_exist(db):
    tables = set(inspect(db.engine).get_table_names())
    assert {"app_users", "alerts", "alert_events", "model_registry",
            "predictions", "schema_version"} <= tables


# ---------------------------------------------------------------- masters and references

def test_orders_wait_for_customers_and_compounds(pipe):
    s = load(pipe, "production_orders", [order(1)])
    assert s.status == STATUS_WAITING
    assert "Customers" in s.message and "Compounds" in s.message


def test_order_with_unknown_compound_is_quarantined(masters_loaded, db):
    s = load(masters_loaded, "production_orders", [order(1), order(2, compound_code="CMP-999")])
    assert s.rows_loaded == 1 and s.rows_quarantined == 1
    un = issues(db, s.import_id, "UNMATCHED_REFERENCE")
    assert list(un["field"]) == ["compound_code"]


def test_lot_category_disagreeing_with_master_is_flagged(masters_loaded, db):
    s = load(masters_loaded, "inventory_lots", [lot(1, material_category="Filler")])
    assert s.rows_loaded == 1
    flagged = issues(db, s.import_id, "REFERENCE_CONSISTENCY")
    assert list(flagged["field"]) == ["material_category"]
    assert bool(db.clean_df("inventory_lots").iloc[0]["needs_review"])


# ---------------------------------------------------------------- natural keys

def test_same_compound_version_under_two_ids_in_one_file(masters_loaded, db):
    s = load(masters_loaded, "formulations",
             [formulation("F-CMP101-V01"), formulation("F-CMP101-V01B")])
    assert s.rows_loaded == 0 and s.rows_quarantined == 2
    assert len(issues(db, s.import_id, "DUPLICATE_NATURAL_KEY")) == 2


def test_same_compound_version_as_loaded_record(masters_loaded, db):
    assert load(masters_loaded, "formulations", [formulation("F-CMP101-V01")]).rows_loaded == 1
    s = load(masters_loaded, "formulations", [formulation("F-CMP101-V01X")], filename="b.csv")
    assert s.rows_loaded == 0 and s.rows_quarantined == 1
    assert "already used by F-CMP101-V01" in issues(db, s.import_id,
                                                    "DUPLICATE_NATURAL_KEY").iloc[0]["message"]


# ---------------------------------------------------------------- spec limits

@pytest.mark.parametrize("bad, field", [
    (dict(lower_limit="70", upper_limit="60"), "lower_limit"),
    (dict(target="80"), "target"),
    (dict(lower_limit="", upper_limit=""), "lower_limit"),
    (dict(unit="MPa"), "unit"),
    (dict(upper_limit="150"), "upper_limit"),
])
def test_inconsistent_spec_limits_are_quarantined(masters_loaded, db, bad, field):
    s = load(masters_loaded, "spec_limits",
             [spec_limit(1), spec_limit(2, effective_from="2025-06-01", **bad)])
    assert s.rows_loaded == 1 and s.rows_quarantined == 1
    logic = issues(db, s.import_id, "SPEC_LOGIC")
    assert field in set(logic["field"]), logic[["field", "message"]]


def test_valid_spec_limits_load(masters_loaded, db):
    s = load(masters_loaded, "spec_limits", [
        spec_limit(1, effective_to="2025-05-31"),
        spec_limit(2, effective_from="2025-06-01", lower_limit="56", upper_limit="64"),
        spec_limit(3, test_type="Tensile Strength", unit="MPa", lower_limit="15", target="",
                   upper_limit="")])
    assert s.rows_loaded == 3 and s.rows_quarantined == 0


def test_spec_effective_to_before_from(masters_loaded, db):
    s = load(masters_loaded, "spec_limits", [spec_limit(1, effective_to="2023-01-01")])
    assert s.rows_quarantined == 1
    assert "effective_to" in set(issues(db, s.import_id, "DATE_LOGIC")["field"])


# ---------------------------------------------------------------- maintenance events

def test_maintenance_events_rules(masters_loaded, db):
    assert load(masters_loaded, "equipment", [machine()]).succeeded
    s = load(masters_loaded, "maintenance_events", [
        event(1),
        event(2, end_time="2025-01-05 05:00"),               # end before start -> error
        event(3, downtime_hours="9"),                        # longer than the event -> warning
        event(4, machine_id="MIX-77"),                       # unknown machine -> error
    ])
    assert s.rows_loaded == 2 and s.rows_quarantined == 2
    assert "end_time" in set(issues(db, s.import_id, "DATE_LOGIC")["field"])
    assert "downtime_hours" in set(issues(db, s.import_id, "QUANTITY_LOGIC")["field"])
    assert "machine_id" in set(issues(db, s.import_id, "UNMATCHED_REFERENCE")["field"])


# ---------------------------------------------------------------- app tables

def _user(c, uid="U-001", role="Quality"):
    c.execute(text("INSERT INTO app_users (user_id, display_name, role, is_active) "
                   "VALUES (:u, 'Test', :r, 1)"), {"u": uid, "r": role})


def _alert(c, aid="AL-000001", status="New", note=None, key="k1", source="Rule",
           model_id=None, team=None):
    t = datetime(2025, 1, 1)
    c.execute(text(
        "INSERT INTO alerts (alert_id, rule_id, source, model_id, category, priority, "
        "entity_type, entity_id, title, explanation, evidence_json, suggested_next_step, "
        "suggested_team, detected_at, last_detected_at, status, assigned_team, updated_at, "
        "resolution_note, dedupe_key) VALUES (:a, 'LAB-01', :src, :m, 'Laboratory', 'High', "
        "'batch', 'B-1', 't', 'why', '{}', 'check', 'Quality', :d, :d, :s, :team, :d, :n, :k)"),
        {"a": aid, "d": t, "s": status, "n": note, "k": key, "src": source, "m": model_id,
         "team": team})


def test_app_table_checks(db):
    with db.begin() as c:
        _user(c)
    with pytest.raises(IntegrityError), db.begin() as c:
        _user(c, "U-002", role="Wizard")                      # role not allowed
    with pytest.raises(IntegrityError), db.begin() as c:
        _alert(c, status="Dismissed")                         # dismiss needs a reason
    with pytest.raises(IntegrityError), db.begin() as c:
        _alert(c, status="Resolved", note="  ")               # resolve needs a real note
    with db.begin() as c:
        _alert(c, "AL-000002", status="Dismissed", note="known trial batch", key="k2")
    with pytest.raises(IntegrityError), db.begin() as c:
        _alert(c, "AL-000003", key="k2")                      # same dedupe key twice
    with pytest.raises(IntegrityError), db.begin() as c:
        _alert(c, "AL-000004", key="k4", source="Model")      # model alert needs its model
    with pytest.raises(IntegrityError), db.begin() as c:
        _alert(c, "AL-000005", key="k5", team="Wizards")      # unknown team


def test_alert_history_rules(db):
    ins = text("INSERT INTO alert_events (alert_id, actor_id, at, action, note) "
               "VALUES ('AL-000001', :u, :t, :a, :n)")
    t = datetime(2025, 1, 2)
    with db.begin() as c:
        _user(c)
        _alert(c)
        c.execute(ins, {"u": "U-001", "t": t, "a": "Note", "n": "checked the mixer log"})
        c.execute(ins, {"u": None, "t": t, "a": "Created", "n": None})   # system action
    with pytest.raises(IntegrityError), db.begin() as c:   # a note needs text
        c.execute(ins, {"u": "U-001", "t": t, "a": "Note", "n": ""})
    with pytest.raises(IntegrityError), db.begin() as c:   # unknown action
        c.execute(ins, {"u": "U-001", "t": t, "a": "Approved batch", "n": None})
    with pytest.raises(IntegrityError), db.begin() as c:   # actor must exist
        c.execute(ins, {"u": "U-404", "t": t, "a": "Note", "n": "x"})


def test_one_active_model_per_target_and_prediction_range(db):
    ins = text("INSERT INTO model_registry (model_id, target, algorithm, trained_at, "
               "training_rows, data_snapshot_hash, feature_list_json, feature_ranges_json, "
               "metrics_json, artifact_path, status) VALUES (:m, 'hardness_shore_a', 'Ridge', "
               ":t, 500, 'h', '[]', '{}', '{}', 'x.joblib', :s)")
    t = datetime(2025, 1, 1)
    with db.begin() as c:
        c.execute(ins, {"m": "M-HARD-001", "t": t, "s": "Active"})
        c.execute(ins, {"m": "M-HARD-002", "t": t, "s": "Candidate"})
    with pytest.raises(IntegrityError), db.begin() as c:
        c.execute(ins, {"m": "M-HARD-003", "t": t, "s": "Active"})
    with pytest.raises(IntegrityError), db.begin() as c:
        c.execute(text("INSERT INTO predictions (model_id, inputs_json, predicted_value, "
                       "range_low, range_high, out_of_range_flag, created_at) VALUES "
                       "('M-HARD-001', '{}', 80, 60, 70, 0, :t)"), {"t": t})


# ---------------------------------------------------------------- schema version

def test_new_database_records_schema_version(db):
    with db.connect() as c:
        assert c.execute(text("SELECT MAX(version) FROM schema_version")).scalar() == \
            migrations.SCHEMA_VERSION


def test_phase1_database_is_refused_with_clear_message(tmp_path):
    url = f"sqlite:///{tmp_path}/old.db"
    db = Database(url)
    with db.begin() as c:
        c.execute(text("DROP TABLE schema_version"))
    with pytest.raises(DatabaseError, match="reset_demo"):
        Database(url)


def test_other_schema_version_is_refused(tmp_path):
    url = f"sqlite:///{tmp_path}/v1.db"
    db = Database(url)
    with db.begin() as c:
        c.execute(text("UPDATE schema_version SET version = 1"))
    with pytest.raises(DatabaseError, match="version 1"):
        Database(url)


def test_reset_keeps_schema_version(db):
    db.reset(actor="tester")
    test_new_database_records_schema_version(db)


def test_spec_unit_required_except_for_dimensionless_tests(masters_loaded, db):
    s = load(masters_loaded, "spec_limits", [
        spec_limit(1, test_type="Specific Gravity", unit="", lower_limit="1.10",
                   target="1.14", upper_limit="1.18"),
        spec_limit(2, unit="")])
    assert s.rows_loaded == 1 and s.rows_quarantined == 1
    assert list(issues(db, s.import_id, "SPEC_LOGIC")["record_key"]) == ["SPEC-0002"]
