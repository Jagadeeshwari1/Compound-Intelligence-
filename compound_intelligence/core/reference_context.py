"""Snapshot of what is already loaded in the clean tables, used for cross-dataset checks.

Lives in ``core`` because both the database layer (which builds it) and the validation
layer (which reads it) need it, and neither should import the other.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class ReferenceContext:
    """What is already loaded in the clean tables (used for cross-dataset checks)."""

    keys: dict[str, set[str]] = field(default_factory=dict)
    formulations: dict[str, dict] = field(default_factory=dict)
    orders: dict[str, dict] = field(default_factory=dict)
    batches: dict[str, dict] = field(default_factory=dict)
    lots: dict[str, dict] = field(default_factory=dict)
    materials: dict[str, dict] = field(default_factory=dict)
    equipment: dict[str, dict] = field(default_factory=dict)
    # dataset -> {natural-key tuple -> primary key} for DatasetSpec.unique_together
    natural_keys: dict[str, dict[tuple, str]] = field(default_factory=dict)
    quarantined_keys: dict[str, set[str]] = field(default_factory=dict)
    now: datetime = field(default_factory=datetime.now)

    def has(self, dataset: str, key: str) -> bool:
        return key in self.keys.get(dataset, set())
