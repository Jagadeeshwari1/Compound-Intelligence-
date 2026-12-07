"""CSV ingestion and schema (column) validation."""
import pytest
from conftest import batch, load, order, to_csv

from compound_intelligence.core import config
from compound_intelligence.core.schemas import DATASETS
from compound_intelligence.data import ingestion
from compound_intelligence.data.ingestion import IngestionError


def test_reads_all_values_as_text_without_alteration():
    data = b"order_id,ordered_quantity,due_date\nPO-1, 0012 ,N/A\n"
    r = ingestion.read_csv_bytes(data)
    assert list(r.frame.columns) == ["order_id", "ordered_quantity", "due_date"]
    assert r.frame.iloc[0]["ordered_quantity"] == " 0012 "   # untouched
    assert r.frame.iloc[0]["due_date"] == "N/A"              # not converted to NaN


def test_utf8_bom_and_latin1_fallback():
    r = ingestion.read_csv_bytes("﻿order_id\nPO-1\n".encode("utf-8"))
    assert r.frame.columns[0] == "order_id" and r.encoding == "utf-8"
    r2 = ingestion.read_csv_bytes("material_name\nPolímero\n".encode("latin-1"))
    assert r2.encoding == "latin-1" and r2.notes
    assert r2.frame.iloc[0, 0] == "Polímero"


@pytest.mark.parametrize("name,size", [("data.xlsx", 10), ("data.txt", 10), ("data.csv", 0)])
def test_file_checks_reject_wrong_type_or_empty(name, size):
    with pytest.raises(IngestionError):
        ingestion.check_file(name, size)


def test_file_too_large(monkeypatch):
    from compound_intelligence.core import config
    monkeypatch.setattr(config, "MAX_UPLOAD_BYTES", 100)
    with pytest.raises(IngestionError, match="larger"):
        ingestion.check_file("a.csv", 101)


@pytest.mark.parametrize("data,match", [
    (b"", "empty"),
    (b"PK\x03\x04\x00\x00binary", "binary"),
    (b"order_id,order_id\nA,B\n", "repeated"),
    (b"order_id,customer_code\n", "no data"),
    (b"a,b\n1,2,3,4\n", "could not be read"),
])
def test_unreadable_files_raise_clear_errors(data, match):
    with pytest.raises(IngestionError, match=match):
        ingestion.read_csv_bytes(data)


def test_blank_rows_ignored_but_row_numbers_preserved():
    r = ingestion.read_csv_bytes(b"order_id,customer_code\nA,1\n,\nB,2\n")
    assert len(r.frame) == 2
    assert list(r.frame.index + 1) == [1, 3]   # row 3 in the file stays row 3


def test_header_aliases_are_mapped_to_canonical_names():
    spec = DATASETS["lab_tests"]
    hm = ingestion.map_headers(spec, ["Test ID", "Batch ID", "Test Type", "Test Date", "Result",
                                      "Unit", "Instrument", "Technician", "Comments"])
    assert hm.ok
    assert hm.mapping["Batch ID"] == "batch_id"
    assert hm.mapping["Result"] == "result_value"
    assert hm.unknown == ["Comments"]
    assert "Batch ID" in hm.renamed


def test_missing_required_columns_are_reported():
    spec = DATASETS["production_batches"]
    hm = ingestion.map_headers(spec, ["batch_id", "order_id"])
    assert not hm.ok
    assert "machine_id" in hm.missing_required
    msg = ingestion.describe_header_problems(spec, hm)
    assert "Machine ID" in msg and "template" in msg


def test_ambiguous_duplicate_meaning_columns_rejected():
    spec = DATASETS["production_orders"]
    cols = DATASETS["production_orders"].field_names + ["Order Number"]
    hm = ingestion.map_headers(spec, cols)
    assert not hm.ok and "order_id" in hm.conflicts


def test_pipeline_rejects_wrong_dataset_file_and_preserves_raw(masters_loaded, pipe, db):
    # A batches file uploaded as "production orders": columns don't match
    s = pipe.process("production_orders", "batches.csv", to_csv([batch()]))
    assert s.status == "Rejected"
    assert "Required columns are missing" in s.message
    assert db.count_where("raw_production_orders") == 1       # raw rows preserved
    assert db.clean_count("production_orders") == 0
    imp = db.get_import(s.import_id)
    assert imp["status"] == "Rejected" and imp["stored_path"]


def test_pipeline_rejects_non_csv_without_storing(pipe, db):
    s = pipe.process("production_orders", "orders.xlsx", b"whatever")
    assert s.status == "Rejected" and s.import_id is None
    assert db.import_history_df().empty


def test_ingestion_end_to_end_loads_and_preserves_file(masters_loaded, pipe, db, storage):
    s = load(pipe, "production_orders", [order(1), order(2)])
    assert s.succeeded and s.rows_loaded == 2
    imp = db.get_import(s.import_id)
    from pathlib import Path
    p = config.stored_file_path(imp["stored_path"])
    assert not Path(imp["stored_path"]).is_absolute()      # portable between machines
    assert p.exists() and p.read_bytes().startswith(b"order_id")
    assert str(storage) in str(p)


def test_safe_filename_strips_paths():
    assert ingestion.safe_filename("../../etc/passwd") == "passwd"
    assert ingestion.safe_filename("my file (1).csv") == "my_file_1_.csv"
