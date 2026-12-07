"""The filter set shared by every dashboard, and how it applies to each kind of record.

An empty selection means "all". Dates are inclusive and refer to the day a batch started,
the day an order is due, or the day a maintenance event started.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, timedelta

import pandas as pd


@dataclass(frozen=True)
class Filters:
    start: date | None = None
    end: date | None = None
    machines: tuple[str, ...] = ()
    compounds: tuple[str, ...] = ()
    shifts: tuple[str, ...] = ()
    statuses: tuple[str, ...] = ()

    # ---------------------------------------------------------------- period
    @property
    def days(self) -> int | None:
        if self.start is None or self.end is None:
            return None
        return (self.end - self.start).days + 1

    def previous_period(self) -> Filters | None:
        """The same filters for the period of equal length just before this one."""
        if self.days is None:
            return None
        end = self.start - timedelta(days=1)
        return replace(self, start=end - timedelta(days=self.days - 1), end=end)

    @property
    def splits_plan(self) -> bool:
        """True when a filter cannot be applied to orders (plans are per order, not per
        machine, shift or batch status)."""
        return bool(self.machines or self.shifts or self.statuses)

    # ---------------------------------------------------------------- application
    def _in_period(self, when: pd.Series) -> pd.Series:
        day = pd.to_datetime(when, errors="coerce").dt.normalize()
        mask = pd.Series(True, index=when.index)
        if self.start is not None:
            mask &= day >= pd.Timestamp(self.start)
        if self.end is not None:
            mask &= day <= pd.Timestamp(self.end)
        return mask & day.notna() if (self.start or self.end) else mask

    def batches(self, df: pd.DataFrame) -> pd.DataFrame:
        if df.empty:
            return df
        mask = self._in_period(df["start_time"])
        if self.machines:
            mask &= df["machine_id"].isin(self.machines)
        if self.compounds:
            mask &= df["compound_code"].isin(self.compounds)
        if self.shifts:
            mask &= df["shift"].isin(self.shifts)
        if self.statuses:
            mask &= df["batch_status"].isin(self.statuses)
        return df[mask]

    def orders(self, df: pd.DataFrame, by: str = "due_date") -> pd.DataFrame:
        """Orders due in the period for the selected compounds. Machine, shift and status
        filters do not apply to orders."""
        if df.empty:
            return df
        mask = self._in_period(df[by])
        if self.compounds:
            mask &= df["compound_code"].isin(self.compounds)
        return df[mask]

    def events(self, df: pd.DataFrame) -> pd.DataFrame:
        if df.empty:
            return df
        mask = self._in_period(df["start_time"])
        if self.machines:
            mask &= df["machine_id"].isin(self.machines)
        return df[mask]

    # ---------------------------------------------------------------- display
    def describe(self) -> str:
        parts = []
        if self.start and self.end:
            parts.append(f"{self.start:%d %b %Y} to {self.end:%d %b %Y}")
        for label, values in (("mixers", self.machines), ("compounds", self.compounds),
                              ("shifts", self.shifts), ("statuses", self.statuses)):
            if values:
                parts.append(f"{label}: {', '.join(values)}")
        return "; ".join(parts) if parts else "all data"
