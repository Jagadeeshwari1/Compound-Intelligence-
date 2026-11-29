"""Unit recognition and conversion to the platform's standard units.

Only conversions that are physically exact are performed. An unrecognized unit is never
guessed: callers receive ``None`` and must raise a validation error.
"""
from __future__ import annotations

from typing import Callable

# Standard unit per quantity kind
STANDARD_UNITS = {
    "mass": "kg",
    "temperature": "C",
    "stress": "MPa",
    "time": "min",
    "hardness": "Shore A",
    "percent": "%",
    "mooney": "MU",
    "dimensionless": "-",
}

# alias (lower-case, stripped) -> canonical unit symbol, per kind
_ALIASES: dict[str, dict[str, str]] = {
    "mass": {
        "kg": "kg", "kgs": "kg", "kilogram": "kg", "kilograms": "kg",
        "g": "g", "gram": "g", "grams": "g", "gm": "g",
        "lb": "lb", "lbs": "lb", "pound": "lb", "pounds": "lb",
        "t": "t", "tonne": "t", "tonnes": "t", "mt": "t",
    },
    "temperature": {
        "c": "C", "°c": "C", "degc": "C", "deg c": "C", "celsius": "C",
        "f": "F", "°f": "F", "degf": "F", "deg f": "F", "fahrenheit": "F",
        "k": "K", "kelvin": "K",
    },
    "stress": {
        "mpa": "MPa", "n/mm2": "MPa", "n/mm²": "MPa",
        "psi": "psi", "lbf/in2": "psi",
        "kpa": "kPa",
    },
    "time": {
        "min": "min", "mins": "min", "minute": "min", "minutes": "min",
        "s": "s", "sec": "s", "secs": "s", "second": "s", "seconds": "s",
        "h": "h", "hr": "h", "hrs": "h", "hour": "h", "hours": "h",
    },
    "hardness": {"shore a": "Shore A", "shorea": "Shore A", "sha": "Shore A", "irhd": None},
    "percent": {"%": "%", "percent": "%", "pct": "%"},
    "mooney": {"mu": "MU", "ml(1+4)": "MU", "ml 1+4": "MU", "mooney": "MU"},
    "dimensionless": {"-": "-", "": "-", "g/cm3": "-", "g/cc": "-", "sg": "-", "none": "-"},
}

_TO_STANDARD: dict[str, dict[str, Callable[[float], float]]] = {
    "mass": {"kg": lambda v: v, "g": lambda v: v / 1000.0, "lb": lambda v: v * 0.45359237,
             "t": lambda v: v * 1000.0},
    "temperature": {"C": lambda v: v, "F": lambda v: (v - 32.0) * 5.0 / 9.0,
                    "K": lambda v: v - 273.15},
    "stress": {"MPa": lambda v: v, "psi": lambda v: v * 0.006894757, "kPa": lambda v: v / 1000.0},
    "time": {"min": lambda v: v, "s": lambda v: v / 60.0, "h": lambda v: v * 60.0},
    "hardness": {"Shore A": lambda v: v},
    "percent": {"%": lambda v: v},
    "mooney": {"MU": lambda v: v},
    "dimensionless": {"-": lambda v: v},
}


def recognize_unit(kind: str, raw_unit: str | None) -> str | None:
    """Return the canonical unit symbol for ``raw_unit`` or ``None`` if unrecognized."""
    if raw_unit is None:
        return None
    key = str(raw_unit).strip().lower()
    return _ALIASES.get(kind, {}).get(key)


def to_standard(kind: str, value: float, canonical_unit: str) -> float:
    """Convert ``value`` expressed in ``canonical_unit`` into the standard unit for ``kind``."""
    converter = _TO_STANDARD[kind][canonical_unit]
    return round(converter(value), 4)


def standard_unit(kind: str) -> str:
    return STANDARD_UNITS[kind]


def accepted_units(kind: str) -> list[str]:
    return sorted({u for u in _ALIASES.get(kind, {}).values() if u})


_DISPLAY = {"C": "°C", "F": "°F", "K": "K", "-": ""}


def display(unit: str | None) -> str:
    """Human-friendly unit label (e.g. 'C' -> '°C')."""
    if unit is None:
        return ""
    return _DISPLAY.get(unit, unit)
