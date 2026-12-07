# Compound Intelligence — Phase 1: Data Foundation & Integration

A Streamlit application that ingests, validates, cleans, standardizes, integrates and stores
manufacturing and operational data for a **fictional** rubber compounding manufacturer.

> **Illustrative data only.** All datasets, identifiers, measurement limits and specifications
> are synthetic. They are not actual TCM data or approved rubber specifications.
>
> **Decision support only.** The application never approves or rejects batches, changes machine
> settings, schedules or purchasing. It flags records for review by an authorized person.

The design (folder structure, database schema, dataset schemas and data-quality rules) is in
[`docs/DESIGN.md`](docs/DESIGN.md).

---

## 1. Installation

Requires Python 3.10 or newer.

```bash
cd compound_intelligence
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

## 2. Run the application

```bash
streamlit run app.py
```

Open the address shown (normally http://localhost:8501). On the **Home** page, click
**Load illustrative sample data** to load all seven sample files, or upload your own files on
**Data Upload**.

The database and preserved original files are created in `storage/` (override with the
`CI_STORAGE_DIR` environment variable).

## 3. Other commands

```bash
python scripts/generate_sample_data.py            # regenerate data/sample/*.csv (seed 42)
python scripts/generate_sample_data.py --seed 7   # a different but equivalent sample
python scripts/load_sample_data.py                # load all samples from the command line
python scripts/load_sample_data.py --reset        # clear the database first
python -m pytest                                  # run the automated tests
```

---

## 4. Using the application

| Sidebar section | What it is for |
|---|---|
| **Home** | Overview, quick start, and the one-click sample-data loader |
| **Data Sources** | The seven datasets: descriptions, record counts, upload status, required columns, templates and sample downloads |
| **Data Upload** | Choose a dataset, upload a CSV, see the column check and a preview, then process it with a progress indicator |
| **Data Validation** | Per import: counts, errors / warnings / info, filterable issue list, chart, every record with its status, and **Excel / CSV reports** |
| **Data Cleaning** | Change log (every value changed), records **held for review** with a review form, clean data browser, plain-language cleaning rules |
| **Data Integration** | Relationship health, one-row-per-batch overview, lab results with batch details, material traceability, batch lookup |
| **Pipeline Monitoring** | Records uploaded / processed / valid / flagged / held, warnings, last processing time, status, quality by dataset, import history |
| **Audit Trail & Admin** | Every operation with who and when; guarded demo reset |

Recommended loading order (the app blocks a dataset until the datasets it refers to are
loaded): Production Orders → Formulations → Equipment & Maintenance → Inventory & Material
Lots → Production Batches → Laboratory Tests → Material Consumption.

### What happens to a file
1. **File checks** — `.csv` only, ≤ 50 MB, not binary, readable encoding, no repeated or
   ragged columns. Unreadable files are rejected with an explanation.
2. **Duplicate file check** — an identical file (SHA-256) already imported for that dataset
   is blocked unless the user ticks *Import again anyway*.
3. **Preservation** — the original file is saved unchanged and each row is stored verbatim in
   the raw table.
4. **Column mapping** — headers such as `Batch ID` are recognized as `batch_id` (logged).
5. **Validation** — every rule in `docs/DESIGN.md` §4; each issue is an error, warning or info.
6. **Cleaning** — standardization on a copy; every change is logged.
7. **Load** — records with errors and exact-duplicate copies go to **quarantine**; records with
   warnings are loaded and flagged; records already loaded are skipped if identical and
   quarantined if different (clean data is never overwritten).
8. **Integration** — connected tables are rebuilt.

Steps 3–7 run in a single database transaction: if anything fails, nothing is half-loaded and
the import is marked *Failed* with the reason.

---

## 5. Sample data

`data/sample/` contains seven connected CSV files plus `INJECTED_ISSUES.csv`, which lists all
361 deliberately introduced problems (missing values, duplicates, invalid dates, mixed date
formats, inconsistent units, invalid measurements, unmatched IDs, cross-reference conflicts,
non-standard headers and text inconsistencies).

Result of loading the sample (seed 42):

| Dataset | Rows | Loaded | …flagged | Held for review |
|---|---:|---:|---:|---:|
| Production Orders | 303 | 297 | 4 | 6 |
| Formulations | 101 | 99 | 4 | 2 |
| Equipment & Maintenance | 101 | 99 | 3 | 2 |
| Inventory & Material Lots | 503 | 495 | 4 | 8 |
| Production Batches | 1,012 | 980 | 25 | 32 |
| Laboratory Tests | 2,022 | 1,936 | 28 | 86 |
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
  config.py                    paths and limits
  schemas.py                   dataset/field specifications (single source of truth)
  units.py, parsing.py         unit conversion; safe date/number parsing
  ingestion.py                 file checks, CSV reading, header mapping, raw-file storage
  validation.py                rule engine (error / warning / info)
  cleaning.py                  standardization, quarantine decisions, transformation log
  integration.py               integrated datasets, relationship health, batch trace
  database.py                  SQLAlchemy schema and data access
  pipeline.py                  orchestration in one transaction per file
  reporting.py                 Excel/CSV reports (formula-injection safe)
  synthetic.py                 synthetic data generator
  ui/components.py, ui/pages/  user interface
scripts/                       generate / load sample data
tests/                         pytest suite (86 tests)
docs/DESIGN.md                 Phase 1 design
```

---

## 7. Tests

`python -m pytest` runs 86 tests (about 30 s):

| Area | File |
|---|---|
| CSV ingestion, file safety, schema (column) validation | `test_ingestion.py` |
| Missing values, types, dates, ranges, categories, duplicate detection | `test_validation.py` |
| Unit standardization, cleaning rules, raw preservation | `test_units_and_cleaning.py` |
| Referential integrity, processing-order protection, FK enforcement | `test_referential_integrity.py` |
| Batch-to-lab integration, one-to-many join correctness | `test_integration.py` |
| Persistence, keys/indexes, repeated imports, audit history, rollback, reports | `test_database_and_imports.py` |
| Full sample run checked against every injected problem | `test_sample_data.py` |
| Every UI page renders (empty and loaded) | `test_app_pages.py` |

---

## 8. Status

### Works
- All seven datasets: upload, preview, column check, validation, cleaning, load, integration.
- Raw / validated / clean layers per dataset, with primary keys, foreign keys and indexes.
- Duplicate-file blocking, deliberate re-import, record-level skip / conflict handling.
- Quarantine with human review status (recorded in the audit trail).
- Full transformation log and audit trail. Original files and rows are always preserved.
- Downloadable Excel and CSV validation reports, change logs, clean and integrated data.
- Monitoring of volumes, quality, status and import history.

### Not yet done (out of scope for Phase 1, or limitations of the prototype)
- **No user accounts or permissions.** Names typed into the app are recorded but not verified.
- **Quarantined records can't be released from inside the app.** The correction route is to
  fix the source file and re-import it. A review only records the decision.
- **No database or API connectors.** Data comes in through CSV upload only.
- **Records can't be deleted or replaced deliberately.** A changed version of a loaded record
  is always held for review, so there is no approved correction workflow yet.
- **Slash dates are always read as MM/DD/YYYY** (a documented assumption, logged on use).
- **Dashboards, alerts, predictive models and issue assignment are not built.** These are
  later phases.
- **SQLite suits a single site.** A multi-user deployment would move to a server database.
  The SQLAlchemy layer is written to make that move straightforward.
