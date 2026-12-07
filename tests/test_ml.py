"""Phase 4: predictive models. Leakage controls, time-based splitting, safe handling of
unknown or missing inputs, persistence, the quality-risk data gate and the anomaly detector.

Most tests use small hand-made tables so they are fast and exact; one module-scoped fixture
loads the illustrative sample data (about 1,000 batches) and trains every model on it.
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta

import numpy as np
import pandas as pd
import pytest
import streamlit as st

from compound_intelligence.core import config
from compound_intelligence.data.pipeline import Pipeline
from compound_intelligence.data.synthetic import SCENARIO_A_DUE, SCENARIO_A_MIXER
from compound_intelligence.db import model_registry
from compound_intelligence.db.database import Database
from compound_intelligence.ml import anomaly, explain, registry, supervised
from compound_intelligence.ml.estimators import GroupMeanRegressor, GroupRateClassifier
from compound_intelligence.ml.evaluation import (
    check_inputs,
    classification_metrics,
    conformal_half_width,
    feature_ranges,
    risk_band,
)
from compound_intelligence.ml.features import (
    FEATURES,
    NUMERIC,
    RECIPE,
    ModelData,
    days_since_preventive,
    first_results,
    load_model_data,
    temperature_shift,
    time_folds,
    time_split,
)
from compound_intelligence.ml.training import train_all

T0 = datetime(2025, 1, 6, 6, 0)


# ------------------------------------------------------------------------- helpers

def synthetic_frame(n: int = 2400, seed: int = 0, fail_from_temp: float | None = 141.0
                    ) -> pd.DataFrame:
    """A modelling table with every input, a hardness outcome driven by the recipe and
    temperature, and (optionally) failures whenever dump temperature is high."""
    rng = np.random.default_rng(seed)
    start = pd.to_datetime([T0 + timedelta(hours=2 * i) for i in range(n)])
    comp = rng.choice(["CMP-101", "CMP-102", "CMP-103"], n)
    df = pd.DataFrame({
        "batch_id": [f"B-{i:05d}" for i in range(n)], "start_time": start,
        "compound_code": comp, "polymer_type": np.where(comp == "CMP-103", "SBR", "NR"),
        "machine_id": rng.choice(["MIX-01", "MIX-02"], n),
        "shift": rng.choice(["A", "B", "C"], n),
    })
    for c in RECIPE:
        df[c] = rng.uniform(0, 5, n)
    df["carbon_black_phr"] = np.where(comp == "CMP-101", 40, 60) + rng.normal(0, 2, n)
    df["batch_weight"] = rng.uniform(150, 250, n)
    df["dump_temperature"] = rng.normal(132, 5, n)
    df["mix_time_min"] = rng.uniform(3, 9, n)
    df["rotor_speed_rpm"] = rng.integers(30, 60, n).astype(float)
    df["ram_pressure_bar"] = rng.uniform(4, 8, n)
    df["energy_per_kg"] = rng.uniform(0.18, 0.32, n)
    df["days_since_pm"] = rng.uniform(0, 60, n)
    df["temp_shift"] = rng.normal(0, 0.5, n)
    df["hardness"] = 45 + 0.3 * df["carbon_black_phr"] + 0.4 * (df["dump_temperature"] - 132) \
        + rng.normal(0, 1, n)
    df["hardness_known_at"] = df["start_time"] + pd.Timedelta(hours=24)
    if fail_from_temp is None:
        df["failed_first_test"] = 0.0
    else:
        df["failed_first_test"] = (df["dump_temperature"] > fail_from_temp).astype(float)
    df["failed_known_at"] = df["start_time"] + pd.Timedelta(hours=30)
    df["failed_tests"] = np.where(df["failed_first_test"] == 1, "Hardness", "")
    return df


def model_data(frame: pd.DataFrame) -> ModelData:
    return ModelData(frame=frame, lab=pd.DataFrame(), specs=pd.DataFrame(),
                     formulations=pd.DataFrame())


# ---------------------------------------------------------------- leakage controls

def test_inputs_never_include_outcomes_or_after_the_fact_fields():
    forbidden = {"batch_status", "hardness", "hardness_known_at", "failed_first_test",
                 "failed_known_at", "failed_tests", "result_value", "test_date",
                 "target_hardness_shore_a", "lower_limit", "upper_limit", "start_time",
                 "end_time", "operator_id", "order_id", "lot_id", "needs_review"}
    assert not forbidden & set(FEATURES)
    assert len(FEATURES) == len(set(FEATURES))


def test_days_since_maintenance_only_counts_maintenance_that_already_started():
    batches = pd.DataFrame({"machine_id": ["MIX-01"] * 3 + ["MIX-02"],
                            "start_time": pd.to_datetime(["2025-01-10 08:00", "2025-01-20 08:00",
                                                          "2025-01-15 08:00",
                                                          "2025-01-20 08:00"])})
    events = pd.DataFrame({"machine_id": ["MIX-01", "MIX-01", "MIX-01"],
                           "event_type": ["Preventive", "Preventive", "Breakdown"],
                           "start_time": pd.to_datetime(["2025-01-05 08:00", "2025-01-15 08:00",
                                                         "2025-01-18 08:00"])})
    d = days_since_preventive(batches, events)
    assert d.iloc[0] == pytest.approx(5.0)      # PM on the 5th, not the later one
    assert d.iloc[1] == pytest.approx(5.0)      # PM on the 15th; breakdowns are not PM
    assert d.iloc[2] == pytest.approx(10.0)     # PM starting at the same moment is not used
    assert np.isnan(d.iloc[3])                  # no earlier PM on that mixer


def test_temperature_shift_does_not_use_the_batch_itself_or_later_batches():
    n = 200
    df = pd.DataFrame({"batch_id": [f"B{i:03d}" for i in range(n)], "machine_id": "MIX-01",
                       "start_time": pd.date_range("2025-01-01", periods=n, freq="h"),
                       "dump_temperature": 130.0})
    base = temperature_shift(df)
    changed = df.copy()
    changed.loc[100:, "dump_temperature"] = 200.0     # batch 100 and everything after
    shifted = temperature_shift(changed)
    assert shifted.iloc[:101].equals(base.iloc[:101])  # batch 100 sees only batches 0..99
    assert shifted.iloc[180] == pytest.approx(70.0)   # recent 200 vs history 130


def test_first_results_drop_retests_and_use_the_spec_in_force_on_the_test_date():
    batches = pd.DataFrame({"batch_id": ["B1", "B2"], "compound_code": ["CMP-101"] * 2})
    lab = pd.DataFrame({
        "test_id": ["T1", "T2", "T3"], "batch_id": ["B1", "B1", "B2"],
        "test_type": ["Hardness"] * 3, "result_value": [72.0, 66.0, 67.0],
        "test_date": pd.to_datetime(["2025-05-30", "2025-05-31", "2025-06-02"]),
        "needs_review": [False, False, False]})
    specs = pd.DataFrame({
        "compound_code": ["CMP-101"] * 2, "test_type": ["Hardness"] * 2,
        "lower_limit": [60.0, 62.0], "upper_limit": [70.0, 66.0],
        "effective_from": pd.to_datetime(["2025-01-01", "2025-06-01"]),
        "effective_to": pd.to_datetime(["2025-05-31", None])})
    first = first_results(lab, batches, specs).set_index("batch_id")
    assert first.loc["B1", "result_value"] == 72.0       # the failed first result, not the retest
    assert first.loc["B1", "upper_limit"] == 70.0 and first.loc["B1", "out_of_spec"] == 1
    assert first.loc["B2", "upper_limit"] == 66.0 and first.loc["B2", "out_of_spec"] == 1


def test_time_split_trains_only_on_the_past_with_outcomes_already_known():
    f = synthetic_frame(1000)
    f.loc[f.index[840:850], "hardness_known_at"] += pd.Timedelta(days=30)   # slow lab results
    sp = time_split(f, "hardness", "hardness_known_at", 0.15)
    assert sp.train["start_time"].max() < sp.cutoff <= sp.test["start_time"].min()
    assert (sp.train["hardness_known_at"] < sp.cutoff).all()
    assert sp.dropped_not_yet_known >= 1
    assert len(sp.test) == pytest.approx(150, abs=2)
    assert not set(sp.train["batch_id"]) & set(sp.test["batch_id"])
    for fit, val in time_folds(sp.train, "hardness_known_at", 4):
        first_val = sp.train.loc[val, "start_time"].min()
        assert sp.train.loc[fit, "start_time"].max() < first_val
        assert (sp.train.loc[fit, "hardness_known_at"] < first_val).all()


# --------------------------------------------------- baselines, ranges and metrics

def test_baselines_fall_back_to_the_overall_value_for_unseen_groups():
    X = pd.DataFrame({"compound_code": ["A", "A", "B", "B"]})
    reg = GroupMeanRegressor().fit(X, [10, 12, 20, 22])
    assert list(reg.predict(pd.DataFrame({"compound_code": ["A", "Z"]}))) == [11, 16]
    clf = GroupRateClassifier(prior_weight=0).fit(X, [0, 0, 1, 1])
    p = clf.predict_proba(pd.DataFrame({"compound_code": ["B", "Z"]}))[:, 1]
    assert list(p) == [1.0, 0.5]


def test_conformal_half_width_and_risk_bands():
    assert conformal_half_width(np.arange(1, 101), 0.9) == 91   # ceil(101 * 0.9) = 91st value
    assert np.isnan(conformal_half_width([], 0.9))
    assert [risk_band(p) for p in (0.01, 0.05, 0.19, 0.2, float("nan"))] == \
        ["Low", "Medium", "Medium", "High", "Unknown"]
    m = classification_metrics([0, 0, 1, 1], [0.1, 0.3, 0.25, 0.9])
    assert m["failures"] == 2 and m["high_band_batches"] == 3 and m["high_band_recall"] == 1.0


def test_input_checks_report_unseen_missing_and_out_of_range_values():
    f = synthetic_frame(500)
    ranges = feature_ranges(f[FEATURES])
    row = f.iloc[0].copy()
    row["compound_code"] = "CMP-999"
    row["dump_temperature"] = 175.0
    row["mix_time_min"] = np.nan
    c = check_inputs(row, ranges)
    assert c["unseen"] == ["Compound CMP-999"]
    assert c["missing"] == ["Mix time (min)"]
    assert len(c["outside"]) == 1 and c["outside"][0].startswith("Dump temperature")


# -------------------------------------------- training, prediction and persistence

def test_hardness_model_beats_baseline_and_handles_unknown_inputs(db):
    res = supervised.train_property_model(db, model_data(synthetic_frame(2400)))
    s = res.summary
    names = {c["name"]: c for c in s["candidates"]}
    assert set(names) == {"baseline", "linear", "boosting"}
    assert s["selected"] != "baseline"
    assert names[s["selected"]]["test"]["mae"] < names["baseline"]["test"]["mae"]
    assert s["interval"]["test_coverage"] > 0.8
    assert s["importance"][0]["feature"] in ("carbon_black_phr", "dump_temperature",
                                             "compound_code")

    row, bundle = registry.load(db, "hardness")
    assert row["status"] == "Active" and row["model_id"] == "hardness-v001"
    odd = pd.DataFrame([{"compound_code": "CMP-NEW", "machine_id": "MIX-99", "shift": None,
                         "dump_temperature": 131.0}])                 # most inputs missing
    p = supervised.predict_property(bundle, odd).iloc[0]
    assert np.isfinite(p["predicted"]) and p["low"] < p["predicted"] < p["high"]
    assert "Compound CMP-NEW" in p["unseen"] and "Mixer MIX-99" in p["unseen"]
    assert "Carbon black (phr)" in p["missing"] and p["caution"]


def test_retraining_retires_the_old_model_and_tampered_files_are_refused(db):
    data = model_data(synthetic_frame(1200))
    supervised.train_property_model(db, data)
    supervised.train_property_model(db, data)
    reg = model_registry.list_models(db, "hardness").set_index("model_id")
    assert reg.loc["hardness-v001", "status"] == "Retired"
    assert reg.loc["hardness-v002", "status"] == "Active"
    row, bundle = registry.load(db, "hardness")
    assert row["metrics"]["environment"]["scikit_learn"]
    assert row["data_snapshot_hash"] and len(row["metrics"]["sha256"]) == 64
    path = config.storage_dir() / row["artifact_path"]
    path.write_bytes(path.read_bytes() + b"tampered")
    with pytest.raises(registry.ModelIntegrityError):
        registry.load(db, "hardness")
    path.unlink()
    with pytest.raises(registry.ModelIntegrityError):
        registry.load(db, "hardness")


def test_risk_model_is_deployed_only_with_enough_predictable_failures(db):
    good = supervised.train_risk_model(db, model_data(synthetic_frame(3000)))
    assert good.deployed, good.summary.get("reason")
    assert all(c["ok"] for c in good.summary["data_checks"])
    assert good.summary["test"]["average_precision"] > 0.8
    row, bundle = registry.load(db, "quality_risk")
    assert row["status"] == "Active" and bundle["model"] is not None
    out = supervised.predict_risk(bundle, synthetic_frame(5, seed=9))
    assert out["probability"].between(0, 1).all()

    none = supervised.train_risk_model(db, model_data(synthetic_frame(3000,
                                                                      fail_from_temp=None)))
    assert not none.deployed and "Not enough" in none.summary["reason"]
    row, bundle = registry.load(db, "quality_risk")         # the old model is retired too
    assert row["status"] == "Candidate" and bundle is None

    noise = synthetic_frame(3000)
    noise["failed_first_test"] = (np.random.default_rng(1).random(3000) < 0.08).astype(float)
    res = supervised.train_risk_model(db, model_data(noise))  # failures nothing can explain
    assert not res.deployed and "baseline" in res.summary["reason"]


# ------------------------------------------------------- the sample data, end to end

@pytest.fixture(scope="module")
def trained_sample(tmp_path_factory):
    storage = tmp_path_factory.mktemp("ml_storage")
    old = {k: os.environ.get(k) for k in ("CI_STORAGE_DIR", "CI_DATABASE_URL")}
    os.environ["CI_STORAGE_DIR"] = str(storage)
    os.environ.pop("CI_DATABASE_URL", None)
    db = Database()
    Pipeline(db).load_directory(config.SAMPLE_DATA_DIR)
    results = {r.target: r for r in train_all(db, log=lambda _m: None)}
    yield db, results
    for k, v in old.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


def test_sample_data_trains_all_three_and_gates_the_risk_model(trained_sample):
    db, res = trained_sample
    assert res["hardness"].deployed and res["process_anomaly"].deployed
    # about 1,000 batches hold only a handful of failures before the test period
    assert not res["quality_risk"].deployed
    assert "Not enough labelled failures" in res["quality_risk"].summary["reason"]
    s = res["hardness"].summary
    assert s["split"]["train_to"] < s["split"]["cutoff"]
    by = {r["machine_id"]: r for r in s["test_by_mixer"]}
    assert by[SCENARIO_A_MIXER]["bias"] < -1.0     # the drifting mixer is under-estimated
    assert by["MIX-01"]["mae"] < by[SCENARIO_A_MIXER]["mae"]


def test_anomaly_detector_finds_the_planted_mixer_drift(trained_sample):
    db, res = trained_sample
    _, bundle = registry.load(db, "process_anomaly")
    data = load_model_data(db)
    scored = data.frame.join(anomaly.score(bundle, data.frame))
    # ground truth from the generator's own constants (never fed to the detector):
    # MIX-02 runs at least 12 °C hot from six weeks after its missed maintenance. Smaller
    # drifts are hard to see batch by batch; the recent-drift summary covers those.
    hot = (scored["machine_id"] == SCENARIO_A_MIXER) & \
        (scored["start_time"] >= pd.Timestamp(SCENARIO_A_DUE) + pd.Timedelta(weeks=6))
    ref_end = pd.Timestamp(bundle["reference_end"])
    normal = (scored["machine_id"] != SCENARIO_A_MIXER) & (scored["start_time"] >= ref_end)
    # only about 16 such batches in the 1,000-batch sample, so the bars are modest; on the
    # 20,000-batch demo the forest flags about 60% of them
    for key in ("flag_forest", "flag_rule"):
        hot_rate, normal_rate = scored.loc[hot, key].mean(), scored.loc[normal, key].mean()
        assert normal_rate < 0.05, key
        assert hot_rate >= 0.15 and hot_rate > 5 * max(normal_rate, 0.005), key
    ev = {e["key"]: e for e in res["process_anomaly"].summary["evaluation"]}
    assert ev["flag_forest"]["reference_period"]["rate"] == pytest.approx(0.01, abs=0.01)
    assert any(m == SCENARIO_A_MIXER for m, _ in
               explain.drift_messages(res["process_anomaly"].summary["recent_drift"]))
    flagged = scored[(scored["flag_forest"] | scored["flag_rule"]) & hot]
    assert flagged["reason"].str.contains("Dump temperature").mean() > 0.5


# --------------------------------------------------------------------------- wording

def test_wording_never_promises_or_approves():
    texts = [explain.spec_check(65, 63, 67, 60, 70)[1], explain.spec_check(69, 67, 71, 60, 70)[1],
             explain.spec_check(72, 70, 74, 60, 70)[1], explain.spec_check(65, 63, 67, None, None)[1],
             explain.actual_vs_range(75, 63, 67, "Shore A") or ""]
    texts += supervised.PROPERTY_LIMITATIONS + supervised.RISK_LIMITATIONS + anomaly.LIMITATIONS
    joined = " ".join(texts).lower()
    for word in ("guarantee", "approved", "will pass", "will fail", "safe to release",
                 "causes"):
        assert word not in joined.replace("not guaranteed", "")
    assert explain.spec_check(72, 70, 74, 60, 70)[0] == "act"
    assert explain.spec_check(69, 67, 71, 60, 70)[0] == "watch"
    assert explain.spec_check(65, 63, 67, 60, 70)[0] == "ok"


def test_stale_note_appears_only_when_data_is_newer_than_the_models():
    assert explain.stale_data_note("2025-01-02 10:00", "2025-01-02 09:00") is None
    assert "Retrain" in explain.stale_data_note("2025-01-02 10:00", "2025-01-02 11:00")


# ---------------------------------------------------------------------------- page

def test_predictions_page_shows_estimates_and_logs_manual_predictions(trained_sample):
    from pathlib import Path

    from streamlit.testing.v1 import AppTest

    db, _ = trained_sample
    st.cache_resource.clear()
    st.cache_data.clear()
    at = AppTest.from_file(str(Path(__file__).resolve().parent.parent / "app.py"),
                           default_timeout=180)
    at.run()
    at.sidebar.radio[0].set_value("🔮  Predictions").run()
    assert not at.exception, at.exception
    assert not at.error, [e.value for e in at.error]
    cards = " ".join(m.value for m in at.markdown if 'class="ci-card"' in m.value)
    assert "Estimated hardness" in cards and "Actual first result" in cards
    assert any("not guaranteed outcomes" in i.value for i in at.info)
    assert any("No quality-risk model is offered" in w.value for w in at.warning)

    at.radio(key="pred_mode").set_value("Try your own values").run()
    before = model_registry.prediction_count(db)
    at.selectbox(key="pi_mixer").set_value("Unlisted / new mixer")
    at.button[0].click().run()
    assert not at.exception, at.exception
    assert model_registry.prediction_count(db) == before + 1
    assert any("Not seen in the past data" in w.value for w in at.warning), [w.value for w in at.warning]
    st.cache_resource.clear()
    st.cache_data.clear()


def test_numeric_inputs_are_all_known_at_mixing_time():
    process_after_mixing = {"cycle_min", "end_time", "batch_status"}
    assert not process_after_mixing & set(NUMERIC)
