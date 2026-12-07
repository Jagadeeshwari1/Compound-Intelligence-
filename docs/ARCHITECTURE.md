# Architecture

A single Streamlit process over a single SQLite database, organised in strict layers. Simple
to run anywhere, with the seams in place to move to a server database or add connectors.

## System and data flow

```mermaid
flowchart LR
    subgraph Sources["Data sources (synthetic)"]
        CSV["CSV uploads<br/>12 datasets"]
        GEN["Synthetic generator<br/>data/synthetic.py"]
        SNAP["Demo snapshot<br/>demo/*.tar.gz"]
    end

    subgraph Pipeline["Data pipeline (one transaction per file)"]
        CHK["File checks<br/>type, size, encoding"]
        RAW["Raw layer<br/>file + rows preserved"]
        VAL["Validation<br/>error / warning / info"]
        CLN["Cleaning<br/>change log"]
        Q["Quarantine<br/>held for review"]
        CLEAN["Clean layer"]
        INT["Integration<br/>batch · order · lot · machine IDs"]
    end

    subgraph Analytics["Analytics"]
        OPS["Operations figures<br/>services/"]
        ML["Models<br/>hardness · risk · anomaly"]
        ALR["Alert engine<br/>17 rules"]
        EXE["Executive overview<br/>and reports"]
    end

    subgraph Store["SQLite + files (storage/)"]
        DB[("compound_intelligence.db")]
        MOD["models/*.joblib<br/>SHA-256 checked"]
        FILES["raw_files/"]
    end

    UI["Streamlit UI<br/>13 pages"]
    USER(("People<br/>review and decide"))

    CSV --> CHK --> RAW --> VAL --> CLN
    CLN -->|errors| Q
    CLN -->|valid / flagged| CLEAN --> INT
    GEN -->|scripts/reset_demo.py| CHK
    SNAP -->|first start| DB
    RAW --- FILES
    INT --> DB
    DB --> OPS & ML & ALR
    ML --- MOD
    ML --> ALR
    OPS & ML & ALR --> EXE
    OPS & ML & ALR & EXE --> UI
    UI <--> USER
    USER -->|assign · note · status| ALR
```

Nothing flows from the app back to machines, schedules or purchasing: people act on what they
see.

## Layers

Each package may import only from its own layer or a lower one. `tests/test_architecture.py`
fails the build if this is broken.

```mermaid
flowchart BT
    core["core<br/>schemas, KPI registry, alert rule book, config, no I/O"]
    db["db<br/>SQLAlchemy schema, repositories, model registry, alert store, snapshot"]
    data["data<br/>ingestion, validation, cleaning, integration, pipeline, reports, generator"]
    services["services<br/>filters, Operations figures and insights"]
    ml["ml<br/>features and time split, estimators, evaluation, training, registry"]
    alerts["alerts<br/>rules, engine, workflow and permissions, context"]
    overview["overview<br/>area status, drill-down, executive report"]
    ui["ui<br/>pages, components, charts, navigation, global filters"]
    core --> db --> data --> services --> ml --> alerts --> overview --> ui
```

| Layer | Responsibility | Key modules |
|---|---|---|
| core | Single sources of truth, pure Python | `schemas.py`, `kpi_definitions.py`, `alert_rules.py`, `config.py`, `permissions.py` |
| db | Persistence and the only SQL | `database.py`, `repositories.py`, `migrations.py`, `model_registry.py`, `alert_store.py`, `snapshot.py` |
| data | Getting data in safely | `ingestion.py`, `validation.py`, `cleaning.py`, `integration.py`, `pipeline.py`, `reporting.py`, `synthetic.py` |
| services | Operational analytics | `filters.py`, `operations.py` |
| ml | Predictive models | `features.py`, `estimators.py`, `evaluation.py`, `supervised.py`, `anomaly.py`, `registry.py` |
| alerts | Recommendations and review | `rules.py`, `engine.py`, `workflow.py`, `context.py` |
| overview | Management view | `executive.py`, `reports.py` |
| ui | Presentation only | `pages/*`, `components.py`, `charts.py`, `navigation.py` |

## Storage

| Item | Where | Notes |
|---|---|---|
| Database | `storage/compound_intelligence.db` | SQLite, schema version 3; raw, validated and clean tables per dataset plus app tables (users, alerts, alert history, models, predictions, audit log) |
| Models | `storage/models/<model>/<model>-v001.joblib` | Registered with a SHA-256 fingerprint; refused if the file changes |
| Original uploads | `storage/raw_files/` | Kept unchanged; paths stored relative to `storage/` |
| Demo snapshot | `demo/compound_intelligence_demo.tar.gz` | Database + models + raw files + manifest; checked before install |

`storage/` is created at runtime and never committed. Its location comes from
`CI_STORAGE_DIR`; the database URL from `CI_DATABASE_URL` (see [DEPLOYMENT.md](DEPLOYMENT.md)).

## Key design decisions

| Decision | Why |
|---|---|
| Streamlit, one process | Fastest path to a usable multi-page app for a prototype; no front-end build |
| SQLite via SQLAlchemy | Zero setup; foreign keys and transactions; SQLAlchemy keeps a later move to PostgreSQL contained in `db/` |
| Raw → validated → clean layers | Nothing is lost; every change is explainable; bad records are held, not dropped |
| One KPI registry | The same number means the same thing on every page and in every report |
| Rules first, ML second | Alerts must be explainable; model-based rules run only for models that passed evaluation |
| Time-based validation | Batches are chronological; random splits would leak the future |
| Prebuilt demo snapshot | A cold build takes about 3 minutes; the snapshot gives an identical demo in seconds on any host |
| Decision support only | No code path changes a batch status, machine, schedule or purchase |

## Request lifecycle (one page view)

1. `app.py` sets the page, installs the demo snapshot on first start (once per server), checks
   the schema version and renders the disclaimer.
2. The selected page module reads through `db/repositories.py` (cached with `st.cache_data`
   for heavy integration and overview queries).
3. Figures come from `services`, `ml`, `alerts` or `overview`; the page only formats them and
   escapes any data shown as HTML.
4. User actions (upload, assign, note, retrain) go through the same layers and are written to
   the audit trail.
