"""Page names and the order of the sidebar menu, in one place.

Two groups: **Decisions** (what managers and teams use day to day) and **Data & setup** (how
data gets in and how good it is). Pages refer to each other through these constants, so a
renamed page cannot break a link.
"""
from __future__ import annotations

OVERVIEW = "📊  Executive overview"
OPERATIONS = "🏭  Operations"
PREDICTIONS = "🔮  Predictions"
ALERTS = "🚨  Alerts"
KPI_DEFINITIONS = "📖  KPI definitions"
HOME = "🏠  Home"
DATA_SOURCES = "🗂️  Data Sources"
DATA_UPLOAD = "⬆️  Data Upload"
DATA_VALIDATION = "✅  Data Validation"
DATA_CLEANING = "🧹  Data Cleaning"
DATA_INTEGRATION = "🔗  Data Integration"
PIPELINE = "📈  Data Loading Status"
AUDIT = "📜  Audit Trail & Admin"

DECISIONS = [OVERVIEW, OPERATIONS, PREDICTIONS, ALERTS, KPI_DEFINITIONS]
DATA = [HOME, DATA_SOURCES, DATA_UPLOAD, DATA_VALIDATION, DATA_CLEANING, DATA_INTEGRATION,
        PIPELINE, AUDIT]
ALL_PAGES = DECISIONS + DATA

# Pages that use the global date and compound filters in the sidebar
USES_GLOBAL_FILTERS = {OVERVIEW, OPERATIONS}

# Where each Executive Overview area leads
AREA_PAGE = {"Operations": OPERATIONS, "Alerts": ALERTS, "Predictions": PREDICTIONS}
