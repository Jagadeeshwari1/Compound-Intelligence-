"""Safe, side-effect-free parsers shared by validation and cleaning."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime

# Text values treated as "no value recorded"
NULL_TOKENS = {"", "na", "n/a", "null", "none", "nan", "-", "--", "?", "missing", "#n/a"}

# (strptime format, label, is_standard)
_DATE_FORMATS = [
    ("%Y-%m-%d", "ISO date", True),
    ("%Y-%m-%d %H:%M:%S", "ISO date-time", True),
    ("%Y-%m-%d %H:%M", "ISO date-time", True),
    ("%Y-%m-%dT%H:%M:%S", "ISO date-time", True),
    ("%Y-%m-%dT%H:%M", "ISO date-time", True),
    ("%m/%d/%Y", "US date (MM/DD/YYYY)", False),
    ("%m/%d/%Y %H:%M", "US date-time (MM/DD/YYYY)", False),
    ("%m/%d/%Y %H:%M:%S", "US date-time (MM/DD/YYYY)", False),
    ("%d-%b-%Y", "DD-Mon-YYYY", False),
    ("%d-%b-%Y %H:%M", "DD-Mon-YYYY", False),
    ("%Y/%m/%d", "YYYY/MM/DD", False),
    ("%Y/%m/%d %H:%M", "YYYY/MM/DD", False),
]

_NUMBER_CLEAN = re.compile(r"^[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?$")


def is_missing(value) -> bool:
    if value is None:
        return True
    try:
        if value != value:  # NaN
            return True
    except Exception:  # pragma: no cover - defensive
        pass
    return str(value).strip().lower() in NULL_TOKENS


def clean_text(value) -> str | None:
    """Trim whitespace and collapse internal runs of spaces. Returns None for missing."""
    if is_missing(value):
        return None
    return re.sub(r"\s+", " ", str(value).strip())


@dataclass(frozen=True)
class NumberParse:
    ok: bool
    value: float | None


def parse_number(value) -> NumberParse:
    """Parse a numeric text value. Thousands separators (``1,250``) are accepted."""
    text = clean_text(value)
    if text is None:
        return NumberParse(True, None)
    candidate = text.replace(",", "")
    if _NUMBER_CLEAN.match(candidate):
        return NumberParse(True, float(candidate))
    return NumberParse(False, None)


@dataclass(frozen=True)
class DateParse:
    ok: bool
    value: datetime | None
    format_label: str | None
    is_standard: bool


def parse_datetime(value) -> DateParse:
    """Parse a date or date-time using the explicit list of accepted formats only."""
    text = clean_text(value)
    if text is None:
        return DateParse(True, None, None, True)
    for fmt, label, standard in _DATE_FORMATS:
        try:
            parsed = datetime.strptime(text, fmt)
        except ValueError:
            continue
        if parsed.year < 1900 or parsed.year > 2100:
            return DateParse(False, None, None, False)
        return DateParse(True, parsed, label, standard)
    return DateParse(False, None, None, False)


def format_date(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d")


def format_datetime(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def normalize_category(value, allowed: list[str]) -> str | None:
    """Case/whitespace-insensitive match against an allowed list; returns the canonical spelling."""
    text = clean_text(value)
    if text is None:
        return None
    lookup = {a.lower(): a for a in allowed}
    return lookup.get(text.lower())
