# Compound Intelligence

A manufacturing intelligence and decision-support application for a **fictional** rubber
compounding manufacturer, built in Python (Streamlit, pandas, SQLAlchemy/SQLite, Plotly,
scikit-learn, pytest).

**Build status:** all seven phases are done:
1. data foundation;
2. Operations dashboard;
3. realistic plant volume;
4. predictive models;
5. alerts;
6. Executive overview and integration;
7. quality assurance.

See [`docs/QA_REPORT.md`](docs/QA_REPORT.md) for the last review and
[`docs/DEMO_GUIDE.md`](docs/DEMO_GUIDE.md) for presenting it.

> **Prototype with synthetic data.** Every batch, measurement, specification, KPI, alert and
> prediction is invented by a data generator for demonstration. None of it is real TCM data,
> an approved rubber specification or a basis for real decisions. The app says so at the top
> of every page and in every report.
>
> **Decision support only.** The application never approves or rejects batches, changes machine
> settings, schedules or purchasing. It flags records for review by an authorized person.

Design documents:
- [`docs/DESIGN.md`](docs/DESIGN.md): Phase 1 data foundation (layers, data-quality rules)
- [`docs/DATA_DICTIONARY.md`](docs/DATA_DICTIONARY.md): every field of every dataset,
  generated from the code
- [`data/sample/PLANTED_SCENARIOS.md`](data/sample/PLANTED_SCENARIOS.md): what the sample data
  contains on purpose
- The architecture blueprint and screen designs are kept in the project's Claude docs.

---

## 1. Installation

Requires Python 3.11 or newer.

```bash
cd compound_intelligence
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python scripts/reset_demo.py       # build the full demo database (about 2–2.5 minutes)
```

`reset_demo.py` generates about 130,000 rows (about 20,000 batches) so the four mixers are as
busy as in a real plant. For a quick start use `python scripts/reset_demo.py --scale 1`
(about 1,000 batches, about 10 s): every page works, but the mixers look almost idle.

## 2. Run the application

```bash
streamlit run app.py
```

Open the address shown (normally http://localhost:8501). If you skipped `reset_demo.py`, click
**Load illustrative sample data** on the **Home** page, or upload your own files on
**Data Upload**.

The database and preserved original files are created in `storage/` (override with the
`CI_STORAGE_DIR` environment variable).

## 3. Other commands

```bash
python scripts/reset_demo.py                      # rebuild the full demo (seed 42, scale 20)
python scripts/reset_demo.py --scale 1            # the small Phase 1 sample (about 10 s)
python scripts/reset_demo.py --seed 7             # a different but equivalent dataset
python scripts/generate_sample_data.py            # only regenerate data/sample/*.csv
python scripts/load_sample_data.py --reset        # only reload the sample files
python scripts/train_models.py                    # retrain the predictive models (~15 s)
python scripts/run_alert_checks.py                # run every alert rule (~10 s)
python scripts/check_demo.py                      # is the demo ready? (PASS / FAIL per check)
python scripts/reset_demo.py --no-train           # rebuild without training the models
python scripts/generate_data_dictionary.py        # refresh docs/DATA_DICTIONARY.md
python -m pytest                                  # run the automated tests
python -m pytest --cov                            # with coverage (UI excluded)
ruff check .                                      # lint
```

---

## 4. Using the application

| Sidebar section | What it is for |
|---|---|
| **Executive overview** | One page for managers: a headline, what needs attention first, a status tile per area (production, quality, efficiency, inventory, equipment, predictive, alerts), the records behind every number, trends and a downloadable Excel report (see below) |
| **KPI definitions** | Every KPI's meaning, formula, status rule and scope, from the same registry the cards and reports use |
| **Home** | What the app does, links to each part, quick start and the one-click sample-data loader |
| **Operations** | Production dashboard for managers: KPI cards, plain-English insights, plan vs actual, output by shift, mixer comparison, cycle time, downtime and order delivery, with filters and downloadable tables (see below) |
| **Predictions** | Estimated hardness for a batch or for values you enter, batch quality risk, unusual mixer behaviour, and how each model was built and tested (see below) |
| **Alerts** | Rule-based alerts with evidence, the rule or model that raised them, a suggested next step and batch / machine context; assign to teams, update review status, add notes, see the full history (see below) |
| **Data Sources** | The twelve datasets: descriptions, record counts, upload status, required columns, templates and sample downloads |
| **Data Upload** | Choose a dataset, upload a CSV, see the column check and a preview, then process it with a progress indicator |
| **Data Validation** | Per import: counts, errors / warnings / info, filterable issue list, chart, every record with its status, and **Excel / CSV reports** |
| **Data Cleaning** | Change log (every value changed), records **held for review** with a review form, clean data browser, plain-language cleaning rules |
| **Data Integration** | Relationship health, one-row-per-batch overview, lab results with batch details, material traceability, batch lookup |
| **Data Loading Status** | Records uploaded / processed / valid / flagged / held, warnings, last processing time, status, quality by dataset, import history |
| **Audit Trail & Admin** | Every operation with who and when; guarded demo reset |

Loading order (the app blocks a dataset until the datasets it refers to are loaded):
Compounds → Customers → Raw Materials → Equipment → Formulations → Specification Limits →
Production Orders → Inventory Lots → Maintenance Events → Production Batches →
Laboratory Tests → Material Consumption.

### Navigation and global filters

The sidebar menu has two groups:
- **Decisions:** Executive overview, Operations, Predictions, Alerts, KPI definitions.
- **Data & setup:** Home and the data pages.

The app opens on the Executive overview once data is loaded.

The **global filters** (period and compounds) appear in the sidebar on the pages that use
them, the Executive overview and Operations. The selection carries across pages, and the
executive report uses it too.

### Executive overview

Built to be read in 30 seconds:
1. A headline (for example "6 of 7 areas need action").
2. A short "needs attention first" list.
3. Seven tiles, one per area. Each shows its status (act now / watch / on track), its main
   figure, what drives the status, and one plain sentence.

**See the records** on a tile opens the area's KPI cards and the tables behind them, each
downloadable as CSV, with a button to the detailed page. Quality and inventory open Alerts
already filtered to that category.

Below the tiles:
- trends of good output and first-pass yield;
- **Prepare the executive report**, an Excel workbook with the summary, the attention list,
  the records per area and the KPI definitions;
- a KPI summary CSV.

How the figures are built:
- **One registry.** Every KPI is defined once in `core/kpi_definitions.py`.
- **Same functions as the detailed pages.** Production and efficiency come from the same
  functions as the Operations page. Quality, inventory, equipment and alert figures use the
  same rules as the alerts. Predictive figures come only from Active models.
- **Two scopes.** Period figures follow the filters and are compared with the previous
  period of the same length. Inventory, overdue maintenance and open alerts show the
  situation now and are not split by compound. The page says which is which.

### Operations dashboard

Filters: the period and compounds come from the global sidebar filters. The page adds mixers,
shifts, batch status and trend grouping (day / week / month); **Reset** clears these page
filters. "Today" is the latest production day in the data, because the
sample data is historical.

| Part | What it shows |
|---|---|
| KPI cards | Good output, batches completed, plan attainment, on-time orders, average cycle time, rework and scrap, downtime, availability. Each has a status (act now / watch / on track), the change against the previous period of equal length, and a "?" with its plain definition and formula (`core/kpi_definitions.py`). |
| What the numbers say | Up to ten statements built only from calculated figures (output trend, plan, slowest mixer, overdue maintenance, downtime concentration, late and overdue orders, where rework comes from, shift balance, spare capacity, missing data). |
| Plan vs actual | Ordered quantity due per week or month against good output made |
| Output by shift | Good output per period, stacked by shift, plus a shift table |
| Mixers | Good output and typical (median) cycle time per mixer; mixers 10% or more slower than the rest are highlighted; full comparison table |
| Cycle time | Average, median, 90th percentile, distribution, spread per mixer, longest batches |
| Downtime | Planned and unplanned hours per mixer, overdue maintenance warnings, event list |
| Orders | Delivery state of every order due in the period (overdue, at risk, delivered late, in progress, not started, on time), with delays and progress |

Rules worth knowing:
- Good output counts Completed batches only. Missing weights or times are left out and the
  number left out is shown; nothing is estimated.
- Plans belong to orders, so mixer, shift and status filters do not change plan or order
  figures; the page says so when those filters are active.
- Every chart is followed by its table, and every table can be downloaded as CSV.

### Predictions

`reset_demo.py` trains the models after loading; `scripts/train_models.py` retrains them, and
the page has a **Retrain** button. Full details, results and limitations are in
[docs/PREDICTIVE_MODELS.md](docs/PREDICTIVE_MODELS.md).

| Tab | What it does |
|---|---|
| Hardness | Pick a batch (or enter your own recipe and process values) to see the estimated first hardness result, its 90% range, the actual lab result when there is one, the spec in force, and warnings for unknown, missing or out-of-range inputs. A chart shows how recent lab results compare with the estimates, per mixer. Manual estimates are written to the prediction log. |
| Quality risk | The chance a batch fails at least one first lab test, with its band, the actual outcome and a list of untested batches ranked by risk. Only offered if the data passes a documented evidence check; otherwise the page says why. |
| Process anomalies | Each mixer's readings compared with its own reference period: drift messages, a timeline with flagged batches and the reason each was flagged. |
| Model details | Model version, training window, data and file fingerprints, baseline vs advanced comparison on validation and test, accuracy per mixer, feature importance, inputs deliberately excluded, limitations, version history. |

Estimates are never presented as guaranteed outcomes or approvals; the lab result decides.

### Alerts

Seventeen rules ([docs/ALERTS.md](docs/ALERTS.md), thresholds in `core/alert_rules.py`)
cover four categories:
- **Production:** readings outside the operating window, a mixer drifting from its usual
  level, slow mixers, many unusual batches.
- **Laboratory:** out-of-spec first results, repeated failures on one mixer, failures that
  share a material lot, data warnings, untested batches, high estimated risk.
- **Inventory:** days of cover below lead time, stock below reorder point, expiring lots.
- **Equipment:** unusual unplanned downtime, repeated breakdowns, overdue maintenance or
  calibration.

Fourteen rules are deterministic; three use model outputs and run only while that model is
Active (passed its evaluation).

Each alert shows:
- category and priority;
- the affected record;
- why it was raised, with the numbers;
- supporting evidence;
- the rule (and model, if any);
- a suggested next step and team;
- its review status.

Batch, machine, lot or material context sits underneath.

Checks run after `reset_demo.py`, from `scripts/run_alert_checks.py`, or with **Run checks
now**. Re-running updates open alerts instead of duplicating them. A closed alert comes back
only if newer data shows the condition still holds.

The demo has no real sign-in. Pick who is acting at the top of the page:
- **Management, Operations and Quality** can assign alerts, dismiss them and reopen them.
- **The responsible team** can move its alerts through Acknowledged, Investigating and
  Resolved.
- **Anyone** can add notes.

Resolving or dismissing an alert needs a note. Every change is kept in the alert's history.
Resolving an alert records the investigation only: the app never approves or rejects a
batch, changes a machine or schedule, changes a lot status or orders material.

### The synthetic plant

- Four internal mixers (MIX-01 to MIX-04) and sixteen two-roll mills, among 100 assets.
- Planned production week: Monday 06:00 to Saturday 06:00, three 8-hour shifts
  (`core/config.py`). Availability and utilization are measured against these planned hours.
- Batches are scheduled one at a time per mixer, first come first served, inside the
  production week and around maintenance downtime: no two batches ever overlap on a mixer.
- Volume is set by `--scale`: 1 gives the Phase 1 brief volumes (about 1,000 batches) and is
  what the tests and the committed `data/sample/` files use; the demo default of 20 gives
  about 20,000 batches and keeps the mixers running about two thirds of their planned time.
  Demo files are written to `storage/demo_data/` so they are never committed.
- Stock follows consumption: older lots are nearly used up and recent deliveries are still
  mostly full. Three problems are planted (`PLANTED_SCENARIOS.md`):
  - **A:** mixer MIX-02 misses its maintenance and drifts hot.
  - **B:** an off-grade carbon black lot.
  - **C:** polychloroprene (RM-CR-W) deliveries fall short, leaving about a week of cover.

### What happens to a file
1. **File checks** — `.csv` only, ≤ 50 MB, not binary, readable encoding, no repeated or
   ragged columns. Unreadable files are rejected with an explanation.
2. **Duplicate file check** — an identical file (SHA-256) already imported for that dataset
   is blocked unless the user ticks *Import again anyway*.
3. **Preservation** — the original file is saved unchanged and each row is stored verbatim in
   the raw table.
4. **Column mapping** — headers such as `Batch ID` are recognized as `batch_id` (logged).
5. **Validation** — every rule in `docs/DESIGN.md` §4, plus business-key uniqueness
   (`DUPLICATE_NATURAL_KEY`), specification-limit logic (`SPEC_LOGIC`) and maintenance-event
   checks; each issue is an error, warning or info.
6. **Cleaning** — standardization on a copy; every change is logged.
7. **Load** — records with errors and exact-duplicate copies go to **quarantine**; records with
   warnings are loaded and flagged; records already loaded are skipped if identical and
   quarantined if different (clean data is never overwritten).
8. **Integration** — connected tables are rebuilt.

Steps 3–7 run in a single database transaction: if anything fails, nothing is half-loaded and
the import is marked *Failed* with the reason.

---

## 5. Sample data

`data/sample/` contains twelve connected CSV files (seed 42, scale 1), plus:
- `INJECTED_ISSUES.csv`: all 384 deliberately introduced data-quality problems (missing values,
  duplicates, invalid dates, mixed date formats, inconsistent units, invalid measurements,
  unmatched IDs, cross-reference conflicts, non-standard headers, text inconsistencies,
  inconsistent spec limits, impossible maintenance times).
- `PLANTED_SCENARIOS.md`: the two operational problems built in for the demo. **Scenario A:**
  mixer MIX-02 misses its maintenance, its dump temperature creeps up and hardness drifts out of
  spec. **Scenario B:** an off-grade carbon black lot causes low tensile strength in every batch
  that used it.

Lab results follow a documented property model (hardness rises with carbon black and falls
with oil, and so on) so dashboards and models have real, illustrative relationships to find.

Result of loading the sample (seed 42, scale 1):

| Dataset | Rows | Loaded | …flagged | Held for review |
|---|---:|---:|---:|---:|
| Compounds | 21 | 20 | 0 | 1 |
| Customers | 46 | 45 | 0 | 1 |
| Raw Materials | 22 | 22 | 1 | 0 |
| Equipment & Maintenance | 101 | 99 | 5 | 2 |
| Formulations | 101 | 99 | 4 | 2 |
| Specification Limits | 127 | 123 | 0 | 4 |
| Production Orders | 303 | 297 | 4 | 6 |
| Inventory & Material Lots | 503 | 495 | 5 | 8 |
| Maintenance Events | 488 | 479 | 4 | 9 |
| Production Batches | 1,012 | 980 | 23 | 32 |
| Laboratory Tests | 2,023 | 1,940 | 29 | 83 |
| Material Consumption | 3,010 | 2,927 | 12 | 83 |

Most lab and consumption records held for review belong to a batch that is itself held. The
message says so ("…is itself held in quarantine in Production Batches"). To release them, fix
the batch in the source file, upload it again, then re-import the lab and consumption files
with *Import again anyway*. Records already loaded are skipped.

---

## 6. Project structure

```
app.py                         Streamlit entry point
compound_intelligence/
  core/                        shared foundations, no I/O
    config.py                  paths and limits
    schemas.py                 dataset/field specifications (single source of truth)
    units.py, parsing.py       unit conversion; safe date/number parsing
    reference_context.py       snapshot of loaded keys used by cross-dataset checks
    kpi_definitions.py         KPI registry: definition, formula, status thresholds
    alert_rules.py             the alert rule book: conditions, thresholds, teams, next steps
    permissions.py             who may assign, move, dismiss and reopen alerts
  data/                        ingestion and data quality
    ingestion.py               file checks, CSV reading, header mapping, raw-file storage
    validation.py              rule engine (error / warning / info)
    cleaning.py                standardization, quarantine decisions, transformation log
    integration.py             integrated datasets, relationship health, batch trace
    pipeline.py                orchestration in one transaction per file
    reporting.py               Excel/CSV reports (formula-injection safe)
    synthetic.py               synthetic data, property model, planted scenarios, demo users
  db/
    database.py                SQLAlchemy schema (generated from schemas.py) and data access
    app_tables.py              users, alerts, issues, issue history, models, predictions
    migrations.py              schema version check
    repositories.py            read queries returning DataFrames (the only SQL the app uses)
    model_registry.py          model register and prediction log
    alert_store.py             alerts and their history
  services/
    filters.py                 the shared filter set and how it applies to each record type
    operations.py              every Operations figure, trend, comparison and insight
  overview/                    executive overview (top analytics layer)
    executive.py               area statuses, attention list, drill-down records, trends
    reports.py                 executive Excel report and KPI summary
  alerts/                      rule engine, alert workflow and alert context (above ml)
    data.py, rules.py          plant data for the checks; one function per rule
    engine.py                  run the checks; update open alerts, never duplicate
    workflow.py                assign, change status, add notes, with permission checks
    context.py                 batch, machine, lot and material context for an alert
  ml/
    features.py                model inputs, outcomes and the time-based split (leakage rules)
    estimators.py              baselines and candidate models (scikit-learn pipelines)
    evaluation.py              metrics, prediction ranges, importance, input checks
    supervised.py              hardness and quality-risk training, evidence gate, prediction
    anomaly.py                 mixer anomaly detection (robust rule vs isolation forest)
    registry.py                saving, versioning and integrity-checked loading of models
    explain.py, training.py    plain-language wording; train everything in one call
  ui/
    components.py, charts.py   shared helpers, KPI cards, status badges, Plotly charts
    navigation.py              page names and menu groups (one place)
    global_filters.py          shared period and compound filters
    pages/                     one module per sidebar page (operations.py is the dashboard)
scripts/                       reset demo, generate / load sample data, data dictionary
tests/                         pytest suite (321 tests)
docs/                          design, data dictionary
```

Layer rule, enforced by `tests/test_architecture.py`:
core < db < data < services < ml < alerts < overview < ui.
A module may import only from its own layer or a lower one.

---

## 7. Tests

`python -m pytest` runs 321 tests (about 5 minutes); coverage of the non-UI code is 96%.

| Area | File |
|---|---|
| CSV ingestion, file safety, schema (column) validation | `test_ingestion.py` |
| Missing values, types, dates, ranges, categories, duplicate detection | `test_validation.py` |
| Unit standardization, cleaning rules, raw preservation | `test_units_and_cleaning.py` |
| Referential integrity, processing-order protection, FK enforcement | `test_referential_integrity.py` |
| Batch-to-lab integration, one-to-many join correctness | `test_integration.py` |
| Persistence, keys/indexes, repeated imports, audit history, rollback, reports | `test_database_and_imports.py` |
| New datasets, natural keys, spec limits, maintenance rules, app-table constraints, schema version | `test_schema_v2.py` |
| Property model and both planted scenarios present in the data, reproducibility | `test_synthetic_scenarios.py` |
| Full sample run checked against every injected problem | `test_sample_data.py` |
| Operations KPIs by hand, filters, missing values, empty selections, insights; figures checked against SQL and each other on the sample | `test_operations.py` |
| Predictive models: no outcome or after-the-fact inputs, backward-looking features, first results only, time split and folds, unseen and missing inputs, baselines, prediction ranges, persistence and tamper detection, the risk evidence gate, anomaly detection of the planted drift, wording, the Predictions page | `test_ml.py` |
| Alerts: rules find the planted problems, grouping and explaining-away, usable-stock arithmetic, required fields on every alert, model rules only with evaluated models, no duplicates on re-run, closed alerts stay closed, permissions, full history, wording, the Alerts page | `test_alerts.py` |
| Executive overview: one definition per KPI, area status rule, figures equal to the Operations functions and the alert rules, independent recalculation of quality, period vs status scope, compound filter, drill-down counts equal the KPIs, figures change with the data, report matches the screen and resists formula injection, navigation, drill-down to filtered alerts, global filters shared across pages | `test_overview.py` |
| Quality review regressions: identifiers with HTML or odd characters held, data escaped in every HTML card, uploaded file names escaped, damaged and old databases explained (menu still works), connections closed, no impossible estimates for typed-in values, physical input limits, one pass for Operations figures, disclaimer on every page and in reports, no technical jargon on the main screens | `test_qa.py` |
| Layer order of imports | `test_architecture.py` |
| Every UI page renders (empty and loaded) from both menus with exactly one page selected; Operations filters, empty selection, reset and global filters kept across pages | `test_app_pages.py` |

---

## 8. Status

### Works
- All twelve datasets: upload, preview, column check, validation, cleaning, load, integration.
- Raw / validated / clean layers per dataset, with primary keys, foreign keys and indexes.
- Duplicate-file blocking, deliberate re-import, record-level skip / conflict handling.
- Quarantine with human review status (recorded in the audit trail).
- Full transformation log and audit trail. Original files and rows are always preserved.
- Downloadable Excel and CSV validation reports, change logs, clean and integrated data.
- Monitoring of volumes, quality, status and import history.

- App tables for users, alerts and their history, models and predictions, with database
  constraints.
- One-command demo rebuild with planted, documented scenarios.

### Not yet done (later steps, or limitations of the prototype)
- **No real user accounts.** Alert permissions are enforced by role, but the acting user is
  chosen on the page (demo sign-in). Names typed elsewhere are recorded but not verified.
- **Quarantined records can't be released from inside the app.** The correction route is to
  fix the source file and re-import it. A review only records the decision.
- **No database or API connectors.** Data comes in through CSV upload only.
- **Records can't be deleted or replaced deliberately.** A changed version of a loaded record
  is always held for review, so there is no approved correction workflow yet.
- **Slash dates are always read as MM/DD/YYYY** (a documented assumption, logged on use).
- **No separate quality or traceability page.** Quality figures are on the Executive
  overview, and alerts show the batches behind a lot or mixer problem; a full forward and
  backward trace screen is not built.
- **Reports are Excel and CSV**, not PDF.
- **The first visit to each page after starting the app is slow** (up to about 10 seconds on
  the 20,000-batch demo) while results are cached; later visits take about 0.5–2 seconds.
  Click through the pages once before presenting.
- **Alerts are checked on demand** (button, script or demo rebuild), not on a schedule, and
  people are not notified by email or chat.
- **Models are retrained by hand** (button or script), never automatically, and the quality-
  risk model mainly learns the planted mixer drift; see the model card for its limits.
- **The small sample (`--scale 1`) leaves the mixers almost idle** (utilization about 3%).
  Use the default demo scale for realistic utilization.
- **Schema upgrades rebuild the demo.** Phase 5 moved the schema to version 3, so run
  `python scripts/reset_demo.py` once after updating. A database from an older version is refused with an
  instruction to run `reset_demo.py`; data-preserving migrations are an enterprise feature.
- **SQLite suits a single site.** A multi-user deployment would move to a server database.
  The SQLAlchemy layer is written to make that move straightforward.
