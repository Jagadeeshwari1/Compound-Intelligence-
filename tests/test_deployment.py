"""Deployment readiness: the demo snapshot, the first-start bootstrap, portable paths,
pinned requirements and the independent-prototype disclaimer."""
from __future__ import annotations

import io
import json
import re
import subprocess
import tarfile
from pathlib import Path

import pytest
import streamlit as st

from compound_intelligence.core import config
from compound_intelligence.db import migrations, snapshot
from compound_intelligence.db.database import Database

ROOT = Path(__file__).resolve().parent.parent
APP = str(ROOT / "app.py")
needs_snapshot = pytest.mark.skipif(not snapshot.SNAPSHOT.exists(),
                                    reason="demo snapshot not built")


@needs_snapshot
def test_snapshot_manifest_matches_this_app():
    m = snapshot.read_manifest()
    assert m["schema_version"] == migrations.SCHEMA_VERSION
    assert m["synthetic"] is True and "not affiliated" in m["notice"]
    assert m["counts"]["clean_production_batches"] > 10000
    assert m["counts"]["model_registry"] == 3 and m["counts"]["alerts"] > 0
    import sklearn
    assert m["scikit_learn"] == sklearn.__version__      # models load with these libraries
    reqs = (ROOT / "requirements.txt").read_text()
    assert f"scikit-learn=={m['scikit_learn']}" in reqs and f"numpy=={m['numpy']}" in reqs


@needs_snapshot
def test_snapshot_installs_and_the_app_can_use_it(tmp_path, monkeypatch):
    monkeypatch.setenv("CI_STORAGE_DIR", str(tmp_path))
    monkeypatch.setenv("CI_AUTO_DEMO", "1")
    manifest = snapshot.ensure_installed()
    assert manifest and (tmp_path / "compound_intelligence.db").exists()
    assert snapshot.ensure_installed() is None                     # only once
    db = Database()
    assert db.clean_count("production_batches") == manifest["counts"][
        "clean_production_batches"]
    from compound_intelligence.ml import registry
    for target in registry.TARGETS:
        row, bundle = registry.load(db, target)                    # hash-checked files
        assert row["status"] == "Active" and bundle is not None, target
    imp = db.read_df("import_history")
    assert not imp["stored_path"].map(lambda p: Path(p).is_absolute()).any()
    assert all(config.stored_file_path(p).exists() for p in imp["stored_path"])
    db.close()


def test_auto_install_can_be_switched_off_and_never_overwrites_data(tmp_path, monkeypatch):
    monkeypatch.setenv("CI_STORAGE_DIR", str(tmp_path))
    monkeypatch.setenv("CI_AUTO_DEMO", "0")
    assert snapshot.ensure_installed() is None
    monkeypatch.setenv("CI_AUTO_DEMO", "1")
    monkeypatch.setenv("CI_DATABASE_URL", "postgresql://example.invalid/db")
    assert snapshot.ensure_installed() is None                     # SQLite only


def test_damaged_or_foreign_snapshots_are_refused(tmp_path):
    def archive(files: dict[str, bytes], name="s.tar.gz") -> Path:
        path = tmp_path / name
        with tarfile.open(path, "w:gz") as tar:
            for fname, data in files.items():
                info = tarfile.TarInfo(fname)
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
        return path

    db_bytes = b"not really a database"
    good = {"version": migrations.SCHEMA_VERSION, "sha": snapshot.hashlib.sha256(
        db_bytes).hexdigest()}
    old = archive({"compound_intelligence.db": db_bytes, "manifest.json": json.dumps(
        {"schema_version": 1, "db_sha256": good["sha"]}).encode()}, "old.tar.gz")
    with pytest.raises(snapshot.SnapshotError, match="data format 1"):
        snapshot.install(old, tmp_path / "st1")
    bad_sum = archive({"compound_intelligence.db": db_bytes, "manifest.json": json.dumps(
        {"schema_version": good["version"], "db_sha256": "0" * 64}).encode()}, "sum.tar.gz")
    with pytest.raises(snapshot.SnapshotError, match="checksum"):
        snapshot.install(bad_sum, tmp_path / "st2")
    evil = archive({"../escape.txt": b"x", "manifest.json": b"{}"}, "evil.tar.gz")
    with pytest.raises(snapshot.SnapshotError, match="unexpected"):
        snapshot.install(evil, tmp_path / "st3")
    assert not (tmp_path / "escape.txt").exists()
    with pytest.raises(snapshot.SnapshotError, match="missing"):
        snapshot.install(tmp_path / "nope.tar.gz", tmp_path / "st4")


@needs_snapshot
def test_fresh_server_opens_on_a_ready_demo(tmp_path, monkeypatch):
    """What a hosted app does after a restart: empty storage, first visitor."""
    from streamlit.testing.v1 import AppTest

    monkeypatch.setenv("CI_STORAGE_DIR", str(tmp_path))
    monkeypatch.setenv("CI_AUTO_DEMO", "1")
    st.cache_resource.clear()
    st.cache_data.clear()
    at = AppTest.from_file(APP, default_timeout=240)
    at.run()
    assert not at.exception, at.exception
    assert not at.error, [e.value for e in at.error]
    assert any("ci-headline" in m.value and "areas" in m.value for m in at.markdown)
    banner = next(m.value for m in at.markdown if 'class="ci-notice"' in m.value)
    assert "Independent prototype" in banner and "not affiliated" in banner
    st.cache_resource.clear()
    st.cache_data.clear()


def test_requirements_are_pinned_and_runtime_only():
    lines = [ln.split("#")[0].strip() for ln in
             (ROOT / "requirements.txt").read_text().splitlines()]
    pkgs = [ln for ln in lines if ln]
    assert pkgs and all(re.fullmatch(r"[A-Za-z0-9_.-]+==[0-9][0-9A-Za-z.]*", p) for p in pkgs)
    names = {p.split("==")[0].lower() for p in pkgs}
    assert {"streamlit", "pandas", "sqlalchemy", "plotly", "scikit-learn", "openpyxl",
            "joblib"} <= names
    assert not names & {"pytest", "ruff", "pytest-cov", "playwright"}   # dev tools apart
    assert "-r requirements.txt" in (ROOT / "requirements-dev.txt").read_text()


def test_repository_has_no_machine_paths_or_secrets():
    files = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True,
                           check=True).stdout.split()
    pattern = re.compile(r"(/home/\w|/Users/\w|[A-Z]:\\\\|/mnt/user-data|"
                         r"(?i:api[_-]?key|secret[_-]?key|password)\s*[:=]\s*\S{6,}|"
                         r"ghp_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16})")
    hits = []
    for f in files:
        p = ROOT / f
        if (p.suffix in (".gz", ".png", ".jpg", ".joblib") or not p.is_file()
                or p.resolve() == Path(__file__).resolve()):      # this file holds the pattern
            continue
        text = p.read_text(errors="ignore")
        hits += [f"{f}: {m.group(0)[:40]}" for m in pattern.finditer(text)]
    assert not hits, hits
    assert not (ROOT / ".streamlit" / "secrets.toml").exists()


def test_independent_prototype_disclaimer():
    assert "independent" in config.DISCLAIMER.lower()
    assert "not affiliated" in config.DISCLAIMER and "TCM" in config.DISCLAIMER
    readme = (ROOT / "README.md").read_text()
    assert "not affiliated" in readme.lower() and "synthetic" in readme.lower()
