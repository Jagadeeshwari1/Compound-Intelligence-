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
    # ---------------------------------------------------------------- quality
    KpiDefinition(
        "first_pass_yield", "First-pass yield", "%",
        "Share of tested batches whose first lab results were all within specification.",
        "Batches with every first result in spec ÷ batches with at least one first result "
        "judged against a spec, for batches started in the period, × 100. Retests are not "
        "counted (same rule as the laboratory alerts).",
        "up", "target", watch=97, act=93),
    KpiDefinition(
        "oos_batches", "Out-of-spec batches", "batches",
        "Batches with at least one first lab result outside specification.",
        "Count of batches started in the period with a first result outside the spec in "
        "force on the test date.",
        "down", "change", watch=10, act=25),
    KpiDefinition(
        "lab_coverage", "Batches tested", "%",
        "Share of batches that have at least one lab result.",
        "Batches with a lab result ÷ batches started in the period × 100 (batches from the "
        "last 3 days are left out: their results may still be on the way).",
        "up", "target", watch=98, act=95),
    # ---------------------------------------------------------------- inventory
    KpiDefinition(
        "materials_short", "Materials short", "materials",
        "Materials whose usable stock covers fewer days than the supplier lead time.",
        "Count of materials where released, unexpired stock ÷ average daily use over the "
        "last 30 days < lead time (same rule as alert INV-01). Stock as at the latest data.",
        "down", "target", watch=0, act=2),
    KpiDefinition(
        "materials_critical", "Materials critical", "materials",
        "Materials with less than half their lead time of stock left.",
        "Count of materials where days of cover < half the supplier lead time.",
        "down", "target", watch=0, act=0),
    KpiDefinition(
        "expired_stock_kg", "Expired stock on hand", "kg",
        "Released stock that is past its expiry date.",
        "Sum of on-hand quantity of released lots whose expiry date has passed, as at the "
        "latest data.",
        "down", "target", watch=0, act=1000),
    # ---------------------------------------------------------------- equipment
    KpiDefinition(
        "unplanned_events", "Breakdowns and repairs", "events",
        "Unplanned maintenance events (breakdowns and corrective repairs) on any equipment.",
        "Count of Breakdown and Corrective events that started in the period.",
        "down", "change", watch=25, act=50),
    KpiDefinition(
        "maintenance_overdue", "Maintenance overdue", "machines",
        "Active production and laboratory equipment past its maintenance or calibration "
        "due date.",
        "Count of active machines in the Mixing, Finishing or Laboratory areas whose next "
        "maintenance due date is before the latest data (same rule as alert EQ-03).",
        "down", "target", watch=0, act=2),
    # ---------------------------------------------------------------- predictive
    KpiDefinition(
        "anomaly_share", "Unusual mixer batches", "%",
        "Share of batches the anomaly detector flagged as unusual for their mixer. About 1% "
        "of normal batches are flagged by design.",
        "Batches flagged by the active anomaly model ÷ batches scored, started in the "
        "period, × 100.",
        "down", "target", watch=2, act=5),
    KpiDefinition(
        "hardness_off_estimate", "Hardness off the estimate", "%",
        "Share of tested batches whose actual hardness fell outside the model's expected "
        "range. About 10% is expected when the process behaves as in training.",
        "Batches with first hardness result outside the active hardness model's 90% range "
        "÷ batches with a hardness result, started in the period, × 100.",
        "down", "target", watch=15, act=30),
    KpiDefinition(
        "high_risk_untested", "High-risk batches not tested", "batches",
        "Batches without a lab result that the quality-risk model rates at 20% or more.",
        "Count of untested batches started in the period with estimated risk ≥ 20% from "
        "the active quality-risk model (same rule as alert ML-RISK).",
        "down", "target", watch=0, act=5),
    # ---------------------------------------------------------------- alerts
    KpiDefinition(
        "open_alerts", "Open alerts", "alerts",
        "Alerts that are new, acknowledged or under investigation.",
        "Count of alerts with status New, Acknowledged or Investigating, now.",
        "down", "target", watch=0, act=0),   # informative: status comes from the next two
    KpiDefinition(
        "high_open_alerts", "High-priority open alerts", "alerts",
        "Open alerts with High priority.",
        "Count of open alerts with priority High, now.",
        "down", "target", watch=0, act=3),
    KpiDefinition(
        "unassigned_alerts", "Open alerts not assigned", "alerts",
        "Open alerts that no team has taken on yet.",
        "Count of open alerts with no assigned team, now.",
        "down", "target", watch=5, act=15),
)}

# Which KPIs belong to which area of the business (Executive Overview and KPI definitions).
KPI_AREAS: dict[str, list[str]] = {
    "Production": ["good_output", "batches_completed", "plan_attainment", "on_time_rate"],
    "Quality": ["first_pass_yield", "oos_batches", "rework_scrap_rate", "lab_coverage"],
    "Efficiency": ["availability", "utilization", "avg_cycle_min"],
    "Inventory": ["materials_short", "materials_critical", "expired_stock_kg"],
    "Equipment": ["downtime_hours", "unplanned_events", "maintenance_overdue"],
    "Predictive": ["anomaly_share", "hardness_off_estimate", "high_risk_untested"],
    "Alerts": ["open_alerts", "high_open_alerts", "unassigned_alerts"],
}
INFORMATIVE = {"utilization", "open_alerts"}   # shown without an on-track / act status
SNAPSHOT = {"materials_short", "materials_critical", "expired_stock_kg", "maintenance_overdue",
            "open_alerts", "high_open_alerts", "unassigned_alerts"}   # "now", not the period
