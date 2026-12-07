# Application overview

Compound Intelligence is a decision-support application for a **fictional** rubber
compounding manufacturer. It is an independent prototype, not affiliated with or connected to
TCM's systems, and every figure in it is synthetic.

## The problem it addresses

In a compounding plant, production, laboratory, inventory, maintenance and formulation
records live in different systems and spreadsheets. Answering "why did hardness drift last
week?" means collecting and reconciling files by hand. The app:

1. takes the data in through checked CSV uploads (or the ready-made demo);
2. validates, cleans and links it by batch, order, lot and machine IDs;
3. shows each role the view it needs;
4. raises explainable alerts and suggests what to investigate;
5. leaves every decision to a person.

## Who it is for

| Role | Where they start |
|---|---|
| Plant / operations manager | Executive overview, Operations |
| Production supervisor | Operations (mixers, shifts, orders) |
| Quality manager, lab technician | Alerts (laboratory), Predictions, Data Validation |
| Maintenance | Alerts (equipment), Operations → Downtime, Process anomalies |
| Inventory planner | Executive overview → Inventory, Alerts (inventory) |
| R&D engineer | Predictions (hardness, model details), Data Integration (batch lookup) |
| Data analyst | Data pages, model details, audit trail |

## Pages

The sidebar has two groups: **Decisions** (Executive overview, Operations, Predictions,
Alerts, KPI definitions) and **Data & setup** (Home and the data pages). The global
**period** and **compound** filters appear on the pages that use them and carry across pages
and into the executive report.

### Executive overview
Built to be read in 30 seconds:
1. a headline such as "6 of 7 areas need action";
2. a short "needs attention first" list;
3. seven tiles (production, quality, efficiency, inventory, equipment, predictive, alerts),
   each with a status (act now / watch / on track), its main figure and one sentence.

**Details** on a tile opens the KPI cards and the records behind them (downloadable as CSV);
quality and inventory jump to Alerts already filtered. Below: trends, the **executive Excel
report** (summary, attention list, records per area, KPI definitions) and a KPI summary CSV.

### Operations
KPI cards with status, change against the previous period and a "?" definition; up to ten
plain-English statements built only from calculated figures; plan vs actual; output by shift;
mixer comparison (slow mixers highlighted); cycle time; downtime and overdue maintenance; order
delivery state. Every chart has its table and every table downloads as CSV.

### Predictions
| Tab | What it does |
|---|---|
| Hardness | Pick a batch or type in recipe and process values: estimated first hardness, 90% range, actual lab result, spec in force, warnings for unknown, missing or out-of-range inputs. Manual estimates are logged. |
| Quality risk | Chance a batch fails a first lab test, shown only because the model passed a documented evidence gate; untested batches ranked by risk. |
| Process anomalies | Each mixer compared with its own reference period: drift messages, a timeline of flagged batches and the reason for each flag. |
| Model details | Version, training window, file fingerprints, baseline vs advanced comparison, accuracy per mixer, feature importance (association, not cause), excluded inputs, limitations, history. |

Estimates are never presented as guaranteed outcomes or approvals; the lab result decides.
Details: [PREDICTIVE_MODELS.md](PREDICTIVE_MODELS.md).

### Alerts
Seventeen rules (fourteen deterministic, three that use a model only while it is Active)
across production, laboratory, inventory and equipment. Each alert shows category, priority,
affected record, why it was raised with numbers, evidence, the rule and model, a suggested
next step and team, and review status, with batch / machine / lot context underneath.

The demo has no real sign-in; pick who is acting at the top of the page. Management,
Operations and Quality can assign, dismiss and reopen; the responsible team moves alerts
through Acknowledged → Investigating → Resolved; anyone can add notes. Resolving or dismissing
needs a note, and every change is kept in the history. Details: [ALERTS.md](ALERTS.md).

### KPI definitions
Every KPI's meaning, formula, status rule and scope, from the single registry
(`core/kpi_definitions.py`) used by the cards, tiles and reports.

### Data pages
| Page | Purpose |
|---|---|
| Home | What the app does, quick start, sample-data loader |
| Data Sources | The twelve datasets: descriptions, counts, required columns, templates |
| Data Upload | Choose a dataset, upload a CSV, see the column check and preview, process it |
| Data Validation | Per import: errors / warnings / info, issue list, every record's status, Excel / CSV reports |
| Data Cleaning | Change log, records held for review with a review form, clean data browser |
| Data Integration | Relationship health, one row per batch, lab results with batch details, material trace, batch lookup |
| Data Loading Status | Uploaded / processed / valid / flagged / held per dataset, import history |
| Audit Trail & Admin | Every operation with who and when; guarded reset; **Restore the demo data** |

## What happens to an uploaded file
1. **File checks:** `.csv` only, ≤ 50 MB, not binary, readable encoding, no repeated or ragged
   columns.
2. **Duplicate check:** an identical file (SHA-256) already imported is blocked unless the
   user chooses to import again.
3. **Preservation:** the original file and every raw row are kept unchanged.
4. **Column mapping:** headers such as `Batch ID` are recognized as `batch_id` (logged).
5. **Validation:** missing values, types, dates, ranges, categories, business-key
   uniqueness, cross-references; each issue is an error, warning or info.
6. **Cleaning:** standardization on a copy; every change is logged.
7. **Load:** records with errors go to quarantine; warnings are loaded and flagged; clean data
   is never overwritten.
8. **Integration:** linked tables are rebuilt.

Steps 3–7 run in one database transaction: a failure leaves nothing half-loaded.

## How the figures stay consistent
- **One KPI registry**, one function per figure, shared by Operations, the Executive overview
  and the reports.
- Quality, inventory, equipment and alert figures use the same rules as the alerts.
- **Two scopes:** period figures follow the filters and are compared with the previous period
  of the same length; inventory, overdue maintenance and open alerts describe the situation now.
- Missing weights or times are left out and counted, never estimated.
