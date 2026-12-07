# Alerts and recommendations (Phase 5)

ILLUSTRATIVE SYNTHETIC DATA. Thresholds are illustrative, not plant standards.

Alerts are transparent, rule-based suggestions to investigate. Each one records:
- its category and priority;
- the affected record;
- why it fired, with the numbers;
- supporting evidence;
- the rule (and model, if any) that raised it;
- a suggested next step and team;
- its review status.

Nothing here approves or rejects a batch, changes a machine or schedule, changes a lot's
status or places an order. Those decisions stay with the responsible people.

## How checks run

- Batch-level rules look at the last 30 days of production. The shared-lot rule looks back 90 days.
- "Today" is the latest production moment in the data, as on the Operations page.
- Checks run after `scripts/reset_demo.py`, from `scripts/run_alert_checks.py`, and with **Run checks now** on the page.
- **Already open:** a condition that is already an open alert updates that alert's evidence. If it got worse, its priority goes up and the change is recorded in the history.
- **One-off facts** (one batch's result) are raised once and never again after they are closed.
- **Lasting conditions** (a drifting mixer, a material running short) are raised again after closing only when newer data shows they still hold.
- **Never closed automatically.** If the latest check no longer sees a condition, the page says so.
- **Too many similar alerts:** five or more out-of-spec results on one mixer become one group alert (LAB-02), not one alert per batch.
- **Co-used lots:** the shared-lot rule (LAB-03) explains away lots used alongside a bad lot. It takes the strongest lot first, sets aside the failures it accounts for, and only then tests the remaining lots.

## Model rules

ML-ANOM, ML-RISK and ML-HARD use model outputs only while that model is **Active**, which means it passed its evaluation (docs/PREDICTIVE_MODELS.md).
- The alert names the model version.
- ML-HARD runs only when no risk model is active, and only on mixers where the hardness model's test-period range held for at least 80% of results.
- A model estimate is never presented as a measurement.

## Rules

### PROD-01: Process reading outside the operating window

- **Category:** Production. **Type:** deterministic business rule. **Suggested team:** Production.
- **Fires when:** A batch from the last 30 days has a dump temperature, mix time, rotor speed, ram pressure or mixing energy outside the typical operating window in the data specification.
- **Priority:** High if a reading is more than 10% beyond the window, otherwise Medium.
- **Suggested next step:** Check the batch record and the mixer's sensor with the operator. Confirm whether the reading is real before relying on this batch's lab results.

### PROD-02: Mixer running away from its usual level

- **Category:** Production. **Type:** deterministic business rule. **Suggested team:** Maintenance.
- **Fires when:** The median of a mixer's last 50 batches has moved from the median of its previous 180 days by at least 3 °C dump temperature, 20% mix time or 15% energy per kg.
- **Priority:** High if dump temperature moved 5 °C or more, otherwise Medium.
- **Suggested next step:** Inspect the mixer's temperature control (thermocouples, cooling water, rotor wear) and compare with its maintenance plan. Review the lab results of its recent batches.

### PROD-03: Mixer slower than the others

- **Category:** Production. **Type:** deterministic business rule. **Suggested team:** Operations.
- **Fires when:** Over the last 30 days a mixer's typical (median) cycle time is at least 10% longer than the other mixers', with at least 5 batches.
- **Priority:** Medium.
- **Suggested next step:** Look at where the time goes on that mixer (loading, mixing, waiting for the mill or materials) on the Operations page, and check whether it links to a process drift.

### ML-ANOM: Many unusual batches on one mixer

- **Category:** Production. **Type:** model (process_anomaly). **Suggested team:** Maintenance.
- **Fires when:** The anomaly detector flagged at least 10% (and at least 5) of a mixer's last 50 batches. By design it flags about 1% of normal batches.
- **Priority:** High if 25% or more were flagged, otherwise Medium.
- **Suggested next step:** Open the mixer on the Predictions page (Process anomalies) to see which readings are unusual, then check the mixer and its recent maintenance.

### LAB-01: First lab result out of specification

- **Category:** Laboratory. **Type:** deterministic business rule. **Suggested team:** Quality.
- **Fires when:** A batch from the last 30 days has a first lab result outside the specification in force on the test date (and is not part of a repeated pattern, see LAB-02).
- **Priority:** High if a result is beyond its limit by a quarter of the spec width or more, otherwise Medium.
- **Suggested next step:** Review the test with the laboratory (sample, instrument calibration, method) and retest per procedure. Check the batch's mixer and material lots. The batch disposition is a Quality decision.

### LAB-02: Repeated out-of-spec results on one mixer

- **Category:** Laboratory. **Type:** deterministic business rule. **Suggested team:** Quality.
- **Fires when:** At least 5 batches from the same mixer failed the same first test in the last 30 days. These batches are grouped into one alert instead of one each.
- **Priority:** High.
- **Suggested next step:** Treat as one investigation: compare the mixer's process readings and maintenance with the failing results, and involve maintenance. Disposition of each batch stays with Quality.

### LAB-03: Out-of-spec results share a material lot

- **Category:** Laboratory. **Type:** deterministic business rule. **Suggested team:** Quality.
- **Fires when:** In the last 90 days at least 3 batches that used the same lot failed the same first test, on at least 2 mixers, and at least 30% of that lot's tested batches failed it: at least three times the failure rate of batches that did not use the lot.
- **Priority:** High.
- **Suggested next step:** Check the lot's certificate of analysis and incoming inspection, trace every batch that used it, and decide with Quality whether remaining stock should be put on hold. The app does not change a lot's status.

### LAB-04: Lab result with a data-quality warning

- **Category:** Laboratory. **Type:** deterministic business rule. **Suggested team:** Laboratory.
- **Fires when:** A lab result from the last 30 days was loaded with a data-quality warning (for example an unusual unit or value).
- **Priority:** Low.
- **Suggested next step:** Check the result against the instrument record and correct the source file if needed.

### LAB-05: Batch without a lab result

- **Category:** Laboratory. **Type:** deterministic business rule. **Suggested team:** Laboratory.
- **Fires when:** A batch made between 3 and 30 days before the latest production data has no lab result.
- **Priority:** Low.
- **Suggested next step:** Confirm whether the batch was sampled and tested, or record why not.

### ML-RISK: Untested batch with high estimated quality risk

- **Category:** Laboratory. **Type:** model (quality_risk). **Suggested team:** Laboratory.
- **Fires when:** The quality-risk model estimates at least a 20% chance that a batch from the last 30 days without a lab result fails a first test.
- **Priority:** High if 50% or more, otherwise Medium.
- **Suggested next step:** Prioritise testing this batch. The estimate is not a result; the lab test decides.

### ML-HARD: Untested batch with hardness estimate outside spec

- **Category:** Laboratory. **Type:** model (hardness). **Suggested team:** Laboratory.
- **Fires when:** Used only when no quality-risk model is active: the hardness model estimates a first hardness result outside the specification for a batch without a lab result, on a mixer where the model's test-period range held for at least 80% of results.
- **Priority:** Medium.
- **Suggested next step:** Prioritise testing this batch. The estimate is not a result; the lab test decides.

### INV-01: Material running short

- **Category:** Inventory. **Type:** deterministic business rule. **Suggested team:** Inventory.
- **Fires when:** Released, unexpired stock divided by average daily use over the last 30 days gives fewer days of cover than the supplier lead time.
- **Priority:** High if cover is under half the lead time, otherwise Medium.
- **Suggested next step:** Check open purchase orders and expected deliveries with purchasing, and review any stock held in quarantine. Purchasing decides; the app does not order anything.

### INV-02: Stock below reorder point

- **Category:** Inventory. **Type:** deterministic business rule. **Suggested team:** Inventory.
- **Fires when:** Released, unexpired stock of a material is below its reorder point in the material master.
- **Priority:** Medium.
- **Suggested next step:** Confirm a replenishment order exists with purchasing.

### INV-03: Released stock expired or expiring

- **Category:** Inventory. **Type:** deterministic business rule. **Suggested team:** Inventory.
- **Fires when:** A released lot with at least 100 kg on hand is past its expiry date or expires within 30 days.
- **Priority:** Medium if already expired, otherwise Low.
- **Suggested next step:** Use or re-test the lot before it expires, or arrange disposal per procedure if it has.

### EQ-01: Unusual unplanned downtime

- **Category:** Equipment. **Type:** deterministic business rule. **Suggested team:** Maintenance.
- **Fires when:** A machine had at least 8 hours of unplanned downtime in the last 30 days and at least twice its own average for a 30-day period over the previous 180 days.
- **Priority:** High if three times its average or more, otherwise Medium.
- **Suggested next step:** Review the breakdown records and root causes with maintenance and check whether the same failure keeps returning.

### EQ-02: Repeated breakdowns

- **Category:** Equipment. **Type:** deterministic business rule. **Suggested team:** Maintenance.
- **Fires when:** A machine had at least 2 breakdowns or corrective repairs in the last 30 days.
- **Priority:** High if 3 or more, or if they share a failure category, otherwise Medium.
- **Suggested next step:** Look for a common root cause before the next failure, and check whether preventive maintenance is up to date.

### EQ-03: Maintenance or calibration overdue

- **Category:** Equipment. **Type:** deterministic business rule. **Suggested team:** Maintenance.
- **Fires when:** An active machine's next maintenance due date (equipment register) has passed.
- **Priority:** High for a mixer more than 30 days overdue, otherwise Medium; Low for utilities and warehouse equipment.
- **Suggested next step:** Schedule the overdue maintenance or calibration. For a lab instrument, check whether results since the due date need review.

## Review workflow

Statuses: New → Acknowledged → Investigating → Resolved, or Dismissed from any open status. Resolved and Dismissed alerts can be reopened (back to Investigating).

- **Assign to a team** (optionally a person in that team): Management, Operations, Quality.
- **Acknowledge, investigate, resolve:** the assigned team (the suggested team while unassigned), and the roles above.
- **Dismiss or reopen:** the roles above only.
- **Notes:** anyone.
- **Resolving, dismissing and reopening need a note.** The database refuses a closed alert without one.
- **Every action is stored with a history row in the same transaction:** who, when, what changed and the note.

The demo has no real sign-in: the acting user is chosen on the page. Permissions are enforced in `alerts/workflow.py`, not only hidden in the interface.

## On the demo data (seed 42, 20,000 batches)

61 alerts.
- **12 High:**
  - MIX-02 drift (PROD-02), unusual batches (ML-ANOM), repeated hardness failures (LAB-02, 423 batches in one alert), breakdowns (EQ-02) and overdue maintenance (EQ-03);
  - the off-grade lot LOT-25-01848 (LAB-03: 51 of 51 batches failed tensile, against 0.1% of other batches);
  - polychloroprene running short (INV-01: about 7 days of cover);
  - four untested batches with high estimated risk (ML-RISK);
  - one batch with a reading outside the operating window (PROD-01).
- **The rest:** mostly untested batches (LAB-05) and overdue utility maintenance (EQ-03, Low).
