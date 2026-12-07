"""Synthetic, ILLUSTRATIVE data generator for a fictional rubber compounding manufacturer.

The generator first builds a fully consistent set of connected records, then injects a
documented set of controlled data-quality problems. Every injected problem is written to
``INJECTED_ISSUES.csv`` so the platform's detection can be checked against it.

Nothing here represents actual TCM data or approved rubber specifications.
"""
from __future__ import annotations

import csv
import random
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

ILLUSTRATIVE_HEADER = "ILLUSTRATIVE SYNTHETIC DATA - not actual TCM data or approved specifications"

POLYMER_MATERIAL = {"NR": "RM-NR-SMR20", "SBR": "RM-SBR-1502", "EPDM": "RM-EPDM-4551",
                    "NBR": "RM-NBR-3345", "CR": "RM-CR-W", "BR": "RM-BR-1220"}

MATERIALS = [
    # code, name, category, typical lot kg (min, max)
    ("RM-NR-SMR20", "Natural rubber SMR 20", "Polymer", (5000, 20000)),
    ("RM-SBR-1502", "SBR 1502", "Polymer", (5000, 20000)),
    ("RM-EPDM-4551", "EPDM 4551", "Polymer", (4000, 15000)),
    ("RM-NBR-3345", "NBR 33/45", "Polymer", (4000, 15000)),
    ("RM-CR-W", "Polychloroprene W", "Polymer", (3000, 10000)),
    ("RM-BR-1220", "Polybutadiene 1220", "Polymer", (3000, 12000)),
    ("RM-CB-N330", "Carbon black N330", "Carbon Black", (5000, 20000)),
    ("RM-CB-N550", "Carbon black N550", "Carbon Black", (5000, 20000)),
    ("RM-CB-N774", "Carbon black N774", "Carbon Black", (5000, 20000)),
    ("RM-FL-CACO3", "Calcium carbonate", "Filler", (4000, 15000)),
    ("RM-FL-CLAY", "Hard clay", "Filler", (4000, 15000)),
    ("RM-FL-SILICA", "Precipitated silica", "Filler", (3000, 10000)),
    ("RM-OIL-PARA", "Paraffinic oil", "Plasticizer", (4000, 15000)),
    ("RM-OIL-NAPH", "Naphthenic oil", "Plasticizer", (4000, 15000)),
    ("RM-ZNO", "Zinc oxide", "Activator", (500, 3000)),
    ("RM-STEARIC", "Stearic acid", "Activator", (300, 2000)),
    ("RM-SULFUR", "Sulfur", "Curative", (300, 2000)),
    ("RM-ACC-CBS", "Accelerator CBS", "Accelerator", (100, 1000)),
    ("RM-ACC-TMTD", "Accelerator TMTD", "Accelerator", (100, 800)),
    ("RM-AO-6PPD", "Antioxidant 6PPD", "Antioxidant", (100, 1000)),
    ("RM-AO-TMQ", "Antioxidant TMQ", "Antioxidant", (100, 1000)),
    ("RM-PA-WAX", "Processing wax", "Processing Aid", (100, 1000)),
]
MATERIAL_INFO = {m[0]: m for m in MATERIALS}

EQUIPMENT_PLAN = [
    # prefix, type, area, count, manufacturer pool, capacity range
    ("MIX", "Internal Mixer", "Mixing", 8, ("Kobelco", "Farrel", "HF Mixing"), (150, 400)),
    ("MIL", "Two-Roll Mill", "Mixing", 12, ("Farrel", "Comerio", "Santec"), (100, 300)),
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


class Generator:
    def __init__(self, seed: int = 42):
        self.r = random.Random(seed)
        self.data = SyntheticData()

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
        r = self.r
        # Formulations: 20 compounds x 5 versions = 100
        polymers = ["NR", "SBR", "EPDM", "NBR", "CR", "BR"]
        compounds = []
        for i in range(20):
            compounds.append({"compound_code": f"CMP-{101 + i}", "polymer": polymers[i % 6],
                              "hardness": r.choice([45, 50, 55, 60, 65, 70, 75, 80]),
                              "black": r.choice(["RM-CB-N330", "RM-CB-N550", "RM-CB-N774"]),
                              "filler": r.choice(["RM-FL-CACO3", "RM-FL-CLAY", "RM-FL-SILICA"]),
                              "oil": r.choice(["RM-OIL-PARA", "RM-OIL-NAPH"])})
        formulations = []
        for c in compounds:
            eff = date(2023, 1, 1) + timedelta(days=r.randint(0, 120))
            draft_last = r.random() < 0.3
            for v in range(1, 6):
                cb = r.uniform(20, 80)
                fil = r.uniform(0, 60)
                oil = r.uniform(5, 35)
                status = "Superseded"
                if v == 5:
                    status = "Draft" if draft_last else "Approved"
                elif v == 4:
                    status = "Approved" if draft_last else "Superseded"
                formulations.append({
                    "formulation_id": f"F-{c['compound_code'].replace('-', '')}-V{v:02d}",
                    "compound_code": c["compound_code"], "version": str(v),
                    "formulation_status": status, "effective_date": _d(eff),
                    "polymer_type": c["polymer"], "polymer_phr": "100",
                    "carbon_black_phr": _num(cb, 1), "filler_phr": _num(fil, 1),
                    "plasticizer_oil_phr": _num(oil, 1),
                    "zinc_oxide_phr": _num(r.uniform(3, 5), 1),
                    "stearic_acid_phr": _num(r.uniform(1, 2), 1),
                    "sulfur_phr": _num(r.uniform(1.2, 2.5), 2),
                    "accelerator_phr": _num(r.uniform(0.8, 2.0), 2),
                    "antioxidant_phr": _num(r.uniform(1, 2.5), 1),
                    "target_hardness_shore_a": str(c["hardness"] + r.choice([-2, 0, 0, 2])),
                    "target_cure_temp_c": str(r.choice([150, 160, 170, 180])),
                    "_eff": eff, "_compound": c,
                })
                eff = eff + timedelta(days=r.randint(110, 170))
        self.compounds = compounds

        # Equipment: 100 assets
        equipment = []
        today = date(2025, 11, 15)
        for prefix, mtype, area, count, makers, cap in EQUIPMENT_PLAN:
            for n in range(1, count + 1):
                inst = date(r.randint(2008, 2022), r.randint(1, 12), r.randint(1, 28))
                last = today - timedelta(days=r.randint(5, 150))
                interval = 30 if area == "Laboratory" else r.choice([60, 90, 120])
                status = r.choices(["Active", "Under Maintenance", "Retired"], [90, 7, 3])[0]
                equipment.append({
                    "machine_id": f"{prefix}-{n:02d}", "machine_name": f"{mtype} {n}",
                    "machine_type": mtype, "area": area, "manufacturer": r.choice(makers),
                    "install_date": _d(inst), "equipment_status": status,
                    "last_maintenance_date": _d(last),
                    "next_maintenance_due": _d(last + timedelta(days=interval)),
                    "last_maintenance_type": "Calibration" if area == "Laboratory" else
                    r.choice(["Preventive", "Preventive", "Corrective", "Inspection"]),
                    "downtime_hours_ytd": _num(r.uniform(0, 120), 1),
                    "rated_capacity_kg": str(r.randint(*cap)) if cap[1] else "",
                })
        mixers = [e for e in equipment if e["machine_type"] == "Internal Mixer"
                  and e["equipment_status"] != "Retired"]
        if len(mixers) < 6:
            mixers = [e for e in equipment if e["machine_type"] == "Internal Mixer"]
            for m in mixers:
                m["equipment_status"] = "Active"
        instruments = {p: [e for e in equipment if e["machine_id"].startswith(p)]
                       for p in TEST_INSTRUMENT.values()}

        # Inventory lots: 500, received Sep 2024 - Oct 2025
        lots = []
        weights = {m[0]: (6 if m[2] in ("Polymer", "Carbon Black", "Filler", "Plasticizer")
                          else 2) for m in MATERIALS}
        codes = list(weights)
        for n in range(1, 501):
            code = r.choices(codes, [weights[c] for c in codes])[0]
            _, name, cat, (lo, hi) = MATERIAL_INFO[code]
            rec = date(2024, 9, 1) + timedelta(days=r.randint(0, 420))
            qty = round(r.uniform(lo, hi) / 25) * 25
            lots.append({
                "lot_id": f"LOT-{rec:%y}-{n:05d}", "material_code": code, "material_name": name,
                "material_category": cat, "supplier_code": f"SUP-{r.randint(1, 18):03d}",
                "received_date": _d(rec), "expiry_date": _d(rec + timedelta(days=r.choice([365, 540, 730]))),
                "_qty": float(qty), "_rec": rec, "_used": 0.0,
                "quantity_unit": "kg", "storage_location": f"WH-{r.choice('ABC')}{r.randint(1, 20):02d}",
                "qc_status": r.choices(["Released", "Quarantine", "Rejected"], [92, 5, 3])[0],
            })
        lots_by_mat: dict[str, list[dict]] = {}
        for lot in lots:
            lots_by_mat.setdefault(lot["material_code"], []).append(lot)
        for code, info in MATERIAL_INFO.items():  # guarantee at least one lot per material
            if code not in lots_by_mat:
                lot = r.choice([l for l in lots if weights[l["material_code"]] == 6 and
                                len(lots_by_mat[l["material_code"]]) > 3])
                lots_by_mat[lot["material_code"]].remove(lot)
                lot.update(material_code=code, material_name=info[1], material_category=info[2])
                lot["_rec"] = date(2024, 9, 2)
                lot["received_date"] = _d(lot["_rec"])
                lots_by_mat[code] = [lot]

        # Production orders: 300 (Dec 2024 - Oct 2025)
        orders = []
        for n in range(1, 301):
            od = date(2024, 12, 1) + timedelta(days=r.randint(0, 320))
            comp = r.choice(compounds)
            orders.append({
                "order_id": f"PO-2025-{n:04d}", "customer_code": f"CUST-{r.randint(1, 45):03d}",
                "compound_code": comp["compound_code"],
                "ordered_quantity": str(r.randint(4, 60) * 250), "quantity_unit": "kg",
                "order_date": _d(od), "due_date": _d(od + timedelta(days=r.randint(14, 60))),
                "priority": r.choices(["High", "Normal", "Low"], [20, 65, 15])[0],
                "order_status": "Completed", "_od": od, "_comp": comp,
            })
        orders.sort(key=lambda o: o["_od"])
        for n, o in enumerate(orders, 1):
            o["order_id"] = f"PO-2025-{n:04d}"
        # 280 orders receive batches; the latest 20 stay open without batches
        producing = orders[:280]
        for o in orders[280:]:
            o["order_status"] = "Open"
        counts = [1] * 280
        for _ in range(1000 - 280):
            counts[r.randrange(280)] += 1

        # Production batches: 1000
        batches = []
        bn = 0
        for o, k in zip(producing, counts):
            comp = o["_comp"]
            start = datetime.combine(o["_od"], datetime.min.time()) + timedelta(
                days=r.randint(1, 10), hours=6)
            for _ in range(k):
                bn += 1
                start = start + timedelta(hours=r.randint(1, 30), minutes=r.randint(0, 59))
                cands = [f for f in formulations if f["_compound"] is comp and
                         f["formulation_status"] != "Draft" and
                         f["_eff"] <= start.date()]
                form = max(cands, key=lambda f: int(f["version"])) if cands else \
                    min((f for f in formulations if f["_compound"] is comp),
                        key=lambda f: int(f["version"]))
                if not cands:  # ensure consistency: batch must use an effective version
                    start = datetime.combine(form["_eff"], datetime.min.time()) + timedelta(hours=8)
                mixer = r.choice(mixers)
                cap = float(mixer["rated_capacity_kg"])
                weight = round(cap * r.uniform(0.6, 0.95), 1)
                mix_time = round(r.uniform(3.0, 9.0), 1)
                temp = round(r.gauss(135, 10), 1)
                batches.append({
                    "batch_id": f"B-2025-{bn:05d}", "order_id": o["order_id"],
                    "compound_code": comp["compound_code"],
                    "formulation_id": form["formulation_id"], "machine_id": mixer["machine_id"],
                    "shift": "A" if 6 <= start.hour < 14 else "B" if 14 <= start.hour < 22 else "C",
                    "operator_id": f"OP-{r.randint(1, 40):03d}",
                    "start_time": _dt(start),
                    "end_time": _dt(start + timedelta(minutes=r.randint(25, 90))),
                    "batch_weight": _num(weight, 1), "weight_unit": "kg",
                    "dump_temperature": _num(temp, 1), "temperature_unit": "C",
                    "mix_time_min": _num(mix_time, 1),
                    "rotor_speed_rpm": str(r.randint(30, 60)),
                    "ram_pressure_bar": _num(r.uniform(4, 8), 1),
                    "energy_kwh": _num(weight * r.uniform(0.18, 0.32), 1),
                    "batch_status": r.choices(["Completed", "On Hold", "Rework", "Scrapped"],
                                              [92, 3, 4, 1])[0],
                    "_start": start, "_form": form, "_temp": temp, "_weight": weight,
                })
        last_batch_by_order = {}
        for b in batches:
            last_batch_by_order[b["order_id"]] = b["_start"]
        for o in producing:
            last = last_batch_by_order[o["order_id"]]
            o["order_status"] = "In Progress" if last > datetime(2025, 10, 15) else "Completed"

        # Laboratory tests: 2000 (800 batches x 2, 100 x 3, 100 x 1)
        lab = []
        plan = [2] * 800 + [3] * 100 + [1] * 100
        r.shuffle(plan)
        others = ["Tensile Strength", "Elongation at Break", "Mooney Viscosity",
                  "Specific Gravity", "Cure Time t90"]
        tn = 0
        for b, k in zip(batches, plan):
            types = ["Hardness"] + r.sample(others, k - 1)
            form = b["_form"]
            target = float(form["target_hardness_shore_a"])
            for t in types:
                tn += 1
                tdate = b["_start"] + timedelta(hours=r.randint(4, 48))
                if t == "Hardness":
                    v = target + (b["_temp"] - 135) * 0.05 + r.gauss(0, 1.5)
                elif t == "Tensile Strength":
                    v = r.gauss(17, 3)
                elif t == "Elongation at Break":
                    v = r.gauss(420, 60)
                elif t == "Mooney Viscosity":
                    v = r.gauss(60, 10)
                elif t == "Specific Gravity":
                    v = 1.05 + float(form["carbon_black_phr"]) * 0.003 + r.gauss(0, 0.01)
                else:
                    v = r.gauss(8, 2)
                nd = 3 if t == "Specific Gravity" else 1
                lab.append({
                    "test_id": f"LT-{tn:06d}", "batch_id": b["batch_id"], "test_type": t,
                    "test_date": _dt(tdate), "result_value": _num(v, nd),
                    "result_unit": TEST_UNIT[t],
                    "instrument_id": r.choice(instruments[TEST_INSTRUMENT[t]])["machine_id"],
                    "technician_id": f"TECH-{r.randint(1, 12):02d}", "_batch": b,
                })

        # Material consumption: lot-tracked materials (polymer, black/filler, oil) ≈ 3,000
        cons = []
        cn = 0
        for b in batches:
            form = b["_form"]
            comp = form["_compound"]
            total_phr = sum(float(form[k]) for k in (
                "polymer_phr", "carbon_black_phr", "filler_phr", "plasticizer_oil_phr",
                "zinc_oxide_phr", "stearic_acid_phr", "sulfur_phr", "accelerator_phr",
                "antioxidant_phr"))
            parts = [(POLYMER_MATERIAL[comp["polymer"]], float(form["polymer_phr"])),
                     (comp["black"] if float(form["carbon_black_phr"]) >= float(form["filler_phr"])
                      else comp["filler"],
                      max(float(form["carbon_black_phr"]), float(form["filler_phr"]))),
                     (comp["oil"], float(form["plasticizer_oil_phr"]))]
            for code, phr in parts:
                avail = [l for l in lots_by_mat.get(code, []) if l["_rec"] <= b["_start"].date()
                         and l["qc_status"] == "Released"]
                if not avail:
                    avail = sorted(lots_by_mat.get(code, []), key=lambda l: l["_rec"])[:1]
                    if avail and avail[0]["_rec"] > b["_start"].date():
                        avail[0]["_rec"] = b["_start"].date() - timedelta(days=20)
                        avail[0]["received_date"] = _d(avail[0]["_rec"])
                        avail[0]["expiry_date"] = _d(avail[0]["_rec"] + timedelta(days=730))
                        avail[0]["qc_status"] = "Released"
                lot = max(avail, key=lambda l: l["_rec"]) if r.random() < 0.7 else r.choice(avail)
                qty = round(b["_weight"] * phr / total_phr, 2)
                lot["_used"] += qty
                cn += 1
                cons.append({
                    "consumption_id": f"MC-{cn:06d}", "batch_id": b["batch_id"],
                    "lot_id": lot["lot_id"], "material_code": code,
                    "quantity_used": _num(qty, 2), "quantity_unit": "kg",
                    "recorded_at": _dt(b["_start"] + timedelta(minutes=r.randint(0, 10))),
                    "_lot": lot,
                })
        for lot in lots:
            lot["_qty"] = max(lot["_qty"], lot["_used"] * 1.1)
            lot["quantity_received"] = _num(lot["_qty"], 0)
            lot["quantity_on_hand"] = _num(max(lot["_qty"] - lot["_used"], 0), 1)

        self.data.tables = {"production_orders": orders, "formulations": formulations,
                            "equipment": equipment, "inventory_lots": lots,
                            "production_batches": batches, "lab_tests": lab,
                            "material_consumption": cons}
        self._inject()
        return self.data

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
        unused = lambda l: l["lot_id"] not in consumed_lots  # noqa: E731
        for l in self.pick(rows, 6, used):
            l["quantity_received"] = _num(float(l["quantity_received"]) / 0.45359237, 0)
            l["quantity_on_hand"] = _num(float(l["quantity_on_hand"]) / 0.45359237, 1)
            l["quantity_unit"] = r.choice(["lb", "lbs", "LB"])
            self.note(ds, l["lot_id"], "Quantities in pounds", "Info; converted to kg")
        for l in self.pick(rows, 3, used, lambda l: float(l["quantity_received"]) < 3000):
            l["quantity_received"] = _num(float(l["quantity_received"]) * 1000, 0)
            l["quantity_on_hand"] = _num(float(l["quantity_on_hand"]) * 1000, 0)
            l["quantity_unit"] = "g"
            self.note(ds, l["lot_id"], "Quantities in grams", "Info; converted to kg")
        for l in self.pick(rows, 2, used, unused):
            l["expiry_date"] = _d(l["_rec"] - timedelta(days=30))
            self.note(ds, l["lot_id"], "Expiry before receipt", "Error; quarantined")
        for l in self.pick(rows, 3, used):
            l["expiry_date"] = ""
            self.note(ds, l["lot_id"], "Missing expiry date", "Warning")
        for l in self.pick(rows, 2, used, unused):
            l["quantity_unit"] = "bags"
            self.note(ds, l["lot_id"], "Unknown unit 'bags'", "Error; quarantined")
        for l in self.pick(rows, 3, used):
            l["received_date"] = _us(l["_rec"])
            self.note(ds, l["lot_id"], "US date format", "Info; standardized")
        for l in self.pick(rows, 2, used):
            l["qc_status"] = l["qc_status"].lower()
            self.note(ds, l["lot_id"], "Lower-case QC status", "Standardized")
        (l,) = self.pick(rows, 1, used, lambda l: l["quantity_unit"] == "kg")
        l["quantity_on_hand"] = _num(float(l["quantity_received"]) + 100, 0)
        self.note(ds, l["lot_id"], "On hand exceeds received", "Warning")
        copies = [dict(l) for l in self.pick(rows, 2, used)]
        for c in copies:
            self.note(ds, c["lot_id"], "Exact duplicate row", "Warning; copy quarantined")
        (l,) = self.pick(rows, 1, used, unused)
        conflict = dict(l, storage_location="WH-Z99")
        self.note(ds, l["lot_id"], "Same lot ID with different location",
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
            b["order_id"] = f"PO-2025-{r.randint(9001, 9999)}"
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
            x["batch_id"] = f"B-2025-{r.randint(9001, 9999):05d}"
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
            c["lot_id"] = f"LOT-25-{r.randint(90000, 99999)}"
            self.note(ds, c["consumption_id"], "Unmatched lot ID", "Error; quarantined")
        for c in self.pick(rows, 4, used):
            c["batch_id"] = f"B-2025-{r.randint(9001, 9999):05d}"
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


# Lab file uses business-style headers to exercise column-name standardization
LAB_HEADER_STYLE = {"test_id": "Test ID", "batch_id": "Batch ID", "test_type": "Test Type",
                    "test_date": "Test Date", "result_value": "Result", "result_unit": "Unit",
                    "instrument_id": "Instrument", "technician_id": "Technician"}


def write_csvs(out_dir: Path, seed: int = 42) -> dict[str, int]:
    from compound_intelligence.core.schemas import DATASETS

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    data = Generator(seed).build()
    counts = {}
    for key, rows in data.tables.items():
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
    (out_dir / "README.txt").write_text(
        f"{ILLUSTRATIVE_HEADER}\n\nGenerated with seed {seed}. Load files in this order:\n"
        + "\n".join(f"  {i + 1}. {DATASETS[k].sample_file}" for i, k in enumerate(DATASETS))
        + "\n\nINJECTED_ISSUES.csv lists every deliberately introduced data-quality problem.\n",
        encoding="utf-8")
    return counts
