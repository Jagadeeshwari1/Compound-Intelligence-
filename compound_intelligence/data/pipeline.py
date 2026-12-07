"""Processing pipeline: ingest → preserve raw → validate → clean → load → integrate.

Each file is processed in a single database transaction: either every layer is written, or
nothing is (and the import is marked *Failed* with an explanation).
"""
from __future__ import annotations

import logging
import traceback
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Callable

import pandas as pd
from sqlalchemy.exc import SQLAlchemyError

from compound_intelligence.data import cleaning, ingestion, integration, validation
from compound_intelligence.core import config
from compound_intelligence.db.database import Database, DatabaseError
from compound_intelligence.core.schemas import DATASETS, PROCESSING_ORDER, DatasetSpec, get_dataset
from compound_intelligence.data.validation import ERROR, INFO, WARNING, Issue

log = logging.getLogger(__name__)

ProgressFn = Callable[[float, str], None]

STATUS_COMPLETED = "Completed"
STATUS_WARNINGS = "Completed with warnings"
STATUS_QUARANTINE = "Completed – some records held for review"
STATUS_REJECTED = "Rejected"
STATUS_FAILED = "Failed"
STATUS_DUPLICATE = "Duplicate file – not imported"
STATUS_WAITING = "Waiting for related data"


@dataclass
class UploadPreview:
    spec: DatasetSpec
    frame: pd.DataFrame
    canonical: pd.DataFrame | None
    headers: ingestion.HeaderMapping
    encoding: str
    notes: list[str]
    sha256: str
    previous_imports: list[dict]
    missing_parents: list[str]

    @property
    def header_problem(self) -> str | None:
        if self.headers.ok:
            return None
        return ingestion.describe_header_problems(self.spec, self.headers)


@dataclass
class ProcessingSummary:
    dataset: str
    status: str
    message: str
    import_id: int | None = None
    rows_uploaded: int = 0
    rows_valid: int = 0
    rows_with_warnings: int = 0
    rows_quarantined: int = 0
    rows_loaded: int = 0
    rows_already_loaded: int = 0
    errors: int = 0
    warnings: int = 0
    infos: int = 0
    notes: list[str] = field(default_factory=list)

    @property
    def succeeded(self) -> bool:
        return self.status in (STATUS_COMPLETED, STATUS_WARNINGS, STATUS_QUARANTINE)


def _comparable(value):
    if value is None:
        return None
    if isinstance(value, float):
        return round(value, 4)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return value


class Pipeline:
    def __init__(self, db: Database | None = None):
        self.db = db or Database()

    # ------------------------------------------------------------------ preview
    def missing_parents(self, spec: DatasetSpec) -> list[str]:
        loaded = self.db.loaded_datasets()
        return [p for p in spec.depends_on if loaded.get(p, 0) == 0]

    def preview(self, dataset_key: str, filename: str, data: bytes) -> UploadPreview:
        """Read and check a file without storing anything. Raises IngestionError."""
        spec = get_dataset(dataset_key)
        ingestion.check_file(filename, len(data))
        read = ingestion.read_csv_bytes(data)
        hm = ingestion.map_headers(spec, list(read.frame.columns))
        canonical = ingestion.to_canonical_frame(spec, read.frame, hm) if hm.ok else None
        sha = ingestion.file_sha256(data)
        return UploadPreview(spec, read.frame, canonical, hm, read.encoding, read.notes, sha,
                             self.db.imports_with_hash(dataset_key, sha),
                             self.missing_parents(spec))

    # ------------------------------------------------------------------ process
    def process(self, dataset_key: str, filename: str, data: bytes,
                uploaded_by: str | None = None, allow_reimport: bool = False,
                progress: ProgressFn | None = None) -> ProcessingSummary:
        spec = get_dataset(dataset_key)
        progress = progress or (lambda f, t: None)
        actor = (uploaded_by or "").strip() or None

        # 1. File-level checks (nothing is stored for unreadable / oversized files)
        progress(0.05, "Checking file")
        try:
            ingestion.check_file(filename, len(data))
            read = ingestion.read_csv_bytes(data)
        except ingestion.IngestionError as exc:
            self.db.audit("FILE_REJECTED", f"{filename}: {exc}", dataset_key, actor=actor)
            return ProcessingSummary(dataset_key, STATUS_REJECTED, str(exc))

        sha = ingestion.file_sha256(data)
        previous = self.db.imports_with_hash(dataset_key, sha)
        if previous and not allow_reimport:
            ids = ", ".join(f"#{p['import_id']}" for p in previous)
            msg = (f"This exact file was already imported for {spec.label} (import {ids}). "
                   "It was not imported again. If you really need to re-import it, tick "
                   "'Import again anyway'.")
            self.db.audit("DUPLICATE_FILE_BLOCKED", f"{filename} matches import {ids}",
                          dataset_key, actor=actor)
            return ProcessingSummary(dataset_key, STATUS_DUPLICATE, msg)

        missing = self.missing_parents(spec)
        if missing:
            labels = ", ".join(get_dataset(m).label for m in missing)
            msg = (f"{spec.label} links to {labels}, which has not been loaded yet. "
                   f"Please load {labels} first, then upload this file again.")
            self.db.audit("WAITING_FOR_PARENT_DATA", msg, dataset_key, actor=actor)
            return ProcessingSummary(dataset_key, STATUS_WAITING, msg)

        # 2. Register the import and preserve the original file
        import_id = self.db.create_import(dataset_key, filename, sha, len(data), actor,
                                          bool(previous), read.encoding)
        try:
            stored = ingestion.save_raw_file(dataset_key, import_id, filename, data)
            # stored relative to the storage folder, so the database is not tied to one
            # machine's directory layout (see config.stored_file_path)
            self.db.update_import(import_id, stored_path=config.relative_to_storage(stored))
        except (OSError, ingestion.IngestionError) as exc:
            msg = f"The original file could not be preserved ({exc}); processing stopped."
            self.db.update_import(import_id, status=STATUS_FAILED, message=msg,
                                  processed_at=datetime.now())
            self.db.audit("PROCESSING_FAILED", msg, dataset_key, import_id, actor)
            return ProcessingSummary(dataset_key, STATUS_FAILED, msg, import_id)

        hm = ingestion.map_headers(spec, list(read.frame.columns))
        summary = ProcessingSummary(dataset_key, "", "", import_id,
                                    rows_uploaded=len(read.frame), notes=list(read.notes))
        if not hm.ok:
            msg = ingestion.describe_header_problems(spec, hm)
            # The raw rows are still preserved for traceability
            with self.db.begin() as c:
                self.db.insert_raw(c, spec, import_id, read.frame)
                self.db.update_import(import_id, conn=c, status=STATUS_REJECTED, message=msg,
                                      rows_uploaded=len(read.frame), processed_at=datetime.now())
                self.db.audit("FILE_REJECTED", msg, dataset_key, import_id, actor, conn=c)
            summary.status, summary.message = STATUS_REJECTED, msg
            return summary

        # 3. Validate, clean and load in one transaction
        try:
            with self.db.begin() as conn:
                progress(0.15, "Preserving original records")
                self.db.insert_raw(conn, spec, import_id, read.frame)
                canonical = ingestion.to_canonical_frame(spec, read.frame, hm)

                progress(0.30, "Validating records")
                context = self.db.reference_context()
                vres = validation.validate(spec, canonical, context)
                file_issues = self._file_level_issues(spec, hm, read.notes)

                progress(0.50, "Cleaning and standardizing")
                cres = cleaning.clean(spec, canonical, vres)

                progress(0.65, "Checking against data already loaded")
                to_load = self._compare_with_existing(conn, spec, canonical, vres, cres, summary)

                progress(0.80, "Saving results")
                self._write_layers(conn, spec, import_id, canonical, vres, cres, to_load,
                                   file_issues, hm)
                s = vres.summary()
                for i in file_issues:
                    s[i.severity] += 1
                summary.errors, summary.warnings, summary.infos = s[ERROR], s[WARNING], s[INFO]
                summary.rows_quarantined = len(cres.quarantined)
                summary.rows_loaded = len(to_load)
                summary.rows_with_warnings = sum(1 for r in to_load if r["dq_status"] == "Warning")
                summary.rows_valid = summary.rows_loaded - summary.rows_with_warnings
                summary.status = (STATUS_QUARANTINE if summary.rows_quarantined else
                                  STATUS_WARNINGS if summary.warnings else STATUS_COMPLETED)
                summary.message = self._message(spec, summary)
                self.db.update_import(
                    import_id, conn=conn, status=summary.status, message=summary.message,
                    processed_at=datetime.now(), rows_uploaded=summary.rows_uploaded,
                    rows_valid=summary.rows_valid, rows_with_warnings=summary.rows_with_warnings,
                    rows_quarantined=summary.rows_quarantined, rows_loaded=summary.rows_loaded,
                    rows_already_loaded=summary.rows_already_loaded, error_count=summary.errors,
                    warning_count=summary.warnings, info_count=summary.infos)
                self.db.audit("PROCESSING_COMPLETED", summary.message, dataset_key, import_id,
                              actor, conn=conn)
        except (SQLAlchemyError, DatabaseError, ValueError, KeyError, TypeError) as exc:
            log.error("Processing failed: %s", traceback.format_exc())
            msg = ("Processing stopped because of an unexpected problem; no records from this "
                   f"file were loaded. The original file is preserved. Details: {exc}")
            self.db.update_import(import_id, status=STATUS_FAILED, message=msg[:2000],
                                  processed_at=datetime.now())
            self.db.audit("PROCESSING_FAILED", msg[:2000], dataset_key, import_id, actor)
            summary.status, summary.message = STATUS_FAILED, msg
            return summary

        # 4. Refresh integrated datasets (does not affect the import outcome)
        progress(0.92, "Updating integrated data")
        try:
            self.rebuild_integration(actor)
        except Exception as exc:  # noqa: BLE001 - reported, never hidden
            summary.notes.append(f"The integrated views could not be refreshed: {exc}")
        progress(1.0, "Done")
        return summary

    # ------------------------------------------------------------------ steps
    @staticmethod
    def _file_level_issues(spec, hm, notes) -> list[Issue]:
        out = []
        for original, canonical in hm.renamed.items():
            out.append(Issue(None, None, canonical, "COLUMN_RENAMED", INFO,
                             f"Column '{original}' was recognized as '{canonical}'.", original))
        for name in hm.missing_optional:
            out.append(Issue(None, None, name, "COLUMN_MISSING", WARNING,
                             f"Optional column '{spec.get(name).label}' is not in the file; "
                             "values will be blank."))
        for col in hm.unknown:
            out.append(Issue(None, None, None, "COLUMN_UNKNOWN", INFO,
                             f"Column '{col}' is not used by {spec.label}. It is kept in the raw "
                             "record but not processed.", col))
        for note in notes:
            out.append(Issue(None, None, None, "FILE_NOTE", INFO, note))
        return out

    def _compare_with_existing(self, conn, spec, canonical, vres, cres, summary) -> list[dict]:
        pk = spec.primary_key
        existing = self.db.existing_clean_records(spec, [r[pk] for r in cres.records], conn)
        to_load: list[dict] = []
        for rec in cres.records:
            key = rec[pk]
            old = existing.get(key)
            if old is None:
                to_load.append(rec)
                continue
            diffs = [f.name for f in spec.fields
                     if _comparable(rec.get(f.name)) != _comparable(old.get(f.name))]
            row = rec["source_row_number"]
            if not diffs:
                summary.rows_already_loaded += 1
                vres.add(Issue(row, key, None, "ALREADY_LOADED", INFO,
                               f"{key} is already loaded with identical values (import "
                               f"#{old['import_id']}); it was skipped."))
                continue
            changed = ", ".join(spec.get(d).label for d in diffs[:6])
            msg = (f"{key} was already loaded in import #{old['import_id']} with different "
                   f"values ({changed}). The existing record was not changed; this version needs "
                   "review.")
            vres.add(Issue(row, key, pk, "EXISTING_KEY_CONFLICT", ERROR, msg, key))
            cres.quarantined.append({"source_row_number": row, "record_key": key,
                                     "reason": msg,
                                     "payload_json": cleaning.payload_of(canonical, row - 1)})
        return to_load

    def _write_layers(self, conn, spec, import_id, canonical, vres, cres, to_load,
                      file_issues, hm) -> None:
        db = self.db
        now = datetime.now().replace(microsecond=0)
        validated_rows = []
        for idx in canonical.index:
            counts = vres.counts_for(idx)
            row = {f: canonical.at[idx, f] for f in spec.field_names}
            row.update(import_id=import_id, source_row_number=vres.row_numbers[idx],
                       validation_status=vres.status_for(idx), error_count=counts[ERROR],
                       warning_count=counts[WARNING], info_count=counts[INFO])
            validated_rows.append(row)
        db.insert_validated(conn, spec, validated_rows)

        db.insert_issues(conn, [dict(i.as_dict(), import_id=import_id, dataset=spec.key)
                                for i in file_issues + vres.issues])
        header_logs = [{"source_row_number": None, "record_key": None, "field": c,
                        "transformation": "Column name standardized", "original_value": o,
                        "new_value": c} for o, c in hm.renamed.items()]
        db.insert_transformations(conn, [dict(t, import_id=import_id, dataset=spec.key)
                                         for t in header_logs + cres.transformations])
        db.insert_quarantine(conn, [dict(q, import_id=import_id, dataset=spec.key,
                                         quarantined_at=now, review_status="Pending review")
                                    for q in cres.quarantined])
        db.insert_clean(conn, spec, [dict(r, import_id=import_id, loaded_at=now)
                                     for r in to_load])

    @staticmethod
    def _message(spec, s: ProcessingSummary) -> str:
        parts = [f"{s.rows_uploaded:,} rows received for {spec.label}",
                 f"{s.rows_loaded:,} loaded"]
        if s.rows_with_warnings:
            parts.append(f"{s.rows_with_warnings:,} of them flagged for review")
        if s.rows_quarantined:
            parts.append(f"{s.rows_quarantined:,} held in quarantine")
        if s.rows_already_loaded:
            parts.append(f"{s.rows_already_loaded:,} already loaded (skipped)")
        return ", ".join(parts) + "."

    # ------------------------------------------------------------------ integration
    def rebuild_integration(self, actor: str | None = None) -> dict[str, int]:
        tables = integration.build_all(self.db)
        self.db.write_integrated(tables)
        counts = {k: len(v) for k, v in tables.items()}
        self.db.audit("INTEGRATION_REBUILT",
                      ", ".join(f"{k}: {v:,} rows" for k, v in counts.items()), actor=actor)
        return counts

    # ------------------------------------------------------------------ convenience
    def load_directory(self, directory: Path | None = None, uploaded_by: str = "sample loader",
                       progress: ProgressFn | None = None) -> list[ProcessingSummary]:
        directory = Path(directory or config.SAMPLE_DATA_DIR)
        results = []
        for n, key in enumerate(PROCESSING_ORDER):
            spec = DATASETS[key]
            path = directory / spec.sample_file
            if progress:
                progress(n / len(PROCESSING_ORDER), f"Loading {spec.label}")
            if not path.exists():
                results.append(ProcessingSummary(key, STATUS_REJECTED,
                                                 f"Sample file {path.name} not found."))
                continue
            results.append(self.process(key, path.name, path.read_bytes(), uploaded_by))
        if progress:
            progress(1.0, "Sample data loaded")
        return results
