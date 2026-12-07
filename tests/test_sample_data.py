"""Full run over the generated synthetic sample data: every injected problem is handled."""
import csv

import pytest

from compound_intelligence.core.schemas import DATASETS
from compound_intelligence.data.pipeline import Pipeline
from compound_intelligence.data.synthetic import write_csvs
from compound_intelligence.db.database import Database


@pytest.fixture(scope="module")
def loaded(tmp_path_factory):
    import os
    base = tmp_path_factory.mktemp("sample")
    old = os.environ.get("CI_STORAGE_DIR")
    os.environ["CI_STORAGE_DIR"] = str(base / "storage")
    try:
        counts = write_csvs(base / "csv", seed=7)
        db = Database(f"sqlite:///{base}/sample.db")
        results = Pipeline(db).load_directory(base / "csv")
        with (base / "csv" / "INJECTED_ISSUES.csv").open() as fh:
            injected = list(csv.DictReader(fh))
        yield db, results, counts, injected
    finally:
        if old is None:
            os.environ.pop("CI_STORAGE_DIR", None)
        else:
            os.environ["CI_STORAGE_DIR"] = old


def test_generated_volumes_match_brief(loaded):
    _, _, counts, _ = loaded
    assert 1000 <= counts["production_batches"] <= 1030
    assert 2000 <= counts["lab_tests"] <= 2030
    assert 100 <= counts["formulations"] <= 105
    assert 500 <= counts["inventory_lots"] <= 510
    assert 100 <= counts["equipment"] <= 105
    assert 300 <= counts["production_orders"] <= 305
    assert 20 <= counts["compounds"] <= 22
    assert 45 <= counts["customers"] <= 47
    assert counts["materials"] == 22
    assert 120 <= counts["spec_limits"] <= 130
    assert 450 <= counts["maintenance_events"] <= 650


def test_planted_scenarios_reach_clean_data(loaded):
    """Both scenarios survive validation: their records load, they are not quarantined."""
    db, _, _, _ = loaded
    events = db.clean_df("maintenance_events")
    mix02 = events[events["machine_id"] == "MIX-02"]
    assert (mix02["event_type"] == "Breakdown").sum() >= 3
    lots = db.clean_df("inventory_lots")
    cons = db.clean_df("material_consumption")
    shared = cons.groupby("lot_id")["batch_id"].nunique()
    released_black = lots[(lots["material_category"] == "Carbon Black") &
                          (lots["qc_status"] == "Released")]["lot_id"]
    assert shared.reindex(released_black).max() >= 8


def test_every_dataset_processed(loaded):
    _, results, _, _ = loaded
    assert [r.dataset for r in results] == list(DATASETS)
    assert all(r.succeeded for r in results), [(r.dataset, r.message) for r in results]


def test_injected_errors_never_reach_clean_data(loaded):
    db, _, _, injected = loaded
    clean_keys = {k: set(db.clean_df(k)[DATASETS[k].primary_key]) for k in DATASETS}
    quarantined = db.read_df("quarantine_records")
    q_keys = set(zip(quarantined["dataset"], quarantined["record_key"], strict=True))
    for item in injected:
        if item["expected_handling"].startswith("Error"):
            key = (item["dataset"], item["record_key"])
            assert key in q_keys, item
            if "both rows" in item["expected_handling"] or "Error; quarantined" == \
                    item["expected_handling"]:
                assert item["record_key"] not in clean_keys[item["dataset"]], item


def test_injected_warnings_are_loaded_and_flagged(loaded):
    db, _, _, injected = loaded
    flagged = {k: set(db.clean_df(k).query("needs_review == True")[DATASETS[k].primary_key])
               for k in DATASETS}
    clean_keys = {k: set(db.clean_df(k)[DATASETS[k].primary_key]) for k in DATASETS}
    missed = []
    for item in injected:
        h = item["expected_handling"]
        if h.startswith("Warning") and "copy quarantined" not in h:
            ds, key = item["dataset"], item["record_key"]
            if key in clean_keys[ds] and key not in flagged[ds]:
                missed.append(item)
    assert not missed


def test_duplicates_quarantined_once_and_originals_kept(loaded):
    db, _, _, injected = loaded
    q = db.read_df("quarantine_records")
    dup_q = q[q["reason"].str.startswith("Exact duplicate")]
    expected = [i for i in injected if i["issue"] == "Exact duplicate row"]
    assert len(dup_q) == len(expected)
    for i in expected:
        ds, key = i["dataset"], i["record_key"]
        in_clean = key in set(db.clean_df(ds)[DATASETS[ds].primary_key])
        # the original is kept unless it is itself held for another reason (e.g. its batch)
        held_other = ((q["dataset"] == ds) & (q["record_key"] == key) &
                      ~q["reason"].str.startswith("Exact duplicate")).any()
        assert in_clean or held_other, i


def test_conversions_applied_in_sample(loaded):
    db, _, _, injected = loaded
    batches = db.clean_df("production_batches")
    assert set(batches["temperature_unit"].dropna()) == {"C"}
    assert set(batches["weight_unit"].dropna()) == {"kg"}
    lab = db.clean_df("lab_tests")
    tensile = lab[lab["test_type"] == "Tensile Strength"]
    assert set(tensile["result_unit"]) == {"MPa"} and tensile["result_value"].max() < 60


def test_overview_one_row_per_batch_on_sample(loaded):
    db, _, _, _ = loaded
    ov = db.read_df("integrated_batch_overview")
    assert len(ov) == db.clean_count("production_batches") and ov["batch_id"].is_unique
    assert ov["lab_test_count"].sum() == db.clean_count("lab_tests")
    assert len(db.read_df("integrated_lab_detail")) == db.clean_count("lab_tests")
