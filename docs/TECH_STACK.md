# Technology stack

All open source, all Python, no paid services, no API keys.

## Runtime (`requirements.txt`, pinned)

| Package | Version | Used for | Why this choice |
|---|---|---|---|
| Python | 3.12 or 3.13 (≥ 3.11 supported) | Everything | One language from data pipeline to UI |
| Streamlit | 1.68.0 | Multi-page UI, forms, caching, file upload | Interactive data app without a separate front end; free hosting on Community Cloud |
| pandas | 3.0.5 | Cleaning, transformation, KPI calculation | Standard for tabular data; readable, testable transforms |
| NumPy | 2.5.3 | Numerical work under pandas and scikit-learn | |
| PyArrow | 26.0.1 | Required by Streamlit to send tables to the browser (pinned for reproducibility) | |
| SQLAlchemy | 2.1.10 | Schema definition, transactions, queries over SQLite | Database-agnostic; moving to PostgreSQL touches only `db/` |
| SQLite | bundled with Python | Storage | Zero setup, file-based, transactional, enforces foreign keys |
| Plotly | 7.2.0 | Interactive charts | Hover, zoom and download in the browser |
| scikit-learn | 1.9.1 | Ridge / logistic baselines, histogram gradient boosting, isolation forest, permutation importance | Mature, well-documented, reproducible pipelines |
| SciPy | 1.18.1 | Required by scikit-learn (pinned so the saved models load identically) | |
| joblib | 1.6.0 | Saving trained model pipelines | Standard scikit-learn persistence; files are SHA-256 checked |
| openpyxl | 3.1.5 | Excel reports and template files | |

Runtime pins match the library versions the demo snapshot's models were trained with (recorded
in the snapshot manifest). If you change them, rebuild the snapshot
(`python scripts/build_demo_snapshot.py`).

## Development (`requirements-dev.txt`)

| Package | Version | Used for |
|---|---|---|
| pytest | 9.1.1 | Unit, integration and page tests (Streamlit `AppTest`) |
| pytest-cov | 7.1.0 | Coverage of the non-UI code |
| ruff | 0.17.6 | Linting and import order |
| Playwright | 1.63.0 | Browser smoke test against a running or deployed app |

## Techniques by area

| Area | Approach |
|---|---|
| Data quality | Rule engine with error / warning / info levels; raw → validated → clean layers; quarantine; full change log and audit trail |
| Integration | Natural keys (batch, order, lot, machine IDs) with database foreign keys; relationship health checks |
| KPIs | One registry of definitions, formulas and status thresholds shared by every page and report |
| Hardness estimate | Group-mean baseline vs ridge regression vs gradient boosting; time-based split and expanding time folds; split-conformal 90% ranges; input-range checks |
| Quality risk | Group-rate baseline vs logistic regression vs gradient boosting; offered only if an evidence gate passes (enough failures, clear gain over the baseline) |
| Anomalies | Per-mixer robust z-scores plus an isolation forest, against each mixer's own reference period |
| Alerts | Deterministic rules with versioned thresholds; model rules only for evaluated, Active models; deduplication |
| Security hygiene | Upload type and size limits, HTML escaping of data, Excel formula-injection protection, XSRF protection, no secrets in the repo |

## Hosting

| | Choice |
|---|---|
| Host | Streamlit Community Cloud (free, deploys from GitHub) |
| Entry point | `app.py` |
| Data on the host | Demo snapshot unpacked into `storage/` on first start; no external database or secrets |
| Alternatives | Any machine with Python: `streamlit run app.py` (see [DEPLOYMENT.md](DEPLOYMENT.md)) |
