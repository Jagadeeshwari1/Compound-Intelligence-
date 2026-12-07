"""Phase 5: rule-based alerts. The rules find the planted problems, alerts are not
duplicated, closed alerts stay closed, permissions are enforced, every change is recorded,
model rules only run with evaluated models, and the page works end to end.
"""
from __future__ import annotations

import os
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import streamlit as st

from compound_intelligence.alerts import rules, workflow
from compound_intelligence.alerts.data import PlantData, load_plant_data
from compound_intelligence.alerts.engine import CheckSummary, evaluate, run_checks, store
from compound_intelligence.core import config, permissions
from compound_intelligence.core.alert_rules import RULES
from compound_intelligence.data.pipeline import Pipeline
from compound_intelligence.data.synthetic import (
    SCENARIO_A_MIXER,
    SCENARIO_C_MATERIAL,
    seed_demo_users,
)
from compound_intelligence.db import alert_store
from compound_intelligence.db.database import Database
from compound_intelligence.ml.features import ModelData
from compound_intelligence.ml.training import train_all

SAMPLE_BAD_LOT = "LOT-25-00489"     # the planted off-grade lot in data/sample (seed 42)
QUALITY, MAINTENANCE, PRODUCTION = "U-007", "U-008", "U-003"
AS_OF = pd.Timestamp("2025-06-30 12:00")


# ----------------------------------------------------------- small hand-made plants

def plant(**kw) -> PlantData:
    empty = pd.DataFrame()
    frame = kw.pop("batches", pd.DataFrame(columns=["batch_id", "machine_id", "start_time",
                                                    "compound_code"]))
    lab = kw.pop("lab", pd.DataFrame(columns=["batch_id", "test_type", "out_of_spec"]))
    md = ModelData(frame=frame, lab=lab, specs=empty, formulations=empty)
    base = dict(lab_all=pd.DataFrame(columns=["test_id", "batch_id", "test_type", "test_date",
                                              "result_value", "needs_review"]),
                equipment=empty, events=empty, lots=empty, consumption=empty,
                materials=empty, as_of=AS_OF)
    base.update(kw)
    return PlantData(model=md, **base)


def test_stock_cover_counts_only_usable_stock():
    lots = pd.DataFrame({
        "lot_id": ["L1", "L2", "L3", "L4", "L5"], "material_code": ["RM-X"] * 5,
        "qc_status": ["Released", "Released", "Quarantine", "Released", "Released"],
        "quantity_on_hand": [300.0, 200.0, 5000.0, 4000.0, 1000.0],
        "received_date": pd.to_datetime(["2025-06-01", "2025-06-10", "2025-06-01",
                                         "2025-07-05", "2024-01-01"]),   # L4 not arrived yet
        "expiry_date": pd.to_datetime(["2026-01-01", "2026-01-01", "2026-01-01", "2026-01-01",
                                       "2025-06-01"])})                   # L5 expired
    cons = pd.DataFrame({"batch_id": ["B"] * 3, "lot_id": ["L1"] * 3,
                         "material_code": ["RM-X"] * 3, "quantity_used": [100.0] * 3,
                         "recorded_at": pd.to_datetime(["2025-06-10", "2025-06-20",
                                                        "2025-04-01"])})  # last one too old
    mats = pd.DataFrame({"material_code": ["RM-X"], "material_name": ["X"],
                         "material_category": ["Polymer"], "reorder_point_kg": [600.0],
                         "lead_time_days": [120], "shelf_life_days": [365]})
    p = plant(lots=lots, consumption=cons, materials=mats)
    row = rules.stock_table(p).iloc[0]
    assert row["usable_kg"] == 500 and row["quarantine_kg"] == 5000
    assert row["use_per_day_kg"] == pytest.approx(200 / 30)
    assert row["days_of_cover"] == pytest.approx(75.0)
    found = {f.rule_id: f for f in rules.inv_01_02(p)}
    assert found["INV-01"].priority == "Medium"         # 75 days < 120-day lead time
    assert found["INV-02"].priority == "Medium"         # 500 kg < 600 kg reorder point
    assert "Purchasing decides" in found["INV-01"].rule.next_step


def test_repeated_results_on_one_mixer_become_one_group_alert():
    n = 7
    batches = pd.DataFrame({"batch_id": [f"B{i}" for i in range(n)],
                            "machine_id": ["MIX-02"] * 5 + ["MIX-01", "MIX-03"],
                            "compound_code": "CMP-101",
                            "start_time": AS_OF - pd.to_timedelta(np.arange(n), unit="D")})
    lab = pd.DataFrame({"batch_id": batches["batch_id"], "test_type": "Hardness",
                        "result_value": 75.0, "lower_limit": 60.0, "upper_limit": 70.0,
                        "out_of_spec": 1.0, "compound_code": "CMP-101",
                        "test_date": batches["start_time"] + pd.Timedelta(hours=6),
                        "needs_review": False})
    found = rules.lab_01_02(plant(batches=batches, lab=lab))
    by = {}
    for f in found:
        by.setdefault(f.rule_id, []).append(f)
    assert len(by["LAB-02"]) == 1 and by["LAB-02"][0].entity_id == "MIX-02"
    assert len(by["LAB-02"][0].rows) == 5
    assert sorted(f.entity_id for f in by["LAB-01"]) == ["B5", "B6"]
    assert all(f.priority == "High" for f in by["LAB-01"])   # 5 over a width of 10


def test_shared_lot_rule_explains_away_lots_used_alongside_the_bad_one():
    n = 12
    ids = [f"B{i:02d}" for i in range(n)]
    batches = pd.DataFrame({"batch_id": ids, "machine_id": [f"MIX-0{i % 3 + 1}"
                                                            for i in range(n)],
                            "compound_code": "CMP-101",
                            "start_time": AS_OF - pd.to_timedelta(np.arange(n), unit="D")})
    bad = ids[:6]                                         # batches that used the bad lot
    lab = pd.DataFrame({"batch_id": ids, "test_type": "Tensile Strength",
                        "result_value": [8.0 if b in bad else 14.0 for b in ids],
                        "lower_limit": 12.0, "upper_limit": np.nan,
                        "out_of_spec": [1.0 if b in bad else 0.0 for b in ids],
                        "compound_code": "CMP-101", "test_date": batches["start_time"],
                        "needs_review": False})
    cons = pd.DataFrame(
        [{"batch_id": b, "lot_id": "BAD", "material_code": "CB"} for b in bad] +
        [{"batch_id": b, "lot_id": "GOOD", "material_code": "CB"} for b in ids[6:]] +
        # the same polymer lot went into 4 bad and 2 good batches: it looks bad too
        [{"batch_id": b, "lot_id": "POLY", "material_code": "NR"} for b in ids[:4] + ids[6:8]])
    lots = pd.DataFrame({"lot_id": ["BAD", "GOOD", "POLY"], "supplier_code": "S",
                         "received_date": AS_OF, "qc_status": "Released",
                         "quantity_on_hand": 10.0})
    found = rules.lab_03(plant(batches=batches, lab=lab, consumption=cons, lots=lots))
    assert [f.entity_id for f in found] == ["BAD"]
    assert "6 of the 6" in found[0].explanation


# ------------------------------------------------------------- the sample, end to end

@pytest.fixture(scope="module")
def sample_db(tmp_path_factory):
    storage = tmp_path_factory.mktemp("alerts_storage")
    old = {k: os.environ.get(k) for k in ("CI_STORAGE_DIR", "CI_DATABASE_URL")}
    os.environ["CI_STORAGE_DIR"] = str(storage)
    os.environ.pop("CI_DATABASE_URL", None)
    db = Database()
    Pipeline(db).load_directory(config.SAMPLE_DATA_DIR)
    seed_demo_users(db)
    train_all(db, log=lambda _m: None)
    summary = run_checks(db, actor="test")
    yield db, summary
    for k, v in old.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


def _alerts(db) -> pd.DataFrame:
    return alert_store.list_alerts(db)


def test_rules_find_the_planted_problems(sample_db):
    db, summary = sample_db
    a = _alerts(db)
    have = set(zip(a["rule_id"], a["entity_id"], strict=True))
    for expected in [("PROD-02", SCENARIO_A_MIXER), ("LAB-02", SCENARIO_A_MIXER),
                     ("EQ-02", SCENARIO_A_MIXER), ("EQ-03", SCENARIO_A_MIXER),
                     ("LAB-03", SAMPLE_BAD_LOT), ("INV-01", SCENARIO_C_MATERIAL)]:
        assert expected in have, expected
    high = a[a["priority"] == "High"]
    assert {("INV-01", SCENARIO_C_MATERIAL), ("LAB-03", SAMPLE_BAD_LOT)} <= \
        set(zip(high["rule_id"], high["entity_id"], strict=True))
    assert set(a["category"]) == {"Production", "Laboratory", "Inventory", "Equipment"}
    # the shared-lot rule names only the planted lot, not lots used alongside it
    assert list(a.loc[a["rule_id"] == "LAB-03", "entity_id"]) == [SAMPLE_BAD_LOT]


def test_every_alert_carries_the_required_fields(sample_db):
    db, _ = sample_db
    for aid in _alerts(db)["alert_id"]:
        al = alert_store.get(db, aid)
        assert al["category"] and al["priority"] in ("High", "Medium", "Low")
        assert al["entity_type"] and al["entity_id"]
        assert al["evidence"]["facts"], aid
        assert al["rule_id"] and al["explanation"] and al["suggested_next_step"]
        assert al["status"] == "New" and al["suggested_team"]
        assert (al["source"] == "Model") == (al["model_id"] is not None)


def test_model_rules_only_run_with_an_evaluated_model(sample_db):
    db, summary = sample_db
    # on 1,000 batches the risk model does not pass its evidence check
    assert "ML-RISK" in summary.model_rules_off
    assert "Not deployed" in summary.model_rules_off["ML-RISK"]
    assert not (_alerts(db)["rule_id"] == "ML-RISK").any()
    p = load_plant_data(db)
    p.models, p.model_notes = {}, {t: "Not trained yet." for t in
                                   ("hardness", "quality_risk", "process_anomaly")}
    findings, off = evaluate(p)
    assert not any(f.rule.source == "Model" for f in findings)
    assert {r.rule_id for r in RULES if r.source == "Model"} <= set(off)


def test_rerunning_updates_open_alerts_instead_of_duplicating(sample_db):
    db, first = sample_db
    before = len(_alerts(db))
    again = run_checks(db, actor="test")
    assert again.new == 0 and again.refreshed == first.findings
    assert len(_alerts(db)) == before


def test_closed_alerts_stay_closed_until_newer_data_shows_the_condition(sample_db):
    db, _ = sample_db
    a = _alerts(db)
    one_off = a[a["rule_id"] == "LAB-01"].iloc[0]["alert_id"]
    lasting = a[(a["rule_id"] == "PROD-02")].iloc[0]["alert_id"]
    for aid in (one_off, lasting):
        workflow.change_status(db, aid, QUALITY, "Resolved", "checked and handled")
    s = run_checks(db, actor="test")
    assert s.new == 0 and s.skipped_closed >= 2
    # newer data where the drift still holds: the lasting condition is raised again
    p = load_plant_data(db)
    findings, _ = evaluate(p)
    later = p.as_of + pd.Timedelta(days=1)
    s2 = CheckSummary(as_of=later)
    store(db, [f for f in findings if f.rule_id in ("PROD-02", "LAB-01")], later, s2)
    reraised = _alerts(db)
    assert ((reraised["rule_id"] == "PROD-02") & (reraised["status"] == "New")).sum() == 1
    assert ((reraised["rule_id"] == "LAB-01") & (reraised["status"] == "New")).sum() == 0


def test_assignment_and_status_follow_the_permission_rules(sample_db):
    db, _ = sample_db
    a = _alerts(db)
    aid = a[(a["rule_id"] == "EQ-02") & (a["status"] == "New")].iloc[0]["alert_id"]
    with pytest.raises(workflow.AlertActionError, match="cannot assign"):
        workflow.assign(db, aid, PRODUCTION, "Maintenance")
    with pytest.raises(workflow.AlertActionError, match="not in the Maintenance team"):
        workflow.assign(db, aid, QUALITY, "Maintenance", assignee_id=PRODUCTION)
    workflow.assign(db, aid, QUALITY, "Maintenance", assignee_id=MAINTENANCE,
                    note="cooling water checks first")
    al = alert_store.get(db, aid)
    assert al["assigned_team"] == "Maintenance" and al["assigned_to"] == MAINTENANCE

    with pytest.raises(workflow.AlertActionError, match="cannot move"):
        workflow.change_status(db, aid, PRODUCTION, "Investigating")   # not their team
    workflow.change_status(db, aid, MAINTENANCE, "Investigating")
    with pytest.raises(workflow.AlertActionError, match="cannot move"):
        workflow.change_status(db, aid, MAINTENANCE, "Dismissed", "not needed")
    with pytest.raises(workflow.AlertActionError, match="what was found"):
        workflow.change_status(db, aid, MAINTENANCE, "Resolved", "   ")
    workflow.add_note(db, aid, PRODUCTION, "Operators saw the temperature alarm twice.")
    with pytest.raises(workflow.AlertActionError, match="write the note"):
        workflow.add_note(db, aid, PRODUCTION, "")
    workflow.change_status(db, aid, MAINTENANCE, "Resolved",
                           "Replaced the thermocouple and serviced the cooling circuit.")
    with pytest.raises(workflow.AlertActionError, match="cannot move"):
        workflow.change_status(db, aid, MAINTENANCE, "Investigating", "again")  # reopen
    with pytest.raises(workflow.AlertActionError, match="Reopen the alert"):
        workflow.assign(db, aid, QUALITY, "Production")
    workflow.change_status(db, aid, QUALITY, "Investigating", "temperature drifting again")
    al = alert_store.get(db, aid)
    assert al["status"] == "Investigating" and al["resolution_note"] is None

    h = alert_store.history(db, aid)
    assert list(h["action"]) == ["Created", "Assigned", "Status changed", "Note",
                                 "Status changed", "Status changed"]
    assert list(h["to_status"].dropna()) == ["New", "Investigating", "Resolved",
                                             "Investigating"]
    assert h.iloc[-2]["note"].startswith("Replaced the thermocouple")
    assert h.iloc[1]["actor"] == "Priya Nair" and h.iloc[1]["assignee"] == "Dan Ortiz"


def test_permission_matrix():
    alert = {"status": "New", "assigned_team": None, "suggested_team": "Maintenance"}
    assert permissions.allowed_statuses("Quality", alert) == \
        ["Acknowledged", "Investigating", "Resolved", "Dismissed"]
    assert permissions.allowed_statuses("Maintenance", alert) == \
        ["Acknowledged", "Investigating", "Resolved"]
    assert permissions.allowed_statuses("Laboratory", alert) == []
    closed = dict(alert, status="Resolved")
    assert permissions.allowed_statuses("Maintenance", closed) == []
    assert permissions.allowed_statuses("Operations", closed) == ["Investigating"]


def test_suggestions_never_make_the_decision():
    text = " ".join(r.next_step + " " + r.condition for r in RULES).lower()
    for phrase in ("approve the batch", "reject the batch", "release the batch", "scrap the",
                   "change the setpoint", "adjust the setpoint", "place an order",
                   "order more", "stop the mixer"):
        assert phrase not in text, phrase
    lot_rule = next(r for r in RULES if r.rule_id == "LAB-03")
    assert "does not change a lot's status" in lot_rule.next_step


# ----------------------------------------------------------------------------- page

def test_alerts_page_assign_update_and_note(sample_db):
    from streamlit.testing.v1 import AppTest

    db, _ = sample_db
    st.cache_resource.clear()
    st.cache_data.clear()
    at = AppTest.from_file(str(Path(__file__).resolve().parent.parent / "app.py"),
                           default_timeout=180)
    at.run()
    at.sidebar.radio[0].set_value("🚨  Alerts").run()
    assert not at.exception, at.exception
    assert not at.error, [e.value for e in at.error]
    cards = " ".join(m.value for m in at.markdown if 'class="ci-card"' in m.value)
    assert "Open alerts" in cards and "High priority open" in cards
    assert any("does not approve or reject a batch" in i.value for i in at.info)

    at.text_input(key="af_text").set_value(SCENARIO_C_MATERIAL).run()
    aid = at.selectbox(key="alerts_open").value
    assert alert_store.get(db, aid)["entity_id"] == SCENARIO_C_MATERIAL
    assert any("Why this alert was raised" in m.value for m in at.markdown)
    assert any("days of cover" in m.value.lower() for m in at.markdown)

    at.selectbox(key=f"as_team_{aid}").set_value("Inventory")
    at.button(key=f"FormSubmitter:assign_{aid}-Assign").click().run()
    assert not at.exception, at.exception
    assert alert_store.get(db, aid)["assigned_team"] == "Inventory"

    at.radio(key=f"st_to_{aid}").set_value("Resolved")
    at.button(key=f"FormSubmitter:status_{aid}-Update status").click().run()
    assert any("what was found" in w.value for w in at.warning)      # note is required
    assert alert_store.get(db, aid)["status"] == "New"

    at.text_area(key=f"nt_{aid}").set_value("Purchasing confirmed a delivery next week.")
    at.button(key=f"FormSubmitter:note_{aid}-Add note").click().run()
    assert alert_store.history(db, aid)["action"].iloc[-1] == "Note"

    at.selectbox(key="alerts_user").set_value(PRODUCTION).run()      # cannot assign
    assert not any(b.key == f"FormSubmitter:assign_{aid}-Assign" for b in at.button)
    st.cache_resource.clear()
    st.cache_data.clear()
