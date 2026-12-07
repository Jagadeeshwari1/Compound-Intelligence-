"""KPI registry: what each number means, how it is calculated and when it needs attention.

The dashboard cards, their "What does this mean?" text, the status colours and the tests all
read from here, so a definition is written once. Thresholds are ILLUSTRATIVE.

Status modes:
* ``target`` - the value itself is judged: ``watch`` and ``act`` are limits in the KPI's unit.
* ``change`` - the change against the previous period of the same length is judged:
  ``watch`` and ``act`` are percentage changes in the bad direction.
"""
from __future__ import annotations

from dataclasses import dataclass

ON_TRACK, WATCH, ACT, NO_DATA = "On track", "Watch", "Act now", "No data"


@dataclass(frozen=True)
class KpiDefinition:
    key: str
    label: str
    unit: str
    definition: str          # plain English, shown to users
    formula: str             # how it is calculated, shown to users
    good_direction: str      # "up" or "down"
    mode: str                # "target" or "change"
    watch: float
    act: float

    def status(self, value: float | None, previous: float | None = None) -> str:
        if value is None:
            return NO_DATA
        if self.mode == "target":
            if self.good_direction == "up":
                return ACT if value < self.act else WATCH if value < self.watch else ON_TRACK
            return ACT if value > self.act else WATCH if value > self.watch else ON_TRACK
        if previous is None or previous == 0:
            return ON_TRACK
        change = (value - previous) / abs(previous) * 100
        worse = -change if self.good_direction == "up" else change
        return ACT if worse >= self.act else WATCH if worse >= self.watch else ON_TRACK


KPIS: dict[str, KpiDefinition] = {k.key: k for k in (
    KpiDefinition(
        "good_output", "Good output", "kg",
        "How much compound was made in batches that passed (status Completed).",
        "Sum of batch weight for Completed batches started in the period.",
        "up", "change", watch=5, act=15),
    KpiDefinition(
        "batches_completed", "Batches completed", "batches",
        "Number of batches finished with status Completed.",
        "Count of Completed batches started in the period.",
        "up", "change", watch=5, act=15),
    KpiDefinition(
        "plan_attainment", "Plan attainment", "%",
        "Good output compared with the quantity of orders due in the same period.",
        "Good output ÷ ordered quantity of orders due in the period (cancelled orders "
        "excluded) × 100.",
        "up", "target", watch=95, act=85),
    KpiDefinition(
        "on_time_rate", "On-time orders", "%",
        "Share of orders due in the period that were delivered by their due date. An order "
        "that is past due and still unfinished counts as late.",
        "Orders delivered on time ÷ (orders delivered + unfinished orders already past due), "
        "for orders due in the period, × 100.",
        "up", "target", watch=95, act=85),
    KpiDefinition(
        "avg_cycle_min", "Average cycle time", "min",
        "Average time a batch occupies the mixer, from start to end.",
        "Mean of (end time − start time) for batches with both times recorded.",
        "down", "change", watch=5, act=10),
    KpiDefinition(
        "rework_scrap_rate", "Rework and scrap", "%",
        "Share of batches that had to be reworked or were scrapped.",
        "(Rework + Scrapped batches) ÷ all batches started in the period × 100.",
        "down", "target", watch=3, act=6),
    KpiDefinition(
        "downtime_hours", "Machine downtime", "h",
        "Hours the selected mixers were unavailable because of maintenance or breakdowns.",
        "Sum of downtime hours of maintenance events that started in the period.",
        "down", "change", watch=25, act=50),
    KpiDefinition(
        "availability", "Machine availability", "%",
        "Share of planned production time the selected mixers were not down for "
        "maintenance or breakdowns.",
        "(1 − downtime hours ÷ planned hours) × 100. Planned hours: Monday 06:00 to "
        "Saturday 06:00, three shifts, for each mixer.",
        "up", "target", watch=98, act=95),
    KpiDefinition(
        "utilization", "Mixer utilization", "%",
        "Share of available planned time the mixers were actually running batches.",
        "Sum of batch cycle times ÷ (planned hours − downtime hours) × 100.",
        "up", "target", watch=0, act=0),   # informative only: no status in the MVP
)}
