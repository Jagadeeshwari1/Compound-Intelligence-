"""Phase 6: Executive Overview and integration. Every figure comes from the database through
the same functions as the detailed pages, filters behave as documented, drill-downs return
the records behind each number, the report matches the screen, and navigation works.
"""
from __future__ import annotations

import io
import os
from dataclasses import replace
from pathlib import Path

import openpyxl
import pandas as pd
import pytest
import streamlit as st

from compound_intelligence.alerts.data import load_plant_data
from compound_intelligence.alerts.engine import run_checks
from compound_intelligence.core import config
from compound_intelligence.core.kpi_definitions import (
    ACT,
    KPI_AREAS,
    KPIS,
    NO_DATA,
    ON_TRACK,
    SNAPSHOT,
    WATCH,
)
from compound_intelligence.data.pipeline import Pipeline
from compound_intelligence.data.synthetic import (
    SCENARIO_A_MIXER,
    SCENARIO_C_MATERIAL,
    seed_demo_users,
)
from compound_intelligence.db import alert_store
from compound_intelligence.db.app_tables import OPEN_STATUSES
from compound_intelligence.db.database import Database
from compound_intelligence.ml.training import train_all
from compound_intelligence.overview import executive as ex
from compound_intelligence.overview import reports
from compound_intelligence.services import operations as ops
from compound_intelligence.ui import navigation as nav

APP = str(Path(__file__).resolve().parent.parent / "app.py")


@pytest.fixture(scope="module")
def plant_db(tmp_path_factory):
    storage = tmp_path_factory.mktemp("overview_storage")
    old = {k: os.environ.get(k) for k in ("CI_STORAGE_DIR", "CI_DATABASE_URL")}
    os.environ["CI_STORAGE_DIR"] = str(storage)
    os.environ.pop("CI_DATABASE_URL", None)
    db = Database()
    Pipeline(db).load_directory(config.SAMPLE_DATA_DIR)
    seed_demo_users(db)
    train_all(db, log=lambda _m: None)
    run_checks(db, actor="test")
    od, p = ops.load_operations_data(db), load_plant_data(db)
    yield db, od, p
    for k, v in old.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


def _overview(plant_db, **kw):
    db, od, p = plant_db
    f = replace(ops.default_filters(od, 30), **kw)
    return ex.build(od, p, alert_store.list_alerts(db), f), f


def kpi(ov, key):
    return next(r for a in ov.areas for r in a.kpis if r.key == key)


# ------------------------------------------------------------------ definitions

def test_every_kpi_has_one_definition_and_one_area():
    keys = [k for v in KPI_AREAS.values() for k in v]
    assert len(keys) == len(set(keys)) and set(keys) <= set(KPIS)
    for k in keys:
        d = KPIS[k]
        assert d.definition and d.formula and d.good_direction in ("up", "down")
    assert SNAPSHOT <= set(keys)
    defs = reports.definitions_table()
    assert len(defs) == len(keys) and defs["How it is calculated"].str.len().min() > 20


def test_area_status_is_the_worst_judged_kpi():
    r = [ex.result("first_pass_yield", 99.0), ex.result("lab_coverage", 96.0),
         ex.result("open_alerts", 40)]                                 # informative
    assert [x.status for x in r] == [ON_TRACK, WATCH, ON_TRACK]
    assert ex.worst(r) == WATCH
    assert ex.worst([ex.result("first_pass_yield", None)]) == NO_DATA
    assert ex.worst(r + [ex.result("materials_critical", 1)]) == ACT


# ------------------------------------------------------------- figures and sources

def test_overview_has_seven_areas_with_valid_status(plant_db):
    ov, _ = _overview(plant_db)
    assert [a.name for a in ov.areas] == list(KPI_AREAS)
    for a in ov.areas:
        assert a.status in (ACT, WATCH, ON_TRACK, NO_DATA)
        assert a.sentence and a.scope
        assert [r.key for r in a.kpis] == KPI_AREAS[a.name]
    assert ov.headline.endswith(".")


def test_production_and_efficiency_match_the_operations_page(plant_db):
    db, od, p = plant_db
    ov, f = _overview(plant_db)
    same = {r.key: r for r in ops.kpis(od, ex.bounded(od, f), KPI_AREAS["Production"] +
                                       KPI_AREAS["Efficiency"] + ["downtime_hours",
                                                                  "rework_scrap_rate"])}
    for key, r in same.items():
        assert kpi(ov, key).value == r.value and kpi(ov, key).status == r.status, key


def test_quality_figures_recalculated_independently(plant_db):
    db, od, p = plant_db
    ov, f = _overview(plant_db)
    lab = p.model.lab
    b = p.batches[(p.batches["start_time"].dt.date >= f.start) &
                  (p.batches["start_time"].dt.date <= f.end)]
    usable = lab[~lab["needs_review"].astype(bool) & lab["out_of_spec"].notna() &
                 lab["batch_id"].isin(b["batch_id"])]
    per_batch = usable.groupby("batch_id")["out_of_spec"].max()
    assert kpi(ov, "oos_batches").value == per_batch.sum()
    assert kpi(ov, "first_pass_yield").value == pytest.approx((1 - per_batch.mean()) * 100)
    recs = dict(ex.records("Quality", od, p, alert_store.list_alerts(db), f))
    assert recs["Out-of-spec first results"]["Batch"].nunique() == per_batch.sum()


def test_status_figures_agree_with_the_alert_rules(plant_db):
    db, od, p = plant_db
    ov, _ = _overview(plant_db)
    alerts = alert_store.list_alerts(db)
    open_ = alerts[alerts["status"].isin(OPEN_STATUSES)]
    assert kpi(ov, "open_alerts").value == len(open_)
    assert kpi(ov, "high_open_alerts").value == (open_["priority"] == "High").sum()
    short = set(alerts.loc[alerts["rule_id"] == "INV-01", "entity_id"])
    assert kpi(ov, "materials_short").value == len(short)
    assert SCENARIO_C_MATERIAL in kpi(ov, "materials_short").note
    assert SCENARIO_A_MIXER in kpi(ov, "maintenance_overdue").note
    assert ov.area["Inventory"].status == ACT        # the planted shortage


def test_snapshot_kpis_ignore_the_period_but_period_kpis_do_not(plant_db):
    _, od, _ = plant_db
    week, _ = _overview(plant_db, start=od.last_day - pd.Timedelta(days=6))
    month, _ = _overview(plant_db)
    for key in SNAPSHOT:
        assert kpi(week, key).value == kpi(month, key).value, key
    assert kpi(week, "batches_completed").value < kpi(month, "batches_completed").value


def test_compound_filter_narrows_period_figures(plant_db):
    db, od, p = plant_db
    comp = od.batches["compound_code"].value_counts().index[0]
    ov, f = _overview(plant_db, compounds=(comp,))
    all_, _ = _overview(plant_db)
    assert kpi(ov, "good_output").value < kpi(all_, "good_output").value
    recs = dict(ex.records("Production", od, p, alert_store.list_alerts(db), f))
    assert set(recs["Batches in the period"]["Compound"]) == {comp}
    assert kpi(ov, "open_alerts").value == kpi(all_, "open_alerts").value   # not split


def test_drill_down_records_match_their_numbers(plant_db):
    db, od, p = plant_db
    ov, f = _overview(plant_db)
    alerts = alert_store.list_alerts(db)
    for area in KPI_AREAS:
        tables = ex.records(area, od, p, alerts, f)
        assert tables and all(isinstance(t, pd.DataFrame) for _, t in tables), area
    prod = dict(ex.records("Production", od, p, alerts, f))["Batches in the period"]
    completed = (prod["Status"] == "Completed").sum()
    assert completed == kpi(ov, "batches_completed").value
    inv = dict(ex.records("Inventory", od, p, alerts, f))["Stock by material"]
    assert (inv["Below lead time"] == "yes").sum() == kpi(ov, "materials_short").value
    al = dict(ex.records("Alerts", od, p, alerts, f))["Open alerts"]
    assert len(al) == kpi(ov, "open_alerts").value
    eq = dict(ex.records("Equipment", od, p, alerts, f))
    assert len(eq["Overdue for maintenance (as at the latest data)"]) == \
        kpi(ov, "maintenance_overdue").value


def test_figures_follow_the_data_not_fixed_values(plant_db):
    db, od, p = plant_db
    before, _ = _overview(plant_db)
    a = alert_store.list_alerts(db)
    aid = a[(a["priority"] == "High") & a["status"].isin(OPEN_STATUSES)].iloc[0]["alert_id"]
    from compound_intelligence.alerts import workflow
    workflow.change_status(db, aid, "U-007", "Dismissed", "duplicate of another alert")
    after, _ = _overview(plant_db)
    assert kpi(after, "open_alerts").value == kpi(before, "open_alerts").value - 1
    assert kpi(after, "high_open_alerts").value == kpi(before, "high_open_alerts").value - 1


def test_executive_report_matches_the_screen(plant_db):
    db, od, p = plant_db
    ov, f = _overview(plant_db)
    alerts = alert_store.list_alerts(db)
    recs = {a.name: ex.records(a.name, od, p, alerts, f) for a in ov.areas}
    wb = openpyxl.load_workbook(io.BytesIO(reports.executive_workbook(ov, recs)))
    names = wb.sheetnames
    assert names[:3] == ["About", "Summary", "Needs attention"]
    assert names[-1] == "KPI definitions" and len(names) > 6
    assert all(len(n) <= 31 for n in names)
    summary = pd.DataFrame(wb["Summary"].values)
    header, rows = list(summary.iloc[0]), summary.iloc[1:]
    rows.columns = header
    fpy = rows[rows["KPI"] == "First-pass yield"].iloc[0]
    assert fpy["Value"] == kpi(ov, "first_pass_yield").value_text
    about = {r[0]: r[1] for r in wb["About"].iter_rows(min_row=2, values_only=True)}
    assert about["Overall"] == ov.headline and "synthetic data" in about["Notice"]


def test_report_cells_cannot_inject_formulas(plant_db):
    db, od, p = plant_db
    ov, f = _overview(plant_db)
    evil = pd.DataFrame({"Note": ["=HYPERLINK(\"http://x\")", "+1+1", "plain"]})
    wb = openpyxl.load_workbook(io.BytesIO(reports.executive_workbook(
        ov, {"Test": [("Evil", evil)]})))
    vals = [c.value for c in wb["Test - Evil"]["A"]][1:]
    assert not any(str(v).startswith(("=", "+")) for v in vals)


# ----------------------------------------------------------------------------- app

def test_navigation_drill_down_and_global_filters(plant_db):
    from streamlit.testing.v1 import AppTest

    db, od, _ = plant_db
    st.cache_resource.clear()
    st.cache_data.clear()
    at = AppTest.from_file(APP, default_timeout=180)
    at.run()                                   # opens on the overview when data exists
    assert not at.exception, at.exception
    assert not at.error, [e.value for e in at.error]
    assert at.sidebar.radio[0].value == nav.OVERVIEW and at.sidebar.radio[1].value is None
    tiles = [m.value for m in at.markdown if "ci-tile" in m.value and "class='area'" in m.value]
    assert len(tiles) == 7
    assert any("areas" in m.value and "ci-headline" in m.value for m in at.markdown)

    at.button(key="ov_btn_Inventory").click().run()          # drill into a tile
    assert at.selectbox(key="ov_area").value == "Inventory"
    assert any(SCENARIO_C_MATERIAL in str(df.value.to_dict()) for df in at.dataframe)
    at.button(key="ov_open_Inventory").click().run()          # on to the Alerts page
    assert not at.exception, at.exception
    assert at.sidebar.radio[0].value == nav.ALERTS
    assert at.multiselect(key="af_cat").value == ["Inventory"]
    shown = alert_store.get(db, at.selectbox(key="alerts_open").value)
    assert shown["category"] == "Inventory"

    at.sidebar.radio[0].set_value(nav.OVERVIEW).run()          # global compound filter
    comp = od.batches["compound_code"].value_counts().index[0]
    at.multiselect(key="g_compounds").set_value([comp]).run()
    assert not at.exception, at.exception
    assert any(comp in c.value for c in at.caption)
    at.sidebar.radio[0].set_value(nav.OPERATIONS).run()        # shared with Operations
    assert at.multiselect(key="g_compounds").value == [comp]
    assert any(f"compounds: {comp}" in c.value for c in at.caption)

    at.sidebar.radio[1].set_value(nav.DATA_SOURCES).run()      # the other menu
    assert at.sidebar.radio[0].value is None
    assert not [s for s in at.selectbox if s.key == "g_period"]   # not relevant here

    at.sidebar.radio[0].set_value(nav.KPI_DEFINITIONS).run()
    assert not at.exception, at.exception
    text = " ".join(str(df.value.to_dict()) for df in at.dataframe)
    assert all(KPIS[k].label in text for v in KPI_AREAS.values() for k in v)
    st.cache_resource.clear()
    st.cache_data.clear()
