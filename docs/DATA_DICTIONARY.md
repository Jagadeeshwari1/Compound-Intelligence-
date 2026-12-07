# Data dictionary

Generated from `compound_intelligence/core/schemas.py` by `scripts/generate_data_dictionary.py`. Do not edit by hand.

All limits and allowed values are ILLUSTRATIVE for a fictional manufacturer.

Req: **Y** = record held in quarantine if blank; **F** = kept blank and flagged (never estimated); **N** = optional.

## 1. Compounds (`clean_compounds`)

Compound grades the plant makes: the master list every order, recipe, batch and specification refers to.

Owner: R&D / compound development. About 20 sample rows. 

| Field | Type | Req | Details |
| --- | --- | --- | --- |
| `compound_code` | TEXT | Y | primary key; Compound grade, e.g. CMP-101 |
| `compound_name` | TEXT | F |  |
| `polymer_family` | TEXT | F | NR, SBR, EPDM, NBR, CR, BR |
| `application` | TEXT | N | Seals, Hoses, Belts, Mounts, Profiles, Other |
| `compound_status` | TEXT | F | Active, Inactive |

## 2. Customers (`clean_customers`)

Customer accounts (fictional names) that place production orders.

Owner: Sales / customer service. About 45 sample rows. 

| Field | Type | Req | Details |
| --- | --- | --- | --- |
| `customer_code` | TEXT | Y | primary key; Customer account, e.g. CUST-014 |
| `customer_name` | TEXT | F |  |
| `region` | TEXT | N | North, South, East, West, Export |
| `segment` | TEXT | N | Automotive, Industrial, Construction, Consumer |

## 3. Raw Materials (`clean_materials`)

Raw-material master: what each material code is, its reorder point and supplier lead time.

Owner: Inventory / material planning. About 22 sample rows. 

| Field | Type | Req | Details |
| --- | --- | --- | --- |
| `material_code` | TEXT | Y | primary key; e.g. RM-NR-SMR20 |
| `material_name` | TEXT | F |  |
| `material_category` | TEXT | F | Polymer, Carbon Black, Filler, Plasticizer, Activator, Curative, Accelerator, Antioxidant, Processing Aid |
| `reorder_point_kg` | REAL | N | plausible 0–1e+06; typical 0–50000 |
| `lead_time_days` | INT | N | plausible 0–365; typical 1–90 |
| `shelf_life_days` | INT | N | plausible 1–3650; typical 90–1095 |

## 4. Equipment & Maintenance (`clean_equipment`)

Asset register for production and laboratory equipment with current maintenance status.

Owner: Maintenance. About 100 sample rows. 

| Field | Type | Req | Details |
| --- | --- | --- | --- |
| `machine_id` | TEXT | Y | primary key; Asset identifier, e.g. MIX-01 |
| `machine_name` | TEXT | N |  |
| `machine_type` | TEXT | F | Internal Mixer, Two-Roll Mill, Extruder, Calender, Batch-Off Unit, Compression Press, Rheometer, Durometer, Tensile Tester, Mooney Viscometer, Density Balance, Weighing Scale, Chiller, Conveyor |
| `area` | TEXT | F | Mixing, Finishing, Laboratory, Utilities, Warehouse |
| `manufacturer` | TEXT | N |  |
| `install_date` | DATE | F |  |
| `equipment_status` | TEXT | F | Active, Under Maintenance, Retired |
| `last_maintenance_date` | DATE | F |  |
| `next_maintenance_due` | DATE | F |  |
| `last_maintenance_type` | TEXT | N | Preventive, Corrective, Calibration, Inspection |
| `downtime_hours_ytd` | REAL | F | plausible 0–8784; typical 0–500 |
| `rated_capacity_kg` | REAL | N | plausible 0–5000; Batch capacity; mixing equipment only |

## 5. Formulations (`clean_formulations`)

Compound recipes by version, with ingredient loadings in phr (parts per hundred rubber).

Owner: R&D / compound development. About 100 sample rows. Loads after: Compounds. Unique business keys: compound_code + version.

| Field | Type | Req | Details |
| --- | --- | --- | --- |
| `formulation_id` | TEXT | Y | primary key; Formulation version, e.g. F-CMP101-V03 |
| `compound_code` | TEXT | Y | → clean_compounds.compound_code; Compound this recipe produces |
| `version` | INT | Y | plausible 1–99 |
| `formulation_status` | TEXT | Y | Approved, Draft, Superseded |
| `effective_date` | DATE | Y |  |
| `polymer_type` | TEXT | F | NR, SBR, EPDM, NBR, CR, BR |
| `polymer_phr` | REAL | F | plausible 0–400; typical 100–100 |
| `carbon_black_phr` | REAL | F | plausible 0–400; typical 0–120 |
| `filler_phr` | REAL | F | plausible 0–400; typical 0–150 |
| `plasticizer_oil_phr` | REAL | F | plausible 0–400; typical 0–80 |
| `zinc_oxide_phr` | REAL | F | plausible 0–400; typical 0–10 |
| `stearic_acid_phr` | REAL | F | plausible 0–400; typical 0–5 |
| `sulfur_phr` | REAL | F | plausible 0–400; typical 0–5 |
| `accelerator_phr` | REAL | F | plausible 0–400; typical 0–6 |
| `antioxidant_phr` | REAL | F | plausible 0–400; typical 0–6 |
| `target_hardness_shore_a` | REAL | F | plausible 0–100; typical 40–90 |
| `target_cure_temp_c` | REAL | F | plausible 0–250; typical 140–200 |

## 6. Specification Limits (`clean_spec_limits`)

Acceptance limits for each compound and lab test, with the dates each version is valid. Lab results are judged against the version in force on the test date. ILLUSTRATIVE limits only.

Owner: Quality. About 124 sample rows. Loads after: Compounds. Unique business keys: compound_code + test_type + effective_from.

| Field | Type | Req | Details |
| --- | --- | --- | --- |
| `spec_id` | TEXT | Y | primary key; Specification line, e.g. SPEC-0001 |
| `compound_code` | TEXT | Y | → clean_compounds.compound_code |
| `test_type` | TEXT | Y | Hardness, Tensile Strength, Elongation at Break, Mooney Viscosity, Specific Gravity, Cure Time t90 |
| `lower_limit` | REAL | N |  |
| `target` | REAL | N |  |
| `upper_limit` | REAL | N |  |
| `unit` | TEXT | N | Shore A, MPa, %, MU, -, min; Blank only for dimensionless tests (specific gravity) |
| `effective_from` | DATE | Y |  |
| `effective_to` | DATE | N |  |

## 7. Production Orders (`clean_production_orders`)

Customer production orders: what compound is needed, how much, and by when.

Owner: Production planning. About 300 sample rows. Loads after: Customers, Compounds. 

| Field | Type | Req | Details |
| --- | --- | --- | --- |
| `order_id` | TEXT | Y | primary key; Production order identifier, e.g. PO-2025-0001 |
| `customer_code` | TEXT | F | → clean_customers.customer_code; Customer account code |
| `compound_code` | TEXT | Y | → clean_compounds.compound_code; Compound ordered, e.g. CMP-101 |
| `ordered_quantity` | REAL | F | stored in kg; plausible 0–100000; typical 50–20000; Quantity ordered |
| `quantity_unit` | TEXT | N | kg, lb … |
| `order_date` | DATE | Y |  |
| `due_date` | DATE | F |  |
| `priority` | TEXT | N (labeled) | High, Normal, Low, Not recorded |
| `order_status` | TEXT | F | Open, In Progress, Completed, Cancelled |

## 8. Inventory & Material Lots (`clean_inventory_lots`)

Raw-material lots received into stock, with quantities, expiry and QC status.

Owner: Inventory / material planning. About 500 sample rows. Loads after: Raw Materials. 

| Field | Type | Req | Details |
| --- | --- | --- | --- |
| `lot_id` | TEXT | Y | primary key; Material lot, e.g. LOT-24-00001 |
| `material_code` | TEXT | Y | → clean_materials.material_code; e.g. RM-NR-SMR20 |
| `material_name` | TEXT | N |  |
| `material_category` | TEXT | F | Polymer, Carbon Black, Filler, Plasticizer, Activator, Curative, Accelerator, Antioxidant, Processing Aid |
| `supplier_code` | TEXT | N |  |
| `received_date` | DATE | Y |  |
| `expiry_date` | DATE | F |  |
| `quantity_received` | REAL | F | stored in kg; plausible 0–100000; typical 5–30000 |
| `quantity_on_hand` | REAL | F | stored in kg; plausible 0–100000 |
| `quantity_unit` | TEXT | N |  |
| `storage_location` | TEXT | N |  |
| `qc_status` | TEXT | F | Released, Quarantine, Rejected |

## 9. Maintenance Events (`clean_maintenance_events`)

Preventive, corrective and calibration work and breakdowns, one row per event, with the downtime each caused.

Owner: Maintenance. About 600 sample rows. Loads after: Equipment & Maintenance. 

| Field | Type | Req | Details |
| --- | --- | --- | --- |
| `event_id` | TEXT | Y | primary key; Maintenance event, e.g. ME-000001 |
| `machine_id` | TEXT | Y | → clean_equipment.machine_id |
| `event_type` | TEXT | Y | Preventive, Corrective, Calibration, Breakdown, Inspection |
| `start_time` | DATETIME | Y |  |
| `end_time` | DATETIME | F |  |
| `downtime_hours` | REAL | F | plausible 0–2000; typical 0–72 |
| `failure_category` | TEXT | N | Mechanical, Electrical, Hydraulic, Sensor, Temperature Control, Other |
| `technician_id` | TEXT | N |  |
| `description` | TEXT | N |  |

## 10. Production Batches (`clean_production_batches`)

Mixing batches with the order, compound, formulation version, machine and process conditions.

Owner: Production. About 1,000 sample rows. Loads after: Compounds, Production Orders, Formulations, Equipment & Maintenance. 

| Field | Type | Req | Details |
| --- | --- | --- | --- |
| `batch_id` | TEXT | Y | primary key; Batch identifier, e.g. B-2025-00001 |
| `order_id` | TEXT | Y | → clean_production_orders.order_id |
| `compound_code` | TEXT | Y | → clean_compounds.compound_code |
| `formulation_id` | TEXT | Y | → clean_formulations.formulation_id |
| `machine_id` | TEXT | Y | → clean_equipment.machine_id |
| `shift` | TEXT | N (labeled) | A, B, C, Not recorded |
| `operator_id` | TEXT | N |  |
| `start_time` | DATETIME | Y |  |
| `end_time` | DATETIME | F |  |
| `batch_weight` | REAL | F | stored in kg; plausible 0–1000; typical 50–400 |
| `weight_unit` | TEXT | N |  |
| `dump_temperature` | REAL | F | stored in °C; plausible 0–250; typical 90–170 |
| `temperature_unit` | TEXT | N |  |
| `mix_time_min` | REAL | F | plausible 0–120; typical 2–15 |
| `rotor_speed_rpm` | REAL | F | plausible 0–200; typical 20–80 |
| `ram_pressure_bar` | REAL | F | plausible 0–20; typical 2–10 |
| `energy_kwh` | REAL | F | plausible 0–1000; typical 5–150 |
| `batch_status` | TEXT | F | Completed, On Hold, Rework, Scrapped |

## 11. Laboratory Tests (`clean_lab_tests`)

Laboratory test results for production batches (one row per test).

Owner: Laboratory / quality. About 2,000 sample rows. Loads after: Production Batches. 

| Field | Type | Req | Details |
| --- | --- | --- | --- |
| `test_id` | TEXT | Y | primary key; Laboratory test identifier, e.g. LT-000001 |
| `batch_id` | TEXT | Y | → clean_production_batches.batch_id |
| `test_type` | TEXT | Y | Hardness, Tensile Strength, Elongation at Break, Mooney Viscosity, Specific Gravity, Cure Time t90 |
| `test_date` | DATETIME | Y |  |
| `result_value` | REAL | F |  |
| `result_unit` | TEXT | N |  |
| `instrument_id` | TEXT | N | → clean_equipment.machine_id (checked, optional) |
| `technician_id` | TEXT | N |  |

## 12. Material Consumption (`clean_material_consumption`)

Which material lots were used in which batch, and how much.

Owner: Production / inventory. About 3,000 sample rows. Loads after: Production Batches, Inventory & Material Lots, Raw Materials. 

| Field | Type | Req | Details |
| --- | --- | --- | --- |
| `consumption_id` | TEXT | Y | primary key; e.g. MC-000001 |
| `batch_id` | TEXT | Y | → clean_production_batches.batch_id |
| `lot_id` | TEXT | Y | → clean_inventory_lots.lot_id |
| `material_code` | TEXT | Y | → clean_materials.material_code |
| `quantity_used` | REAL | F | stored in kg; plausible 0–5000; typical 0.1–400 |
| `quantity_unit` | TEXT | N |  |
| `recorded_at` | DATETIME | F |  |
