"""The alert rule book: every rule, its threshold, the team it suggests and its next step.

Rules are deterministic business rules on the clean data. Three rules use model outputs;
they only run when that model is Active, which means it passed its evaluation (see
docs/PREDICTIVE_MODELS.md), and they say which model and version raised the alert.

All thresholds are ILLUSTRATIVE and live here so they can be read on the Alerts page and
changed in one place. No rule decides anything: each suggests what a person should check.
Nothing here approves or rejects a batch, changes a machine, a schedule or a lot status, or
places an order.
"""
from __future__ import annotations

from dataclasses import dataclass, field

PRODUCTION, LABORATORY, INVENTORY, EQUIPMENT = "Production", "Laboratory", "Inventory", \
    "Equipment"
HIGH, MEDIUM, LOW = "High", "Medium", "Low"
PRIORITY_ORDER = {HIGH: 0, MEDIUM: 1, LOW: 2}

SCAN_DAYS = 30            # batch-level rules look at batches from the last 30 days
LOT_LOOKBACK_DAYS = 90    # shared-lot rule looks further back: lots are used for months


@dataclass(frozen=True)
class Rule:
    rule_id: str
    name: str
    category: str
    team: str                        # suggested team; a person decides who is assigned
    condition: str                   # when it fires, in plain words with the thresholds
    priority_rule: str
    next_step: str
    source: str = "Rule"             # "Rule" or "Model"
    model_target: str | None = None  # for model rules: which model must be Active
    persistent: bool = False         # a condition that can last (re-raised only on new data)
    thresholds: dict = field(default_factory=dict)


RULES: tuple[Rule, ...] = (
    # ------------------------------------------------------------------ production
    Rule("PROD-01", "Process reading outside the operating window", PRODUCTION, "Production",
         "A batch from the last 30 days has a dump temperature, mix time, rotor speed, ram "
         "pressure or mixing energy outside the typical operating window in the data "
         "specification.",
         "High if a reading is more than 10% beyond the window, otherwise Medium.",
         "Check the batch record and the mixer's sensor with the operator. Confirm whether the "
         "reading is real before relying on this batch's lab results."),
    Rule("PROD-02", "Mixer running away from its usual level", PRODUCTION, "Maintenance",
         "The median of a mixer's last 50 batches has moved from the median of its previous "
         "180 days by at least 3 °C dump temperature, 20% mix time or 15% energy per kg.",
         "High if dump temperature moved 5 °C or more, otherwise Medium.",
         "Inspect the mixer's temperature control (thermocouples, cooling water, rotor wear) "
         "and compare with its maintenance plan. Review the lab results of its recent batches.",
         persistent=True,
         thresholds={"recent_batches": 50, "baseline_days": 180, "temp_watch_c": 3.0,
                     "temp_act_c": 5.0, "mix_time_pct": 20.0, "energy_pct": 15.0}),
    Rule("PROD-03", "Mixer slower than the others", PRODUCTION, "Operations",
         "Over the last 30 days a mixer's typical (median) cycle time is at least 10% longer "
         "than the other mixers', with at least 5 batches.",
         "Medium.",
         "Look at where the time goes on that mixer (loading, mixing, waiting for the mill or "
         "materials) on the Operations page, and check whether it links to a process drift.",
         persistent=True),
    Rule("ML-ANOM", "Many unusual batches on one mixer", PRODUCTION, "Maintenance",
         "The anomaly detector flagged at least 10% (and at least 5) of a mixer's last 50 "
         "batches. By design it flags about 1% of normal batches.",
         "High if 25% or more were flagged, otherwise Medium.",
         "Open the mixer on the Predictions page (Process anomalies) to see which readings are "
         "unusual, then check the mixer and its recent maintenance.",
         source="Model", model_target="process_anomaly", persistent=True,
         thresholds={"recent_batches": 50, "share": 0.10, "min_count": 5, "high_share": 0.25}),
    # ------------------------------------------------------------------ laboratory
    Rule("LAB-01", "First lab result out of specification", LABORATORY, "Quality",
         "A batch from the last 30 days has a first lab result outside the specification in "
         "force on the test date (and is not part of a repeated pattern, see LAB-02).",
         "High if a result is beyond its limit by a quarter of the spec width or more, "
         "otherwise Medium.",
         "Review the test with the laboratory (sample, instrument calibration, method) and "
         "retest per procedure. Check the batch's mixer and material lots. The batch "
         "disposition is a Quality decision."),
    Rule("LAB-02", "Repeated out-of-spec results on one mixer", LABORATORY, "Quality",
         "At least 5 batches from the same mixer failed the same first test in the last 30 "
         "days. These batches are grouped into one alert instead of one each.",
         "High.",
         "Treat as one investigation: compare the mixer's process readings and maintenance "
         "with the failing results, and involve maintenance. Disposition of each batch stays "
         "with Quality.",
         persistent=True, thresholds={"min_batches": 5}),
    Rule("LAB-03", "Out-of-spec results share a material lot", LABORATORY, "Quality",
         "In the last 90 days at least 3 batches that used the same lot failed the same first "
         "test, on at least 2 mixers, and at least 30% of that lot's tested batches failed it: "
         "at least three times the failure rate of batches that did not use the lot.",
         "High.",
         "Check the lot's certificate of analysis and incoming inspection, trace every batch "
         "that used it, and decide with Quality whether remaining stock should be put on hold. "
         "The app does not change a lot's status.",
         persistent=True,
         thresholds={"min_batches": 3, "min_mixers": 2, "min_failure_share": 0.30,
                     "min_lift": 3.0}),
    Rule("LAB-04", "Lab result with a data-quality warning", LABORATORY, "Laboratory",
         "A lab result from the last 30 days was loaded with a data-quality warning (for "
         "example an unusual unit or value).",
         "Low.",
         "Check the result against the instrument record and correct the source file if "
         "needed."),
    Rule("LAB-05", "Batch without a lab result", LABORATORY, "Laboratory",
         "A batch made between 3 and 30 days before the latest production data has no lab "
         "result.",
         "Low.",
         "Confirm whether the batch was sampled and tested, or record why not.",
         thresholds={"min_age_days": 3}),
    Rule("ML-RISK", "Untested batch with high estimated quality risk", LABORATORY, "Laboratory",
         "The quality-risk model estimates at least a 20% chance that a batch from the last "
         "30 days without a lab result fails a first test.",
         "High if 50% or more, otherwise Medium.",
         "Prioritise testing this batch. The estimate is not a result; the lab test decides.",
         source="Model", model_target="quality_risk",
         thresholds={"medium": 0.20, "high": 0.50}),
    Rule("ML-HARD", "Untested batch with hardness estimate outside spec", LABORATORY,
         "Laboratory",
         "Used only when no quality-risk model is active: the hardness model estimates a "
         "first hardness result outside the specification for a batch without a lab result, "
         "on a mixer where the model's test-period range held for at least 80% of results.",
         "Medium.",
         "Prioritise testing this batch. The estimate is not a result; the lab test decides.",
         source="Model", model_target="hardness", thresholds={"min_coverage": 0.80}),
    # ------------------------------------------------------------------ inventory
    Rule("INV-01", "Material running short", INVENTORY, "Inventory",
         "Released, unexpired stock divided by average daily use over the last 30 days gives "
         "fewer days of cover than the supplier lead time.",
         "High if cover is under half the lead time, otherwise Medium.",
         "Check open purchase orders and expected deliveries with purchasing, and review any "
         "stock held in quarantine. Purchasing decides; the app does not order anything.",
         persistent=True),
    Rule("INV-02", "Stock below reorder point", INVENTORY, "Inventory",
         "Released, unexpired stock of a material is below its reorder point in the material "
         "master.",
         "Medium.",
         "Confirm a replenishment order exists with purchasing.",
         persistent=True),
    Rule("INV-03", "Released stock expired or expiring", INVENTORY, "Inventory",
         "A released lot with at least 100 kg on hand is past its expiry date or expires "
         "within 30 days.",
         "Medium if already expired, otherwise Low.",
         "Use or re-test the lot before it expires, or arrange disposal per procedure if it "
         "has.",
         thresholds={"min_kg": 100, "warn_days": 30}),
    # ------------------------------------------------------------------ equipment
    Rule("EQ-01", "Unusual unplanned downtime", EQUIPMENT, "Maintenance",
         "A machine had at least 8 hours of unplanned downtime in the last 30 days and at "
         "least twice its own average for a 30-day period over the previous 180 days.",
         "High if three times its average or more, otherwise Medium.",
         "Review the breakdown records and root causes with maintenance and check whether the "
         "same failure keeps returning.",
         persistent=True, thresholds={"min_hours": 8.0, "factor": 2.0, "high_factor": 3.0}),
    Rule("EQ-02", "Repeated breakdowns", EQUIPMENT, "Maintenance",
         "A machine had at least 2 breakdowns or corrective repairs in the last 30 days.",
         "High if 3 or more, or if they share a failure category, otherwise Medium.",
         "Look for a common root cause before the next failure, and check whether preventive "
         "maintenance is up to date.",
         persistent=True, thresholds={"min_events": 2, "high_events": 3}),
    Rule("EQ-03", "Maintenance or calibration overdue", EQUIPMENT, "Maintenance",
         "An active machine's next maintenance due date (equipment register) has passed.",
         "High for a mixer more than 30 days overdue, otherwise Medium; Low for utilities and "
         "warehouse equipment.",
         "Schedule the overdue maintenance or calibration. For a lab instrument, check whether "
         "results since the due date need review.",
         persistent=True, thresholds={"high_days": 30}),
)

RULES_BY_ID = {r.rule_id: r for r in RULES}
