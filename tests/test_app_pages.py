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
    for page in at.sidebar.radio[0].options:
        at.sidebar.radio[0].set_value(page).run()
        assert not at.exception, (page, at.exception)
        assert not at.error, (page, [e.value for e in at.error])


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
