"""Smoke test: every page of the Streamlit app renders without errors, empty and loaded."""
from pathlib import Path

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from compound_intelligence.data.pipeline import Pipeline
from compound_intelligence.data.synthetic import write_csvs
from compound_intelligence.db.database import Database

APP = str(Path(__file__).resolve().parent.parent / "app.py")


def _render_all(at: AppTest) -> None:
    at.run()
    assert not at.exception, at.exception
    seen = []
    for menu in (0, 1):                      # "Decisions" and "Data & setup"
        for page in at.sidebar.radio[menu].options:
            at.sidebar.radio[menu].set_value(page).run()
            assert not at.exception, (page, at.exception)
            assert not at.error, (page, [e.value for e in at.error])
            # exactly one page is selected across the two menus
            picked = [r.value for r in at.sidebar.radio if r.value]
            assert picked == [page], (page, picked)
            seen.append(page)
    assert len(seen) == 13


@pytest.mark.parametrize("with_data", [False, True])
def test_all_pages_render(tmp_path, monkeypatch, with_data):
    storage = tmp_path / "storage"
    monkeypatch.setenv("CI_STORAGE_DIR", str(storage))
    monkeypatch.delenv("CI_DATABASE_URL", raising=False)
    st.cache_resource.clear()
    if with_data:
        write_csvs(tmp_path / "csv", seed=3)
        Pipeline(Database()).load_directory(tmp_path / "csv")
    _render_all(AppTest.from_file(APP, default_timeout=120))
    st.cache_resource.clear()


def test_operations_page_filters_and_empty_selection(tmp_path, monkeypatch):
    storage = tmp_path / "storage"
    monkeypatch.setenv("CI_STORAGE_DIR", str(storage))
    monkeypatch.delenv("CI_DATABASE_URL", raising=False)
    st.cache_resource.clear()
    st.cache_data.clear()
    write_csvs(tmp_path / "csv", seed=3)
    Pipeline(Database()).load_directory(tmp_path / "csv")
    at = AppTest.from_file(APP, default_timeout=120)
    at.run()
    at.sidebar.radio[0].set_value("🏭  Operations").run()
    assert not at.exception, at.exception
    cards = [m for m in at.markdown if 'class="ci-card"' in m.value]
    assert len(cards) == 8                                     # eight KPI cards
    assert any("What the numbers say" in m.value for m in at.markdown)

    at.selectbox(key="g_period").set_value("All data").run()      # global sidebar filter
    at.multiselect(key="ops_machines").set_value(["MIX-02"]).run()
    assert not at.exception, at.exception
    assert any("mixers: MIX-02" in c.value for c in at.caption)

    # a combination with no batches: a clear message instead of empty charts
    from compound_intelligence.services.operations import load_operations_data
    b = load_operations_data(Database()).batches
    used = set(b.loc[(b["machine_id"] == "MIX-02") & (b["batch_status"] == "Scrapped"),
                     "compound_code"])
    empty_compound = next(c for c in at.multiselect(key="g_compounds").options
                          if c not in used)
    at.multiselect(key="ops_statuses").set_value(["Scrapped"]).run()
    at.multiselect(key="g_compounds").set_value([empty_compound]).run()   # global filter
    assert not at.exception, at.exception
    assert any("No batches match these filters" in w.value for w in at.warning)
    assert not [m for m in at.markdown if 'class="ci-card"' in m.value]   # no misleading cards

    reset = next(b for b in at.button if b.label == "Reset")   # page filters only
    reset.click().run()
    assert not at.exception, at.exception
    assert at.multiselect(key="ops_machines").value == []
    assert at.multiselect(key="g_compounds").value == [empty_compound]   # global kept

    # the global period survives a visit to another page
    at.sidebar.radio[0].set_value("🚨  Alerts").run()
    at.sidebar.radio[0].set_value("🏭  Operations").run()
    assert at.selectbox(key="g_period").value == "All data"
    st.cache_resource.clear()
    st.cache_data.clear()
