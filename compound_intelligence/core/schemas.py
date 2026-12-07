"""Dataset and field specifications — the single source of truth.

Every validation rule, cleaning rule, database column and UI description is derived from
these specifications. All measurement limits are ILLUSTRATIVE ONLY: they express physical
plausibility (hard limits) and a typical operating window (soft limits) for a fictional
manufacturer, not approved rubber specifications.
"""
from __future__ import annotations

from dataclasses import dataclass, field

# Missing-value rules
REJECT = "reject"  # error -> quarantine
FLAG = "flag"      # keep blank, warning (engineering measurements: never imputed)
ALLOW = "allow"    # keep blank, info (descriptive fields)
LABEL = "label"    # fill with "Not recorded" (descriptive categories only), logged
IGNORE = "ignore"  # blank is expected (not applicable); no note

NOT_RECORDED = "Not recorded"


@dataclass(frozen=True)
class FieldSpec:
    name: str
    label: str
    dtype: str  # id | text | category | int | float | date | datetime | unit
    description: str = ""
    required_column: bool = True
    missing_rule: str = ALLOW
    aliases: tuple[str, ...] = ()
    allowed: tuple[str, ...] = ()
    category_strict: bool = False          # invalid category -> error (else warning)
    kind: str | None = None                # quantity kind for unit conversion
    unit_field: str | None = None          # field holding this measurement's unit
    hard_min: float | None = None
    hard_max: float | None = None
    hard_min_exclusive: bool = False
    soft_min: float | None = None
    soft_max: float | None = None
    references: tuple[str, str] | None = None  # (dataset_key, field)
    reference_required: bool = True        # unmatched -> error (else warning)
    future_allowed: bool = False


@dataclass(frozen=True)
class CategoryMeasurement:
    """A measurement whose unit and limits depend on a category (e.g. lab test type)."""

    value_field: str
    unit_field: str
    category_field: str
    # category -> (kind, hard_min, hard_max, soft_min, soft_max)
    specs: dict[str, tuple[str, float, float, float, float]]


@dataclass(frozen=True)
class DatasetSpec:
    key: str
    label: str
    description: str
    owner: str
    primary_key: str
    fields: tuple[FieldSpec, ...]
    depends_on: tuple[str, ...] = ()
    sample_file: str = ""
    category_measurement: CategoryMeasurement | None = None
    approx_rows: int = 0
    indexes: tuple[str, ...] = field(default=())
    # Natural keys that must be unique besides the primary key, e.g. (compound_code, version)
    unique_together: tuple[tuple[str, ...], ...] = field(default=())

    @property
    def field_names(self) -> list[str]:
        return [f.name for f in self.fields]

    def get(self, name: str) -> FieldSpec:
        for f in self.fields:
            if f.name == name:
                return f
        raise KeyError(name)

    @property
    def required_columns(self) -> list[str]:
        return [f.name for f in self.fields if f.required_column]

    @property
    def raw_table(self) -> str:
        return f"raw_{self.key}"

    @property
    def validated_table(self) -> str:
        return f"validated_{self.key}"

    @property
    def clean_table(self) -> str:
        return f"clean_{self.key}"


def _id(name, label, description="", **kw):
    kw.setdefault("missing_rule", REJECT)
    return FieldSpec(name, label, "id", description, **kw)


# ---------------------------------------------------------------------------------------
# Dataset definitions
# ---------------------------------------------------------------------------------------

POLYMER_FAMILIES = ("NR", "SBR", "EPDM", "NBR", "CR", "BR")
MATERIAL_CATEGORIES = ("Polymer", "Carbon Black", "Filler", "Plasticizer", "Activator",
                       "Curative", "Accelerator", "Antioxidant", "Processing Aid")

COMPOUNDS = DatasetSpec(
    key="compounds",
    label="Compounds",
    description="Compound grades the plant makes: the master list every order, recipe, batch "
                "and specification refers to.",
    owner="R&D / compound development",
    primary_key="compound_code",
    sample_file="compounds.csv",
    approx_rows=20,
    fields=(
        _id("compound_code", "Compound", "Compound grade, e.g. CMP-101",
            aliases=("compound", "compound id", "grade")),
        FieldSpec("compound_name", "Compound name", "text", missing_rule=FLAG,
                  aliases=("name", "description")),
        FieldSpec("polymer_family", "Polymer family", "category", missing_rule=FLAG,
                  allowed=POLYMER_FAMILIES, aliases=("polymer",)),
        FieldSpec("application", "Application", "category", missing_rule=ALLOW,
                  allowed=("Seals", "Hoses", "Belts", "Mounts", "Profiles", "Other")),
        FieldSpec("compound_status", "Status", "category", missing_rule=FLAG,
                  allowed=("Active", "Inactive"), aliases=("status",)),
    ),
)

CUSTOMERS = DatasetSpec(
    key="customers",
    label="Customers",
    description="Customer accounts (fictional names) that place production orders.",
    owner="Sales / customer service",
    primary_key="customer_code",
    sample_file="customers.csv",
    approx_rows=45,
    fields=(
        _id("customer_code", "Customer", "Customer account, e.g. CUST-014",
            aliases=("customer", "customer id", "account")),
        FieldSpec("customer_name", "Customer name", "text", missing_rule=FLAG,
                  aliases=("name",)),
        FieldSpec("region", "Region", "category", missing_rule=ALLOW,
                  allowed=("North", "South", "East", "West", "Export")),
        FieldSpec("segment", "Segment", "category", missing_rule=ALLOW,
                  allowed=("Automotive", "Industrial", "Construction", "Consumer")),
    ),
)

MATERIALS = DatasetSpec(
    key="materials",
    label="Raw Materials",
    description="Raw-material master: what each material code is, its reorder point and "
                "supplier lead time.",
    owner="Inventory / material planning",
    primary_key="material_code",
    sample_file="materials.csv",
    approx_rows=22,
    fields=(
        _id("material_code", "Material code", "e.g. RM-NR-SMR20", aliases=("material",)),
        FieldSpec("material_name", "Material name", "text", missing_rule=FLAG,
                  aliases=("name",)),
        FieldSpec("material_category", "Category", "category", missing_rule=FLAG,
                  allowed=MATERIAL_CATEGORIES, aliases=("category",)),
        FieldSpec("reorder_point_kg", "Reorder point (kg)", "float", missing_rule=ALLOW,
                  hard_min=0, hard_max=1_000_000, soft_min=0, soft_max=50_000,
                  aliases=("reorder point",)),
        FieldSpec("lead_time_days", "Lead time (days)", "int", missing_rule=ALLOW,
                  hard_min=0, hard_max=365, soft_min=1, soft_max=90, aliases=("lead time",)),
        FieldSpec("shelf_life_days", "Shelf life (days)", "int", missing_rule=ALLOW,
                  hard_min=1, hard_max=3650, soft_min=90, soft_max=1095,
                  aliases=("shelf life",)),
    ),
)


PRODUCTION_ORDERS = DatasetSpec(
    key="production_orders",
    label="Production Orders",
    description="Customer production orders: what compound is needed, how much, and by when.",
    owner="Production planning",
    primary_key="order_id",
    sample_file="production_orders.csv",
    approx_rows=300,
    depends_on=("customers", "compounds"),
    indexes=("compound_code", "customer_code"),
    fields=(
        _id("order_id", "Order ID", "Production order identifier, e.g. PO-2025-0001",
            aliases=("order id", "order no", "order number", "production order", "po number")),
        _id("customer_code", "Customer", "Customer account code", missing_rule=FLAG,
            references=("customers", "customer_code"), aliases=("customer", "customer id")),
        _id("compound_code", "Compound", "Compound ordered, e.g. CMP-101",
            references=("compounds", "compound_code"), aliases=("compound", "compound id")),
        FieldSpec("ordered_quantity", "Ordered quantity", "float", "Quantity ordered",
                  missing_rule=FLAG, kind="mass", unit_field="quantity_unit",
                  hard_min=0, hard_min_exclusive=True, hard_max=100000,
                  soft_min=50, soft_max=20000, aliases=("quantity", "order quantity")),
        FieldSpec("quantity_unit", "Quantity unit", "unit", "kg, lb …", aliases=("unit", "uom")),
        FieldSpec("order_date", "Order date", "date", missing_rule=REJECT),
        FieldSpec("due_date", "Due date", "date", missing_rule=FLAG, future_allowed=True),
        FieldSpec("priority", "Priority", "category", missing_rule=LABEL,
                  allowed=("High", "Normal", "Low", NOT_RECORDED)),
        FieldSpec("order_status", "Order status", "category", missing_rule=FLAG,
                  allowed=("Open", "In Progress", "Completed", "Cancelled"),
                  aliases=("status",)),
    ),
)

PHR = dict(missing_rule=FLAG, hard_min=0, hard_max=400)

FORMULATIONS = DatasetSpec(
    key="formulations",
    label="Formulations",
    description="Compound recipes by version, with ingredient loadings in phr "
                "(parts per hundred rubber).",
    owner="R&D / compound development",
    primary_key="formulation_id",
    sample_file="formulations.csv",
    approx_rows=100,
    depends_on=("compounds",),
    indexes=("compound_code",),
    unique_together=(("compound_code", "version"),),
    fields=(
        _id("formulation_id", "Formulation ID", "Formulation version, e.g. F-CMP101-V03",
            aliases=("formulation", "formulation id", "recipe id")),
        _id("compound_code", "Compound", "Compound this recipe produces",
            references=("compounds", "compound_code"), aliases=("compound",)),
        FieldSpec("version", "Version", "int", missing_rule=REJECT, hard_min=1, hard_max=99,
                  aliases=("version number", "rev")),
        FieldSpec("formulation_status", "Status", "category", missing_rule=REJECT,
                  allowed=("Approved", "Draft", "Superseded"), category_strict=True,
                  aliases=("status",)),
        FieldSpec("effective_date", "Effective date", "date", missing_rule=REJECT,
                  future_allowed=True),
        FieldSpec("polymer_type", "Polymer type", "category", missing_rule=FLAG,
                  allowed=POLYMER_FAMILIES),
        FieldSpec("polymer_phr", "Polymer (phr)", "float", soft_min=100, soft_max=100, **PHR),
        FieldSpec("carbon_black_phr", "Carbon black (phr)", "float", soft_min=0, soft_max=120, **PHR),
        FieldSpec("filler_phr", "Mineral filler (phr)", "float", soft_min=0, soft_max=150, **PHR),
        FieldSpec("plasticizer_oil_phr", "Plasticizer oil (phr)", "float", soft_min=0, soft_max=80, **PHR),
        FieldSpec("zinc_oxide_phr", "Zinc oxide (phr)", "float", soft_min=0, soft_max=10, **PHR),
        FieldSpec("stearic_acid_phr", "Stearic acid (phr)", "float", soft_min=0, soft_max=5, **PHR),
        FieldSpec("sulfur_phr", "Sulfur (phr)", "float", soft_min=0, soft_max=5, **PHR),
        FieldSpec("accelerator_phr", "Accelerator (phr)", "float", soft_min=0, soft_max=6, **PHR),
        FieldSpec("antioxidant_phr", "Antioxidant (phr)", "float", soft_min=0, soft_max=6, **PHR),
        FieldSpec("target_hardness_shore_a", "Target hardness (Shore A)", "float",
                  missing_rule=FLAG, hard_min=0, hard_max=100, soft_min=40, soft_max=90),
        FieldSpec("target_cure_temp_c", "Target cure temperature (°C)", "float",
                  missing_rule=FLAG, hard_min=0, hard_max=250, soft_min=140, soft_max=200),
    ),
)

EQUIPMENT = DatasetSpec(
    key="equipment",
    label="Equipment & Maintenance",
    description="Asset register for production and laboratory equipment with current "
                "maintenance status.",
    owner="Maintenance",
    primary_key="machine_id",
    sample_file="equipment.csv",
    approx_rows=100,
    indexes=("machine_type",),
    fields=(
        _id("machine_id", "Machine ID", "Asset identifier, e.g. MIX-01",
            aliases=("machine", "machine id", "asset id", "equipment id")),
        FieldSpec("machine_name", "Machine name", "text"),
        FieldSpec("machine_type", "Machine type", "category", missing_rule=FLAG,
                  allowed=("Internal Mixer", "Two-Roll Mill", "Extruder", "Calender",
                           "Batch-Off Unit", "Compression Press", "Rheometer", "Durometer",
                           "Tensile Tester", "Mooney Viscometer", "Density Balance",
                           "Weighing Scale", "Chiller", "Conveyor")),
        FieldSpec("area", "Area", "category", missing_rule=FLAG,
                  allowed=("Mixing", "Finishing", "Laboratory", "Utilities", "Warehouse")),
        FieldSpec("manufacturer", "Manufacturer", "text"),
        FieldSpec("install_date", "Install date", "date", missing_rule=FLAG),
        FieldSpec("equipment_status", "Status", "category", missing_rule=FLAG,
                  allowed=("Active", "Under Maintenance", "Retired"), aliases=("status",)),
        FieldSpec("last_maintenance_date", "Last maintenance", "date", missing_rule=FLAG),
        FieldSpec("next_maintenance_due", "Next maintenance due", "date", missing_rule=FLAG,
                  future_allowed=True),
        FieldSpec("last_maintenance_type", "Last maintenance type", "category",
                  allowed=("Preventive", "Corrective", "Calibration", "Inspection")),
        FieldSpec("downtime_hours_ytd", "Downtime YTD (h)", "float", missing_rule=FLAG,
                  hard_min=0, hard_max=8784, soft_min=0, soft_max=500),
        FieldSpec("rated_capacity_kg", "Rated capacity (kg)", "float", missing_rule=IGNORE,
                  hard_min=0, hard_max=5000, required_column=False,
                  description="Batch capacity; mixing equipment only"),
    ),
)

INVENTORY_LOTS = DatasetSpec(
    key="inventory_lots",
    label="Inventory & Material Lots",
    description="Raw-material lots received into stock, with quantities, expiry and QC status.",
    owner="Inventory / material planning",
    primary_key="lot_id",
    sample_file="inventory_lots.csv",
    approx_rows=500,
    depends_on=("materials",),
    indexes=("material_code",),
    fields=(
        _id("lot_id", "Lot ID", "Material lot, e.g. LOT-24-00001",
            aliases=("lot", "lot id", "lot number", "material lot")),
        _id("material_code", "Material code", "e.g. RM-NR-SMR20",
            references=("materials", "material_code"), aliases=("material",)),
        FieldSpec("material_name", "Material name", "text"),
        FieldSpec("material_category", "Category", "category", missing_rule=FLAG,
                  allowed=MATERIAL_CATEGORIES),
        FieldSpec("supplier_code", "Supplier", "text", aliases=("supplier",)),
        FieldSpec("received_date", "Received date", "date", missing_rule=REJECT),
        FieldSpec("expiry_date", "Expiry date", "date", missing_rule=FLAG, future_allowed=True),
        FieldSpec("quantity_received", "Quantity received", "float", missing_rule=FLAG,
                  kind="mass", unit_field="quantity_unit", hard_min=0, hard_min_exclusive=True,
                  hard_max=100000, soft_min=5, soft_max=30000),
        FieldSpec("quantity_on_hand", "Quantity on hand", "float", missing_rule=FLAG,
                  kind="mass", unit_field="quantity_unit", hard_min=0, hard_max=100000),
        FieldSpec("quantity_unit", "Quantity unit", "unit", aliases=("unit", "uom")),
        FieldSpec("storage_location", "Storage location", "text", aliases=("location",)),
        FieldSpec("qc_status", "QC status", "category", missing_rule=FLAG,
                  allowed=("Released", "Quarantine", "Rejected")),
    ),
)

PRODUCTION_BATCHES = DatasetSpec(
    key="production_batches",
    label="Production Batches",
    description="Mixing batches with the order, compound, formulation version, machine and "
                "process conditions.",
    owner="Production",
    primary_key="batch_id",
    sample_file="production_batches.csv",
    approx_rows=1000,
    depends_on=("compounds", "production_orders", "formulations", "equipment"),
    indexes=("order_id", "formulation_id", "machine_id", "compound_code", "start_time"),
    fields=(
        _id("batch_id", "Batch ID", "Batch identifier, e.g. B-2025-00001",
            aliases=("batch", "batch id", "batch no", "batch number")),
        _id("order_id", "Order ID", references=("production_orders", "order_id"),
            aliases=("order", "order id", "production order")),
        _id("compound_code", "Compound", references=("compounds", "compound_code"),
            aliases=("compound",)),
        _id("formulation_id", "Formulation ID", references=("formulations", "formulation_id"),
            aliases=("formulation", "formulation id", "recipe id")),
        _id("machine_id", "Machine ID", references=("equipment", "machine_id"),
            aliases=("machine", "machine id", "mixer")),
        FieldSpec("shift", "Shift", "category", missing_rule=LABEL,
                  allowed=("A", "B", "C", NOT_RECORDED)),
        FieldSpec("operator_id", "Operator", "text", aliases=("operator",)),
        FieldSpec("start_time", "Start time", "datetime", missing_rule=REJECT,
                  aliases=("start", "start date")),
        FieldSpec("end_time", "End time", "datetime", missing_rule=FLAG, aliases=("end",)),
        FieldSpec("batch_weight", "Batch weight", "float", missing_rule=FLAG, kind="mass",
                  unit_field="weight_unit", hard_min=0, hard_min_exclusive=True, hard_max=1000,
                  soft_min=50, soft_max=400, aliases=("weight",)),
        FieldSpec("weight_unit", "Weight unit", "unit"),
        FieldSpec("dump_temperature", "Dump temperature", "float", missing_rule=FLAG,
                  kind="temperature", unit_field="temperature_unit", hard_min=0, hard_max=250,
                  soft_min=90, soft_max=170, aliases=("dump temp", "temperature")),
        FieldSpec("temperature_unit", "Temperature unit", "unit", aliases=("temp unit",)),
        FieldSpec("mix_time_min", "Mix time (min)", "float", missing_rule=FLAG,
                  hard_min=0, hard_min_exclusive=True, hard_max=120, soft_min=2, soft_max=15,
                  aliases=("mix time",)),
        FieldSpec("rotor_speed_rpm", "Rotor speed (rpm)", "float", missing_rule=FLAG,
                  hard_min=0, hard_max=200, soft_min=20, soft_max=80),
        FieldSpec("ram_pressure_bar", "Ram pressure (bar)", "float", missing_rule=FLAG,
                  hard_min=0, hard_max=20, soft_min=2, soft_max=10),
        FieldSpec("energy_kwh", "Mixing energy (kWh)", "float", missing_rule=FLAG,
                  hard_min=0, hard_max=1000, soft_min=5, soft_max=150),
        FieldSpec("batch_status", "Batch status", "category", missing_rule=FLAG,
                  allowed=("Completed", "On Hold", "Rework", "Scrapped"), aliases=("status",)),
    ),
)

LAB_TEST_SPECS = {
    # test type: (kind, hard_min, hard_max, soft_min, soft_max) — ILLUSTRATIVE
    "Hardness": ("hardness", 0, 100, 40, 90),
    "Tensile Strength": ("stress", 0, 60, 5, 30),
    "Elongation at Break": ("percent", 0, 1500, 100, 800),
    "Mooney Viscosity": ("mooney", 0, 200, 20, 120),
    "Specific Gravity": ("dimensionless", 0.5, 3.0, 0.9, 1.6),
    "Cure Time t90": ("time", 0, 120, 1, 30),
}

LAB_TESTS = DatasetSpec(
    key="lab_tests",
    label="Laboratory Tests",
    description="Laboratory test results for production batches (one row per test).",
    owner="Laboratory / quality",
    primary_key="test_id",
    sample_file="lab_tests.csv",
    approx_rows=2000,
    depends_on=("production_batches",),
    indexes=("batch_id", "test_type", "instrument_id"),
    category_measurement=CategoryMeasurement("result_value", "result_unit", "test_type",
                                             LAB_TEST_SPECS),
    fields=(
        _id("test_id", "Test ID", "Laboratory test identifier, e.g. LT-000001",
            aliases=("test id", "test no", "sample id")),
        _id("batch_id", "Batch ID", references=("production_batches", "batch_id"),
            aliases=("batch", "batch id", "batch no")),
        FieldSpec("test_type", "Test type", "category", missing_rule=REJECT,
                  allowed=tuple(LAB_TEST_SPECS), category_strict=True,
                  aliases=("test", "test name", "property")),
        FieldSpec("test_date", "Test date", "datetime", missing_rule=REJECT,
                  aliases=("tested on", "test time")),
        FieldSpec("result_value", "Result", "float", missing_rule=FLAG,
                  aliases=("result", "value", "measurement")),
        FieldSpec("result_unit", "Result unit", "unit", aliases=("unit", "units")),
        FieldSpec("instrument_id", "Instrument ID", "id", missing_rule=ALLOW,
                  references=("equipment", "machine_id"), reference_required=False,
                  aliases=("instrument",)),
        FieldSpec("technician_id", "Technician", "text", aliases=("technician", "tested by")),
    ),
)

MATERIAL_CONSUMPTION = DatasetSpec(
    key="material_consumption",
    label="Material Consumption",
    description="Which material lots were used in which batch, and how much.",
    owner="Production / inventory",
    primary_key="consumption_id",
    sample_file="material_consumption.csv",
    approx_rows=3000,
    depends_on=("production_batches", "inventory_lots", "materials"),
    indexes=("batch_id", "lot_id", "material_code"),
    fields=(
        _id("consumption_id", "Consumption ID", "e.g. MC-000001",
            aliases=("consumption id", "issue id", "transaction id")),
        _id("batch_id", "Batch ID", references=("production_batches", "batch_id"),
            aliases=("batch", "batch id")),
        _id("lot_id", "Lot ID", references=("inventory_lots", "lot_id"),
            aliases=("lot", "lot id", "material lot")),
        _id("material_code", "Material code", references=("materials", "material_code"),
            aliases=("material",)),
        FieldSpec("quantity_used", "Quantity used", "float", missing_rule=FLAG, kind="mass",
                  unit_field="quantity_unit", hard_min=0, hard_min_exclusive=True,
                  hard_max=5000, soft_min=0.1, soft_max=400, aliases=("quantity",)),
        FieldSpec("quantity_unit", "Quantity unit", "unit", aliases=("unit", "uom")),
        FieldSpec("recorded_at", "Recorded at", "datetime", missing_rule=FLAG),
    ),
)

SPEC_LIMITS = DatasetSpec(
    key="spec_limits",
    label="Specification Limits",
    description="Acceptance limits for each compound and lab test, with the dates each "
                "version is valid. Lab results are judged against the version in force on "
                "the test date. ILLUSTRATIVE limits only.",
    owner="Quality",
    primary_key="spec_id",
    sample_file="spec_limits.csv",
    approx_rows=124,
    depends_on=("compounds",),
    indexes=("compound_code", "test_type"),
    unique_together=(("compound_code", "test_type", "effective_from"),),
    fields=(
        _id("spec_id", "Spec ID", "Specification line, e.g. SPEC-0001",
            aliases=("spec id", "specification id")),
        _id("compound_code", "Compound", references=("compounds", "compound_code"),
            aliases=("compound",)),
        FieldSpec("test_type", "Test type", "category", missing_rule=REJECT,
                  allowed=tuple(LAB_TEST_SPECS), category_strict=True,
                  aliases=("test", "property")),
        FieldSpec("lower_limit", "Lower limit", "float", missing_rule=ALLOW,
                  aliases=("lower", "min", "lsl")),
        FieldSpec("target", "Target", "float", missing_rule=ALLOW, aliases=("nominal",)),
        FieldSpec("upper_limit", "Upper limit", "float", missing_rule=ALLOW,
                  aliases=("upper", "max", "usl")),
        FieldSpec("unit", "Unit", "category", missing_rule=ALLOW, category_strict=True,
                  allowed=("Shore A", "MPa", "%", "MU", "-", "min"),
                  description="Blank only for dimensionless tests (specific gravity)"),
        FieldSpec("effective_from", "Effective from", "date", missing_rule=REJECT,
                  future_allowed=True, aliases=("valid from",)),
        FieldSpec("effective_to", "Effective to", "date", missing_rule=ALLOW,
                  future_allowed=True, aliases=("valid to",)),
    ),
)

MAINTENANCE_EVENTS = DatasetSpec(
    key="maintenance_events",
    label="Maintenance Events",
    description="Preventive, corrective and calibration work and breakdowns, one row per "
                "event, with the downtime each caused.",
    owner="Maintenance",
    primary_key="event_id",
    sample_file="maintenance_events.csv",
    approx_rows=600,
    depends_on=("equipment",),
    indexes=("machine_id", "start_time", "event_type"),
    fields=(
        _id("event_id", "Event ID", "Maintenance event, e.g. ME-000001",
            aliases=("event id", "work order", "work order id")),
        _id("machine_id", "Machine ID", references=("equipment", "machine_id"),
            aliases=("machine", "asset id", "equipment id")),
        FieldSpec("event_type", "Event type", "category", missing_rule=REJECT,
                  allowed=("Preventive", "Corrective", "Calibration", "Breakdown",
                           "Inspection"), category_strict=True, aliases=("type",)),
        FieldSpec("start_time", "Start time", "datetime", missing_rule=REJECT,
                  aliases=("start",)),
        FieldSpec("end_time", "End time", "datetime", missing_rule=FLAG, aliases=("end",)),
        FieldSpec("downtime_hours", "Downtime (h)", "float", missing_rule=FLAG,
                  hard_min=0, hard_max=2000, soft_min=0, soft_max=72,
                  aliases=("downtime",)),
        FieldSpec("failure_category", "Failure category", "category", missing_rule=ALLOW,
                  allowed=("Mechanical", "Electrical", "Hydraulic", "Sensor",
                           "Temperature Control", "Other")),
        FieldSpec("technician_id", "Technician", "text", aliases=("technician",)),
        FieldSpec("description", "Description", "text", aliases=("notes",)),
    ),
)

# Processing order respects dependencies (parents first)
DATASETS: dict[str, DatasetSpec] = {
    d.key: d for d in (COMPOUNDS, CUSTOMERS, MATERIALS, EQUIPMENT, FORMULATIONS, SPEC_LIMITS,
                       PRODUCTION_ORDERS, INVENTORY_LOTS, MAINTENANCE_EVENTS,
                       PRODUCTION_BATCHES, LAB_TESTS, MATERIAL_CONSUMPTION)
}
PROCESSING_ORDER = list(DATASETS)


def get_dataset(key: str) -> DatasetSpec:
    if key not in DATASETS:
        raise KeyError(f"Unknown dataset '{key}'")
    return DATASETS[key]


def unit_fields(spec: DatasetSpec) -> set[str]:
    return {f.name for f in spec.fields if f.dtype == "unit"}
