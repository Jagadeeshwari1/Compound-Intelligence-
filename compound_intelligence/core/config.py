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
APP_SUBTITLE = "Manufacturing decision support"
ILLUSTRATIVE_NOTICE = (
    "All data, identifiers, limits and specifications shown here are synthetic and "
    "illustrative. They are not actual TCM data or approved rubber specifications."
)
# Shown at the top of every page, in every report and on the sample files.
DISCLAIMER_TITLE = "Prototype with synthetic data"
DISCLAIMER = (
    "Every batch, measurement, specification, KPI, alert and prediction in this app is "
    "invented for demonstration by a data generator. None of it is real TCM data, an approved "
    "rubber specification or a basis for real production, quality or purchasing decisions."
)

# Upload safety limits
MAX_UPLOAD_BYTES = 50 * 1024 * 1024  # 50 MB
ALLOWED_EXTENSIONS = {".csv"}
MAX_ROWS = 500_000

# Planned production week (ILLUSTRATIVE): three 8-hour shifts, Monday 06:00 to Saturday 06:00.
# Availability and utilization are measured against these planned hours.
PRODUCTION_WEEK_TEXT = "Monday 06:00 to Saturday 06:00 (three 8-hour shifts, five days a week)"
PLANNED_HOURS_BY_WEEKDAY = {0: 18, 1: 24, 2: 24, 3: 24, 4: 24, 5: 6, 6: 0}   # Monday = 0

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


def models_dir() -> Path:
    """Where trained model files are kept (one folder per prediction target)."""
    path = storage_dir() / "models"
    path.mkdir(parents=True, exist_ok=True)
    return path
