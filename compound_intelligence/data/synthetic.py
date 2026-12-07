"""Synthetic, ILLUSTRATIVE data generator for a fictional rubber compounding manufacturer.

The generator first builds a fully consistent set of connected records, then injects a
documented set of controlled data-quality problems. Every injected problem is written to
``INJECTED_ISSUES.csv`` so the platform's detection can be checked against it.

Lab results follow a simple, documented property model (``expected_properties``) plus
process effects and noise, so the dashboards and the ML step have real relationships to
find. Two operational problems are planted on top and described in
``PLANTED_SCENARIOS.md``:

* Scenario A: mixer MIX-02 misses its preventive maintenance; its dump temperature then
  creeps up and hardness (and Mooney viscosity) of everything it mixes drifts high.
* Scenario B: one released carbon black lot is off-grade; every batch that used it has low
  tensile strength and elongation, whatever the compound or mixer.

Volume is set by ``scale``: 1 gives the Phase 1 brief volumes (about 1,000 batches), used by
the tests and the committed sample files; the demo uses a larger scale so the mixers are as
busy as in a real plant. Batches are scheduled on the mixers without overlapping, inside the
plant's production week and around maintenance downtime.

Nothing here represents actual TCM data or approved rubber specifications.
"""
from __future__ import annotations

import csv
import math
import random
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

ILLUSTRATIVE_HEADER = ("ILLUSTRATIVE SYNTHETIC DATA from an independent prototype - not affiliated with or "
                       "connected to TCM; not actual TCM data or approved specifications")

# Horizon for maintenance planning; the data then ends on the last production day
DATA_TODAY = date(2025, 10, 15)
# Production week (ILLUSTRATIVE): three 8-hour shifts, Monday 06:00 to Saturday 06:00
SCHEDULE_START_HOUR = 6
DATA_START = date(2024, 12, 1)

POLYMER_MATERIAL = {"NR": "RM-NR-SMR20", "SBR": "RM-SBR-1502", "EPDM": "RM-EPDM-4551",
                    "NBR": "RM-NBR-3345", "CR": "RM-CR-W", "BR": "RM-BR-1220"}

MATERIALS = [
    # code, name, category, typical lot kg (min, max), lead time days, shelf life days
    ("RM-NR-SMR20", "Natural rubber SMR 20", "Polymer", (5000, 20000), 45, 730),
    ("RM-SBR-1502", "SBR 1502", "Polymer", (5000, 20000), 30, 730),
    ("RM-EPDM-4551", "EPDM 4551", "Polymer", (4000, 15000), 35, 730),
    ("RM-NBR-3345", "NBR 33/45", "Polymer", (4000, 15000), 35, 540),
    ("RM-CR-W", "Polychloroprene W", "Polymer", (3000, 10000), 40, 365),
    ("RM-BR-1220", "Polybutadiene 1220", "Polymer", (3000, 12000), 30, 730),
    ("RM-CB-N330", "Carbon black N330", "Carbon Black", (5000, 20000), 21, 1095),
    ("RM-CB-N550", "Carbon black N550", "Carbon Black", (5000, 20000), 21, 1095),
    ("RM-CB-N774", "Carbon black N774", "Carbon Black", (5000, 20000), 21, 1095),
    ("RM-FL-CACO3", "Calcium carbonate", "Filler", (4000, 15000), 14, 1095),
    ("RM-FL-CLAY", "Hard clay", "Filler", (4000, 15000), 14, 1095),
    ("RM-FL-SILICA", "Precipitated silica", "Filler", (3000, 10000), 28, 730),
    ("RM-OIL-PARA", "Paraffinic oil", "Plasticizer", (4000, 15000), 14, 730),
    ("RM-OIL-NAPH", "Naphthenic oil", "Plasticizer", (4000, 15000), 14, 730),
    ("RM-ZNO", "Zinc oxide", "Activator", (500, 3000), 21, 1095),
    ("RM-STEARIC", "Stearic acid", "Activator", (300, 2000), 21, 730),
    ("RM-SULFUR", "Sulfur", "Curative", (300, 2000), 21, 1095),
    ("RM-ACC-CBS", "Accelerator CBS", "Accelerator", (100, 1000), 28, 540),
    ("RM-ACC-TMTD", "Accelerator TMTD", "Accelerator", (100, 800), 28, 540),
    ("RM-AO-6PPD", "Antioxidant 6PPD", "Antioxidant", (100, 1000), 28, 540),
    ("RM-AO-TMQ", "Antioxidant TMQ", "Antioxidant", (100, 1000), 28, 540),
    ("RM-PA-WAX", "Processing wax", "Processing Aid", (100, 1000), 14, 730),
]
MATERIAL_INFO = {m[0]: m for m in MATERIALS}

EQUIPMENT_PLAN = [
    # prefix, type, area, count, manufacturer pool, capacity range
    ("MIX", "Internal Mixer", "Mixing", 4, ("Kobelco", "Farrel", "HF Mixing"), (150, 400)),
    ("MIL", "Two-Roll Mill", "Mixing", 16, ("Farrel", "Comerio", "Santec"), (100, 300)),
    ("EXT", "Extruder", "Finishing", 6, ("Troester", "Berstorff"), (0, 0)),
    ("CAL", "Calender", "Finishing", 4, ("Comerio", "Berstorff"), (0, 0)),
    ("BOF", "Batch-Off Unit", "Finishing", 8, ("Kobelco", "Santec"), (0, 0)),
    ("PRS", "Compression Press", "Finishing", 14, ("Wabash", "Rutil"), (0, 0)),
    ("RHE", "Rheometer", "Laboratory", 6, ("Alpha Technologies", "MonTech"), (0, 0)),
    ("DUR", "Durometer", "Laboratory", 6, ("Zwick", "Bareiss"), (0, 0)),
    ("TEN", "Tensile Tester", "Laboratory", 4, ("Instron", "Zwick"), (0, 0)),
    ("MOO", "Mooney Viscometer", "Laboratory", 4, ("Alpha Technologies", "MonTech"), (0, 0)),
    ("DEN", "Density Balance", "Laboratory", 4, ("Mettler Toledo", "Sartorius"), (0, 0)),
    ("SCL", "Weighing Scale", "Warehouse", 12, ("Mettler Toledo", "Avery"), (0, 0)),
    ("CHL", "Chiller", "Utilities", 6, ("Carrier", "Trane"), (0, 0)),
    ("CNV", "Conveyor", "Utilities", 6, ("Interroll", "Hytrol"), (0, 0)),
]

TEST_INSTRUMENT = {"Hardness": "DUR", "Tensile Strength": "TEN", "Elongation at Break": "TEN",
                   "Mooney Viscosity": "MOO", "Specific Gravity": "DEN", "Cure Time t90": "RHE"}
TEST_UNIT = {"Hardness": "Shore A", "Tensile Strength": "MPa", "Elongation at Break": "%",
             "Mooney Viscosity": "MU", "Specific Gravity": "", "Cure Time t90": "min"}
SPEC_UNIT = {"Hardness": "Shore A", "Tensile Strength": "MPa", "Elongation at Break": "%",
             "Mooney Viscosity": "MU", "Specific Gravity": "", "Cure Time t90": "min"}
TEST_TYPES = tuple(TEST_UNIT)

APPLICATIONS = ("Seals", "Hoses", "Belts", "Mounts", "Profiles")
CUSTOMER_FIRST = ("Northfield", "Lakeside", "Ridgeway", "Harbor", "Summit", "Prairie",
                  "Granite", "Riverbend", "Oakmont", "Westbrook", "Cedar", "Pioneer",
                  "Bluewater", "Ironwood", "Maple")
CUSTOMER_SECOND = ("Seals", "Hose Co.", "Mounts", "Industrial", "Automotive Parts")
REGIONS = ("North", "South", "East", "West", "Export")
SEGMENTS = ("Automotive", "Industrial", "Construction", "Consumer")

# ---------------------------------------------------------------- planted scenarios
SCENARIO_A_MIXER = "MIX-02"
SCENARIO_A_LAST_PM = date(2025, 6, 9)        # last preventive maintenance actually done
SCENARIO_A_PM_INTERVAL = 45                   # days, so the next PM was due 2025-07-24
SCENARIO_A_DUE = SCENARIO_A_LAST_PM + timedelta(days=SCENARIO_A_PM_INTERVAL)
SCENARIO_A_DRIFT_C_PER_WEEK = 2.0             # dump temperature creep after the due date
SCENARIO_A_DRIFT_CAP_C = 14.0
SCENARIO_A_HARDNESS_PER_C = 0.6               # Shore A per °C of drift (over-mixing/scorch)
SCENARIO_A_MOONEY_PER_C = 0.6
SCENARIO_B_WINDOW = (date(2025, 7, 1), date(2025, 10, 15))
SCENARIO_C_MATERIAL = "RM-CR-W"               # polychloroprene: recent deliveries fell short
SCENARIO_C_DAYS = 30                          # deliveries in the last 30 days were short
STOCK_IN_USE_DAYS = 21                        # lots received this recently are still full
SCENARIO_B_TENSILE_DROP = 5.5                 # MPa
SCENARIO_B_ELONGATION_DROP = 70.0             # %

# ---------------------------------------------------------------- property model
# ILLUSTRATIVE coefficients chosen to give plausible magnitudes, not real compound science.
POLYMER_EFFECT = {
    #       hardness, tensile, mooney, specific gravity
    "NR":   (0.0, 6.0, 0.0, 0.00),
    "SBR":  (2.0, 2.0, 5.0, 0.01),
    "EPDM": (1.0, 0.0, 8.0, -0.07),
    "NBR":  (3.0, 3.0, 10.0, 0.07),
    "CR":   (4.0, 4.0, 6.0, 0.20),
    "BR":   (-2.0, -1.0, -3.0, -0.02),
}


def expected_properties(recipe: dict, polymer: str) -> dict[str, float]:
    """Expected first-test results for a recipe (phr values) before process effects and noise.

    hardness  = 45 + polymer + 0.32·black + 0.10·filler − 0.40·oil + 1.5·(sulfur − 1.8)
    tensile   = 11 + polymer + 0.10·black + 0.02·filler − 0.10·oil
    elongation= 620 − 3.0·black − 1.2·filler + 4.0·oil
    mooney    = 38 + polymer + 0.45·black + 0.12·filler − 0.65·oil
    sp. grav. = 0.93 + polymer + 0.004·black + 0.004·filler − 0.001·oil
    t90 (min) = 13 − 2.2·accelerator − 1.3·sulfur + 0.02·black
    """
    cb, fil, oil = recipe["carbon_black_phr"], recipe["filler_phr"], recipe["plasticizer_oil_phr"]
    sul, acc = recipe["sulfur_phr"], recipe["accelerator_phr"]
    ph, pt, pm, psg = POLYMER_EFFECT[polymer]
    return {
        "Hardness": 45 + ph + 0.32 * cb + 0.10 * fil - 0.40 * oil + 1.5 * (sul - 1.8),
        "Tensile Strength": 11 + pt + 0.10 * cb + 0.02 * fil - 0.10 * oil,
        "Elongation at Break": 620 - 3.0 * cb - 1.2 * fil + 4.0 * oil,
        "Mooney Viscosity": 38 + pm + 0.45 * cb + 0.12 * fil - 0.65 * oil,
        "Specific Gravity": 0.93 + psg + 0.004 * cb + 0.004 * fil - 0.001 * oil,
        "Cure Time t90": 13 - 2.2 * acc - 1.3 * sul + 0.02 * cb,
    }


def spec_window(test: str, expected: float) -> tuple[float | None, float | None, float | None]:
    """Illustrative (lower, target, upper) limits around a compound's expected value."""
    if test == "Hardness":
        t = round(expected)
        return t - 5, t, t + 5
    if test == "Tensile Strength":
        return round(expected - 3.5, 1), None, None
    if test == "Elongation at Break":
        return round(expected - 100, -1), None, None
    if test == "Mooney Viscosity":
        t = round(expected)
        return t - 15, t, t + 15
    if test == "Specific Gravity":
        t = round(expected, 2)
        return round(t - 0.04, 2), t, round(t + 0.04, 2)
    t = round(expected, 1)
    return round(t - 2.5, 1), t, round(t + 2.5, 1)


PHR_FIELDS = ("polymer_phr", "carbon_black_phr", "filler_phr", "plasticizer_oil_phr",
              "zinc_oxide_phr", "stearic_acid_phr", "sulfur_phr", "accelerator_phr",
              "antioxidant_phr")

# Demo users for the interface (fictional people); role names match app_users.role
DEMO_USERS = [
    ("U-001", "Morgan Lee", "Management"),
    ("U-002", "Sam Patel", "Operations"),
    ("U-003", "Jordan Kim", "Production"),
    ("U-004", "Alex Rivera", "Production"),
    ("U-005", "Taylor Brooks", "Inventory"),
    ("U-006", "Casey Nguyen", "Laboratory"),
    ("U-007", "Priya Nair", "Quality"),
    ("U-008", "Dan Ortiz", "Maintenance"),
    ("U-009", "Robin Chen", "Maintenance"),
    ("U-010", "Elena Rossi", "R&D"),
    ("U-011", "Chris Walker", "Data Analyst"),
    ("U-012", "Jamie Fox", "Laboratory"),
]


def open_at(t: datetime) -> datetime:
    """The first moment at or after t inside the production week (Mon 06:00 - Sat 06:00)."""
    h = SCHEDULE_START_HOUR
    wd = t.weekday()
    if wd == 0 and t.hour < h:
        return t.replace(hour=h, minute=0, second=0, microsecond=0)
    if (wd == 5 and t.hour >= h) or wd == 6:
        monday = (t + timedelta(days=7 - wd)).date()
        return datetime.combine(monday, datetime.min.time()) + timedelta(hours=h)
    return t


def week_close(t: datetime) -> datetime:
    """Saturday 06:00 that ends the production week containing t (t must be open)."""
    monday = t.date() - timedelta(days=t.weekday())
    return datetime.combine(monday + timedelta(days=5), datetime.min.time()) + \
        timedelta(hours=SCHEDULE_START_HOUR)


def _d(x: date) -> str:
    return x.strftime("%Y-%m-%d")


def _dt(x: datetime) -> str:
    return x.strftime("%Y-%m-%d %H:%M")


def _us(x: datetime | date, with_time=False) -> str:
    return x.strftime("%m/%d/%Y %H:%M" if with_time else "%m/%d/%Y")


def _num(v: float, nd: int = 2) -> str:
    return f"{round(v, nd):.{nd}f}".rstrip("0").rstrip(".") if nd else str(int(round(v)))


@dataclass
class SyntheticData:
    tables: dict[str, list[dict]] = field(default_factory=dict)
    injected: list[dict] = field(default_factory=list)
    scenarios: dict[str, dict] = field(default_factory=dict)


class Generator:
    def __init__(self, seed: int = 42, scale: int = 1):
        if scale < 1:
            raise ValueError("scale must be at least 1")
        self.r = random.Random(seed)
        self.seed = seed
        self.scale = int(scale)
        self.data = SyntheticData()
        self.data_end = DATA_TODAY   # replaced by the last production day once batches exist

    # ------------------------------------------------------------------ helpers
    def note(self, dataset, key, issue, expected):
        self.data.injected.append({"dataset": dataset, "record_key": key, "issue": issue,
                                   "expected_handling": expected})

    def pick(self, rows: list[dict], n: int, used: set, cond=lambda r: True) -> list[dict]:
        pool = [r for r in rows if id(r) not in used and cond(r)]
        chosen = self.r.sample(pool, min(n, len(pool)))
        used.update(id(c) for c in chosen)
        return chosen

    def insert_copies(self, rows: list[dict], copies: list[dict]) -> None:
        for c in copies:
            rows.insert(self.r.randint(0, len(rows)), c)

    # ------------------------------------------------------------------ build
    def build(self) -> SyntheticData:
        compounds, formulations = self._compounds_and_formulations()
        equipment = self._equipment()
        lots, lots_by_mat = self._lots()
        orders, producing, counts = self._orders(compounds)
        # maintenance is planned first so batches can be scheduled around it; the three
        # Scenario A breakdowns fall in the last weeks before the final order is released
        events = self._maintenance_events(equipment, DATA_TODAY, producing[-1]["_od"])
        batches = self._batches(producing, counts, formulations, events)
        events = self._finish_events(equipment, events)   # ends on the last production day
        cons = self._consumption(batches, lots, lots_by_mat)
        bad_lot, bad_batches = self._scenario_b_lot(cons)
        self.bad_lot, self.bad_batches = bad_lot, bad_batches
        specs = self._spec_limits(compounds)
        lab = self._lab_tests(batches, equipment, specs, bad_batches)
        self._statuses_from_results(batches, lab, specs)

        self.data.tables = {
            "compounds": self._compound_rows(compounds),
            "customers": self._customers(),
            "materials": self._materials(),
            "equipment": equipment,
            "formulations": formulations,
            "spec_limits": specs,
            "production_orders": orders,
            "inventory_lots": lots,
            "maintenance_events": events,
            "production_batches": batches,
            "lab_tests": lab,
            "material_consumption": cons,
        }
        self._record_scenarios(batches, lab, bad_lot, bad_batches, specs)
        self._inject()
        self._inject_new_datasets()
        return self.data

    # ------------------------------------------------------------------ masters
    def _compounds_and_formulations(self):
        r = self.r
        polymers = ["NR", "SBR", "EPDM", "NBR", "CR", "BR"]
        compounds = []
        for i in range(20):
            base = {"carbon_black_phr": r.uniform(25, 70), "filler_phr": r.uniform(0, 45),
                    "plasticizer_oil_phr": r.uniform(5, 28), "sulfur_phr": r.uniform(1.3, 2.4),
                    "accelerator_phr": r.uniform(0.9, 1.9)}
            poly = polymers[i % 6]
            compounds.append({
                "compound_code": f"CMP-{101 + i}", "polymer": poly, "base": base,
                "expected": expected_properties(base, poly),
                "application": r.choice(APPLICATIONS),
                "black": r.choice(["RM-CB-N330", "RM-CB-N550", "RM-CB-N774"]),
                "filler": r.choice(["RM-FL-CACO3", "RM-FL-CLAY", "RM-FL-SILICA"]),
                "oil": r.choice(["RM-OIL-PARA", "RM-OIL-NAPH"]),
            })
        formulations = []
        for c in compounds:
            eff = date(2023, 1, 1) + timedelta(days=r.randint(0, 120))
            c["first_effective"] = eff
            draft_last = r.random() < 0.3
            b = c["base"]
            for v in range(1, 6):
                # each version is a small adjustment of the compound's base recipe
                recipe = {
                    "polymer_phr": 100.0,
                    "carbon_black_phr": max(0.0, b["carbon_black_phr"] + r.uniform(-3, 3)),
                    "filler_phr": max(0.0, b["filler_phr"] + r.uniform(-3, 3)),
                    "plasticizer_oil_phr": max(0.0, b["plasticizer_oil_phr"] + r.uniform(-2, 2)),
                    "zinc_oxide_phr": r.uniform(3, 5),
                    "stearic_acid_phr": r.uniform(1, 2),
                    "sulfur_phr": max(0.5, b["sulfur_phr"] + r.uniform(-0.15, 0.15)),
                    "accelerator_phr": max(0.3, b["accelerator_phr"] + r.uniform(-0.15, 0.15)),
                    "antioxidant_phr": r.uniform(1, 2.5),
                }
                status = "Superseded"
                if v == 5:
                    status = "Draft" if draft_last else "Approved"
                elif v == 4:
                    status = "Approved" if draft_last else "Superseded"
                expected = expected_properties(recipe, c["polymer"])
                formulations.append({
                    "formulation_id": f"F-{c['compound_code'].replace('-', '')}-V{v:02d}",
                    "compound_code": c["compound_code"], "version": str(v),
                    "formulation_status": status, "effective_date": _d(eff),
                    "polymer_type": c["polymer"], "polymer_phr": "100",
                    "carbon_black_phr": _num(recipe["carbon_black_phr"], 1),
                    "filler_phr": _num(recipe["filler_phr"], 1),
                    "plasticizer_oil_phr": _num(recipe["plasticizer_oil_phr"], 1),
                    "zinc_oxide_phr": _num(recipe["zinc_oxide_phr"], 1),
                    "stearic_acid_phr": _num(recipe["stearic_acid_phr"], 1),
                    "sulfur_phr": _num(recipe["sulfur_phr"], 2),
                    "accelerator_phr": _num(recipe["accelerator_phr"], 2),
                    "antioxidant_phr": _num(recipe["antioxidant_phr"], 1),
                    "target_hardness_shore_a": str(round(expected["Hardness"])),
                    "target_cure_temp_c": str(r.choice([150, 160, 170, 180])),
                    "_eff": eff, "_compound": c, "_recipe": recipe, "_expected": expected,
                })
                eff = eff + timedelta(days=r.randint(110, 170))
        self.compounds = compounds
        return compounds, formulations

    def _compound_rows(self, compounds):
        rows = []
        for c in compounds:
            hard = int(round(c["expected"]["Hardness"] / 5) * 5)
            noun = {"Seals": "seal", "Hoses": "hose", "Belts": "belt", "Mounts": "mount",
                    "Profiles": "profile"}[c["application"]]
            rows.append({"compound_code": c["compound_code"],
                         "compound_name": f"{c['polymer']} {noun} compound, {hard} Shore A",
                         "polymer_family": c["polymer"], "application": c["application"],
                         "compound_status": "Active"})
        return rows

    def _customers(self):
        r = self.r
        names, rows = set(), []
        for n in range(1, 46):
            while True:
                name = f"{r.choice(CUSTOMER_FIRST)} {r.choice(CUSTOMER_SECOND)}"
                if name not in names:
                    names.add(name)
                    break
            rows.append({"customer_code": f"CUST-{n:03d}", "customer_name": name,
                         "region": r.choices(REGIONS, [25, 20, 25, 20, 10])[0],
                         "segment": r.choices(SEGMENTS, [45, 35, 15, 5])[0]})
        return rows

    def _materials(self):
        rows = []
        for code, name, cat, (lo, hi), lead, shelf in MATERIALS:
            rows.append({"material_code": code, "material_name": name, "material_category": cat,
                         "reorder_point_kg": _num(round((lo + hi) / 2 * 0.6 / 50) * 50, 0),
                         "lead_time_days": str(lead), "shelf_life_days": str(shelf)})
        return rows

    # ------------------------------------------------------------------ equipment
    def _equipment(self):
        r = self.r
        equipment = []
        for prefix, mtype, area, count, makers, cap in EQUIPMENT_PLAN:
            for n in range(1, count + 1):
                inst = date(r.randint(2008, 2022), r.randint(1, 12), r.randint(1, 28))
                status = r.choices(["Active", "Under Maintenance", "Retired"], [90, 7, 3])[0]
                equipment.append({
                    "machine_id": f"{prefix}-{n:02d}", "machine_name": f"{mtype} {n}",
                    "machine_type": mtype, "area": area, "manufacturer": r.choice(makers),
                    "install_date": _d(inst), "equipment_status": status,
                    "rated_capacity_kg": str(r.randint(*cap)) if cap[1] else "",
                    "_interval": 30 if area == "Laboratory" else r.choice([60, 90, 120]),
                    "_mean_temp": r.uniform(130, 140),
                })
        for e in equipment:
            if e["machine_type"] == "Internal Mixer":
                e["equipment_status"] = "Active"   # every mixer is in use in the window
            if e["machine_id"] == SCENARIO_A_MIXER:
                e["_interval"] = SCENARIO_A_PM_INTERVAL
        self.mixers = [e for e in equipment if e["machine_type"] == "Internal Mixer"]
        self.instruments = {p: [e for e in equipment if e["machine_id"].startswith(p)]
                            for p in TEST_INSTRUMENT.values()}
        return equipment

    def _maintenance_events(self, equipment, horizon: date, anchor: date):
        """Planned work at each asset's interval, random repairs, and Scenario A.

        Planned work is done on weekdays, in production time, so it costs output.
        """
        r = self.r
        events = []

        def add(machine, etype, start, hours, down, category="", desc=""):
            # times are recorded to the minute; downtime (to 0.1 h) never exceeds the event
            minutes = max(1, round(hours * 60))
            down = math.floor(min(down, minutes / 60) * 10) / 10
            events.append({"machine_id": machine["machine_id"], "_machine": machine["machine_id"],
                           "event_type": etype,
                           "_start": start, "_end": start + timedelta(minutes=minutes),
                           "downtime_hours": _num(down, 1), "failure_category": category,
                           "technician_id": f"TECH-{r.randint(13, 24):02d}", "description": desc})

        for e in equipment:
            retired_from = DATA_START + timedelta(days=r.randint(60, 200)) \
                if e["equipment_status"] == "Retired" else None
            lab = e["area"] == "Laboratory"
            etype = "Calibration" if lab else ("Inspection" if e["area"] in ("Warehouse",
                                                                             "Utilities")
                                               else "Preventive")
            interval = e["_interval"] if e["area"] in ("Mixing", "Finishing", "Laboratory") \
                else 180
            day = DATA_START + timedelta(days=r.randint(0, interval - 1))
            while day <= horizon:
                if retired_from and day > retired_from:
                    break
                if e["machine_id"] == SCENARIO_A_MIXER and day > SCENARIO_A_LAST_PM:
                    break
                if e["machine_id"] == SCENARIO_A_MIXER and \
                        SCENARIO_A_LAST_PM - timedelta(days=interval) < day:
                    day = SCENARIO_A_LAST_PM   # the last PM really done on MIX-02
                work_day = day + timedelta(days=(7 - day.weekday()) % 7 if day.weekday() >= 5
                                           else 0)
                start = datetime.combine(work_day, datetime.min.time()) + timedelta(
                    hours=r.choice([6, 7, 8, 14]))
                hours = r.uniform(0.5, 1.5) if lab else r.uniform(2, 6)
                add(e, etype, start, hours, hours, desc="Planned " + etype.lower())
                day = day + timedelta(days=interval + r.randint(-3, 3))
            if e["area"] in ("Mixing", "Finishing") and e["machine_id"] != SCENARIO_A_MIXER:
                for _ in range(r.choices([0, 1, 2], [55, 35, 10])[0]):
                    day = DATA_START + timedelta(days=r.randint(0, (horizon - DATA_START).days))
                    start = datetime.combine(day, datetime.min.time()) + timedelta(
                        hours=r.randint(0, 23))
                    hours = r.uniform(1, 12)
                    etype2 = r.choice(["Corrective", "Breakdown"])
                    cat = r.choice(["Mechanical", "Electrical", "Hydraulic", "Sensor", "Other"])
                    add(e, etype2, start, hours, hours * r.uniform(0.7, 1.0), cat,
                        f"{cat} fault repaired")
        mix02 = next(e for e in equipment if e["machine_id"] == SCENARIO_A_MIXER)
        for back, hours, desc in (
                (25, 1.5, "Dump temperature reading high; thermocouple cleaned"),
                (11, 2.0, "Temperature control unstable; cooling water flow adjusted"),
                (1, 3.5, "Rotor cooling fault; temporary repair, full service still outstanding")):
            day = anchor - timedelta(days=back)
            day -= timedelta(days=max(0, day.weekday() - 4))     # a weekday
            add(mix02, "Breakdown", datetime.combine(day, datetime.min.time()) +
                timedelta(hours=10), hours, hours, "Temperature Control", desc)

        return events

    def _finish_events(self, equipment, events):
        """Drop work planned after the last production day, number the events, and derive
        the equipment register's maintenance summary from them."""
        events = [ev for ev in events if ev["_start"].date() <= self.data_end]
        events.sort(key=lambda ev: ev["_start"])
        for n, ev in enumerate(events, 1):
            ev["event_id"] = f"ME-{n:06d}"
            ev["start_time"], ev["end_time"] = _dt(ev["_start"]), _dt(ev["_end"])

        # the equipment register's maintenance summary is derived from the events
        by_machine: dict[str, list[dict]] = {}
        for ev in events:
            by_machine.setdefault(ev["machine_id"], []).append(ev)
        for e in equipment:
            evs = by_machine.get(e["machine_id"], [])
            planned = [ev for ev in evs if ev["event_type"] in ("Preventive", "Calibration",
                                                                 "Inspection")]
            last = evs[-1] if evs else None
            e["last_maintenance_date"] = _d(last["_end"].date()) if last else ""
            e["last_maintenance_type"] = ("Corrective" if last and last["event_type"] in (
                "Corrective", "Breakdown") else last["event_type"]) if last else ""
            nxt = (planned[-1]["_start"].date() + timedelta(days=e["_interval"])) if planned \
                else self.data_end + timedelta(days=30)
            e["next_maintenance_due"] = _d(nxt)
            e["downtime_hours_ytd"] = _num(sum(float(ev["downtime_hours"]) for ev in evs
                                               if ev["_start"].year == 2025), 1)
            if e["machine_id"] == SCENARIO_A_MIXER:
                e["next_maintenance_due"] = _d(SCENARIO_A_DUE)
        return events

    # ------------------------------------------------------------------ inventory
    def _lots(self):
        r = self.r
        lots = []
        weights = {m[0]: (6 if m[2] in ("Polymer", "Carbon Black", "Filler", "Plasticizer")
                          else 2) for m in MATERIALS}
        codes = list(weights)
        n_lots = 500 * max(1, round(self.scale ** 0.5))
        for n in range(1, n_lots + 1):
            code = r.choices(codes, [weights[c] for c in codes])[0]
            _, name, cat, (lo, hi), _, shelf = MATERIAL_INFO[code]
            rec = date(2024, 9, 1) + timedelta(days=r.randint(0, 420))
            qty = round(r.uniform(lo, hi) / 25) * 25
            lots.append({
                "lot_id": f"LOT-{rec:%y}-{n:05d}", "material_code": code, "material_name": name,
                "material_category": cat, "supplier_code": f"SUP-{r.randint(1, 18):03d}",
                "received_date": _d(rec), "expiry_date": _d(rec + timedelta(days=shelf)),
                "_qty": float(qty), "_rec": rec, "_used": 0.0,
                "quantity_unit": "kg", "storage_location": f"WH-{r.choice('ABC')}{r.randint(1, 20):02d}",
                "qc_status": r.choices(["Released", "Quarantine", "Rejected"], [92, 5, 3])[0],
            })
        lots_by_mat: dict[str, list[dict]] = {}
        for lot in lots:
            lots_by_mat.setdefault(lot["material_code"], []).append(lot)
        for code, info in MATERIAL_INFO.items():  # guarantee at least one lot per material
            if code not in lots_by_mat:
                lot = r.choice([lt for lt in lots if weights[lt["material_code"]] == 6 and
                                len(lots_by_mat[lt["material_code"]]) > 3])
                lots_by_mat[lot["material_code"]].remove(lot)
                lot.update(material_code=code, material_name=info[1], material_category=info[2])
                lot["_rec"] = date(2024, 9, 2)
                lot["received_date"] = _d(lot["_rec"])
                lot["expiry_date"] = _d(lot["_rec"] + timedelta(days=info[5]))
                lots_by_mat[code] = [lot]
        return lots, lots_by_mat

    # ------------------------------------------------------------------ orders and batches
    def _orders(self, compounds):
        r = self.r
        orders = []
        n_orders, n_producing, n_batches = 300 * self.scale, 280 * self.scale, 1000 * self.scale
        for n in range(1, n_orders + 1):
            od = DATA_START + timedelta(days=r.randint(0, 320))
            comp = r.choice(compounds)
            orders.append({
                "order_id": f"PO-2025-{n:04d}", "customer_code": f"CUST-{r.randint(1, 45):03d}",
                "compound_code": comp["compound_code"],
                "ordered_quantity": str(r.randint(4, 60) * 250), "quantity_unit": "kg",
                "order_date": _d(od), "due_date": _d(od + timedelta(days=r.randint(6, 40))),
                "priority": r.choices(["High", "Normal", "Low"], [20, 65, 15])[0],
                "order_status": "Completed", "_od": od, "_comp": comp,
            })
        orders.sort(key=lambda o: o["_od"])
        for n, o in enumerate(orders, 1):
            o["order_id"] = f"PO-2025-{n:04d}"
        # most orders receive batches; the latest ones stay open without batches
        producing = orders[:n_producing]
        for o in orders[n_producing:]:
            o["order_status"] = "Open"
        counts = [1] * n_producing
        for _ in range(n_batches - n_producing):
            counts[r.randrange(n_producing)] += 1
        self._orders_list = orders
        return orders, producing, counts

    def _place(self, t: datetime, minutes: float, downs: list[tuple]) -> datetime:
        """Earliest start at or after t that fits inside the production week and does not
        overlap the mixer's downtime."""
        while True:
            t = open_at(t)
            end = t + timedelta(minutes=minutes)
            if end > week_close(t):
                t = week_close(t)
                continue
            clash = next((e for s, e in downs if s < end and e > t), None)
            if clash is None:
                return t
            t = clash

    def _batches(self, producing, counts, formulations, events):
        """Schedule every order's batches on the first free mixer (first come, first served),
        one batch at a time per mixer, inside the production week and around downtime."""
        r = self.r
        batches = []
        bn = 0
        downs = {m["machine_id"]: sorted((ev["_start"], ev["_end"]) for ev in events
                                         if ev["machine_id"] == m["machine_id"])
                 for m in self.mixers}
        free = {m["machine_id"]: datetime.combine(DATA_START, datetime.min.time())
                for m in self.mixers}
        for o, k in zip(producing, counts, strict=True):
            comp = o["_comp"]
            release = datetime.combine(o["_od"], datetime.min.time()) + timedelta(
                days=1, hours=SCHEDULE_START_HOUR + r.randint(0, 14))
            for _ in range(k):
                bn += 1
                # the mixer that can start soonest takes the batch
                options = [(self._place(max(release, free[m["machine_id"]]), 40,
                                        downs[m["machine_id"]]), i, m)
                           for i, m in enumerate(self.mixers)]
                start, _, mixer = min(options, key=lambda x: (x[0], x[1]))
                cap = float(mixer["rated_capacity_kg"])
                weight = round(cap * r.uniform(0.6, 0.95), 1)
                mix_time = r.uniform(3.0, 9.0)
                temp = r.gauss(mixer["_mean_temp"], 4)
                energy_factor = r.uniform(0.18, 0.32)
                drift = 0.0
                if mixer["machine_id"] == SCENARIO_A_MIXER and start.date() > SCENARIO_A_DUE:
                    weeks = (start.date() - SCENARIO_A_DUE).days / 7
                    drift = min(SCENARIO_A_DRIFT_C_PER_WEEK * weeks, SCENARIO_A_DRIFT_CAP_C)
                    temp += drift
                    mix_time += min(0.35 * weeks, 3.5)   # longer mixing to reach dispersion
                    energy_factor *= 1 + 0.02 * weeks
                temp, mix_time = round(temp, 1), round(mix_time, 1)
                # time on the mixer: loading + mixing + discharge, sometimes a wait for
                # material or the downstream mill (right-skewed, like real cycle times)
                cycle = 18 + 2.4 * mix_time + 0.02 * cap + r.gauss(0, 3)
                if r.random() < 0.12:
                    cycle += r.uniform(10, 40)
                cycle = round(max(12.0, cycle))
                start = self._place(start, cycle, downs[mixer["machine_id"]])
                end = start + timedelta(minutes=cycle)
                free[mixer["machine_id"]] = end + timedelta(minutes=r.randint(2, 8))
                cands = [f for f in formulations if f["_compound"] is comp and
                         f["formulation_status"] != "Draft" and f["_eff"] <= start.date()]
                form = max(cands, key=lambda f: int(f["version"])) if cands else \
                    min((f for f in formulations if f["_compound"] is comp),
                        key=lambda f: int(f["version"]))
                batches.append({
                    "batch_id": f"B-2025-{bn:05d}", "order_id": o["order_id"],
                    "compound_code": comp["compound_code"],
                    "formulation_id": form["formulation_id"], "machine_id": mixer["machine_id"],
                    "shift": "A" if 6 <= start.hour < 14 else "B" if 14 <= start.hour < 22 else "C",
                    "operator_id": f"OP-{r.randint(1, 40):03d}",
                    "start_time": _dt(start), "end_time": _dt(end),
                    "batch_weight": _num(weight, 1), "weight_unit": "kg",
                    "dump_temperature": _num(temp, 1), "temperature_unit": "C",
                    "mix_time_min": _num(mix_time, 1),
                    "rotor_speed_rpm": str(r.randint(30, 60)),
                    "ram_pressure_bar": _num(r.uniform(4, 8), 1),
                    "energy_kwh": _num(weight * energy_factor, 1),
                    "batch_status": r.choices(["Completed", "On Hold", "Rework", "Scrapped"],
                                              [96, 2, 1.5, 0.5])[0],
                    "_start": start, "_end": end, "_form": form, "_temp": temp,
                    "_weight": weight, "_mixer": mixer, "_drift": drift,
                })
        # ordered quantities match what the batches make: completed orders within a few
        # percent of their output, recent orders still in progress, unstarted orders open
        self.data_end = max(b["_start"] for b in batches).date()
        last_batch_by_order: dict[str, datetime] = {}
        made: dict[str, float] = {}
        for b in batches:
            last_batch_by_order[b["order_id"]] = b["_start"]
            made[b["order_id"]] = made.get(b["order_id"], 0.0) + b["_weight"]
        for o in producing:
            last = last_batch_by_order[o["order_id"]]
            if last.date() >= self.data_end - timedelta(days=21):
                o["order_status"] = "In Progress"
                qty = made[o["order_id"]] * r.uniform(1.3, 2.0)
            else:
                o["order_status"] = "Completed"
                qty = made[o["order_id"]] * r.uniform(0.97, 1.05)
            o["ordered_quantity"] = str(max(250, int(round(qty / 25) * 25)))
        for o in self._orders_list:
            if o["order_status"] == "Open":
                o["ordered_quantity"] = str(r.randint(3, 10) * 225)
        return batches

    def _consumption(self, batches, lots, lots_by_mat):
        r = self.r
        cons = []
        cn = 0
        for b in batches:
            form = b["_form"]
            comp = form["_compound"]
            total_phr = sum(float(form[k]) for k in PHR_FIELDS)
            parts = [(POLYMER_MATERIAL[comp["polymer"]], float(form["polymer_phr"])),
                     (comp["black"] if float(form["carbon_black_phr"]) >= float(form["filler_phr"])
                      else comp["filler"],
                      max(float(form["carbon_black_phr"]), float(form["filler_phr"]))),
                     (comp["oil"], float(form["plasticizer_oil_phr"]))]
            for code, phr in parts:
                avail = [lt for lt in lots_by_mat.get(code, []) if lt["_rec"] <= b["_start"].date()
                         and lt["qc_status"] == "Released"]
                if not avail:
                    avail = sorted(lots_by_mat.get(code, []), key=lambda lt: lt["_rec"])[:1]
                    if avail and avail[0]["_rec"] > b["_start"].date():
                        avail[0]["_rec"] = b["_start"].date() - timedelta(days=20)
                        avail[0]["received_date"] = _d(avail[0]["_rec"])
                        avail[0]["expiry_date"] = _d(avail[0]["_rec"] + timedelta(days=730))
                        avail[0]["qc_status"] = "Released"
                lot = max(avail, key=lambda lt: lt["_rec"]) if r.random() < 0.7 else r.choice(avail)
                qty = round(b["_weight"] * phr / total_phr, 2)
                lot["_used"] += qty
                cn += 1
                cons.append({
                    "consumption_id": f"MC-{cn:06d}", "batch_id": b["batch_id"],
                    "lot_id": lot["lot_id"], "material_code": code,
                    "quantity_used": _num(qty, 2), "quantity_unit": "kg",
                    "recorded_at": _dt(b["_start"] + timedelta(minutes=r.randint(0, 10))),
                    "_lot": lot, "_batch": b,
                })
        self._stock_levels(lots)
        return cons

    def _stock_levels(self, lots):
        """Received quantities that follow consumption, so stock on hand is realistic.

        A lot that was drawn from and received more than three weeks before the last
        production day was bought to cover what was used: only a small remainder is left.
        Recent lots are still mostly full. Scenario C: deliveries of one material in the last
        30 days were short (just enough for what was used), its unused recent lots have not
        arrived yet and its older unused lots are held in quarantine, so it is close to
        running out. A separate random stream keeps every
        other table identical to the data generated before stock levels were modelled."""
        qr = random.Random(f"stock-{self.seed}")
        end = self.data_end
        recent = end - timedelta(days=STOCK_IN_USE_DAYS)
        short_from = end - timedelta(days=SCENARIO_C_DAYS)
        self.short_lots = []
        for lot in lots:
            used, short = lot["_used"], lot["material_code"] == SCENARIO_C_MATERIAL
            if used > 0 and (lot["_rec"] < recent or (short and lot["_rec"] >= short_from)):
                lot["_qty"] = math.ceil(used * qr.uniform(1.0, 1.05) / 25) * 25
            else:
                lot["_qty"] = max(lot["_qty"], used * 1.1)
            if short and used == 0 and lot["_rec"] < short_from:
                lot["qc_status"] = "Quarantine"      # held after a supplier quality complaint
            if short and used == 0 and short_from <= lot["_rec"] <= end:
                lot["_rec"] = end + timedelta(days=qr.randint(10, 25))   # not arrived yet
                lot["received_date"] = _d(lot["_rec"])
                lot["expiry_date"] = _d(lot["_rec"] + timedelta(
                    days=MATERIAL_INFO[lot["material_code"]][5]))
            if short and short_from <= lot["_rec"] <= end:
                self.short_lots.append(lot["lot_id"])
            lot["quantity_received"] = _num(lot["_qty"], 0)
            lot["quantity_on_hand"] = _num(max(lot["_qty"] - used, 0), 1)

    def _scenario_b_lot(self, cons):
        """Pick the carbon black lot that fed the most batches in the window (Scenario B)."""
        lo, hi = SCENARIO_B_WINDOW
        use: dict[str, list[dict]] = {}
        for c in cons:
            lot = c["_lot"]
            if MATERIAL_INFO[lot["material_code"]][2] != "Carbon Black":
                continue
            if lo <= c["_batch"]["_start"].date() <= hi:
                use.setdefault(lot["lot_id"], []).append(c["_batch"])

        target = 12 * self.scale ** 0.5

        def score(item):
            # a lot shared by several compounds and mixers, used by about a dozen batches
            # (more at larger scales)
            bs = item[1]
            comps = {b["compound_code"] for b in bs}
            mixers = {b["machine_id"] for b in bs}
            return (len(comps) >= 2 and len(mixers) >= 2, -abs(len(bs) - target))

        lot_id, bs = max(use.items(), key=score)
        return lot_id, {b["batch_id"] for b in bs}

    # ------------------------------------------------------------------ specifications
    def _spec_limits(self, compounds):
        r = self.r
        specs = []
        tightened = set(r.sample([c["compound_code"] for c in compounds], 4))
        for c in compounds:
            for test in TEST_TYPES:
                lo, tgt, hi = spec_window(test, c["expected"][test])
                row = {"compound_code": c["compound_code"], "test_type": test,
                       "lower_limit": "" if lo is None else _num(lo, 2),
                       "target": "" if tgt is None else _num(tgt, 2),
                       "upper_limit": "" if hi is None else _num(hi, 2),
                       "unit": SPEC_UNIT[test], "effective_from": _d(date(2023, 1, 1)),
                       "effective_to": "", "_lo": lo, "_hi": hi,
                       "_from": date(2023, 1, 1), "_to": None}
                specs.append(row)
                if test == "Hardness" and c["compound_code"] in tightened:
                    row["effective_to"] = _d(date(2025, 5, 31))
                    row["_to"] = date(2025, 5, 31)
                    specs.append(dict(row, lower_limit=_num(tgt - 4, 2),
                                      upper_limit=_num(tgt + 4, 2),
                                      effective_from=_d(date(2025, 6, 1)), effective_to="",
                                      _lo=tgt - 4, _hi=tgt + 4, _from=date(2025, 6, 1), _to=None))
        for n, s in enumerate(specs, 1):
            s["spec_id"] = f"SPEC-{n:04d}"
        self.tightened = sorted(tightened)
        return specs

    @staticmethod
    def spec_for(specs, compound, test, on: date):
        for s in specs:
            if s["compound_code"] == compound and s["test_type"] == test and \
                    s["_from"] <= on and (s["_to"] is None or on <= s["_to"]):
                return s
        return None

    # ------------------------------------------------------------------ lab results
    def _lab_tests(self, batches, equipment, specs, bad_batches):
        r = self.r
        lab = []
        sc = self.scale
        plan = [2] * 800 * sc + [3] * 100 * sc + [1] * 85 * sc + [0] * 15 * sc  # some untested
        r.shuffle(plan)
        others = ["Tensile Strength", "Elongation at Break", "Mooney Viscosity",
                  "Specific Gravity", "Cure Time t90"]
        tn = 0
        retests = 0
        for b, k in zip(batches, plan, strict=True):
            if k == 0 and b["batch_id"] in bad_batches:
                k = 1                    # every batch from the off-grade lot gets tested
            if k == 0:
                continue
            types = ["Hardness"] + r.sample(others, k - 1)
            if b["batch_id"] in bad_batches and "Tensile Strength" not in types:
                if len(types) > 1:
                    types[1] = "Tensile Strength"
                else:
                    types.append("Tensile Strength")
            form = b["_form"]
            exp = form["_expected"]
            dtemp = b["_temp"] - b["_mixer"]["_mean_temp"] - b["_drift"]
            drift = b["_drift"]
            bad = b["batch_id"] in bad_batches
            for t in types:
                tdate = b["_start"] + timedelta(hours=r.randint(4, 48))
                if t == "Hardness":
                    v = exp[t] + 0.05 * dtemp + SCENARIO_A_HARDNESS_PER_C * drift + r.gauss(0, 1.2)
                elif t == "Tensile Strength":
                    v = exp[t] + r.gauss(0, 1.0) - (SCENARIO_B_TENSILE_DROP if bad else 0)
                elif t == "Elongation at Break":
                    v = exp[t] + r.gauss(0, 25) - (SCENARIO_B_ELONGATION_DROP if bad else 0)
                elif t == "Mooney Viscosity":
                    v = exp[t] + SCENARIO_A_MOONEY_PER_C * drift + r.gauss(0, 3)
                elif t == "Specific Gravity":
                    v = exp[t] + r.gauss(0, 0.008)
                else:
                    v = exp[t] - 0.04 * dtemp + r.gauss(0, 0.4)
                nd = 3 if t == "Specific Gravity" else 1
                tn += 1
                row = {
                    "test_id": f"LT-{tn:06d}", "batch_id": b["batch_id"], "test_type": t,
                    "test_date": _dt(tdate), "result_value": _num(v, nd),
                    "result_unit": TEST_UNIT[t],
                    "instrument_id": r.choice(self.instruments[TEST_INSTRUMENT[t]])["machine_id"],
                    "technician_id": f"TECH-{r.randint(1, 12):02d}", "_batch": b,
                    "_value": round(v, nd), "_retest": False, "_type": t,
                }
                lab.append(row)
                # a failed first result is usually retested once (not counted in yield)
                spec = self.spec_for(specs, b["compound_code"], t, tdate.date())
                out = spec and ((spec["_lo"] is not None and v < spec["_lo"]) or
                                (spec["_hi"] is not None and v > spec["_hi"]))
                if out and retests < 15 * self.scale and r.random() < 0.5:
                    retests += 1
                    tn += 1
                    v2 = v + r.gauss(0, 0.6)
                    lab.append(dict(row, test_id=f"LT-{tn:06d}",
                                    test_date=_dt(tdate + timedelta(hours=r.randint(6, 30))),
                                    result_value=_num(v2, nd), _value=round(v2, nd),
                                    _retest=True))
        return lab

    def _statuses_from_results(self, batches, lab, specs):
        """Batches with an out-of-spec first result are usually put on hold or reworked."""
        r = self.r
        failed = set()
        for x in lab:
            if x["_retest"]:
                continue
            b = x["_batch"]
            spec = self.spec_for(specs, b["compound_code"], x["test_type"],
                                 datetime.strptime(x["test_date"], "%Y-%m-%d %H:%M").date())
            if spec and ((spec["_lo"] is not None and x["_value"] < spec["_lo"]) or
                         (spec["_hi"] is not None and x["_value"] > spec["_hi"])):
                failed.add(b["batch_id"])
        for b in batches:
            if b["batch_id"] in failed:
                b["batch_status"] = r.choices(["Rework", "On Hold", "Completed"], [50, 30, 20])[0]
        self.failed_batches = failed

    def _record_scenarios(self, batches, lab, bad_lot, bad_batches, specs):
        a_batches = [b for b in batches if b["_drift"] > 0]
        a_fail = [b for b in a_batches if b["batch_id"] in self.failed_batches]
        b_rows = [b for b in batches if b["batch_id"] in bad_batches]
        b_tensile = [x for x in lab if x["batch_id"] in bad_batches and not x["_retest"]
                     and x["test_type"] == "Tensile Strength"]
        self.data.scenarios = {
            "A": {"mixer": SCENARIO_A_MIXER, "last_pm": SCENARIO_A_LAST_PM,
                  "pm_due": SCENARIO_A_DUE, "affected_batches": len(a_batches),
                  "batches_with_out_of_spec_result": len(a_fail),
                  "max_drift_c": round(max((b["_drift"] for b in a_batches), default=0), 1)},
            "B": {"lot_id": bad_lot, "material": next(
                c["material_code"] for c in self.data_cons_lookup(bad_lot)),
                  "batches": len(b_rows), "tensile_tests": len(b_tensile),
                  "compounds": sorted({b["compound_code"] for b in b_rows}),
                  "mixers": sorted({b["machine_id"] for b in b_rows})},
            "tightened_hardness_specs": self.tightened,
            "C": self._scenario_c_summary(),
        }

    def _scenario_c_summary(self) -> dict:
        lots = self.data.tables["inventory_lots"]
        cons = self.data.tables["material_consumption"]
        end = self.data_end
        mine = [lt for lt in lots if lt["material_code"] == SCENARIO_C_MATERIAL]
        on_hand = sum(max(lt["_qty"] - lt["_used"], 0) for lt in mine
                      if lt["_rec"] <= end and lt["qc_status"] == "Released")
        used_30 = sum(float(c["quantity_used"]) for c in cons
                      if c["material_code"] == SCENARIO_C_MATERIAL
                      and c["_batch"]["_start"].date() > end - timedelta(days=30))
        per_day = used_30 / 30
        return {"material": SCENARIO_C_MATERIAL, "name": MATERIAL_INFO[SCENARIO_C_MATERIAL][1],
                "lead_time_days": MATERIAL_INFO[SCENARIO_C_MATERIAL][4],
                "released_on_hand_kg": round(on_hand), "use_per_day_kg": round(per_day),
                "days_of_cover": round(on_hand / per_day, 1) if per_day else None,
                "short_lots": len(self.short_lots),
                "late_lots": sum(lt["_rec"] > end for lt in mine
                                 if lt["lot_id"] in self.short_lots)}

    def data_cons_lookup(self, lot_id):
        return [c for c in self.data.tables["material_consumption"] if c["lot_id"] == lot_id]

    # ------------------------------------------------------------------ injection
    def _inject(self):
        r = self.r
        t = self.data.tables
        batches, lab, cons = t["production_batches"], t["lab_tests"], t["material_consumption"]
        used_form = {b["formulation_id"] for b in batches}
        ordered = {b["order_id"] for b in batches}
        consumed_lots = {c["lot_id"] for c in cons}
        tested = {lt["batch_id"] for lt in lab}
        consumed_batches = {c["batch_id"] for c in cons}

        # --- Production orders
        rows, used, ds = t["production_orders"], set(), "production_orders"
        for o in self.pick(rows, 3, used):
            o["due_date"] = ""
            self.note(ds, o["order_id"], "Missing due date", "Warning; kept blank")
        o1, o2 = self.pick(rows, 2, used, lambda o: o["order_id"] not in ordered)
        o1["order_date"] = "2025-02-30"
        o2["order_date"] = "N/A"
        for o in (o1, o2):
            self.note(ds, o["order_id"], "Invalid order date", "Error; quarantined")
        for o in self.pick(rows, 5, used):
            o["order_date"] = _us(o["_od"])
            self.note(ds, o["order_id"], "US date format", "Info; standardized to ISO")
        for o in self.pick(rows, 4, used):
            o["ordered_quantity"] = _num(float(o["ordered_quantity"]) / 0.45359237, 0)
            o["quantity_unit"] = "lb"
            self.note(ds, o["order_id"], "Quantity in lb", "Info; converted to kg")
        for o in self.pick(rows, 3, used):
            o["priority"] = ""
            self.note(ds, o["order_id"], "Missing priority", "Info; labeled 'Not recorded'")
        for o in self.pick(rows, 2, used):
            o["order_status"] = f"  {o['order_status'].lower()} "
            self.note(ds, o["order_id"], "Inconsistent status text", "Standardized")
        (o,) = self.pick(rows, 1, used)
        o["due_date"] = _d(o["_od"] - timedelta(days=5))
        self.note(ds, o["order_id"], "Due date before order date", "Warning")
        copies = [dict(o) for o in self.pick(rows, 2, used)]
        for c in copies:
            self.note(ds, c["order_id"], "Exact duplicate row", "Warning; copy quarantined")
        (o,) = self.pick(rows, 1, used, lambda o: o["order_id"] not in ordered)
        conflict = dict(o, ordered_quantity=str(int(o["ordered_quantity"]) + 500))
        self.note(ds, o["order_id"], "Same order ID with different quantity",
                  "Error; both rows quarantined")
        self.insert_copies(rows, copies + [conflict])

        # --- Formulations
        rows, used, ds = t["formulations"], set(), "formulations"
        for f in self.pick(rows, 3, used, lambda f: f["formulation_id"] in used_form):
            f["carbon_black_phr"] = ""
            self.note(ds, f["formulation_id"], "Missing carbon black phr",
                      "Warning; kept blank, never estimated")
        (f,) = self.pick(rows, 1, used, lambda f: f["formulation_id"] not in used_form)
        f["sulfur_phr"] = "abc"
        self.note(ds, f["formulation_id"], "Text in numeric field", "Error; quarantined")
        for f in self.pick(rows, 3, used):
            f["effective_date"] = f["_eff"].strftime("%d-%b-%Y")
            self.note(ds, f["formulation_id"], "DD-Mon-YYYY date", "Info; standardized")
        (f,) = self.pick(rows, 1, used)
        f["polymer_phr"] = "95"
        self.note(ds, f["formulation_id"], "Polymer phr not 100", "Warning")
        for f in self.pick(rows, 3, used):
            f["formulation_status"] = f["formulation_status"].lower()
            self.note(ds, f["formulation_id"], "Lower-case status", "Standardized")
        copies = [dict(f) for f in self.pick(rows, 1, used)]
        self.note(ds, copies[0]["formulation_id"], "Exact duplicate row", "Warning; copy quarantined")
        self.insert_copies(rows, copies)

        # --- Equipment
        rows, used, ds = t["equipment"], set(), "equipment"
        prod_or_lab = lambda e: e["area"] in ("Mixing", "Laboratory")  # noqa: E731
        for e in self.pick(rows, 2, used):
            e["install_date"] = ""
            self.note(ds, e["machine_id"], "Missing install date", "Warning")
        (e,) = self.pick(rows, 1, used)
        e["last_maintenance_date"] = "2025-13-05"
        self.note(ds, e["machine_id"], "Invalid maintenance date", "Warning; left blank")
        (e,) = self.pick(rows, 1, used, lambda e: not prod_or_lab(e))
        e["downtime_hours_ytd"] = "-12"
        self.note(ds, e["machine_id"], "Negative downtime", "Error; quarantined")
        for e in self.pick(rows, 4, used):
            e["machine_type"] = e["machine_type"].upper()
            self.note(ds, e["machine_id"], "Upper-case machine type", "Standardized")
        copies = [dict(e) for e in self.pick(rows, 1, used)]
        self.note(ds, copies[0]["machine_id"], "Exact duplicate row", "Warning; copy quarantined")
        self.insert_copies(rows, copies)

        # --- Inventory lots
        rows, used, ds = t["inventory_lots"], set(), "inventory_lots"
        unused = lambda lt: lt["lot_id"] not in consumed_lots  # noqa: E731
        for lt in self.pick(rows, 6, used):
            lt["quantity_received"] = _num(float(lt["quantity_received"]) / 0.45359237, 0)
            lt["quantity_on_hand"] = _num(float(lt["quantity_on_hand"]) / 0.45359237, 1)
            lt["quantity_unit"] = r.choice(["lb", "lbs", "LB"])
            self.note(ds, lt["lot_id"], "Quantities in pounds", "Info; converted to kg")
        for lt in self.pick(rows, 3, used, lambda lt: float(lt["quantity_received"]) < 3000):
            lt["quantity_received"] = _num(float(lt["quantity_received"]) * 1000, 0)
            lt["quantity_on_hand"] = _num(float(lt["quantity_on_hand"]) * 1000, 0)
            lt["quantity_unit"] = "g"
            self.note(ds, lt["lot_id"], "Quantities in grams", "Info; converted to kg")
        for lt in self.pick(rows, 2, used, unused):
            lt["expiry_date"] = _d(lt["_rec"] - timedelta(days=30))
            self.note(ds, lt["lot_id"], "Expiry before receipt", "Error; quarantined")
        for lt in self.pick(rows, 3, used):
            lt["expiry_date"] = ""
            self.note(ds, lt["lot_id"], "Missing expiry date", "Warning")
        for lt in self.pick(rows, 2, used, unused):
            lt["quantity_unit"] = "bags"
            self.note(ds, lt["lot_id"], "Unknown unit 'bags'", "Error; quarantined")
        for lt in self.pick(rows, 3, used):
            lt["received_date"] = _us(lt["_rec"])
            self.note(ds, lt["lot_id"], "US date format", "Info; standardized")
        for lt in self.pick(rows, 2, used):
            lt["qc_status"] = lt["qc_status"].lower()
            self.note(ds, lt["lot_id"], "Lower-case QC status", "Standardized")
        (lt,) = self.pick(rows, 1, used, lambda lt: lt["quantity_unit"] == "kg")
        lt["quantity_on_hand"] = _num(float(lt["quantity_received"]) + 100, 0)
        self.note(ds, lt["lot_id"], "On hand exceeds received", "Warning")
        copies = [dict(lt) for lt in self.pick(rows, 2, used)]
        for c in copies:
            self.note(ds, c["lot_id"], "Exact duplicate row", "Warning; copy quarantined")
        (lt,) = self.pick(rows, 1, used, unused)
        conflict = dict(lt, storage_location="WH-Z99")
        self.note(ds, lt["lot_id"], "Same lot ID with different location",
                  "Error; both rows quarantined")
        self.insert_copies(rows, copies + [conflict])

        # --- Production batches
        rows, used, ds = batches, set(), "production_batches"
        for b in self.pick(rows, 25, used):
            b["dump_temperature"] = _num(b["_temp"] * 9 / 5 + 32, 1)
            b["temperature_unit"] = r.choice(["F", "°F", "degF"])
            self.note(ds, b["batch_id"], "Temperature in °F", "Info; converted to °C")
        for b in self.pick(rows, 15, used):
            b["batch_weight"] = _num(b["_weight"] / 0.45359237, 1)
            b["weight_unit"] = r.choice(["lb", "lbs"])
            self.note(ds, b["batch_id"], "Weight in lb", "Info; converted to kg")
        for b in self.pick(rows, 5, used):
            b["weight_unit"] = "KG"
            self.note(ds, b["batch_id"], "Unit spelled 'KG'", "Standardized")
        for b in self.pick(rows, 10, used):
            b["dump_temperature"] = ""
            self.note(ds, b["batch_id"], "Missing dump temperature",
                      "Warning; kept blank, never estimated")
        for b in self.pick(rows, 5, used):
            b["end_time"] = ""
            self.note(ds, b["batch_id"], "Missing end time", "Warning")
        for b in self.pick(rows, 4, used):
            b["end_time"] = _dt(b["_start"] - timedelta(minutes=45))
            self.note(ds, b["batch_id"], "End before start", "Error; quarantined")
        for b in self.pick(rows, 3, used):
            b["start_time"] = r.choice(["2025-06-31 08:00", "31/31/2025 07:15", "unknown"])
            self.note(ds, b["batch_id"], "Invalid start time", "Error; quarantined")
        for b in self.pick(rows, 5, used):
            b["start_time"] = _us(b["_start"], True)
            self.note(ds, b["batch_id"], "US date-time format", "Info; standardized")
        for b in self.pick(rows, 3, used):
            b["order_id"] = f"PO-2026-{r.randint(9001, 9999)}"
            self.note(ds, b["batch_id"], "Unmatched order ID", "Error; quarantined")
        for b in self.pick(rows, 2, used):
            b["machine_id"] = r.choice(["MIX-99", "MX-7"])
            self.note(ds, b["batch_id"], "Unmatched machine ID", "Error; quarantined")
        for b in self.pick(rows, 2, used):
            other = [f for f in t["formulations"]
                     if f["compound_code"] != b["compound_code"] and
                     f["formulation_status"] == "Approved" and f["formulation_id"] in used_form]
            b["formulation_id"] = r.choice(other)["formulation_id"]
            self.note(ds, b["batch_id"], "Formulation belongs to another compound",
                      "Error; quarantined")
        (b,) = self.pick(rows, 1, used)
        b["batch_weight"] = "-150"
        self.note(ds, b["batch_id"], "Negative batch weight", "Error; quarantined")
        (b,) = self.pick(rows, 1, used)
        b["dump_temperature"] = "320"
        self.note(ds, b["batch_id"], "Dump temperature 320 °C", "Error; quarantined")
        for b in self.pick(rows, 8, used):
            b["dump_temperature"] = _num(r.uniform(172, 185), 1)
            self.note(ds, b["batch_id"], "Dump temperature above typical range", "Warning")
        for b in self.pick(rows, 2, used):
            b["mix_time_min"] = "approx 5"
            self.note(ds, b["batch_id"], "Text in mix time", "Error; quarantined")
        for b in self.pick(rows, 5, used):
            b["batch_status"] = r.choice([" completed", "COMPLETED", "Completed "])
            self.note(ds, b["batch_id"], "Inconsistent status text", "Standardized")
        for b in self.pick(rows, 4, used):
            b["shift"] = ""
            self.note(ds, b["batch_id"], "Missing shift", "Info; labeled 'Not recorded'")
        for b in self.pick(rows, 3, used):
            b["operator_id"] = ""
            self.note(ds, b["batch_id"], "Missing operator", "Info")
        copies = [dict(b) for b in self.pick(rows, 10, used)]
        for c in copies:
            self.note(ds, c["batch_id"], "Exact duplicate row", "Warning; copy quarantined")
        conflicts = []
        for b in self.pick(rows, 2, used, lambda b: b["batch_id"] not in tested and
                           b["batch_id"] not in consumed_batches) or \
                self.pick(rows, 2, used):
            conflicts.append(dict(b, batch_weight=_num(b["_weight"] + 25, 1)))
            self.note(ds, b["batch_id"], "Same batch ID with different weight",
                      "Error; both rows quarantined")
        self.insert_copies(rows, copies + conflicts)

        # --- Laboratory tests
        rows, used, ds = lab, set(), "lab_tests"
        for x in self.pick(rows, 20, used, lambda x: x["test_type"] == "Tensile Strength"):
            x["result_value"] = _num(float(x["result_value"]) / 0.006894757, 0)
            x["result_unit"] = "psi"
            self.note(ds, x["test_id"], "Tensile strength in psi", "Info; converted to MPa")
        for x in self.pick(rows, 15, used, lambda x: x["test_type"] == "Cure Time t90"):
            x["result_value"] = _num(float(x["result_value"]) * 60, 0)
            x["result_unit"] = r.choice(["s", "sec"])
            self.note(ds, x["test_id"], "t90 in seconds", "Info; converted to minutes")
        for x in self.pick(rows, 15, used):
            x["result_value"] = ""
            self.note(ds, x["test_id"], "Missing result", "Warning; kept blank, never estimated")
        for x in self.pick(rows, 8, used):
            x["batch_id"] = f"B-2026-{r.randint(9001, 9999):05d}"
            self.note(ds, x["test_id"], "Unmatched batch ID", "Error; quarantined")
        for x in self.pick(rows, 5, used):
            x["instrument_id"] = r.choice(["DUR-99", "LAB-X1", "TEN-07"])
            self.note(ds, x["test_id"], "Unmatched instrument ID", "Warning")
        for x in self.pick(rows, 4, used, lambda x: x["test_type"] == "Hardness"):
            x["result_value"] = "150"
            self.note(ds, x["test_id"], "Hardness 150 Shore A", "Error; quarantined")
        for x in self.pick(rows, 6, used, lambda x: x["test_type"] == "Mooney Viscosity"):
            x["result_value"] = _num(r.uniform(125, 160), 1)
            self.note(ds, x["test_id"], "Mooney above typical range", "Warning")
        for x in self.pick(rows, 3, used, lambda x: x["test_type"] == "Tensile Strength"):
            x["result_unit"] = "kgf/cm2"
            self.note(ds, x["test_id"], "Unknown unit kgf/cm2", "Error; quarantined")
        for x in self.pick(rows, 8, used):
            x["test_type"] = r.choice([x["test_type"].lower(), x["test_type"].upper(),
                                       x["test_type"] + "  "])
            self.note(ds, x["test_id"], "Inconsistent test type text", "Standardized")
        for x in self.pick(rows, 3, used):
            x["test_type"] = "Abrasion"
            self.note(ds, x["test_id"], "Unknown test type", "Error; quarantined")
        for x in self.pick(rows, 5, used):
            x["test_date"] = _us(datetime.strptime(x["test_date"], "%Y-%m-%d %H:%M"), True)
            self.note(ds, x["test_id"], "US date-time format", "Info; standardized")
        for x in self.pick(rows, 2, used):
            x["test_date"] = "2025-02-29 10:00"
            self.note(ds, x["test_id"], "Invalid test date", "Error; quarantined")
        for x in self.pick(rows, 3, used):
            x["test_date"] = _dt(x["_batch"]["_start"] - timedelta(days=3))
            self.note(ds, x["test_id"], "Test before batch production", "Warning")
        for x in self.pick(rows, 2, used):
            x["result_value"] = "n.d."
            self.note(ds, x["test_id"], "Text in result", "Error; quarantined")
        for x in self.pick(rows, 6, used):
            x["technician_id"] = ""
            self.note(ds, x["test_id"], "Missing technician", "Info")
        copies = [dict(x) for x in self.pick(rows, 20, used)]
        for c in copies:
            self.note(ds, c["test_id"], "Exact duplicate row", "Warning; copy quarantined")
        conflicts = []
        for x in self.pick(rows, 2, used, lambda x: x["test_type"] == "Hardness"):
            conflicts.append(dict(x, result_value=_num(float(x["result_value"]) + 4, 1)))
            self.note(ds, x["test_id"], "Same test ID with different result",
                      "Error; both rows quarantined")
        self.insert_copies(rows, copies + conflicts)

        # --- Material consumption
        rows, used, ds = cons, set(), "material_consumption"
        for c in self.pick(rows, 10, used, lambda c: float(c["quantity_used"]) < 60):
            c["quantity_used"] = _num(float(c["quantity_used"]) * 1000, 0)
            c["quantity_unit"] = "g"
            self.note(ds, c["consumption_id"], "Quantity in grams", "Info; converted to kg")
        for c in self.pick(rows, 5, used):
            c["quantity_used"] = _num(float(c["quantity_used"]) / 0.45359237, 2)
            c["quantity_unit"] = "lb"
            self.note(ds, c["consumption_id"], "Quantity in lb", "Info; converted to kg")
        for c in self.pick(rows, 6, used):
            c["lot_id"] = f"LOT-26-{r.randint(90000, 99999)}"
            self.note(ds, c["consumption_id"], "Unmatched lot ID", "Error; quarantined")
        for c in self.pick(rows, 4, used):
            c["batch_id"] = f"B-2026-{r.randint(9001, 9999):05d}"
            self.note(ds, c["consumption_id"], "Unmatched batch ID", "Error; quarantined")
        for c in self.pick(rows, 4, used):
            c["material_code"] = r.choice([m for m in MATERIAL_INFO if m != c["material_code"]])
            self.note(ds, c["consumption_id"], "Material differs from lot material", "Warning")
        for c in self.pick(rows, 5, used):
            c["quantity_used"] = ""
            self.note(ds, c["consumption_id"], "Missing quantity", "Warning")
        for c in self.pick(rows, 3, used):
            c["quantity_used"] = "-" + c["quantity_used"]
            self.note(ds, c["consumption_id"], "Negative quantity", "Error; quarantined")
        for c in self.pick(rows, 3, used):
            c["recorded_at"] = ""
            self.note(ds, c["consumption_id"], "Missing recorded time", "Warning")
        copies = [dict(c) for c in self.pick(rows, 10, used)]
        for c in copies:
            self.note(ds, c["consumption_id"], "Exact duplicate row", "Warning; copy quarantined")
        self.insert_copies(rows, copies)



    def _inject_new_datasets(self):
        """Controlled problems for the datasets added in step 2.

        Errors are only placed on records nothing else depends on (extra spec rows and
        maintenance events), so they never cascade into unrelated quarantines.
        """
        r = self.r
        t = self.data.tables
        not_a = lambda ev: ev["machine_id"] != SCENARIO_A_MIXER  # noqa: E731

        # --- Compounds
        rows, used, ds = t["compounds"], set(), "compounds"
        (c,) = self.pick(rows, 1, used)
        c["polymer_family"] = c["polymer_family"].lower()
        self.note(ds, c["compound_code"], "Lower-case polymer family", "Standardized")
        (c,) = self.pick(rows, 1, used)
        c["application"] = ""
        self.note(ds, c["compound_code"], "Missing application", "Info")
        copies = [dict(c) for c in self.pick(rows, 1, used)]
        self.note(ds, copies[0]["compound_code"], "Exact duplicate row",
                  "Warning; copy quarantined")
        self.insert_copies(rows, copies)

        # --- Customers
        rows, used, ds = t["customers"], set(), "customers"
        for c in self.pick(rows, 2, used):
            c["region"] = ""
            self.note(ds, c["customer_code"], "Missing region", "Info")
        (c,) = self.pick(rows, 1, used)
        c["segment"] = c["segment"].upper()
        self.note(ds, c["customer_code"], "Upper-case segment", "Standardized")
        copies = [dict(c) for c in self.pick(rows, 1, used)]
        self.note(ds, copies[0]["customer_code"], "Exact duplicate row",
                  "Warning; copy quarantined")
        self.insert_copies(rows, copies)

        # --- Materials
        rows, used, ds = t["materials"], set(), "materials"
        (m,) = self.pick(rows, 1, used)
        m["lead_time_days"] = "120"
        self.note(ds, m["material_code"], "Lead time above typical range", "Warning")
        (m,) = self.pick(rows, 1, used)
        m["reorder_point_kg"] = ""
        self.note(ds, m["material_code"], "Missing reorder point", "Info")

        # --- Specification limits (extra rows; the real specs stay intact except one)
        rows, ds = t["spec_limits"], "spec_limits"
        base = r.choice([s for s in rows if s["test_type"] == "Hardness" and not s["_to"]])
        extra = [dict(base, spec_id="SPEC-9001", effective_from="2026-01-01",
                      lower_limit=_num(float(base["upper_limit"]) + 2, 2)),
                 dict(r.choice([s for s in rows if s["test_type"] == "Tensile Strength"]),
                      spec_id="SPEC-9002", effective_from="2026-01-01", unit="psi")]
        self.note(ds, "SPEC-9001", "Lower limit above upper limit", "Error; quarantined")
        self.note(ds, "SPEC-9002", "Tensile limit in psi", "Error; quarantined")
        twin = r.choice([s for s in rows if s["test_type"] == "Cure Time t90"])
        extra.append(dict(twin, spec_id="SPEC-9003",
                          upper_limit=_num(float(twin["upper_limit"]) + 1, 2)))
        for key in (twin["spec_id"], "SPEC-9003"):
            self.note(ds, key, "Same compound, test and start date under two IDs",
                      "Error; both rows quarantined")
        self.insert_copies(rows, extra)

        # --- Maintenance events
        rows, used, ds = t["maintenance_events"], set(), "maintenance_events"
        for ev in self.pick(rows, 2, used, not_a):
            ev["end_time"] = _dt(ev["_start"] - timedelta(hours=2))
            self.note(ds, ev["event_id"], "End before start", "Error; quarantined")
        (ev,) = self.pick(rows, 1, used, not_a)
        ev["machine_id"] = "MIX-77"
        self.note(ds, ev["event_id"], "Unmatched machine ID", "Error; quarantined")
        for ev in self.pick(rows, 2, used, not_a):
            ev["start_time"] = _us(ev["_start"], True)
            self.note(ds, ev["event_id"], "US date-time format", "Info; standardized")
        for ev in self.pick(rows, 2, used, lambda e: not_a(e) and
                            (e["_end"] - e["_start"]).total_seconds() < 6 * 3600):
            hours = (ev["_end"] - ev["_start"]).total_seconds() / 3600
            ev["downtime_hours"] = _num(hours + 5, 1)
            self.note(ds, ev["event_id"], "Downtime longer than the event", "Warning")
        for ev in self.pick(rows, 2, used, not_a):
            ev["end_time"] = ""
            self.note(ds, ev["event_id"], "Missing end time", "Warning")
        copies = [dict(ev) for ev in self.pick(rows, 1, used, not_a)]
        self.note(ds, copies[0]["event_id"], "Exact duplicate row", "Warning; copy quarantined")
        self.insert_copies(rows, copies)


# Lab file uses business-style headers to exercise column-name standardization
LAB_HEADER_STYLE = {"test_id": "Test ID", "batch_id": "Batch ID", "test_type": "Test Type",
                    "test_date": "Test Date", "result_value": "Result", "result_unit": "Unit",
                    "instrument_id": "Instrument", "technician_id": "Technician"}


def scenarios_markdown(data: SyntheticData, seed: int) -> str:
    a, b, c = data.scenarios["A"], data.scenarios["B"], data.scenarios["C"]
    return f"""# Planted scenarios (seed {seed})

{ILLUSTRATIVE_HEADER}

These problems are built into the synthetic data on purpose so the demo has something real
to find. Detection is the platform's job; nothing below is fed to it.

## Property model

Lab results follow `expected_properties()` in `compound_intelligence/data/synthetic.py`:
hardness rises with carbon black and filler and falls with oil; tensile strength and Mooney
viscosity rise with carbon black; elongation falls with carbon black and filler; cure time
falls with accelerator and sulfur. Small process effects (dump temperature) and noise are
added. Coefficients are illustrative, not real compound science.

Specification limits are set around each compound's expected values. Hardness specs were
tightened from 1 June 2025 for {", ".join(data.scenarios["tightened_hardness_specs"])}.

## Scenario A: mixer {a["mixer"]} misses maintenance

- Last preventive maintenance done: {a["last_pm"]:%d %b %Y}; next was due {a["pm_due"]:%d %b %Y}
  and never happened.
- After the due date, its dump temperature creeps up about {SCENARIO_A_DRIFT_C_PER_WEEK} °C per
  week (largest drift {a["max_drift_c"]} °C), mix time (so cycle time) and energy rise, and
  hardness and Mooney viscosity of everything it mixes drift high.
- {a["affected_batches"]} batches affected; {a["batches_with_out_of_spec_result"]} have at least one
  out-of-spec first result.
- Three temperature-control breakdowns on {a["mixer"]} in the last four weeks of data.
- Expected path in the app: overdue maintenance → process drift → hardness drift and out-of-spec
  alerts → traceability shows the common mixer → issue for maintenance.

## Scenario B: an off-grade carbon black lot

- Lot {b["lot_id"]} ({b["material"]}) was released but is off-grade.
- {b["batches"]} batches used it, across {len(b["compounds"])} compounds
  ({", ".join(b["compounds"])}) and {len(b["mixers"])} mixers ({", ".join(b["mixers"])}).
- Their tensile strength is about {SCENARIO_B_TENSILE_DROP} MPa low and elongation about
  {SCENARIO_B_ELONGATION_DROP:g}% low; {b["tensile_tests"]} of them have a tensile test.
- Expected path in the app: low-tensile out-of-spec alerts → traceability shows the shared lot →
  forward trace lists every batch that used it → issue for quality.

## Scenario C: polychloroprene is running short

- Deliveries of {c["material"]} ({c["name"]}) in the last {SCENARIO_C_DAYS} days were short (just
  enough for what was used), and {c["late_lots"]} of the lots due in that period have not arrived
  yet (received after the last production day). Its older unused lots are held in quarantine
  after a supplier quality complaint.
- On the last production day it has about {c["released_on_hand_kg"]:,} kg of released stock
  against about {c["use_per_day_kg"]:,} kg used per day: roughly {c["days_of_cover"]} days of
  cover, with a {c["lead_time_days"]}-day supplier lead time.
- Stock of every other material follows consumption: older lots are nearly used up and recent
  deliveries are still mostly full.
- Expected path in the app: shortage alert for {c["material"]} → open orders that need it →
  purchasing decides (the app does not order anything).
"""


def write_csvs(out_dir: Path, seed: int = 42, scale: int = 1) -> dict[str, int]:
    from compound_intelligence.core.schemas import DATASETS

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    data = Generator(seed, scale).build()
    counts = {}
    for key in DATASETS:
        rows = data.tables[key]
        spec = DATASETS[key]
        cols = spec.field_names
        header = [LAB_HEADER_STYLE.get(c, c) for c in cols] if key == "lab_tests" else cols
        path = out_dir / spec.sample_file
        with path.open("w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(header)
            for row in rows:
                w.writerow([row.get(c, "") for c in cols])
        counts[key] = len(rows)
    with (out_dir / "INJECTED_ISSUES.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["dataset", "record_key", "issue", "expected_handling"])
        w.writeheader()
        w.writerows(data.injected)
    (out_dir / "PLANTED_SCENARIOS.md").write_text(scenarios_markdown(data, seed),
                                                  encoding="utf-8")
    (out_dir / "README.txt").write_text(
        f"{ILLUSTRATIVE_HEADER}\n\nGenerated with seed {seed}, scale {scale}. "
        "Load files in this order:\n"
        + "\n".join(f"  {i + 1}. {DATASETS[k].sample_file}" for i, k in enumerate(DATASETS))
        + "\n\nINJECTED_ISSUES.csv lists every deliberately introduced data-quality problem.\n"
        + "PLANTED_SCENARIOS.md describes the two operational problems built into the data.\n",
        encoding="utf-8")
    return counts


def seed_demo_users(db) -> int:
    """Insert the fictional demo users if they are not there yet. Returns rows added."""
    table = db.app["app_users"]
    with db.begin() as c:
        existing = {row[0] for row in c.execute(table.select().with_only_columns(
            table.c.user_id))}
        new = [{"user_id": u, "display_name": n, "role": role, "is_active": True}
               for u, n, role in DEMO_USERS if u not in existing]
        if new:
            c.execute(table.insert(), new)
    return len(new)
