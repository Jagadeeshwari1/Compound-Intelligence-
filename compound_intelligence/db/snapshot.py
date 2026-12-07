"""Demo snapshot: a ready-made, fully synthetic demo database shipped with the app.

Building the 20,000-batch demo from scratch takes about three minutes (validating and
cleaning 129,000 rows), too long for a hosted app that starts cold after sleeping. So
``scripts/build_demo_snapshot.py`` builds it once and packs the result into
``demo/compound_intelligence_demo.tar.gz``:

* ``compound_intelligence.db``: the SQLite database (data, models register, alerts);
* ``models/``: the trained model files;
* ``raw_files/``: the preserved copies of the synthetic CSV files that were loaded;
* ``manifest.json``: what it contains, the data-format version, library versions and a
  checksum of the database.

On first start the app calls :func:`ensure_installed`. If the database is missing or empty,
the snapshot is unpacked into the storage folder (a few seconds). Nothing is downloaded and
no credentials are involved. Everything in the snapshot is invented by the data generator.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import tarfile
import tempfile
from pathlib import Path

from compound_intelligence.core import config
from compound_intelligence.db import migrations

SNAPSHOT = config.PROJECT_ROOT / "demo" / "compound_intelligence_demo.tar.gz"
DB_NAME = "compound_intelligence.db"
CONTENTS = (DB_NAME, "models", "raw_files", "manifest.json")


class SnapshotError(RuntimeError):
    """The snapshot is missing, damaged or made for another version of the app."""


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sqlite_path(url: str | None = None) -> Path | None:
    """The database file behind a SQLite URL, or None for any other database."""
    url = url or config.database_url()
    if not url.startswith("sqlite:///") or ":memory:" in url:
        return None
    return Path(url.replace("sqlite:///", "", 1))


def has_production_data(db_file: Path) -> bool:
    if not db_file.exists() or db_file.stat().st_size == 0:
        return False
    try:
        con = sqlite3.connect(f"file:{db_file}?mode=ro", uri=True)
        try:
            n = con.execute("SELECT COUNT(*) FROM clean_production_batches").fetchone()[0]
        finally:
            con.close()
    except sqlite3.Error:
        return False
    return n > 0


def read_manifest(archive: Path = SNAPSHOT) -> dict | None:
    if not archive.exists():
        return None
    with tarfile.open(archive, "r:gz") as tar:
        try:
            member = tar.extractfile("manifest.json")
        except KeyError:
            return None
        return json.load(member) if member else None


def _safe_extract(archive: Path, target: Path) -> None:
    """Extract only regular files and folders, and only inside ``target``."""
    with tarfile.open(archive, "r:gz") as tar:
        root = target.resolve()
        for m in tar.getmembers():
            dest = (target / m.name).resolve()
            if not (m.isfile() or m.isdir()) or not str(dest).startswith(str(root)):
                raise SnapshotError(f"The demo snapshot contains an unexpected entry: {m.name}")
            if m.name.split("/")[0] not in CONTENTS:
                raise SnapshotError(f"The demo snapshot contains an unexpected file: {m.name}")
        if hasattr(tarfile, "data_filter"):      # Python 3.12+: refuse links, devices, etc.
            tar.extractall(target, filter="data")
        else:                                    # members were checked above
            tar.extractall(target)


def install(archive: Path = SNAPSHOT, storage: Path | None = None) -> dict:
    """Unpack the snapshot into the storage folder, replacing any database there.
    Returns the manifest. Raises SnapshotError if it cannot be used."""
    if not archive.exists():
        raise SnapshotError("The demo snapshot file is missing. Build it with "
                            "'python scripts/build_demo_snapshot.py'.")
    storage = Path(storage or config.storage_dir())
    db_file = sqlite_path() if storage == config.storage_dir() else storage / DB_NAME
    if db_file is None:
        raise SnapshotError("The demo snapshot only works with the built-in SQLite database "
                            "(CI_DATABASE_URL points elsewhere).")
    storage.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=storage, prefix=".snapshot-") as tmp:
        tmp = Path(tmp)
        _safe_extract(archive, tmp)
        manifest = json.loads((tmp / "manifest.json").read_text())
        if manifest.get("schema_version") != migrations.SCHEMA_VERSION:
            raise SnapshotError(
                f"The demo snapshot uses data format {manifest.get('schema_version')} and "
                f"this version of the app needs format {migrations.SCHEMA_VERSION}. Rebuild "
                "it with 'python scripts/build_demo_snapshot.py'.")
        if sha256(tmp / DB_NAME) != manifest.get("db_sha256"):
            raise SnapshotError("The demo snapshot's database does not match its checksum.")
        for suffix in ("", "-wal", "-shm"):
            Path(f"{db_file}{suffix}").unlink(missing_ok=True)
        db_file.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(tmp / DB_NAME), db_file)
        for folder in ("models", "raw_files"):
            shutil.rmtree(storage / folder, ignore_errors=True)
            if (tmp / folder).exists():
                shutil.move(str(tmp / folder), storage / folder)
    return manifest


def ensure_installed() -> dict | None:
    """Install the snapshot if the database has no production data yet. Returns the
    manifest when it installed something, otherwise None. Switch off with CI_AUTO_DEMO=0."""
    if os.environ.get("CI_AUTO_DEMO", "1").strip().lower() in ("0", "false", "no", "off"):
        return None
    db_file = sqlite_path()
    if db_file is None or has_production_data(db_file) or not SNAPSHOT.exists():
        return None
    return install()


def pack(storage: Path, out: Path, info: dict) -> dict:
    """Pack a built demo storage folder into a snapshot (used by the build script)."""
    db_file = storage / DB_NAME
    con = sqlite3.connect(db_file)
    try:
        con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        con.execute("PRAGMA journal_mode = DELETE")
        con.execute("VACUUM")
    finally:
        con.close()
    manifest = dict(info, schema_version=migrations.SCHEMA_VERSION,
                    db_sha256=sha256(db_file), synthetic=True,
                    notice=config.DISCLAIMER)
    (storage / "manifest.json").write_text(json.dumps(manifest, indent=2))
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp_out = out.with_suffix(".tmp")
    with tarfile.open(tmp_out, "w:gz", compresslevel=9) as tar:
        for name in CONTENTS:
            if (storage / name).exists():
                tar.add(storage / name, arcname=name)
    tmp_out.replace(out)
    return manifest
