"""Database persistence, schema constraints, repeated imports and audit history."""
from conftest import customer, load, load_masters, order, to_csv
from sqlalchemy import inspect

from compound_intelligence.core.schemas import DATASETS
from compound_intelligence.data.pipeline import STATUS_DUPLICATE, Pipeline
from compound_intelligence.db.database import Database


def test_layers_tables_keys_and_indexes_exist(db):
    insp = inspect(db.engine)
    tables = set(insp.get_table_names())
    for spec in DATASETS.values():
        assert {spec.raw_table, spec.validated_table, spec.clean_table} <= tables
        assert insp.get_pk_constraint(spec.clean_table)["constrained_columns"] == [spec.primary_key]
        idx_cols = {c for i in insp.get_indexes(spec.clean_table) for c in i["column_names"]}
        assert set(spec.indexes) <= idx_cols
    fks = {(f["referred_table"], tuple(f["constrained_columns"]))
           for f in insp.get_foreign_keys("clean_production_batches")}
    assert ("clean_production_orders", ("order_id",)) in fks
    assert ("clean_formulations", ("formulation_id",)) in fks
    assert ("clean_equipment", ("machine_id",)) in fks
    assert {"import_history", "audit_log", "validation_issues", "transformation_log",
            "quarantine_records"} <= tables


def test_data_persists_across_connections(masters_loaded, pipe, storage):
    s = load(pipe, "production_orders", [order(1), order(2)])
    again = Database(f"sqlite:///{storage}/test.db")
    assert again.clean_count("production_orders") == 2
    assert again.get_import(s.import_id)["rows_loaded"] == 2
    assert len(again.read_df("raw_production_orders")) == 2
    assert len(again.read_df("validated_production_orders")) == 2


def test_identical_file_import_is_blocked(masters_loaded, pipe, db):
    data = to_csv([order(1)], DATASETS["production_orders"].field_names)
    first = pipe.process("production_orders", "orders.csv", data)
    second = pipe.process("production_orders", "orders_copy.csv", data)
    assert first.succeeded and second.status == STATUS_DUPLICATE
    assert f"#{first.import_id}" in second.message
    hist = db.import_history_df()
    assert len(hist[hist["dataset"] == "production_orders"]) == 1
    assert db.clean_count("production_orders") == 1
    assert "DUPLICATE_FILE_BLOCKED" in set(db.read_df("audit_log")["action"])


def test_deliberate_reimport_skips_already_loaded_records(masters_loaded, pipe, db):
    data = to_csv([order(1), order(2)], DATASETS["production_orders"].field_names)
    pipe.process("production_orders", "orders.csv", data)
    s = pipe.process("production_orders", "orders.csv", data, allow_reimport=True)
    assert s.succeeded and s.rows_loaded == 0 and s.rows_already_loaded == 2
    assert db.clean_count("production_orders") == 2      # no duplicates
    hist = db.import_history_df()
    hist = hist[hist["dataset"] == "production_orders"]
    assert len(hist) == 2 and bool(hist.iloc[0]["is_reimport"])


def test_new_file_with_new_and_changed_records(masters_loaded, pipe, db):
    load(pipe, "production_orders", [order(1), order(2)], filename="jan.csv")
    s = load(pipe, "production_orders",
             [order(2), order(1, ordered_quantity="9999"), order(3)], filename="feb.csv")
    assert s.rows_loaded == 1 and s.rows_already_loaded == 1 and s.rows_quarantined == 1
    clean = db.clean_df("production_orders").set_index("order_id")
    assert clean.loc["PO-2025-0001", "ordered_quantity"] == 1000.0   # never overwritten
    assert "PO-2025-0003" in clean.index
    q = db.read_df("quarantine_records", where={"import_id": s.import_id})
    assert q.iloc[0]["record_key"] == "PO-2025-0001"
    assert "Ordered quantity" in q.iloc[0]["reason"]
    v = db.read_df("validated_production_orders", where={"import_id": s.import_id})
    assert sorted(v["validation_status"]) == ["Error", "Valid", "Valid"]


def test_audit_trail_records_each_operation(masters_loaded, pipe, db):
    s = load(pipe, "production_orders", [order(1)], uploaded_by="Dana (Planning)")
    audit = db.read_df("audit_log")
    mine = audit[audit["import_id"] == s.import_id]
    assert list(mine["action"]) == ["FILE_RECEIVED", "PROCESSING_COMPLETED"]
    assert "INTEGRATION_REBUILT" in list(audit["action"])
    assert set(mine["actor"]) == {"Dana (Planning)"}
    qid = None
    s2 = load(pipe, "production_orders", [order(5, order_date="bad")])
    qid = int(db.read_df("quarantine_records", where={"import_id": s2.import_id})
              .iloc[0]["quarantine_id"])
    db.review_quarantine(qid, "Under review", "Lee", "checking with planner")
    q = db.read_df("quarantine_records", where={"quarantine_id": qid}).iloc[0]
    assert q["review_status"] == "Under review" and q["reviewed_by"] == "Lee"
    assert "QUARANTINE_REVIEWED" in set(db.read_df("audit_log")["action"])
    assert db.clean_count("production_orders") == 1   # review never releases data


def test_failed_processing_rolls_back_and_is_recorded(masters_loaded, pipe, db, monkeypatch):
    def boom(*a, **k):
        raise ValueError("simulated failure")
    monkeypatch.setattr(Pipeline, "_write_layers", boom)
    s = load(pipe, "production_orders", [order(1)])
    assert s.status == "Failed" and "simulated failure" in s.message
    assert db.count_where("raw_production_orders") == 0     # transaction rolled back
    assert db.clean_count("production_orders") == 0
    imp = db.get_import(s.import_id)
    assert imp["status"] == "Failed" and imp["stored_path"]  # original file still preserved
    assert "PROCESSING_FAILED" in set(db.read_df("audit_log")["action"])


def test_reset_keeps_preserved_files(masters_loaded, pipe, db, storage):
    load(pipe, "production_orders", [order(1)])
    files_before = list((storage / "raw_files").rglob("*.csv"))
    db.reset(actor="tester")
    assert db.clean_count("production_orders") == 0
    assert list((storage / "raw_files").rglob("*.csv")) == files_before
    load_masters(pipe)                                 # masters are cleared by the reset too
    s = load(pipe, "production_orders", [order(1)])   # import #1 again, file name differs
    assert s.succeeded
    # the new orders file plus the three reloaded master files
    assert len(list((storage / "raw_files").rglob("*.csv"))) == len(files_before) + 4


def test_reports_generate(masters_loaded, pipe, db):
    from compound_intelligence.data import reporting
    s = load(pipe, "production_orders", [order(1), order(2, order_date="bad")])
    load(pipe, "customers", [customer("CUST-002", customer_name="=HYPERLINK(1)")])
    xlsx = reporting.import_report_xlsx(db, s.import_id)
    assert xlsx[:2] == b"PK"
    csv_bytes = reporting.issues_csv(db.read_df("validation_issues",
                                                where={"import_id": s.import_id}))
    assert b"Row in file" in csv_bytes
    clean = reporting.dataframe_csv(db.clean_df("customers"))
    assert b"'=HYPERLINK" in clean     # formula injection neutralized
