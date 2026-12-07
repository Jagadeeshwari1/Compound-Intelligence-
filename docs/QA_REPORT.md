# Quality assurance and UX review (Phase 7)

ILLUSTRATIVE SYNTHETIC DATA. The review used the 1,000-batch sample (automated tests) and the
20,000-batch demo (seed 42) for calculations, speed and screenshots.

## Test results

| | Before the review | After the review |
|---|---|---|
| Automated tests | 307 passed, 0 failed | **321 passed, 0 failed** (14 new regression tests) |
| Lint (ruff) | clean | clean |
| Coverage, non-interface code | 96% | 96% |

Two existing tests were updated on purpose because wording they matched was replaced with
plain language: "Not seen in training" became "Not seen in the past data", and the
old-database message now says "data format". The Phase 4 page test failed once until that
update; nothing else failed.

## Bugs found and fixed

| # | Area | Problem | Fix | Guarded by |
|---|---|---|---|---|
| 1 | File upload safety | Identifiers were not checked for allowed characters. A compound code such as `<img src=x onerror=…>` loaded with only a warning and could run script where cards render data as HTML. | New validation rule `ID_FORMAT`: letters, digits and `- _ . /` only, up to 64 characters, otherwise the row is held (quarantined). All sample identifiers already comply. | `test_identifiers_with_html_or_odd_characters_are_held` |
| 2 | Error handling / security | Data values (codes, names, alert titles, upload file names) were inserted unescaped into HTML cards, badges, tiles and sentences on six pages. | One helper (`ui.esc`) escapes every value. Only HTML the app builds itself (`ui.Safe`: badges, layout) passes through. | `test_html_from_data_is_escaped_in_cards_and_badges`, `test_uploaded_file_names_are_not_rendered_as_html` |
| 3 | Error handling | A damaged database file crashed the app at start with a raw SQLAlchemy error and no menu. | The database layer reports a plain `DatabaseError` with a kind (old version, unreadable, unwritable). The app keeps its menu and explains what to do. | `test_damaged_database_file_gives_a_plain_message`, `test_app_keeps_its_menu_when_the_database_is_damaged` |
| 4 | Error handling / wording | A database from an older version said "could not be reached … contact your administrator" (wrong and alarming), with "schema" jargon and a double full stop. | The title now says what happened ("made by an older version of the app"), followed by one instruction. | `test_old_database_version_is_explained` |
| 5 | ML reliability | Values typed into "Try your own values" were not limited. Extreme inputs gave impossible hardness estimates (274 Shore A, −365,649 Shore A). | The input boxes are limited to physical values. There is no estimate when an input is far outside the past data, or when a result would be off the 0–100 scale; the page says why instead. Recorded batches still get an estimate with a caution, which is the honest signal on the drifting mixer. | `test_far_out_typed_values_get_no_estimate`, `test_recorded_batches_never_show_off_scale_estimates`, `test_typed_in_inputs_have_physical_limits` |
| 6 | Performance | Data Integration re-read up to 60,000 rows and rebuilt its CSV downloads on every click (about 8 s per view, even on revisits). | Reads, link checks and CSV files are cached by data version. The screen shows the first 2,000 rows (downloads keep everything). | measured below |
| 7 | Performance | The Executive overview computed the Operations figures four times per view, and checked "was this batch tested?" against a Python set (slow with the newer pandas text type). About 2 s per view. | One calculation pass, a faster lookup, and the overview cached per filter selection. | `test_overview_computes_operations_figures_in_one_pass` |
| 8 | Responsive layout | On tablets, four tiles or cards per row were too narrow: words broke mid-word and buttons were cut off. On phones the sidebar opened over the page. | Rows wrap to two per row below 1,100 px and one per row below 640 px. The sidebar collapses on small screens. The tile button is shortened to "Details". | screenshots below |
| 9 | Test hygiene | Tests left database connections open ("unclosed database" warnings). | `Database.close()` releases connections. The app itself keeps one shared connection. | `test_database_connections_can_be_closed` |

## What was checked and found sound

- **Database integrity** (demo database):
  - SQLite integrity check: ok. Foreign-key check: no violations; foreign keys are enforced on
    every connection.
  - No orphan batches, lab results or consumption records, and no duplicate keys.
  - Every alert has its history, and exactly one model per target is in use.
  - The single lot with more on hand than received is flagged with a plain note.
- **Data processing:** hostile files were all refused or flagged with plain messages and none
  crashed the app. The files tried:
  - an empty file;
  - a binary file renamed `.csv`;
  - an `.exe`;
  - a path-traversal file name;
  - a header-only file;
  - Latin-1 encoding;
  - a 300 KB field;
  - unclosed quotes;
  - spreadsheet formulas;
  - the wrong dataset;
  - a file of blank lines.

  Re-uploading an identical file is blocked as a duplicate.
- **Dashboard calculations:** eight headline figures were recalculated directly in SQL on the
  20,000-batch demo, independently of the app's code, and all matched exactly:
  - good output;
  - batches completed;
  - rework and scrap;
  - out-of-spec batches;
  - first-pass yield;
  - open and high-priority alerts;
  - breakdowns.
- **ML reliability:**
  - Training twice on the same data gives identical models, metrics and importance.
  - Missing model files, unknown compounds or mixers and blank inputs are handled with
    messages.
  - The risk model's evidence check and its low-probability caveat are unchanged and
    documented.
- **Empty and broken states:** all 13 pages were opened in each state. They run without
  errors in the first three; in the last two every page shows the plain database message and
  the menu still works:
  - an empty database;
  - data with no models and no alerts;
  - model files deleted;
  - an old database version;
  - a damaged database file.

## Speed (20,000-batch demo, after a first visit)

| Page | Before | After |
|---|---|---|
| Executive overview (revisit) | 2.0 s | **0.4 s** |
| Data Integration (revisit) | 7.9 s | **under 1.5 s** |
| Operations | 1.8 s | 2.1 s (unchanged within noise) |
| Predictions, Alerts | 3–4 s first visit | unchanged |

The first visit to each page after starting the server is slow while results are cached (up
to about 10 s on the full demo). `docs/DEMO_SCRIPT.md` covers warming the pages up before
presenting.

## UX review by role

**Production manager.** On the Executive overview, the headline, the attention list and the
seven tiles answer "how are we doing?" in under 30 seconds.
- Changed: the tablet and phone layouts, and the tile button ("Details").
- Checked: every "Act now" item says what the target is, and drill-downs lead to records or
  to a filtered alert list.

**Laboratory technician.** The Upload, Validation and Alerts pages were read for plain
language.
- Upload explains each step, and problems are described in words. Internal rule codes are
  hidden.
- The new identifier rule explains what to change.
- "Pipeline Monitoring" was renamed **Data Loading Status**.

**R&D engineer.** Predictions → "Try your own values" and Model details.
- The input boxes now have physical limits, and far-out values get a reason instead of a
  number.
- Model details now leads with plain measures: typical miss in Shore A, share of results
  within ±2, how many High-risk batches really failed, and failures caught.
- MAE, RMSE, R², ROC AUC, Brier score, algorithm class names, file fingerprints and the
  validation design moved into a **Technical details (for data analysts)** box.
- "Isolation forest" is now the "pattern detector", and "typical spreads" is now "normal
  variation".

A test (`test_main_screens_avoid_technical_language`) fails if statistical or programming
terms appear on the main screens outside those boxes.

## Synthetic-data disclaimer

- One banner at the top of every page: **"Prototype with synthetic data.** Every batch,
  measurement, specification, KPI, alert and prediction in this app is invented for
  demonstration…". It replaces the 13 separate page notices.
- A short version sits in the sidebar.
- The text also appears in the Excel executive report and the validation report.
- Tests check that the banner appears exactly once on every page and that it is in the
  reports.

## Known limitations (unchanged, documented)

- **No real sign-in.** The acting user is chosen on the Alerts page; permissions are still
  enforced in code.
- **The risk model mainly learns the planted mixer drift** and its probabilities run low (see
  `docs/PREDICTIVE_MODELS.md`). The test figures are somewhat optimistic because one input
  was added after a first look at the test period.
- **Checks run on demand only:** alert checks and retraining run from a button or a script.
  There is no schedule and no notifications.
- **Reports are Excel and CSV.**

## Deployment check (interview release 1.0.0)

The `deploy` branch was verified as a new host would run it: fresh clone, fresh Python 3.12
environment with `requirements.txt` only, empty storage. The demo snapshot installed on first
start and `scripts/smoke_test.py --restore` passed 10 of 10 browser steps (details in
[DEPLOYMENT.md](DEPLOYMENT.md#5-verification-performed)).

Fixed during this check: the **Data Upload** buttons "See the validation report →" and
"See records held for review →" and the **Data Sources** upload button did nothing, because they still
used the navigation key from before Phase 6. They now navigate correctly, with regression
tests. Out-of-range input messages on Predictions now show numbers with consistent precision.
