"""Schema version tracking.

The MVP keeps migrations deliberately simple: the schema is created from code, and each
database records which schema version created it. Opening a database made by an older
version stops with a clear message instead of silently running on a schema that is missing
tables or keys. The demo database is rebuilt in one command (``scripts/reset_demo.py``).
Upgrade steps that preserve data belong to the enterprise phase.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import Column, DateTime, Integer, MetaData, String, Table, inspect, select
from sqlalchemy.engine import Engine

SCHEMA_VERSION = 3
HISTORY = {
    1: "Phase 1: seven datasets, raw / validated / clean layers, governance tables",
    2: "Compound, customer, material, spec-limit and maintenance datasets; app tables for "
       "users, alerts, issues, models and predictions",
    3: "Alerts with categories, team assignment and review history (alert_events); "
       "the unused issues tables are folded into alerts.",
}


class SchemaVersionError(Exception):
    """The database file was created by a different schema version."""


def build_version_table(md: MetaData) -> Table:
    return Table(
        "schema_version", md,
        Column("version", Integer, primary_key=True),
        Column("description", String(255), nullable=False),
        Column("applied_at", DateTime, nullable=False),
    )


def check(engine: Engine) -> None:
    """Raise SchemaVersionError if the database was made by another schema version."""
    tables = set(inspect(engine).get_table_names())
    if "schema_version" not in tables:
        if any(t.startswith("clean_") for t in tables):
            raise SchemaVersionError(
                "This database was created by Phase 1 (schema version 1). The current app "
                f"needs schema version {SCHEMA_VERSION}. Rebuild the demo database with "
                "'python scripts/reset_demo.py'.")
        return  # brand-new, empty database
    with engine.connect() as c:
        found = c.exec_driver_sql("SELECT MAX(version) FROM schema_version").scalar()
    if found != SCHEMA_VERSION:
        raise SchemaVersionError(
            f"This database uses schema version {found}, but the app needs version "
            f"{SCHEMA_VERSION}. Rebuild the demo database with 'python scripts/reset_demo.py'.")


def record(engine: Engine, table: Table) -> None:
    """Store the current version if it is not recorded yet."""
    with engine.begin() as c:
        if c.execute(select(table.c.version).where(table.c.version == SCHEMA_VERSION)).first():
            return
        c.execute(table.insert().values(version=SCHEMA_VERSION,
                                        description=HISTORY[SCHEMA_VERSION],
                                        applied_at=datetime.now().replace(microsecond=0)))
