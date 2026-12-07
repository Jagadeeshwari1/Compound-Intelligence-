# Compound Intelligence — Phase 1 Design: Data Foundation & Integration

> **All data, identifiers, measurement limits and specifications in this project are synthetic and
> illustrative.** They do not represent actual TCM data or approved rubber specifications.

This document was written before implementation, as required by the Phase 1 brief (steps 1–4).
It covers the folder structure, the database schema, the synthetic dataset schemas and their
relationships, and the data-quality rules.

---

## 1. Folder structure

```
compound_intelligence/                 project root
├── app.py                             Streamlit entry point (sidebar navigation)
├── .streamlit/config.toml             theme, 50 MB upload limit
├── requirements.txt
├── pytest.ini
├── README.md
├── docs/
│   └── DESIGN.md                      this document
├── compound_intelligence/             application package
│   ├── config.py                      paths, limits (file size, encodings), app settings
│   ├── schemas.py                     dataset + field specifications (single source of truth)
│   ├── units.py                       unit aliases and conversions (mass, temperature, stress, time)
│   ├── parsing.py                     safe date / number / text parsers shared by validation & cleaning
│   ├── ingestion.py                   safe CSV reading, file checks, hashing, header mapping
│   ├── validation.py                  rule engine → issues (error / warning / info); never modifies data
│   ├── cleaning.py                    standardization, unit conversion, duplicate quarantine, missing rules,
│   │                                  transformation log
│   ├── integration.py                 relational datasets (batch overview, lab detail, material trace)
│   ├── database.py                    SQLAlchemy schema (raw / validated / clean / governance tables)
│   ├── pipeline.py                    orchestration: ingest → raw → validate → clean → load → integrate
│   ├── reporting.py                   downloadable validation / quality reports (CSV, Excel)
│   ├── synthetic.py                   synthetic data generator with controlled data-quality problems
│   └── ui/
│       ├── components.py              shared UI helpers (styling, metric cards, messages)
│       └── pages/                     one module per sidebar section
│           ├── home.py
│           ├── data_sources.py
│           ├── data_upload.py
│           ├── data_validation.py
│           ├── data_cleaning.py
│           ├── data_integration.py
│           ├── pipeline_monitoring.py
│           └── audit_admin.py
├── scripts/
│   ├── generate_sample_data.py        writes data/sample/*.csv
│   └── load_sample_data.py            loads all sample files through the pipeline (CLI)
├── data/
│   └── sample/                        generated illustrative CSV files + INJECTED_ISSUES.csv
├── storage/                           created at runtime: SQLite database + preserved raw files
└── tests/                             pytest suite
```

Layering: the UI calls only `pipeline.py` / `database.py` read helpers; it contains no SQL.
Validation, cleaning and integration are pure pandas/Python functions that can be tested
without a database.

---

## 2. Synthetic datasets and relationships

Seven datasets. The brief lists six; it also requires "material lot IDs must connect to
material consumption records" and an integration of "material consumption and inventory lots",
so material consumption is a seventh dataset (one row per lot used in a batch). Without it the
lot-to-batch relationship cannot be represented.

| Dataset | Key | Approx. rows | Depends on |
|---|---|---|---|
| Production Orders | `order_id` | 300 | — |
| Formulations (versions + ingredients, phr) | `formulation_id` | 100 | — |
| Equipment & Maintenance (asset register) | `machine_id` | 100 | — |
| Inventory & Material Lots | `lot_id` | 500 | — |
| Production Batches | `batch_id` | 1,000 | Orders, Formulations, Equipment |
| Laboratory Tests | `test_id` | 2,000 | Production Batches (Equipment, optional) |
| Material Consumption | `consumption_id` | ~3,000 | Production Batches, Inventory Lots |

```
production_orders 1 ──< production_batches >── 1 formulations
                               │  >── 1 equipment (machine_id)
                               │
                               ├──< lab_tests >── 0..1 equipment (instrument_id)
                               └──< material_consumption >── 1 inventory_lots
```

### Field definitions

**Production Orders** — `order_id` (PO-2025-0001), `customer_code`, `compound_code`,
`ordered_quantity`, `quantity_unit` (kg | lb), `order_date`, `due_date`, `priority`
(High/Normal/Low), `order_status` (Open/In Progress/Completed/Cancelled).

**Formulations** — `formulation_id` (F-CMP101-V03), `compound_code` (CMP-101), `version` (int),
`formulation_status` (Approved/Draft/Superseded), `effective_date`, `polymer_type`
(NR/SBR/EPDM/NBR/CR), ingredient loadings in phr: `polymer_phr`, `carbon_black_phr`,
`filler_phr`, `plasticizer_oil_phr`, `zinc_oxide_phr`, `stearic_acid_phr`, `sulfur_phr`,
`accelerator_phr`, `antioxidant_phr`; `target_hardness_shore_a`, `target_cure_temp_c`.
One row = one formulation version with its ingredient recipe.

**Equipment & Maintenance** — `machine_id` (MIX-01, MIL-03, EXT-02, RHE-01 …), `machine_name`,
`machine_type` (Internal Mixer, Two-Roll Mill, Extruder, Calender, Rheometer, Durometer,
Tensile Tester, Mooney Viscometer, Density Balance …), `area` (Mixing, Finishing, Laboratory,
Utilities), `manufacturer`, `install_date`, `equipment_status` (Active/Under Maintenance/Retired),
`last_maintenance_date`, `next_maintenance_due`, `last_maintenance_type`
(Preventive/Corrective/Calibration), `downtime_hours_ytd`, `rated_capacity_kg`.
One row = one asset with its current maintenance summary.

**Inventory & Material Lots** — `lot_id` (LOT-24-00001), `material_code` (RM-NR-SMR20),
`material_name`, `material_category`, `supplier_code`, `received_date`, `expiry_date`,
`quantity_received`, `quantity_on_hand`, `quantity_unit` (kg | lb | g), `storage_location`,
`qc_status` (Released/Quarantine/Rejected).

**Production Batches** — `batch_id` (B-2025-00001), `order_id`, `compound_code`,
`formulation_id`, `machine_id`, `shift` (A/B/C), `operator_id`, `start_time`, `end_time`,
`batch_weight`, `weight_unit` (kg | lb), `dump_temperature`, `temperature_unit` (C | F),
`mix_time_min`, `rotor_speed_rpm`, `ram_pressure_bar`, `energy_kwh`, `batch_status`
(Completed/On Hold/Rework/Scrapped).

**Laboratory Tests** (long format, ~2 tests per batch) — `test_id` (LT-000001), `batch_id`,
`test_type` (Hardness, Tensile Strength, Elongation at Break, Mooney Viscosity, Specific Gravity,
Cure Time t90), `test_date`, `result_value`, `result_unit`, `instrument_id`, `technician_id`.

**Material Consumption** — `consumption_id` (MC-000001), `batch_id`, `lot_id`, `material_code`,
`quantity_used`, `quantity_unit` (kg | g | lb), `recorded_at`.

### Controlled data-quality problems injected by the generator

| Problem | Examples |
|---|---|
| Missing values | blank `dump_temperature`, blank `result_value`, blank `due_date`, blank `operator_id` |
| Duplicate records | exact duplicate rows; same key with conflicting values |
| Invalid dates | `2025-13-41`, `N/A`, end before start, expiry before receipt |
| Mixed date formats (valid) | `2025-03-15`, `03/15/2025`, `15-Mar-2025` |
| Inconsistent units | °F vs °C, lb vs kg, g vs kg, psi vs MPa, s vs min, unit spelling (`KG`, `degF`) |
| Invalid measurements | negative weight, hardness 150 Shore A, text in numeric fields |
| Unmatched identifiers | lab tests for unknown batches, unknown machines, unknown lots, unknown orders |
| Cross-reference conflicts | batch compound ≠ formulation compound; consumption material ≠ lot material |
| Header variations | `Batch ID`, `Test Type`, `Result` instead of canonical names |
| Text inconsistencies | `completed`, ` COMPLETED `, `Hardness ` |

---

## 3. Database schema (SQLite via SQLAlchemy)

`PRAGMA foreign_keys = ON` is set on every connection.

### Governance tables
| Table | Purpose | Key columns |
|---|---|---|
| `import_history` | one row per uploaded file | `import_id` PK, `dataset`, `original_filename`, `stored_path`, `file_sha256`, `file_size_bytes`, `uploaded_at`, `processed_at`, `status`, `is_reimport`, row counters (`rows_uploaded`, `rows_valid`, `rows_with_warnings`, `rows_quarantined`, `rows_loaded`, `rows_already_loaded`), issue counters, `message`, `uploaded_by`. Index on (`dataset`, `file_sha256`). |
| `audit_log` | append-only trail of every operation | `audit_id` PK, `timestamp`, `import_id`, `dataset`, `action`, `details`, `actor` |
| `validation_issues` | every detected issue | `issue_id` PK, `import_id` FK, `dataset`, `source_row_number`, `record_key`, `field`, `rule_id`, `severity`, `message`, `observed_value` |
| `transformation_log` | every value change made by cleaning | `transformation_id` PK, `import_id` FK, `dataset`, `source_row_number`, `record_key`, `field`, `transformation`, `original_value`, `new_value` |
| `quarantine_records` | records held for human review | `quarantine_id` PK, `import_id` FK, `dataset`, `source_row_number`, `record_key`, `reason`, `payload_json`, `review_status`, `reviewed_by`, `reviewed_at`, `review_notes` |

### Per-dataset tables (× 7)
| Layer | Table name | Content |
|---|---|---|
| Raw | `raw_<dataset>` | `raw_id` PK, `import_id` FK, `source_row_number`, `raw_payload` (JSON of the original headers and values, verbatim). Unique (`import_id`, `source_row_number`). The uploaded file is also kept on disk unchanged. |
| Validated | `validated_<dataset>` | `validated_id` PK, `import_id` FK, `source_row_number`, every canonical field as TEXT (as received, header-mapped only), `validation_status` (Valid/Warning/Error), `error_count`, `warning_count`, `info_count`. |
| Clean | `clean_<dataset>` | typed canonical fields in standard units, business key as PK, foreign keys, indexes, lineage (`import_id`, `source_row_number`) and flags (`dq_status`, `needs_review`, `dq_notes`). |

Clean-table keys and constraints:
- `clean_production_orders(order_id PK)`; index `compound_code`
- `clean_formulations(formulation_id PK)`; index `compound_code`
- `clean_equipment(machine_id PK)`; index `machine_type`
- `clean_inventory_lots(lot_id PK)`; index `material_code`
- `clean_production_batches(batch_id PK, FK order_id, FK formulation_id, FK machine_id)`; indexes on each FK and `start_time`
- `clean_lab_tests(test_id PK, FK batch_id)`; indexes `batch_id`, `test_type`, `instrument_id`
  (`instrument_id` is validated against equipment but not FK-constrained because it is optional)
- `clean_material_consumption(consumption_id PK, FK batch_id, FK lot_id)`; indexes on both FKs

### Integrated tables (rebuilt from clean tables after each successful load)
- `integrated_batch_overview` — **one row per batch**: production + order + formulation +
  equipment + lab results pivoted by test type (mean, test count) + consumption totals.
- `integrated_lab_detail` — one row per lab test with its batch context (test grain).
- `integrated_material_trace` — one row per consumption record with lot and batch context.

### Duplicate-import protection
Each file's SHA-256 is compared with `import_history` for the same dataset. An identical file
is blocked with a clear message; the user can deliberately re-import, which is recorded
(`is_reimport = 1`). Record-level protection also applies: a record whose key is already in
the clean table is skipped if identical, and quarantined if different. Clean data is never
overwritten.

---

## 4. Data-quality rules

### Severity
- **Error** — the record cannot be trusted as-is. It is **not** loaded to the clean table; it
  goes to quarantine for human review.
- **Warning** — the record is loaded but flagged `needs_review = 1`.
- **Info** — an observation or a safe, logged standardization (e.g. a date reformatted).

Nothing is deleted. The raw file, raw rows and validated rows are always preserved.

### File-level rules (upload)
| Rule | Severity |
|---|---|
| Extension must be `.csv`; size ≤ 50 MB; not empty; decodes as UTF-8 (fallback Latin-1, info) | Error (file rejected) |
| Required columns present (after header-alias mapping) | Error (file rejected; missing columns listed) |
| Optional columns missing | Warning |
| Unrecognized extra columns | Info (kept in raw, ignored downstream) |
| Header renamed to canonical name (e.g. `Batch ID` → `batch_id`) | Info (logged) |
| Same file already imported for this dataset | Blocked unless user confirms re-import |
| Parent datasets not loaded yet | Processing blocked with a message naming them |

### Record-level rules
| Rule ID | Check | Severity |
|---|---|---|
| `MISSING_KEY` | primary key blank | Error |
| `MISSING_REQUIRED` | required field blank (IDs, key dates, test type, units for measurements present) | Error |
| `MISSING_MEASUREMENT` | engineering measurement blank (e.g. dump temperature, lab result) | Warning — stays blank, never imputed |
| `MISSING_OPTIONAL` | optional descriptive field blank | Info |
| `INVALID_TYPE` | text where a number is expected | Error |
| `INVALID_DATE` | unparseable or impossible date | Error (required date) / Warning (optional date) |
| `DATE_FORMAT` | valid date in a non-standard format | Info (normalized to ISO 8601) |
| `DATE_LOGIC` | end before start, expiry before receipt, due before order date | Error / Warning |
| `FUTURE_DATE` | date after processing time | Warning |
| `INVALID_CATEGORY` | value outside the allowed list (after trimming / case-folding) | Error for key categories (test type), Warning otherwise |
| `UNIT_UNKNOWN` | unit not recognized for that measurement | Error |
| `UNIT_CONVERSION` | recognized non-standard unit | Info (converted to kg, °C, MPa, min) |
| `OUT_OF_RANGE_HARD` | physically implausible (e.g. hardness > 100 Shore A, negative weight) | Error |
| `OUT_OF_RANGE_SOFT` | outside the illustrative typical range | Warning |
| `DUPLICATE_EXACT` | identical to an earlier row in the same file | Warning — first kept, copies quarantined |
| `DUPLICATE_KEY_CONFLICT` | same key, different values in the same file | Error — all copies quarantined |
| `ALREADY_LOADED` | same key and identical values already in clean data | Info — skipped |
| `EXISTING_KEY_CONFLICT` | same key already loaded with different values | Error — quarantined, existing record untouched |
| `UNMATCHED_REFERENCE` | foreign key not found in the loaded parent dataset | Error (optional references: Warning) |
| `REFERENCE_MISMATCH` | batch compound ≠ formulation compound | Error |
| `REFERENCE_CONSISTENCY` | batch compound ≠ order compound; consumed material ≠ lot material; lot QC status Rejected/Quarantine; formulation still Draft, not yet effective, or superseded by a newer version already effective at batch start; test before batch start | Warning |
| `DURATION` / `QUANTITY_LOGIC` | batch longer than 12 h; quantity on hand > quantity received | Warning |

### Field-specific missing-value rules
| Rule | Fields | Action |
|---|---|---|
| reject | IDs, `start_time`, `test_type`, `test_date`, `received_date`, `order_date` | Error → quarantine |
| flag | engineering measurements (`dump_temperature`, `batch_weight`, `result_value`, `mix_time_min`, phr fields …) | Kept blank + Warning; never imputed |
| allow | descriptive fields (`operator_id`, `technician_id`, `storage_location`, `manufacturer` …) | Kept blank + Info |
| label | `priority`, `shift` | Filled with "Not recorded" (logged transformation) — descriptive only, never engineering values |
| ignore | `rated_capacity_kg` (not applicable to non-mixing assets) | Kept blank, no note |

### Unit standards (illustrative)
| Quantity | Standard | Accepted and converted |
|---|---|---|
| Mass | kg | g, lb/lbs, t |
| Temperature | °C | °F, K |
| Tensile strength | MPa | psi, kPa, N/mm² |
| Time | min | s, h |

### Illustrative measurement limits
Hard limits express physical plausibility; soft limits express an illustrative typical
operating window. Both are configured in `schemas.py` and labeled illustrative in the UI.

| Measurement | Hard limits | Soft (typical, illustrative) |
|---|---|---|
| Hardness (Shore A) | 0–100 | 40–90 |
| Tensile strength (MPa) | 0–60 | 5–30 |
| Elongation at break (%) | 0–1500 | 100–800 |
| Mooney viscosity (MU) | 0–200 | 20–120 |
| Specific gravity | 0.5–3.0 | 0.9–1.6 |
| Cure time t90 (min) | 0–120 | 1–30 |
| Dump temperature (°C) | 0–250 | 90–170 |
| Batch weight (kg) | >0–1000 | 50–400 |
| Mix time (min) | >0–120 | 2–15 |

### One-to-many integration rule
Laboratory tests and material consumption are aggregated to batch grain before joining to
production for `integrated_batch_overview`, so each batch appears exactly once. Test-grain
detail is published separately in `integrated_lab_detail`. Tests assert the row count of the
overview equals the number of clean batches.
