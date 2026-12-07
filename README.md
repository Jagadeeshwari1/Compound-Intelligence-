# Compound Intelligence

**Manufacturing intelligence and decision support for a fictional rubber compounding plant.**
One application that turns production, laboratory, inventory, equipment and formulation records
into a management overview, an operations dashboard, explainable predictions and reviewable
alerts.

> **Independent prototype with synthetic data.** This is an independent portfolio project. It is
> **not affiliated with, endorsed by or connected to TCM** or any of its systems. Every batch,
> measurement, specification, KPI, alert and prediction is invented by a data generator. None of
> it is real TCM or company data, an approved rubber specification or a basis for real
> decisions. The app shows this notice on every page and in every report.
>
> **Decision support only.** The app never approves or rejects batches, changes machine
> settings or schedules, or orders material. It flags records for review by an authorized
> person.

![Executive overview](docs/images/executive-overview.png)

| Predictions with an honest range and the actual lab result | Alerts with evidence, owner and history |
|---|---|
| ![Predictions](docs/images/predictions.png) | ![Alerts](docs/images/alerts.png) |

## What it does

| Area | Highlights |
|---|---|
| **Executive overview** | A 30-second read: headline, "needs attention first", seven status tiles, drill-down to the records behind every number, Excel report |
| **Operations** | Good output, plan attainment, on-time orders, cycle time, downtime, mixer comparison and plain-English insights, all filterable and downloadable |
| **Predictions** | Hardness estimate with a 90% range next to the actual result; batch quality risk (only after an evidence gate); mixer anomaly detection; full model cards |
| **Alerts** | 17 transparent rules across production, lab, inventory and equipment; evidence, rule, next step, team assignment, review status, notes and history |
| **Data pipeline** | CSV upload with file safety checks, validation, cleaning with a change log, quarantine for review, integration by batch / order / lot / machine IDs, audit trail |

The synthetic plant has three problems planted on purpose (a drifting mixer, an off-grade
carbon black lot, a material shortage). The app finds them without being told.

## Try it

**Live demo:** _add your Streamlit Community Cloud URL here after deploying_ ([how](docs/DEPLOYMENT.md)).

**Run locally** (Python 3.12 or 3.13):

```bash
git clone https://github.com/Jagadeeshwari1/Compound-Intelligence-.git
cd Compound-Intelligence-
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
streamlit run app.py
```

On first start the app unpacks the ready-made synthetic demo (about 20,000 batches, trained
models and alerts) in a few seconds. No database server, credentials or API keys are needed.

## Documentation

| Document | Contents |
|---|---|
| [Application overview](docs/OVERVIEW.md) | Every page, what it shows and the rules behind the figures |
| [Architecture](docs/ARCHITECTURE.md) | Diagram, layers, data flow, storage and design decisions |
| [Synthetic dataset](docs/SYNTHETIC_DATA.md) | The twelve datasets, volumes, property model, planted scenarios, injected data problems |
| [Technology stack](docs/TECH_STACK.md) | Libraries, versions and why each was chosen |
| [Setup and deployment](docs/DEPLOYMENT.md) | Local setup, Streamlit Community Cloud, configuration, verification |
| [Known limitations](docs/LIMITATIONS.md) | What the prototype does not do, and what production would need |
| [Five-minute demo script](docs/DEMO_SCRIPT.md) | What to click and say in an interview |
| [Predictive models](docs/PREDICTIVE_MODELS.md) · [Alerts](docs/ALERTS.md) · [Data dictionary](docs/DATA_DICTIONARY.md) · [Data design](docs/DESIGN.md) · [QA report](docs/QA_REPORT.md) | Detail for reviewers |

## Quality

- **332 automated tests** (pytest) covering ingestion, validation, cleaning, integration,
  KPI arithmetic checked against SQL, leakage rules and time-based splits, alert rules,
  permissions, every page rendering, HTML escaping, deployment packaging and the disclaimer.
- **Browser smoke test** (`scripts/smoke_test.py`, Playwright) drives every major workflow
  against a running server or the deployed URL; 10 of 10 steps pass on a fresh clone.
- Lint: `ruff check .` is clean. Import layering is enforced by a test.

```bash
pip install -r requirements-dev.txt
python -m pytest                                   # unit and page tests
python scripts/smoke_test.py http://localhost:8501 --restore   # browser walk-through
```

## Project layout

```
app.py                  Streamlit entry point
compound_intelligence/  core · db · data · services · ml · alerts · overview · ui (layered)
demo/                   prebuilt synthetic demo snapshot (database, models, raw files)
data/sample/            small synthetic sample CSVs with deliberate data problems
scripts/                rebuild demo, build snapshot, train models, run alert checks, smoke test
tests/                  pytest suite (332 tests)
docs/                   documentation
```

## Data

Portfolio prototype. All data in this repository is synthetic and generated by
`compound_intelligence/data/synthetic.py`; no real company data, credentials or personal
information are included.
