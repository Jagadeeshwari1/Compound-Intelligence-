"""Application configuration.

Paths can be overridden with the ``CI_STORAGE_DIR`` environment variable, which is how the
test-suite isolates its database and preserved files.
"""
from __future__ import annotations

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
SAMPLE_DATA_DIR = PROJECT_ROOT / "data" / "sample"

APP_NAME = "Compound Intelligence"
APP_SUBTITLE = "Phase 1 · Data Foundation & Integration"
ILLUSTRATIVE_NOTICE = (
    "All data, identifiers, limits and specifications shown here are synthetic and "
    "illustrative. They are not actual TCM data or approved rubber specifications."
)

# Upload safety limits
MAX_UPLOAD_BYTES = 50 * 1024 * 1024  # 50 MB
ALLOWED_EXTENSIONS = {".csv"}
MAX_ROWS = 500_000

# Date convention for slash-separated dates (documented assumption, logged on use)
SLASH_DATE_CONVENTION = "MM/DD/YYYY"


def storage_dir() -> Path:
    path = Path(os.environ.get("CI_STORAGE_DIR", PROJECT_ROOT / "storage"))
    path.mkdir(parents=True, exist_ok=True)
    return path


def database_url() -> str:
    explicit = os.environ.get("CI_DATABASE_URL")
    if explicit:
        return explicit
    return f"sqlite:///{storage_dir() / 'compound_intelligence.db'}"


def raw_files_dir() -> Path:
    path = storage_dir() / "raw_files"
    path.mkdir(parents=True, exist_ok=True)
    return path
