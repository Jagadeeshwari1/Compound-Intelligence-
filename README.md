# Compound Intelligence

A manufacturing intelligence and decision-support application for a **fictional** rubber
compounding manufacturer, built in Python (Streamlit, pandas, SQLAlchemy/SQLite, Plotly,
scikit-learn, pytest).

**Build status:** steps 0–3 of the implementation plan are done: screen designs, the package
restructure, the extended schema (12 datasets + app tables), and synthetic data with
documented relationships and two planted problems. Dashboards, alerts and prediction come next
(steps 4–10).

> **Illustrative data only.** All datasets, identifiers, measurement limits and specifications
> are synthetic. They are not actual TCM data or approved rubber specifications.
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
python scripts/reset_demo.py       # build the demo database (about 10 s)
```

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
python scripts/reset_demo.py                      # rebuild everything from scratch (seed 42)
python scripts/reset_demo.py --seed 7             # a different but equivalent dataset
python scripts/generate_sample_data.py            # only regenerate data/sample/*.csv
python scripts/load_sample_data.py --reset        # only reload the sample files
python scripts/generate_data_dictionary.py        # refresh docs/DATA_DICTIONARY.md
python -m pytest                                  # run the automated tests
python -m pytest --cov                            # with coverage (UI excluded)
ruff check .                                      # lint
```

---

## 4. Using the application

| Sidebar section | What it is for |
|---|---|
| **Home** | Overview, quick start, and the one-click sample-data loader |
| **Data Sources** | The twelve datasets: descriptions, record counts, upload status, required columns, templates and sample downloads |
| **Data Upload** | Choose a dataset, upload a CSV, see the column check and a preview, then process it with a progress indicator |
| **Data Validation** | Per import: counts, errors / warnings / info, filterable issue list, chart, every record with its status, and **Excel / CSV reports** |
| **Data Cleaning** | Change log (every value changed), records **held for review** with a review form, clean data browser, plain-language cleaning rules |
| **Data Integration** | Relationship health, one-row-per-batch overview, lab results with batch details, material traceability, batch lookup |
| **Pipeline Monitoring** | Records uploaded / processed / valid / flagged / held, warnings, last processing time, status, quality by dataset, import history |
| **Audit Trail & Admin** | Every operation with who and when; guarded demo reset |

Loading order (the app blocks a dataset until the datasets it refers to are loaded):
Compounds → Customers → Raw Materials → Equipment → Formulations → Specification Limits →
Production Orders → Inventory Lots → Maintenance Events → Production Batches →
Laboratory Tests → Material Consumption.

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

`data/sample/` contains twelve connected CSV files (seed 42), plus:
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

Result of loading the sample (seed 42):

| Dataset | Rows | Loaded | …flagged | Held for review |
|---|---:|---:|---:|---:|
| Compounds | 21 | 20 | 0 | 1 |
| Customers | 46 | 45 | 0 | 1 |
| Raw Materials | 22 | 22 | 1 | 0 |
| Equipment & Maintenance | 101 | 99 | 6 | 2 |
| Formulations | 101 | 99 | 4 | 2 |
| Specification Limits | 127 | 123 | 0 | 4 |
| Production Orders | 303 | 297 | 4 | 6 |
| Inventory & Material Lots | 503 | 495 | 5 | 8 |
| Maintenance Events | 504 | 496 | 10 | 8 |
| Production Batches | 1,012 | 980 | 23 | 32 |
| Laboratory Tests | 2,024 | 1,935 | 48 | 89 |
| Material Consumption | 3,010 | 2,929 | 12 | 81 |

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
  ui/components.py, ui/pages/  user interface
scripts/                       reset demo, generate / load sample data, data dictionary
tests/                         pytest suite (163 tests)
docs/                          design, data dictionary
```

Layer rule, enforced by `tests/test_architecture.py`: core < db < data < services < ml < ui.
A module may import only from its own layer or a lower one.

---

## 7. Tests

`python -m pytest` runs 163 tests (about 40 s); coverage of the non-UI code is 96%.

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
| Layer order of imports | `test_architecture.py` |
| Every UI page renders (empty and loaded) | `test_app_pages.py` |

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

- App tables for users, alerts, issues, models and predictions, with database constraints
  (the screens that use them come in steps 5–9).
- One-command demo rebuild with planted, documented scenarios.

### Not yet done (later steps, or limitations of the prototype)
- **No user accounts or permissions.** Names typed into the app are recorded but not verified.
- **Quarantined records can't be released from inside the app.** The correction route is to
  fix the source file and re-import it. A review only records the decision.
- **No database or API connectors.** Data comes in through CSV upload only.
- **Records can't be deleted or replaced deliberately.** A changed version of a loaded record
  is always held for review, so there is no approved correction workflow yet.
- **Slash dates are always read as MM/DD/YYYY** (a documented assumption, logged on use).
- **Dashboards, alerts, predictive models and issue assignment are not built yet.** They are
  steps 4–9 of the plan.
- **Schema upgrades rebuild the demo.** A database from an older version is refused with an
  instruction to run `reset_demo.py`; data-preserving migrations are an enterprise feature.
- **SQLite suits a single site.** A multi-user deployment would move to a server database.
  The SQLAlchemy layer is written to make that move straightforward.
