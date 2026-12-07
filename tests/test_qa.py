"""Phase 7: regression tests for the problems found in the quality review.

Each test names the bug it guards against, so a future change that brings one back fails
here with an explanation.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

import numpy as np
import pytest
import streamlit as st

from compound_intelligence.core import config
from compound_intelligence.db.database import Database, DatabaseError
from compound_intelligence.ml import supervised
from compound_intelligence.ml.evaluation import feature_ranges
from compound_intelligence.ml.features import FEATURES, INPUT_LIMITS, NUMERIC
from compound_intelligence.services import operations as ops
from compound_intelligence.ui import components as ui
from tests.conftest import compound, load, load_masters
from tests.test_ml import model_data, synthetic_frame

APP = str(Path(__file__).resolve().parent.parent / "app.py")


# ------------------------------------------------- bug: HTML in identifiers (injection)

def test_identifiers_with_html_or_odd_characters_are_held(pipe, db):
    res = load(pipe, "compounds", [
        compound("CMP-101"),
        compound("<img src=x onerror=alert(1)>"),
        compound("CMP 102"),                      # space
        compound("CMP-103;DROP"),
        compound("CMP-104/V2.1_A"),               # allowed characters
    ])
    assert res.rows_quarantined == 3
    codes = set(db.read_df("clean_compounds")["compound_code"])
    assert codes == {"CMP-101", "CMP-104/V2.1_A"}
    issues = db.read_df("validation_issues")
    assert (issues["rule_id"] == "ID_FORMAT").sum() == 3
    assert "not allowed" in issues.loc[issues["rule_id"] == "ID_FORMAT", "message"].iloc[0]


def test_html_from_data_is_escaped_in_cards_and_badges():
    evil = "<img src=x onerror=alert(1)>"
    out = ui.card(evil, evil, evil)
    assert "<img" not in out and "&lt;img" in out
    assert "<img" not in ui.status_badge(evil)
    badge = ui.badge("Act now")
    assert isinstance(badge, ui.Safe) and ui.esc(badge) == badge     # trusted HTML kept
    assert "<span" in ui.card("Risk", "12%", badge)
    k = ops.KpiResult("materials_short", evil, "materials", 1.0, None, "Watch", "d", "f",
                      evil, None)
    html = ui.kpi_card_html(k)
    assert "<img" not in html and html.count("&lt;img") == 2


def test_uploaded_file_names_are_not_rendered_as_html(pipe, db):
    res = pipe.process("compounds", "<b onmouseover=x>.txt", b"a,b\n1,2\n")
    assert res.status == "Rejected"
    assert "<b onmouseover" in res.message                      # stored as typed
    assert "<b" not in ui.esc(res.message)                      # but escaped on screen


# ------------------------------------------- bug: damaged or old database crashed the app

def test_damaged_database_file_gives_a_plain_message(tmp_path):
    bad = tmp_path / "broken.db"
    bad.write_bytes(b"this is not a database" * 50)
    with pytest.raises(DatabaseError) as exc:
        Database(f"sqlite:///{bad}")
    assert exc.value.kind == "unreadable" and "reset_demo" in str(exc.value)
    assert "sqlite3" not in str(exc.value)


def test_old_database_version_is_explained(tmp_path):
    path = tmp_path / "old.db"
    Database(f"sqlite:///{path}").close()
    con = sqlite3.connect(path)
    con.execute("UPDATE schema_version SET version = 2")
    con.commit()
    con.close()
    with pytest.raises(DatabaseError) as exc:
        Database(f"sqlite:///{path}")
    assert exc.value.kind == "old_version"
    assert "format 2" in str(exc.value) and "schema" not in str(exc.value).lower()


def test_app_keeps_its_menu_when_the_database_is_damaged(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest

    monkeypatch.setenv("CI_STORAGE_DIR", str(tmp_path))
    (tmp_path / "compound_intelligence.db").write_bytes(b"garbage" * 100)
    st.cache_resource.clear()
    st.cache_data.clear()
    at = AppTest.from_file(APP, default_timeout=60)
    at.run()
    assert not at.exception, at.exception
    assert len(at.sidebar.radio) == 2                           # navigation still works
    assert any("cannot be opened" in e.value for e in at.error)
    assert not any("sqlalche" in e.value.lower() for e in at.error)
    st.cache_resource.clear()


def test_database_connections_can_be_closed(db):
    db.close()
    assert db.engine.pool.checkedout() == 0


# ---------------------------------- bug: impossible hardness estimates for typed-in values

@pytest.fixture(scope="module")
def hardness_bundle(tmp_path_factory):
    import os
    old = os.environ.get("CI_STORAGE_DIR")
    os.environ["CI_STORAGE_DIR"] = str(tmp_path_factory.mktemp("qa_models"))
    db = Database()
    supervised.train_property_model(db, model_data(synthetic_frame(1500)))
    from compound_intelligence.ml import registry
    _, bundle = registry.load(db, "hardness")
    db.close()
    if old is None:
        os.environ.pop("CI_STORAGE_DIR", None)
    else:
        os.environ["CI_STORAGE_DIR"] = old
    return bundle


def test_far_out_typed_values_get_no_estimate(hardness_bundle):
    base = synthetic_frame(1, seed=4)[FEATURES]
    ok = supervised.predict_property(hardness_bundle, base, refuse_far=True).iloc[0]
    assert not ok["no_estimate"] and 0 <= ok["low"] <= ok["predicted"] <= ok["high"] <= 100
    for col, value in (("dump_temperature", 1000.0), ("mix_time_min", 1e9),
                       ("carbon_black_phr", 900.0)):
        far = base.assign(**{col: value})
        p = supervised.predict_property(hardness_bundle, far, refuse_far=True).iloc[0]
        assert p["no_estimate"] and np.isnan(p["predicted"]), col
        assert any(col.split("_")[0].lower() in t.lower() for t in p["too_far"]), col


def test_recorded_batches_never_show_off_scale_estimates(hardness_bundle):
    far = synthetic_frame(3, seed=5)[FEATURES].assign(dump_temperature=[132.0, 400.0, -300.0])
    p = supervised.predict_property(hardness_bundle, far)       # no refusal for real batches
    shown = p.dropna(subset=["predicted"])
    assert shown["predicted"].between(0, 100).all()
    assert p["no_estimate"].iloc[1:].all() or shown["predicted"].between(0, 100).all()
    assert p[["low", "high"]].dropna().stack().between(0, 100).all()


def test_typed_in_inputs_have_physical_limits():
    assert set(NUMERIC) <= set(INPUT_LIMITS)
    for c, (lo, hi) in INPUT_LIMITS.items():
        assert lo < hi, c
    ranges = feature_ranges(synthetic_frame(400)[FEATURES])
    for c in NUMERIC:                       # every typical value can be typed in
        r = ranges["numeric"][c]
        assert INPUT_LIMITS[c][0] <= r["median"] <= INPUT_LIMITS[c][1], c


# --------------------------------------------- performance: one pass for operations KPIs

def test_overview_computes_operations_figures_in_one_pass(monkeypatch):
    """The overview used to recompute the Operations figures four times (2 s per view)."""
    from compound_intelligence.overview import executive as ex
    from compound_intelligence.services.filters import Filters
    from tests.test_operations import PERIOD
    from tests.test_operations import data as make_data

    od = make_data.__wrapped__() if hasattr(make_data, "__wrapped__") else None
    if od is None:
        pytest.skip("operations test data not available")
    calls = {"n": 0}
    real = ops.period_metrics

    def counting(*a, **kw):
        calls["n"] += 1
        return real(*a, **kw)

    monkeypatch.setattr(ops, "period_metrics", counting)
    f = Filters(start=PERIOD.start, end=PERIOD.end)
    ok = {r.key: r for r in ops.kpis(od, f, ex.OPS_KEYS)}
    assert set(ex.OPS_KEYS) <= set(ok)
    assert calls["n"] <= 2                  # this period and the previous one, once each


# ------------------------------------------------------------- disclaimer on every page

def test_synthetic_data_disclaimer_on_every_page(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest

    monkeypatch.setenv("CI_STORAGE_DIR", str(tmp_path))
    st.cache_resource.clear()
    st.cache_data.clear()
    at = AppTest.from_file(APP, default_timeout=120)
    at.run()
    for menu in (0, 1):
        for page in at.sidebar.radio[menu].options:
            at.sidebar.radio[menu].set_value(page).run()
            banners = [m.value for m in at.markdown if config.DISCLAIMER_TITLE in m.value
                       and "ci-notice" in m.value]
            assert len(banners) == 1, (page, len(banners))
    assert "invented" in config.DISCLAIMER and "None of it is real" in config.DISCLAIMER
    st.cache_resource.clear()


def test_disclaimer_in_downloaded_reports(pipe, db):
    import io

    import openpyxl

    from compound_intelligence.data import reporting

    load_masters(pipe)
    wb = openpyxl.load_workbook(io.BytesIO(reporting.import_report_xlsx(db, 1)))
    cells = " ".join(str(c.value) for row in wb.worksheets[0].iter_rows() for c in row)
    assert config.DISCLAIMER_TITLE in cells and config.DISCLAIMER in cells


# --------------------------------------------------- plain language on the main screens

TECH_WORDS = ("MAE", "RMSE", "ROC", "Brier", "isolation forest", "schema", "dedupe",
              "conformal", "permutation", "SHA-256", "joblib", "scikit", "dataframe",
              "validation fold", "None", "NaN")


def test_main_screens_avoid_technical_language(tmp_path, monkeypatch):
    """Statistics are allowed only inside the 'Technical details (for data analysts)' boxes."""
    from streamlit.testing.v1 import AppTest

    from compound_intelligence.alerts.engine import run_checks
    from compound_intelligence.data.pipeline import Pipeline
    from compound_intelligence.data.synthetic import seed_demo_users
    from compound_intelligence.ml.training import train_all
    from compound_intelligence.ui import navigation as nav

    monkeypatch.setenv("CI_STORAGE_DIR", str(tmp_path))
    db = Database()
    Pipeline(db).load_directory(config.SAMPLE_DATA_DIR)
    seed_demo_users(db)
    train_all(db, log=lambda _m: None)
    run_checks(db)
    st.cache_resource.clear()
    st.cache_data.clear()
    at = AppTest.from_file(APP, default_timeout=180)
    at.run()
    for page in (nav.OVERVIEW, nav.OPERATIONS, nav.PREDICTIONS, nav.ALERTS):
        at.sidebar.radio[0].set_value(page).run()
        assert not at.exception, (page, at.exception)
        technical = set()
        for exp in at.expander:
            if exp.label.startswith("Technical details"):
                technical |= {m.value for m in exp.markdown} | {c.value for c in exp.caption}
        visible = [x.value for x in list(at.markdown) + list(at.caption) + list(at.info) +
                   list(at.warning) + list(at.success) if x.value not in technical]
        text = " ".join(visible).replace(config.DISCLAIMER, "")
        for word in TECH_WORDS:
            assert f" {word} " not in f" {text} " and f"{word}:" not in text, (page, word)
    st.cache_resource.clear()
    st.cache_data.clear()
    db.close()


# ------------------------------- bug: buttons that opened another page silently did nothing

def test_no_page_uses_the_old_navigation_key():
    pages = Path(__file__).resolve().parent.parent / "compound_intelligence" / "ui" / "pages"
    for f in pages.glob("*.py"):
        src = f.read_text()
        assert 'session_state["nav"]' not in src, f.name


def test_data_sources_upload_button_opens_the_upload_page(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest

    from compound_intelligence.ui import navigation as nav

    monkeypatch.setenv("CI_STORAGE_DIR", str(tmp_path))
    st.cache_resource.clear()
    st.cache_data.clear()
    at = AppTest.from_file(APP, default_timeout=60)
    at.run()
    at.sidebar.radio[1].set_value(nav.DATA_SOURCES).run()
    at.button(key="up_lab_tests").click().run()
    assert not at.exception, at.exception
    assert at.sidebar.radio[1].value == nav.DATA_UPLOAD
    assert at.selectbox[0].value == "lab_tests"
    st.cache_resource.clear()
