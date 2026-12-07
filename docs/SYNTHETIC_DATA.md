# Synthetic dataset

> **Every record in this project is synthetic.** It is produced by
> `compound_intelligence/data/synthetic.py` for a fictional rubber compounding plant. It is not
> TCM data or any company's data, and the specifications are not approved rubber
> specifications. This prototype is independent and not affiliated with or connected to TCM's
> systems. Generated files carry an "ILLUSTRATIVE SYNTHETIC DATA" header.

## Two sizes

| | Sample (`--scale 1`) | Demo (`--scale 20`, the default) |
|---|---|---|
| Purpose | Tests and the committed `data/sample/` CSVs; shows the data-quality pipeline | Realistic plant volume for the live demo |
| Batches | about 1,000 | 19,980 |
| Where | `data/sample/*.csv` (committed) | `demo/compound_intelligence_demo.tar.gz` (committed snapshot); rebuilt files go to `storage/demo_data/` (never committed) |
| Deliberate data problems | 384 (listed in `INJECTED_ISSUES.csv`) | yes, same kinds, at scale |
| Rebuild | `python scripts/generate_sample_data.py` | `python scripts/reset_demo.py` or `python scripts/build_demo_snapshot.py` |

Both are deterministic: seed 42 by default; `--seed N` gives a different but equivalent plant.

## The twelve datasets (clean records in the demo)

| Dataset | Key | Demo records | Links to |
|---|---|---:|---|
| Compounds | `compound_code` | 20 | |
| Customers | `customer_id` | 45 | |
| Raw Materials | `material_code` | 22 | |
| Equipment & Maintenance | `machine_id` | 99 | |
| Formulations | `formulation_id` | 99 | compound, materials (phr recipe) |
| Specification Limits | compound + test + effective date | 123 | compound |
| Production Orders | `production_order_id` | 5,997 | compound, customer |
| Inventory & Material Lots | `lot_id` | 1,995 | material |
| Maintenance Events | `event_id` | 481 | machine |
| Production Batches | `batch_id` | 19,980 | order, formulation, machine |
| Laboratory Tests | `test_id` | 39,942 | batch |
| Material Consumption | consumption line | 59,927 | batch, lot |

Every field is documented in [DATA_DICTIONARY.md](DATA_DICTIONARY.md), generated from
`core/schemas.py`. The demo also holds 61 alerts, 3 trained models and 12 fictional users
(for example "Priya Nair, Quality"); names are invented and have no email or contact details.

## How the plant behaves

- **Period:** production from December 2024 to late September 2025.
- **Assets:** four internal mixers (MIX-01 to MIX-04) and sixteen two-roll mills among 99
  assets.
- **Schedule:** Monday 06:00 to Saturday 06:00, three 8-hour shifts. Batches are scheduled one
  at a time per mixer around maintenance; no two batches overlap on a mixer. At demo scale the
  mixers run about two thirds of their planned time.
- **Stock follows consumption:** older lots are nearly used up; recent deliveries are mostly
  full.
- **Lab results follow an illustrative property model** (`expected_properties()`), plus small
  process effects and noise, so dashboards and models have relationships to find:

| Property | Rises with | Falls with |
|---|---|---|
| Hardness (Shore A) | carbon black, filler, sulfur | oil |
| Tensile strength (MPa) | carbon black | oil |
| Elongation at break (%) | oil | carbon black, filler |
| Mooney viscosity | carbon black, filler | oil |
| Cure time t90 (min) | carbon black (slightly) | accelerator, sulfur |

The coefficients give plausible magnitudes; they are not real compound science. Specification
limits are set around each compound's expected values, and four compounds have hardness specs
tightened from 1 June 2025 (so the "spec in force" depends on the batch date).

## Planted operational problems

Built in on purpose so the demo has something real to find. Nothing tells the app where they
are; detection is the app's job. Figures below are for the demo snapshot.

| | Problem | What the app shows |
|---|---|---|
| **A** | Mixer **MIX-02** missed its preventive maintenance (due 24 Jul 2025). Its dump temperature creeps up about 2 °C a week (capped at 14 °C); mix time, energy, hardness and Mooney drift high; three breakdowns in the last four weeks. | Maintenance 67 days overdue; process readings moved (+13.4 °C); 37 of its last 50 batches unusual; 423 batches with failed first hardness tests; Operations shows it as the slow mixer |
| **B** | Carbon black lot **LOT-25-01848** was released but is off-grade: tensile about 5.5 MPa and elongation about 70% low in every batch that used it. | "Lot LOT-25-01848: 51 batches failed first tensile strength tests"; lots used alongside it are explained away rather than blamed |
| **C** | **Polychloroprene (RM-CR-W)** deliveries fell short and older lots are quarantined after a supplier complaint. | "RM-CR-W: about 7 days of stock left" against a 40-day lead time; Inventory tile at "Act now" |

The sample size has the same scenarios with smaller numbers; see
[`data/sample/PLANTED_SCENARIOS.md`](../data/sample/PLANTED_SCENARIOS.md).

## Deliberate data-quality problems (sample)

`data/sample/INJECTED_ISSUES.csv` lists all 384 problems and how each should be handled, for
example:

| Kind | Examples | Expected handling |
|---|---|---|
| Missing values | missing due date, missing carbon black phr | warning, kept blank, never estimated |
| Invalid values | text in a numeric field, invalid date, impossible maintenance times | error, quarantined |
| Mixed formats | US dates, `DD-Mon-YYYY`, inconsistent status text | standardized, logged |
| Mixed units | °F, psi, lb, t90 in seconds | converted, logged |
| Duplicates | exact duplicate rows; same ID with different values | copy quarantined; both held for review |
| Broken links | unmatched batch, lot or machine IDs | held until the parent record exists |
| Inconsistent limits | lower limit above upper limit | held for review |
| Non-standard headers | `Batch ID` for `batch_id` | mapped, logged |

`tests/test_sample_data.py` loads the sample and checks every listed problem is handled as
expected.

## Using your own synthetic data

Download a template from **Data Sources**, fill it in, and upload on **Data Upload** in the
loading order shown there (compounds first, laboratory tests and consumption last). Do not
upload real company data to a public deployment.
