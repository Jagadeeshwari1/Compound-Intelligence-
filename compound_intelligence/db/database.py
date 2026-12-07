"""SQLite persistence layer (SQLAlchemy Core).

Layers per dataset: ``raw_<dataset>`` (verbatim JSON payload), ``validated_<dataset>``
(header-mapped text + validation status) and ``clean_<dataset>`` (typed, standardized, keyed).
Governance tables: import_history, audit_log, validation_issues, transformation_log,
quarantine_records. Integrated tables are rebuilt from the clean tables.
"""
from __future__ import annotations

import json
from datetime import date, datetime
from typing import Iterable

import pandas as pd
from sqlalchemy import (
    Boolean,
    Column,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    UniqueConstraint,
    create_engine,
    event,
    func,
    inspect,
    select,
    text,
    update,
)
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import SQLAlchemyError

from compound_intelligence.core import config
from compound_intelligence.core.reference_context import ReferenceContext
from compound_intelligence.core.schemas import DATASETS, PROCESSING_ORDER, DatasetSpec
from compound_intelligence.db import migrations
from compound_intelligence.db.app_tables import build_app_tables


class DatabaseError(Exception):
    """A database problem, with a message suitable for users. ``kind`` says what went wrong
    (old_version, unreadable, unwritable, other) so the app can say what to do."""

    def __init__(self, message: str, kind: str = "other"):
        super().__init__(message)
        self.kind = kind


_TYPE_MAP = {"id": String(64), "text": String(255), "category": String(64), "unit": String(16),
             "int": Integer, "float": Float, "date": Date, "datetime": DateTime}

INTEGRATED_TABLES = ("integrated_batch_overview", "integrated_lab_detail",
                     "integrated_material_trace")


def _now() -> datetime:
    return datetime.now().replace(microsecond=0)


class Database:
    def __init__(self, url: str | None = None):
        self.url = url or config.database_url()
        if self.url.startswith("sqlite:///") and ":memory:" not in self.url:
            from pathlib import Path
            Path(self.url.replace("sqlite:///", "", 1)).parent.mkdir(parents=True, exist_ok=True)
        try:
            self.engine: Engine = create_engine(self.url, future=True)
        except SQLAlchemyError as exc:  # pragma: no cover - defensive
            raise DatabaseError(f"Could not open the database: {exc}") from exc

        @event.listens_for(self.engine, "connect")
        def _sqlite_pragmas(dbapi_conn, _record):  # pragma: no cover - trivial
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys = ON")
            cur.execute("PRAGMA journal_mode = WAL")
            cur.close()

        self.metadata = MetaData()
        self._build_schema()
        try:
            migrations.check(self.engine)
        except migrations.SchemaVersionError as exc:
            self.engine.dispose()
            raise DatabaseError(str(exc), kind="old_version") from exc
        except SQLAlchemyError as exc:
            self.engine.dispose()
            raise DatabaseError(
                "It may be damaged or not a Compound Intelligence database. Rebuild the demo "
                "database with "
                "'python scripts/reset_demo.py'.", kind="unreadable") from exc
        try:
            self.metadata.create_all(self.engine)
            migrations.record(self.engine, self.schema_version)
        except SQLAlchemyError as exc:
            self.engine.dispose()
            raise DatabaseError("The database tables could not be created. Check that the "
                                "storage folder is writable.", kind="unwritable") from exc

    def close(self) -> None:
        """Release the database connections (the app keeps one Database open; scripts and
        tests should close theirs)."""
        self.engine.dispose()

    # ------------------------------------------------------------------ schema
    def _build_schema(self) -> None:
        md = self.metadata
        self.import_history = Table(
            "import_history", md,
            Column("import_id", Integer, primary_key=True, autoincrement=True),
            Column("dataset", String(64), nullable=False),
            Column("original_filename", String(255), nullable=False),
            Column("stored_path", String(500)),
            Column("file_sha256", String(64), nullable=False),
            Column("file_size_bytes", Integer, nullable=False),
            Column("encoding", String(16)),
            Column("uploaded_by", String(100)),
            Column("uploaded_at", DateTime, nullable=False),
            Column("processed_at", DateTime),
            Column("status", String(40), nullable=False),
            Column("is_reimport", Boolean, nullable=False, default=False),
            Column("rows_uploaded", Integer, default=0),
            Column("rows_valid", Integer, default=0),
            Column("rows_with_warnings", Integer, default=0),
            Column("rows_quarantined", Integer, default=0),
            Column("rows_loaded", Integer, default=0),
            Column("rows_already_loaded", Integer, default=0),
            Column("error_count", Integer, default=0),
            Column("warning_count", Integer, default=0),
            Column("info_count", Integer, default=0),
            Column("message", Text),
            Index("ix_import_dataset_hash", "dataset", "file_sha256"),
        )
        self.audit_log = Table(
            "audit_log", md,
            Column("audit_id", Integer, primary_key=True, autoincrement=True),
            Column("timestamp", DateTime, nullable=False),
            Column("import_id", Integer),
            Column("dataset", String(64)),
            Column("action", String(64), nullable=False),
            Column("details", Text),
            Column("actor", String(100)),
            Index("ix_audit_import", "import_id"),
        )
        self.validation_issues = Table(
            "validation_issues", md,
            Column("issue_id", Integer, primary_key=True, autoincrement=True),
            Column("import_id", Integer, ForeignKey("import_history.import_id"), nullable=False),
            Column("dataset", String(64), nullable=False),
            Column("source_row_number", Integer),
            Column("record_key", String(64)),
            Column("field", String(64)),
            Column("rule_id", String(40), nullable=False),
            Column("severity", String(10), nullable=False),
            Column("message", Text, nullable=False),
            Column("observed_value", Text),
            Index("ix_issue_import", "import_id"),
            Index("ix_issue_severity", "severity"),
        )
        self.transformation_log = Table(
            "transformation_log", md,
            Column("transformation_id", Integer, primary_key=True, autoincrement=True),
            Column("import_id", Integer, ForeignKey("import_history.import_id"), nullable=False),
            Column("dataset", String(64), nullable=False),
            Column("source_row_number", Integer),
            Column("record_key", String(64)),
            Column("field", String(64)),
            Column("transformation", String(120), nullable=False),
            Column("original_value", Text),
            Column("new_value", Text),
            Index("ix_transform_import", "import_id"),
        )
        self.quarantine = Table(
            "quarantine_records", md,
            Column("quarantine_id", Integer, primary_key=True, autoincrement=True),
            Column("import_id", Integer, ForeignKey("import_history.import_id"), nullable=False),
            Column("dataset", String(64), nullable=False),
            Column("source_row_number", Integer),
            Column("record_key", String(64)),
            Column("reason", Text, nullable=False),
            Column("payload_json", Text, nullable=False),
            Column("quarantined_at", DateTime, nullable=False),
            Column("review_status", String(40), nullable=False, default="Pending review"),
            Column("reviewed_by", String(100)),
            Column("reviewed_at", DateTime),
            Column("review_notes", Text),
            Index("ix_quarantine_import", "import_id"),
            Index("ix_quarantine_dataset", "dataset", "review_status"),
        )

        self.raw: dict[str, Table] = {}
        self.validated: dict[str, Table] = {}
        self.clean: dict[str, Table] = {}
        for key in PROCESSING_ORDER:
            spec = DATASETS[key]
            self.raw[key] = Table(
                spec.raw_table, md,
                Column("raw_id", Integer, primary_key=True, autoincrement=True),
                Column("import_id", Integer, ForeignKey("import_history.import_id"),
                       nullable=False),
                Column("source_row_number", Integer, nullable=False),
                Column("raw_payload", Text, nullable=False),
                UniqueConstraint("import_id", "source_row_number",
                                 name=f"uq_{spec.raw_table}_row"),
            )
            vcols = [Column(f.name, Text) for f in spec.fields]
            self.validated[key] = Table(
                spec.validated_table, md,
                Column("validated_id", Integer, primary_key=True, autoincrement=True),
                Column("import_id", Integer, ForeignKey("import_history.import_id"),
                       nullable=False),
                Column("source_row_number", Integer, nullable=False),
                *vcols,
                Column("validation_status", String(10), nullable=False),
                Column("error_count", Integer, nullable=False, default=0),
                Column("warning_count", Integer, nullable=False, default=0),
                Column("info_count", Integer, nullable=False, default=0),
                UniqueConstraint("import_id", "source_row_number",
                                 name=f"uq_{spec.validated_table}_row"),
            )
            ccols = []
            for f in spec.fields:
                args = [f.name, _TYPE_MAP[f.dtype]]
                if f.references and f.reference_required:
                    ref_ds, ref_field = f.references
                    args.append(ForeignKey(f"{DATASETS[ref_ds].clean_table}.{ref_field}"))
                ccols.append(Column(*args, primary_key=(f.name == spec.primary_key),
                                    nullable=(f.name != spec.primary_key)))
            self.clean[key] = Table(
                spec.clean_table, md,
                *ccols,
                Column("import_id", Integer, ForeignKey("import_history.import_id"),
                       nullable=False),
                Column("source_row_number", Integer, nullable=False),
                Column("dq_status", String(10), nullable=False),
                Column("needs_review", Boolean, nullable=False, default=False),
                Column("dq_notes", Text),
                Column("loaded_at", DateTime, nullable=False),
                *[Index(f"ix_{spec.clean_table}_{c}", c) for c in spec.indexes],
                *[UniqueConstraint(*cols, name=f"uq_{spec.clean_table}_{'_'.join(cols)}")
                  for cols in spec.unique_together],
            )

        self.schema_version = migrations.build_version_table(md)
        self.app = build_app_tables(md)

    # ------------------------------------------------------------------ helpers
    def connect(self):
        return self.engine.connect()

    def begin(self):
        return self.engine.begin()

    def audit(self, action: str, details: str = "", dataset: str | None = None,
              import_id: int | None = None, actor: str | None = None,
              conn: Connection | None = None) -> None:
        row = dict(timestamp=_now(), import_id=import_id, dataset=dataset, action=action,
                   details=details, actor=actor or "system")
        if conn is not None:
            conn.execute(self.audit_log.insert().values(**row))
            return
        with self.begin() as c:
            c.execute(self.audit_log.insert().values(**row))

    # ------------------------------------------------------------------ imports
    def create_import(self, dataset: str, filename: str, sha256: str, size: int,
                      uploaded_by: str | None, is_reimport: bool, encoding: str | None) -> int:
        with self.begin() as c:
            res = c.execute(self.import_history.insert().values(
                dataset=dataset, original_filename=filename, file_sha256=sha256,
                file_size_bytes=size, uploaded_by=uploaded_by, uploaded_at=_now(),
                status="Received", is_reimport=is_reimport, encoding=encoding))
            import_id = int(res.inserted_primary_key[0])
            self.audit("FILE_RECEIVED", f"{filename} ({size:,} bytes, sha256 {sha256[:12]}…)",
                       dataset, import_id, uploaded_by, conn=c)
        return import_id

    def update_import(self, import_id: int, conn: Connection | None = None, **values) -> None:
        stmt = update(self.import_history).where(
            self.import_history.c.import_id == import_id).values(**values)
        if conn is not None:
            conn.execute(stmt)
        else:
            with self.begin() as c:
                c.execute(stmt)

    def imports_with_hash(self, dataset: str, sha256: str) -> list[dict]:
        ih = self.import_history
        with self.connect() as c:
            rows = c.execute(select(ih).where(ih.c.dataset == dataset,
                                              ih.c.file_sha256 == sha256,
                                              ih.c.status.notin_(["Failed", "Rejected"]))
                             ).mappings().all()
        return [dict(r) for r in rows]

    def get_import(self, import_id: int) -> dict | None:
        with self.connect() as c:
            row = c.execute(select(self.import_history).where(
                self.import_history.c.import_id == import_id)).mappings().first()
        return dict(row) if row else None

    # ------------------------------------------------------------------ writes (in a txn)
    def insert_raw(self, conn: Connection, spec: DatasetSpec, import_id: int,
                   frame: pd.DataFrame) -> None:
        rows = [{"import_id": import_id, "source_row_number": int(idx) + 1,
                 "raw_payload": json.dumps({c: frame.at[idx, c] for c in frame.columns},
                                           ensure_ascii=False)}
                for idx in frame.index]
        self._bulk(conn, self.raw[spec.key], rows)

    def insert_validated(self, conn: Connection, spec: DatasetSpec, rows: list[dict]) -> None:
        self._bulk(conn, self.validated[spec.key], rows)

    def insert_issues(self, conn, rows: list[dict]) -> None:
        self._bulk(conn, self.validation_issues, rows)

    def insert_transformations(self, conn, rows: list[dict]) -> None:
        self._bulk(conn, self.transformation_log, rows)

    def insert_quarantine(self, conn, rows: list[dict]) -> None:
        self._bulk(conn, self.quarantine, rows)

    def insert_clean(self, conn, spec: DatasetSpec, rows: list[dict]) -> None:
        self._bulk(conn, self.clean[spec.key], rows)

    @staticmethod
    def _bulk(conn: Connection, table: Table, rows: list[dict], chunk: int = 500) -> None:
        for i in range(0, len(rows), chunk):
            part = rows[i:i + chunk]
            if part:
                conn.execute(table.insert(), part)

    # ------------------------------------------------------------------ reads
    def existing_clean_records(self, spec: DatasetSpec, keys: Iterable[str],
                               conn: Connection | None = None) -> dict[str, dict]:
        table = self.clean[spec.key]
        pk_col = table.c[spec.primary_key]
        keys = [k for k in set(keys) if k is not None]
        out: dict[str, dict] = {}
        close = conn is None
        conn = conn or self.connect()
        try:
            for i in range(0, len(keys), 500):
                part = keys[i:i + 500]
                for r in conn.execute(select(table).where(pk_col.in_(part))).mappings():
                    out[r[spec.primary_key]] = dict(r)
        finally:
            if close:
                conn.close()
        return out

    def clean_count(self, dataset: str) -> int:
        with self.connect() as c:
            return int(c.execute(select(func.count()).select_from(self.clean[dataset])).scalar())

    def loaded_datasets(self) -> dict[str, int]:
        return {k: self.clean_count(k) for k in PROCESSING_ORDER}

    def reference_context(self) -> ReferenceContext:
        ctx = ReferenceContext()

        def as_dt(v):
            if isinstance(v, datetime):
                return v
            if isinstance(v, date):
                return datetime.combine(v, datetime.min.time())
            return None

        with self.connect() as c:
            for key in PROCESSING_ORDER:
                spec = DATASETS[key]
                col = self.clean[key].c[spec.primary_key]
                ctx.keys[key] = {r[0] for r in c.execute(select(col))}
            t = self.clean["formulations"]
            for r in c.execute(select(t.c.formulation_id, t.c.compound_code, t.c.version,
                                      t.c.formulation_status, t.c.effective_date)).mappings():
                ctx.formulations[r["formulation_id"]] = {
                    "compound_code": r["compound_code"], "version": r["version"],
                    "formulation_status": r["formulation_status"],
                    "effective_date": as_dt(r["effective_date"])}
            t = self.clean["production_orders"]
            for r in c.execute(select(t.c.order_id, t.c.compound_code)).mappings():
                ctx.orders[r["order_id"]] = {"compound_code": r["compound_code"]}
            t = self.clean["production_batches"]
            for r in c.execute(select(t.c.batch_id, t.c.start_time)).mappings():
                ctx.batches[r["batch_id"]] = {"start_time": as_dt(r["start_time"])}
            q = self.quarantine
            for r in c.execute(select(q.c.dataset, q.c.record_key).where(
                    q.c.record_key.isnot(None))):
                ctx.quarantined_keys.setdefault(r[0], set()).add(r[1])
            t = self.clean["inventory_lots"]
            for r in c.execute(select(t.c.lot_id, t.c.material_code, t.c.qc_status,
                                      t.c.received_date)).mappings():
                ctx.lots[r["lot_id"]] = {"material_code": r["material_code"],
                                         "qc_status": r["qc_status"],
                                         "received_date": as_dt(r["received_date"])}
            t = self.clean["materials"]
            for r in c.execute(select(t.c.material_code, t.c.material_category)).mappings():
                ctx.materials[r["material_code"]] = {"material_category": r["material_category"]}
            t = self.clean["equipment"]
            for r in c.execute(select(t.c.machine_id, t.c.install_date)).mappings():
                ctx.equipment[r["machine_id"]] = {"install_date": as_dt(r["install_date"])}
            for key in PROCESSING_ORDER:
                spec = DATASETS[key]
                table = self.clean[key]
                for cols in spec.unique_together:
                    sel = select(table.c[spec.primary_key], *[table.c[col] for col in cols])
                    found = ctx.natural_keys.setdefault(key, {})
                    for r in c.execute(sel):
                        nk = tuple(v.isoformat() if isinstance(v, (date, datetime)) else v
                                   for v in r[1:])
                        found[nk] = r[0]
        return ctx

    def read_df(self, table_name: str, where: dict | None = None,
                order_by: str | None = None, limit: int | None = None) -> pd.DataFrame:
        table = self.metadata.tables.get(table_name)
        if table is None:
            if table_name in INTEGRATED_TABLES:
                if not inspect(self.engine).has_table(table_name):
                    return pd.DataFrame()
                with self.connect() as c:
                    return pd.read_sql_table(table_name, c)
            raise DatabaseError(f"Unknown table {table_name}")
        stmt = select(table)
        for col, val in (where or {}).items():
            stmt = stmt.where(table.c[col] == val)
        if order_by:
            desc = order_by.startswith("-")
            col = table.c[order_by.lstrip("-")]
            stmt = stmt.order_by(col.desc() if desc else col)
        if limit:
            stmt = stmt.limit(limit)
        with self.connect() as c:
            return pd.read_sql(stmt, c)

    def clean_df(self, dataset: str) -> pd.DataFrame:
        return self.read_df(DATASETS[dataset].clean_table)

    def import_history_df(self) -> pd.DataFrame:
        return self.read_df("import_history", order_by="-import_id")

    def count_where(self, table_name: str, **where) -> int:
        table = self.metadata.tables[table_name]
        stmt = select(func.count()).select_from(table)
        for col, val in where.items():
            stmt = stmt.where(table.c[col] == val)
        with self.connect() as c:
            return int(c.execute(stmt).scalar())

    # ------------------------------------------------------------------ integrated
    def write_integrated(self, tables: dict[str, pd.DataFrame]) -> None:
        try:
            with self.begin() as c:
                for name, df in tables.items():
                    if name not in INTEGRATED_TABLES:
                        raise DatabaseError(f"Unexpected integrated table {name}")
                    df.to_sql(name, c, if_exists="replace", index=False)
        except SQLAlchemyError as exc:
            raise DatabaseError(f"Could not save integrated data: {exc}") from exc

    # ------------------------------------------------------------------ quarantine review
    def review_quarantine(self, quarantine_id: int, status: str, reviewer: str,
                          notes: str) -> None:
        with self.begin() as c:
            c.execute(update(self.quarantine)
                      .where(self.quarantine.c.quarantine_id == quarantine_id)
                      .values(review_status=status, reviewed_by=reviewer or "unspecified",
                              reviewed_at=_now(), review_notes=notes))
            row = c.execute(select(self.quarantine.c.dataset, self.quarantine.c.import_id,
                                   self.quarantine.c.record_key)
                            .where(self.quarantine.c.quarantine_id == quarantine_id)).first()
            self.audit("QUARANTINE_REVIEWED",
                       f"Quarantine #{quarantine_id} ({row.record_key if row else '?'}) marked "
                       f"'{status}'. Notes: {notes or '-'}",
                       row.dataset if row else None, row.import_id if row else None,
                       reviewer, conn=c)

    # ------------------------------------------------------------------ admin
    def reset(self, actor: str | None = None) -> None:
        """Drop and recreate every table (demo reset). Preserved raw files are not deleted."""
        with self.begin() as c:
            for name in INTEGRATED_TABLES:
                c.execute(text(f'DROP TABLE IF EXISTS "{name}"'))
        self.metadata.drop_all(self.engine)
        self.metadata.create_all(self.engine)
        migrations.record(self.engine, self.schema_version)
        self.audit("DATABASE_RESET", "All tables were cleared and recreated.", actor=actor)
