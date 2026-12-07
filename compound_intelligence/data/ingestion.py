"""Safe CSV ingestion: file checks, decoding, header mapping and raw-file preservation.

Every value is read as text so that nothing is altered before the raw record is stored.
"""
from __future__ import annotations

import csv
import hashlib
import io
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import pandas as pd

from compound_intelligence.core import config
from compound_intelligence.core.schemas import DatasetSpec


class IngestionError(Exception):
    """A file-level problem, with a message written for nontechnical users."""


@dataclass
class ReadResult:
    frame: pd.DataFrame
    encoding: str
    notes: list[str] = field(default_factory=list)


@dataclass
class HeaderMapping:
    mapping: dict[str, str]            # original header -> canonical field
    missing_required: list[str]
    missing_optional: list[str]
    unknown: list[str]
    renamed: dict[str, str]            # original -> canonical, where they differ
    conflicts: dict[str, list[str]]    # canonical -> several original headers

    @property
    def ok(self) -> bool:
        return not self.missing_required and not self.conflicts


def normalize_header(header: str) -> str:
    text = str(header).replace("﻿", "").strip().lower()
    text = re.sub(r"[^0-9a-z]+", "_", text)
    return text.strip("_")


def file_sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def safe_filename(name: str) -> str:
    base = Path(str(name)).name  # drop any directory components
    base = re.sub(r"[^A-Za-z0-9._-]+", "_", base).strip("._")
    return (base or "upload")[:120]


def check_file(filename: str, size_bytes: int) -> None:
    ext = Path(str(filename)).suffix.lower()
    if ext not in config.ALLOWED_EXTENSIONS:
        raise IngestionError(
            f"'{filename}' is not a CSV file. Please upload a file ending in .csv "
            "(in Excel: File → Save As → CSV UTF-8)."
        )
    if size_bytes == 0:
        raise IngestionError(f"'{filename}' is empty.")
    if size_bytes > config.MAX_UPLOAD_BYTES:
        mb = config.MAX_UPLOAD_BYTES // (1024 * 1024)
        raise IngestionError(f"'{filename}' is larger than the {mb} MB limit.")


def read_csv_bytes(data: bytes) -> ReadResult:
    """Decode and parse CSV bytes into an all-text DataFrame."""
    if not data:
        raise IngestionError("The file is empty.")
    if b"\x00" in data[:4096]:
        raise IngestionError("The file appears to be binary (for example an Excel .xlsx "
                             "renamed to .csv). Please export it as CSV.")
    notes: list[str] = []
    try:
        text = data.decode("utf-8-sig")
        encoding = "utf-8"
    except UnicodeDecodeError:
        text = data.decode("latin-1")
        encoding = "latin-1"
        notes.append("The file was not UTF-8 encoded; it was read using Latin-1 encoding.")

    # Parse with the csv module so that every row is checked against the header: pandas
    # would silently shift values into an index when a row has extra fields.
    try:
        records = list(csv.reader(io.StringIO(text, newline="")))
    except csv.Error as exc:
        raise IngestionError(f"The file could not be read as CSV ({exc}).") from None
    if not records:
        raise IngestionError("The file has no header row.")
    header = [h.strip() for h in records[0]]
    if not any(header):
        raise IngestionError("The file's first row is empty; it must contain column names.")
    seen, dupes = set(), set()
    for h in header:
        key = normalize_header(h)
        if key in seen and key:
            dupes.add(h)
        seen.add(key)
    if dupes:
        raise IngestionError("The file has repeated column names: " + ", ".join(sorted(dupes)))

    width = len(header)
    data_rows, index, too_long, padded = [], [], [], 0
    for pos, row in enumerate(records[1:]):
        if not row:  # a completely empty line
            continue
        if len(row) > width:
            if any(v.strip() for v in row[width:]):
                too_long.append(pos + 1)
                continue
            row = row[:width]
        elif len(row) < width:
            row = row + [""] * (width - len(row))
            padded += 1
        data_rows.append(row)
        index.append(pos)
    if too_long:
        rows_txt = ", ".join(str(r) for r in too_long[:10])
        raise IngestionError(
            f"The file could not be read as CSV: {len(too_long)} row(s) have more values than "
            f"there are column names (data rows {rows_txt}). This usually means a value contains "
            "an unquoted comma.")
    if not data_rows:
        raise IngestionError("The file contains column names but no data rows.")
    if padded:
        notes.append(f"{padded} row(s) had fewer values than columns; the missing values were "
                     "treated as blank.")
    frame = pd.DataFrame(data_rows, columns=header, index=index, dtype=str)
    frame.columns = [str(c).strip() for c in frame.columns]
    unnamed = [c for c in frame.columns if c == ""]
    if unnamed:
        # Columns with an empty header are kept in the raw record but not processed
        frame.columns = [c or f"(unnamed column {i + 1})" for i, c in enumerate(frame.columns)]
        notes.append(f"{len(unnamed)} column(s) had no header name and will be ignored.")
    if len(frame) > config.MAX_ROWS:
        raise IngestionError(f"The file has {len(frame):,} rows; the limit is {config.MAX_ROWS:,}.")
    # Drop rows that are entirely blank (common at the end of exported files)
    blank = frame.apply(lambda r: all(str(v).strip() == "" for v in r), axis=1)
    if blank.any():
        notes.append(f"{int(blank.sum())} completely empty row(s) were ignored.")
        frame = frame.loc[~blank]
    # The index is kept: row number = index + 1 (data rows, header excluded), so every
    # issue can be traced back to the exact row in the uploaded file.
    return ReadResult(frame=frame, encoding=encoding, notes=notes)


def map_headers(spec: DatasetSpec, columns: list[str]) -> HeaderMapping:
    lookup: dict[str, str] = {}
    for f in spec.fields:
        lookup[normalize_header(f.name)] = f.name
        lookup[normalize_header(f.label)] = f.name
        for alias in f.aliases:
            lookup.setdefault(normalize_header(alias), f.name)

    mapping: dict[str, str] = {}
    targets: dict[str, list[str]] = {}
    unknown: list[str] = []
    for col in columns:
        canonical = lookup.get(normalize_header(col))
        if canonical is None or col.startswith("(unnamed column"):
            unknown.append(col)
            continue
        mapping[col] = canonical
        targets.setdefault(canonical, []).append(col)

    conflicts = {k: v for k, v in targets.items() if len(v) > 1}
    present = set(targets)
    missing_required = [f.name for f in spec.fields if f.required_column and f.name not in present]
    missing_optional = [f.name for f in spec.fields
                        if not f.required_column and f.name not in present]
    renamed = {o: c for o, c in mapping.items() if o != c}
    return HeaderMapping(mapping, missing_required, missing_optional, unknown, renamed, conflicts)


def describe_header_problems(spec: DatasetSpec, hm: HeaderMapping) -> str:
    parts = []
    if hm.missing_required:
        labels = [f"'{spec.get(n).label}' ({n})" for n in hm.missing_required]
        parts.append("Required columns are missing: " + ", ".join(labels) + ".")
    for canonical, originals in hm.conflicts.items():
        parts.append(f"Several columns mean the same thing ({', '.join(originals)} → "
                     f"{canonical}); keep only one.")
    if hm.missing_required:
        parts.append(f"Check that you selected the right dataset ({spec.label}) and that the "
                     "file has a header row. You can download a template on the Data Sources page.")
    return " ".join(parts)


def to_canonical_frame(spec: DatasetSpec, frame: pd.DataFrame, hm: HeaderMapping) -> pd.DataFrame:
    """Return a frame with exactly the canonical columns (as text), in spec order."""
    out = pd.DataFrame(index=frame.index)
    inverse = {canonical: original for original, canonical in hm.mapping.items()}
    for f in spec.fields:
        if f.name in inverse:
            out[f.name] = frame[inverse[f.name]].astype(str)
        else:
            out[f.name] = ""
    return out


def save_raw_file(dataset_key: str, import_id: int, filename: str, data: bytes) -> Path:
    folder = config.raw_files_dir() / dataset_key
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d%H%M%S")
    name = safe_filename(filename)
    path = folder / f"import_{import_id:05d}_{stamp}_{name}"
    n = 2
    while path.exists():  # never overwrite an existing preserved file
        path = folder / f"import_{import_id:05d}_{stamp}_{n}_{name}"
        n += 1
    with path.open("xb") as fh:
        fh.write(data)
    return path


def template_csv(spec: DatasetSpec) -> bytes:
    return (",".join(spec.field_names) + "\n").encode("utf-8")
