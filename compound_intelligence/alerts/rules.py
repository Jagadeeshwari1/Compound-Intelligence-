"""Rule evaluation: each function looks at the plant data and returns findings.

A finding is everything an alert needs: what it is about, how urgent, why it fired (with the
numbers), the evidence rows and the suggested next step. Thresholds come from
core.alert_rules. Functions are pure (no database writes) so they are easy to test.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from compound_intelligence.alerts.data import PlantData
from compound_intelligence.core.alert_rules import (
    HIGH,
    LOT_LOOKBACK_DAYS,
    LOW,
    MEDIUM,
    RULES_BY_ID,
    SCAN_DAYS,
)
from compound_intelligence.core.schemas import PRODUCTION_BATCHES
from compound_intelligence.ml import explain
from compound_intelligence.ml.anomaly import PARAM_LABELS
from compound_intelligence.services import operations as ops


@dataclass
class Finding:
    rule_id: str
    entity_type: str
    entity_id: str
    priority: str
    title: str
    explanation: str
    facts: list[tuple[str, str]]
    subject: str = ""                    # extra detail that makes it a separate alert
    batch_id: str | None = None
    machine_id: str | None = None
    rows: list[dict] = field(default_factory=list)
    rows_title: str = ""
    model_id: str | None = None
    team: str | None = None              # overrides the rule's suggested team

    @property
    def rule(self):
        return RULES_BY_ID[self.rule_id]

    @property
    def dedupe_subject(self) -> str:
        return "|".join(x for x in (self.rule_id, self.entity_id, self.subject) if x)


def _f(v, nd=1, unit="") -> str:
    if v is None or (isinstance(v, float) and not np.isfinite(v)) or pd.isna(v):
        return "—"
    return f"{v:,.{nd}f}{(' ' + unit) if unit else ''}"


def _d(t) -> str:
    return "—" if pd.isna(t) else pd.Timestamp(t).strftime("%d %b %Y %H:%M")


def recent_batches(p: PlantData, days: int = SCAN_DAYS) -> pd.DataFrame:
    b = p.batches
    return b[b["start_time"] > p.as_of - pd.Timedelta(days=days)]


# -------------------------------------------------------------------- production

PROCESS_FIELDS = {"dump_temperature": "°C", "mix_time_min": "min", "rotor_speed_rpm": "rpm",
                  "ram_pressure_bar": "bar", "energy_kwh": "kWh"}


def prod_01(p: PlantData) -> list[Finding]:
    out = []
    specs = {f: PRODUCTION_BATCHES.get(f) for f in PROCESS_FIELDS}
    for r in recent_batches(p).itertuples():
        bad, high = [], False
        for col, unit in PROCESS_FIELDS.items():
            v, fs = getattr(r, col, np.nan), specs[col]
            if pd.isna(v) or fs.soft_min is None or fs.soft_max is None:
                continue
            width = fs.soft_max - fs.soft_min
            if v < fs.soft_min or v > fs.soft_max:
                beyond = (fs.soft_min - v) if v < fs.soft_min else (v - fs.soft_max)
                high |= beyond > 0.10 * width
                bad.append((fs.label, f"{v:g} {unit} (window {fs.soft_min:g}–{fs.soft_max:g})"))
        if bad:
            out.append(Finding(
                "PROD-01", "batch", r.batch_id, HIGH if high else MEDIUM,
                f"{r.batch_id}: {bad[0][0].lower()} outside the operating window",
                f"{len(bad)} process reading(s) of batch {r.batch_id} on {r.machine_id} were "
                "outside the typical operating window: " + "; ".join(f"{a} {b}" for a, b in bad),
                [("Batch", r.batch_id), ("Mixer", str(r.machine_id)),
                 ("Compound", str(r.compound_code)), ("Started", _d(r.start_time))] + bad,
                batch_id=r.batch_id, machine_id=str(r.machine_id)))
    return out


def prod_02(p: PlantData) -> list[Finding]:
    th = RULES_BY_ID["PROD-02"].thresholds
    out = []
    for m, g in p.batches.dropna(subset=["machine_id"]).groupby("machine_id"):
        g = g.sort_values("start_time")
        last = g.tail(th["recent_batches"])
        if len(last) < th["recent_batches"]:
            continue
        start = last["start_time"].iloc[0]
        base = g[(g["start_time"] < start) &
                 (g["start_time"] >= start - pd.Timedelta(days=th["baseline_days"]))]
        if len(base) < th["recent_batches"]:
            continue
        rows, shifted, act = [], [], False
        for col, unit, rel in (("dump_temperature", "°C", None), ("mix_time_min", "min",
                                                                 th["mix_time_pct"]),
                               ("energy_per_kg", "kWh/kg", th["energy_pct"])):
            now_v, was = last[col].median(), base[col].median()
            if pd.isna(now_v) or pd.isna(was) or was == 0:
                continue
            diff, pct = now_v - was, (now_v - was) / was * 100
            nd = 3 if col == "energy_per_kg" else 1
            fired = (abs(diff) >= th["temp_watch_c"]) if rel is None else abs(pct) >= rel
            if col == "dump_temperature" and abs(diff) >= th["temp_act_c"]:
                act = True
            rows.append({"Reading": PARAM_LABELS[col], "Previous 180 days (median)":
                         _f(was, nd, unit), "Last 50 batches (median)": _f(now_v, nd, unit),
                         "Change": f"{diff:+.{nd}f} {unit} ({pct:+.0f}%)",
                         "Over threshold": "yes" if fired else "no"})
            if fired:
                shifted.append(f"{PARAM_LABELS[col].lower()} {diff:+.{nd}f} {unit}")
        if shifted:
            out.append(Finding(
                "PROD-02", "machine", str(m), HIGH if act else MEDIUM,
                f"{m}: process readings have moved ({shifted[0]})",
                f"Over its last {len(last)} batches (from {_d(start)}), {m}'s readings moved "
                f"from its previous 180 days: " + ", ".join(shifted) + ".",
                [("Mixer", str(m)), ("Last 50 batches from", _d(start)),
                 ("Compared with", f"{len(base)} batches in the previous 180 days")],
                machine_id=str(m), rows=rows, rows_title="Median readings"))
    return out


def prod_03(p: PlantData, ops_data=None) -> list[Finding]:
    if ops_data is None or ops_data.empty:
        return []
    f = ops.default_filters(ops_data, SCAN_DAYS)
    mc = ops.machine_comparison(ops_data, f)
    out = []
    for m, own, others in ops.slow_mixers(ops_data, f, mc):
        pct = (own / others - 1) * 100
        out.append(Finding(
            "PROD-03", "machine", str(m), MEDIUM, f"{m}: typical batch {pct:.0f}% slower",
            f"Over the last {SCAN_DAYS} days a typical batch on {m} took {own:.0f} minutes, "
            f"{pct:.0f}% longer than the {others:.0f} minutes on the other mixers.",
            [("Mixer", str(m)), ("Typical cycle on this mixer", _f(own, 0, "min")),
             ("Typical cycle on the other mixers", _f(others, 0, "min")),
             ("Period", f"last {SCAN_DAYS} days")], machine_id=str(m)))
    return out


def ml_anom(p: PlantData) -> list[Finding]:
    if "process_anomaly" not in p.models or "flag_forest" not in p.batches:
        return []
    row, _ = p.models["process_anomaly"]
    th = RULES_BY_ID["ML-ANOM"].thresholds
    out = []
    scored = p.batches[p.batches["anomaly_score"].notna()]
    for m, g in scored.groupby("machine_id"):
        last = g.sort_values("start_time").tail(th["recent_batches"])
        flags = last["flag_forest"].astype(bool)
        n, share = int(flags.sum()), float(flags.mean())
        if n < th["min_count"] or share < th["share"]:
            continue
        rows = [{"Batch": r.batch_id, "Started": _d(r.start_time), "What was unusual": r.reason}
                for r in last[flags].sort_values("start_time", ascending=False).head(10)
                .itertuples()]
        out.append(Finding(
            "ML-ANOM", "machine", str(m), HIGH if share >= th["high_share"] else MEDIUM,
            f"{m}: {n} of its last {len(last)} batches look unusual",
            f"The anomaly detector ({row['model_id']}) flagged {n} of {m}'s last {len(last)} "
            f"batches ({share:.0%}), against about 1% for normal batches.",
            [("Mixer", str(m)), ("Flagged", f"{n} of {len(last)} ({share:.0%})"),
             ("Expected for normal batches", "about 1%"),
             ("Model", f"{row['model_id']} (trained {pd.Timestamp(row['trained_at']):%d %b %Y})")],
            machine_id=str(m), rows=rows, rows_title="Most recent flagged batches",
            model_id=row["model_id"]))
    return out


# -------------------------------------------------------------------- laboratory

def _oos(p: PlantData, days: int) -> pd.DataFrame:
    lab = p.model.lab
    if lab.empty:
        return lab
    b = p.batches[["batch_id", "machine_id", "start_time"]]
    x = lab.merge(b, on="batch_id", how="inner")
    x = x[x["start_time"] > p.as_of - pd.Timedelta(days=days)]
    return x[x["out_of_spec"] == 1]


def _limits(lo, hi) -> str:
    if pd.notna(lo) and pd.notna(hi):
        return f"{lo:g}–{hi:g}"
    return f"≥ {lo:g}" if pd.notna(lo) else f"≤ {hi:g}" if pd.notna(hi) else "—"


def _clusters(oos: pd.DataFrame, min_batches: int) -> pd.DataFrame:
    if oos.empty:
        return oos.assign(n=[])[["machine_id", "test_type"]]
    g = oos.groupby(["machine_id", "test_type"])["batch_id"].nunique().reset_index(name="n")
    return g[g["n"] >= min_batches]


def lab_01_02(p: PlantData) -> list[Finding]:
    oos = _oos(p, SCAN_DAYS)
    if oos.empty:
        return []
    th = RULES_BY_ID["LAB-02"].thresholds
    cl = _clusters(oos, th["min_batches"])
    in_cluster = oos.merge(cl[["machine_id", "test_type"]], on=["machine_id", "test_type"],
                           how="inner")["batch_id"].unique()
    retests = _retests(p)
    out = []
    for c in cl.itertuples():
        part = oos[(oos["machine_id"] == c.machine_id) & (oos["test_type"] == c.test_type)]
        part = part.sort_values("start_time", ascending=False)
        rows = [{"Batch": r.batch_id, "Compound": r.compound_code, "Started": _d(r.start_time),
                 "Result": _f(r.result_value, 2), "Spec": _limits(r.lower_limit, r.upper_limit)}
                for r in part.itertuples()]
        weeks = part.groupby(part["start_time"].dt.to_period("W"))["batch_id"].nunique()
        trend = ", ".join(f"week of {w.start_time:%d %b}: {n}" for w, n in weeks.items())
        out.append(Finding(
            "LAB-02", "machine", str(c.machine_id), HIGH,
            f"{c.machine_id}: {c.n} batches failed first {c.test_type.lower()} tests",
            f"{c.n} batches mixed on {c.machine_id} in the last {SCAN_DAYS} days failed their "
            f"first {c.test_type.lower()} test ({th['min_batches']} or more triggers this "
            f"group alert). By week: {trend}.",
            [("Mixer", str(c.machine_id)), ("Test", c.test_type), ("Batches failing", str(c.n)),
             ("Compounds involved", ", ".join(sorted(part["compound_code"].astype(str)
                                                      .unique())))],
            subject=c.test_type, machine_id=str(c.machine_id), rows=rows,
            rows_title="Batches in this group"))
    single = oos[~oos["batch_id"].isin(in_cluster)]
    for bid, part in single.groupby("batch_id"):
        r0 = part.iloc[0]
        facts = [("Batch", bid), ("Compound", str(r0["compound_code"])),
                 ("Mixer", str(r0["machine_id"])), ("Started", _d(r0["start_time"]))]
        high, parts = False, []
        for r in part.itertuples():
            lo, hi, v = r.lower_limit, r.upper_limit, r.result_value
            width = (hi - lo) if pd.notna(lo) and pd.notna(hi) else \
                abs(lo if pd.notna(lo) else hi) * 0.4
            beyond = (lo - v) if pd.notna(lo) and v < lo else (v - hi)
            high |= width > 0 and beyond >= 0.25 * width
            facts.append((f"{r.test_type} (first result)",
                          f"{v:g} against spec {_limits(lo, hi)}, tested {_d(r.test_date)}"))
            parts.append(f"{r.test_type.lower()} {v:g} (spec {_limits(lo, hi)})")
            for rv, rd in retests.get((bid, r.test_type), []):
                facts.append((f"{r.test_type} retest", f"{rv:g} on {_d(rd)}"))
            if r.needs_review:
                facts.append(("Data quality", "this result was loaded with a data warning"))
        out.append(Finding(
            "LAB-01", "batch", bid, HIGH if high else MEDIUM,
            f"{bid}: first {part.iloc[0]['test_type'].lower()} result out of spec",
            f"Batch {bid} ({r0['compound_code']}, {r0['machine_id']}) had a first result "
            "outside the specification in force: " + "; ".join(parts) + ".",
            facts, batch_id=bid, machine_id=str(r0["machine_id"])))
    return out


def _retests(p: PlantData) -> dict:
    lab = p.lab_all.sort_values(["test_date", "test_id"])
    later = lab[lab.duplicated(["batch_id", "test_type"], keep="first")]
    out: dict = {}
    for r in later.itertuples():
        out.setdefault((r.batch_id, r.test_type), []).append((r.result_value, r.test_date))
    return out


def lab_03(p: PlantData) -> list[Finding]:
    th = RULES_BY_ID["LAB-03"].thresholds
    lab = p.model.lab
    if lab.empty or p.consumption.empty:
        return []
    b = p.batches[["batch_id", "machine_id", "start_time"]]
    judged = lab[lab["out_of_spec"].notna()].merge(b, on="batch_id")
    judged = judged[judged["start_time"] > p.as_of - pd.Timedelta(days=LOT_LOOKBACK_DAYS)]
    used = p.consumption[["batch_id", "lot_id", "material_code"]].drop_duplicates()
    x = judged.merge(used, on="batch_id")
    rate_by_test = judged.groupby("test_type").agg(
        tested=("batch_id", "nunique"),
        failed=("batch_id", lambda s: s[judged.loc[s.index, "out_of_spec"] == 1].nunique()))
    # Batches use several lots at once, so a bad lot makes the other lots in the same batches
    # look bad too. Take the strongest lot first, set aside the failures it accounts for,
    # then test the remaining lots again on what is left (explaining away).
    cands = []
    for (lot, test), g in x.groupby(["lot_id", "test_type"]):
        fails = g[g["out_of_spec"] == 1]
        if fails["batch_id"].nunique() >= th["min_batches"]:
            cands.append((fails["batch_id"].nunique() / g["batch_id"].nunique(),
                          fails["batch_id"].nunique(), lot, test))
    explained: dict[str, set] = {}
    out = []
    for _, _, lot, test in sorted(cands, reverse=True):
        g = x[(x["lot_id"] == lot) & (x["test_type"] == test)]
        done = explained.get(test, set())
        fails = g[(g["out_of_spec"] == 1) & ~g["batch_id"].isin(done)]
        g = g[~g["batch_id"].isin(done)]
        nb, nm = fails["batch_id"].nunique(), fails["machine_id"].nunique()
        tested = g["batch_id"].nunique()
        if tested == 0 or nb < th["min_batches"] or nm < th["min_mixers"]:
            continue
        share = nb / tested
        others_tested = rate_by_test.loc[test, "tested"] - tested
        others_failed = rate_by_test.loc[test, "failed"] - nb
        others = others_failed / others_tested if others_tested > 0 else 0.0
        if share < th["min_failure_share"] or share < th["min_lift"] * others:
            continue
        explained.setdefault(test, set()).update(fails["batch_id"])
        co_used = used[used["batch_id"].isin(fails["batch_id"]) & (used["lot_id"] != lot)]
        lotrow = p.lots[p.lots["lot_id"] == lot]
        mat = str(g["material_code"].iloc[0])
        rows = [{"Batch": r.batch_id, "Mixer": r.machine_id, "Compound": r.compound_code,
                 "Started": _d(r.start_time), "Result": _f(r.result_value, 2),
                 "Spec": _limits(r.lower_limit, r.upper_limit)}
                for r in fails.sort_values("start_time").itertuples()]
        facts = [("Lot", lot), ("Material", mat), ("Test", test),
                 ("Failing batches that used the lot", f"{nb} of {tested} tested ({share:.0%})"),
                 ("Failure rate of batches that did not use it", f"{others:.1%}"),
                 ("Mixers involved", ", ".join(sorted(fails["machine_id"].astype(str)
                                                      .unique()))),
                 ("Other lots in the same batches", f"{co_used['lot_id'].nunique()} lots; "
                  "checked after setting aside the failures this lot accounts for")]
        if len(lotrow):
            lr = lotrow.iloc[0]
            facts += [("Supplier", str(lr["supplier_code"])),
                      ("Received", _d(lr["received_date"])[:11]),
                      ("QC status (lot record)", str(lr["qc_status"])),
                      ("On hand", _f(pd.to_numeric(lr["quantity_on_hand"], errors="coerce"),
                                     0, "kg"))]
        out.append(Finding(
            "LAB-03", "lot", str(lot), HIGH,
            f"Lot {lot}: {nb} batches failed first {test.lower()} tests",
            f"{nb} of the {tested} batches that used lot {lot} ({mat}) in the last "
            f"{LOT_LOOKBACK_DAYS} days failed their first {test.lower()} test ({share:.0%}), on "
            f"{nm} different mixers, against {others:.1%} for batches that did not use it.",
            facts, subject=test, rows=rows, rows_title="Failing batches that used this lot"))
    return out


def lab_04(p: PlantData) -> list[Finding]:
    lab = p.lab_all
    x = lab[lab["needs_review"].astype(bool) &
            (lab["test_date"] > p.as_of - pd.Timedelta(days=SCAN_DAYS))]
    out = []
    for bid, g in x.groupby("batch_id"):
        facts = [("Batch", bid)] + [(f"{r.test_type} ({r.test_id})",
                                     f"{_f(r.result_value, 2)} {r.result_unit or ''} on "
                                     f"{_d(r.test_date)}") for r in g.itertuples()]
        out.append(Finding("LAB-04", "batch", bid, LOW,
                           f"{bid}: lab result with a data warning",
                           f"{len(g)} lab result(s) for {bid} were loaded with a data-quality "
                           "warning; see Data Validation for the exact rule.",
                           facts, batch_id=bid))
    return out


def lab_05(p: PlantData) -> list[Finding]:
    th = RULES_BY_ID["LAB-05"].thresholds
    tested = p.lab_all["batch_id"].drop_duplicates()
    rb = recent_batches(p)
    rb = rb[(rb["start_time"] <= p.as_of - pd.Timedelta(days=th["min_age_days"])) &
            ~rb["batch_id"].isin(tested)]
    return [Finding("LAB-05", "batch", r.batch_id, LOW, f"{r.batch_id}: no lab result yet",
                    f"Batch {r.batch_id} was made {(p.as_of - r.start_time).days} days before "
                    "the latest production data and has no lab result.",
                    [("Batch", r.batch_id), ("Compound", str(r.compound_code)),
                     ("Mixer", str(r.machine_id)), ("Started", _d(r.start_time))],
                    batch_id=r.batch_id, machine_id=str(r.machine_id))
            for r in rb.itertuples()]


def ml_risk(p: PlantData) -> list[Finding]:
    if "quality_risk" not in p.models or "risk" not in p.batches:
        return []
    row, _ = p.models["quality_risk"]
    th = RULES_BY_ID["ML-RISK"].thresholds
    t = row["metrics"].get("test", {})
    tested = p.lab_all["batch_id"].drop_duplicates()
    rb = recent_batches(p)
    rb = rb[~rb["batch_id"].isin(tested) & (rb["risk"] >= th["medium"])]
    out = []
    for r in rb.itertuples():
        out.append(Finding(
            "ML-RISK", "batch", r.batch_id, HIGH if r.risk >= th["high"] else MEDIUM,
            f"{r.batch_id}: estimated {r.risk:.0%} chance of failing a first test",
            f"The quality-risk model ({row['model_id']}) estimates a {r.risk:.0%} chance that "
            f"batch {r.batch_id}, which has no lab result yet, fails a first test.",
            [("Batch", r.batch_id), ("Compound", str(r.compound_code)),
             ("Mixer", str(r.machine_id)), ("Started", _d(r.start_time)),
             ("Estimated risk", f"{r.risk:.0%}"),
             ("Model", f"{row['model_id']}, {row['algorithm']}"),
             ("Model test result", f"average precision {t.get('average_precision')}, "
                                   f"{t.get('failures')} failures in {t.get('rows')} test "
                                   "batches"),
             ("Caution", "an estimate, not a result; probabilities ran low in the test "
                         "period")],
            batch_id=r.batch_id, machine_id=str(r.machine_id), model_id=row["model_id"]))
    return out


def ml_hard(p: PlantData) -> list[Finding]:
    if "quality_risk" in p.models or "hardness" not in p.models or "h_pred" not in p.batches:
        return []
    row, bundle = p.models["hardness"]
    th = RULES_BY_ID["ML-HARD"].thresholds
    cover = {r["machine_id"]: r["coverage"] for r in row["metrics"].get("test_by_mixer", [])}
    tested = p.lab_all["batch_id"].drop_duplicates()
    rb = recent_batches(p)
    rb = rb[~rb["batch_id"].isin(tested)]
    out = []
    for _, r in rb.iterrows():
        if cover.get(str(r["machine_id"]), 0) < th["min_coverage"]:
            continue
        lo, hi = explain.spec_for_batch(p.model, r, "Hardness")
        v = r["h_pred"]
        if not ((pd.notna(lo) and v < lo) or (pd.notna(hi) and v > hi)):
            continue
        out.append(Finding(
            "ML-HARD", "batch", r["batch_id"], MEDIUM,
            f"{r['batch_id']}: hardness estimate {v:.1f} outside spec",
            f"The hardness model ({row['model_id']}) estimates {v:.1f} Shore A for "
            f"{r['batch_id']} (range {r['h_low']:.1f}–{r['h_high']:.1f}), outside the spec "
            f"{_limits(lo, hi)}.",
            [("Batch", r["batch_id"]), ("Mixer", str(r["machine_id"])),
             ("Estimate", f"{v:.1f} Shore A (range {r['h_low']:.1f}–{r['h_high']:.1f})"),
             ("Spec in force", _limits(lo, hi)),
             ("Model test range held on this mixer", f"{cover[str(r['machine_id'])]:.0%}"),
             ("Model", row["model_id"])],
            batch_id=r["batch_id"], machine_id=str(r["machine_id"]), model_id=row["model_id"]))
    return out


# -------------------------------------------------------------------- inventory

def stock_table(p: PlantData) -> pd.DataFrame:
    """Per material: usable stock (released, received, unexpired), quarantined stock, use per
    day over the last 30 days, days of cover, reorder point and lead time."""
    lots = p.lots.copy()
    lots["quantity_on_hand"] = pd.to_numeric(lots["quantity_on_hand"], errors="coerce")
    arrived = lots["received_date"] <= p.as_of
    fresh = lots["expiry_date"].isna() | (lots["expiry_date"] > p.as_of)
    usable = lots[arrived & fresh & (lots["qc_status"] == "Released")]
    held = lots[arrived & (lots["qc_status"] == "Quarantine")]
    c = p.consumption
    c = c[(c["recorded_at"] > p.as_of - pd.Timedelta(days=30)) & (c["recorded_at"] <= p.as_of)]
    use = pd.to_numeric(c["quantity_used"], errors="coerce").groupby(c["material_code"]).sum()
    m = p.materials.set_index("material_code").copy()
    m["usable_kg"] = usable.groupby("material_code")["quantity_on_hand"].sum()
    m["usable_lots"] = usable.groupby("material_code")["lot_id"].count()
    m["quarantine_kg"] = held.groupby("material_code")["quantity_on_hand"].sum()
    m["on_order_lots"] = lots[~arrived].groupby("material_code")["lot_id"].count()
    m[["usable_kg", "usable_lots", "quarantine_kg", "on_order_lots"]] = \
        m[["usable_kg", "usable_lots", "quarantine_kg", "on_order_lots"]].fillna(0)
    m["use_per_day_kg"] = (use / 30).reindex(m.index).fillna(0)
    m["days_of_cover"] = np.where(m["use_per_day_kg"] > 0,
                                  m["usable_kg"] / m["use_per_day_kg"].replace(0, np.nan),
                                  np.nan)
    return m.reset_index()


def _stock_facts(r) -> list[tuple[str, str]]:
    return [("Material", f"{r.material_code} ({r.material_name})"),
            ("Usable stock", f"{r.usable_kg:,.0f} kg in {int(r.usable_lots)} released lots"),
            ("Average use (last 30 days)", _f(r.use_per_day_kg, 0, "kg/day")),
            ("Days of cover", _f(r.days_of_cover, 1, "days")),
            ("Supplier lead time", _f(r.lead_time_days, 0, "days")),
            ("Reorder point", _f(r.reorder_point_kg, 0, "kg")),
            ("In quarantine (not usable)", _f(r.quarantine_kg, 0, "kg")),
            ("Lots recorded with a later receipt date", str(int(r.on_order_lots)))]


def inv_01_02(p: PlantData) -> list[Finding]:
    out = []
    for r in stock_table(p).itertuples():
        lead = r.lead_time_days
        if pd.notna(r.days_of_cover) and pd.notna(lead) and r.days_of_cover < lead:
            out.append(Finding(
                "INV-01", "material", r.material_code,
                HIGH if r.days_of_cover < lead / 2 else MEDIUM,
                f"{r.material_code}: about {r.days_of_cover:.0f} days of stock left",
                f"{r.material_code} has {r.usable_kg:,.0f} kg of usable stock and has been "
                f"using about {r.use_per_day_kg:,.0f} kg a day, so about "
                f"{r.days_of_cover:.0f} days of cover against a {lead:.0f}-day lead time.",
                _stock_facts(r)))
        rp = r.reorder_point_kg
        if pd.notna(rp) and r.usable_kg < rp:
            out.append(Finding(
                "INV-02", "material", r.material_code, MEDIUM,
                f"{r.material_code}: stock below reorder point",
                f"{r.material_code} has {r.usable_kg:,.0f} kg of usable stock, below its "
                f"reorder point of {rp:,.0f} kg.", _stock_facts(r)))
    return out


def inv_03(p: PlantData) -> list[Finding]:
    th = RULES_BY_ID["INV-03"].thresholds
    lots = p.lots.copy()
    lots["quantity_on_hand"] = pd.to_numeric(lots["quantity_on_hand"], errors="coerce")
    x = lots[(lots["qc_status"] == "Released") & (lots["received_date"] <= p.as_of) &
             (lots["quantity_on_hand"] >= th["min_kg"]) &
             (lots["expiry_date"] <= p.as_of + pd.Timedelta(days=th["warn_days"]))]
    out = []
    for r in x.itertuples():
        expired = r.expiry_date <= p.as_of
        days = (r.expiry_date - p.as_of).days
        out.append(Finding(
            "INV-03", "lot", r.lot_id, MEDIUM if expired else LOW,
            f"Lot {r.lot_id}: {'expired' if expired else f'expires in {days} days'}",
            f"Released lot {r.lot_id} ({r.material_code}) has {r.quantity_on_hand:,.0f} kg on "
            f"hand and {'expired on' if expired else 'expires on'} {r.expiry_date:%d %b %Y}.",
            [("Lot", r.lot_id), ("Material", f"{r.material_code} ({r.material_name})"),
             ("On hand", _f(r.quantity_on_hand, 0, "kg")),
             ("Expiry date", f"{r.expiry_date:%d %b %Y}"),
             ("Storage location", str(r.storage_location))],
            subject=f"{r.expiry_date:%Y%m%d}"))
    return out


# -------------------------------------------------------------------- equipment

UNPLANNED = ("Breakdown", "Corrective")


def _named(p: PlantData, m: str) -> str:
    e = p.equipment[p.equipment["machine_id"] == m]
    return f"{m} ({e.iloc[0]['machine_type']})" if len(e) else m


def eq_01(p: PlantData) -> list[Finding]:
    th = RULES_BY_ID["EQ-01"].thresholds
    ev = p.events[p.events["event_type"].isin(UNPLANNED)].copy()
    ev["downtime_hours"] = pd.to_numeric(ev["downtime_hours"], errors="coerce")
    start = p.as_of - pd.Timedelta(days=30)
    recent = ev[(ev["start_time"] > start) & (ev["start_time"] <= p.as_of)]
    base = ev[(ev["start_time"] <= start) & (ev["start_time"] > start - pd.Timedelta(days=180))]
    out = []
    for m, g in recent.groupby("machine_id"):
        hours = g["downtime_hours"].sum()
        typical = base.loc[base["machine_id"] == m, "downtime_hours"].sum() / 6
        if hours < th["min_hours"] or hours < th["factor"] * typical:
            continue
        ratio = hours / typical if typical > 0 else np.inf
        rows = [{"Event": r.event_id, "Type": r.event_type, "Started": _d(r.start_time),
                 "Downtime": _f(r.downtime_hours, 1, "h"),
                 "Failure category": r.failure_category or "—"}
                for r in g.sort_values("start_time").itertuples()]
        out.append(Finding(
            "EQ-01", "machine", str(m), HIGH if ratio >= th["high_factor"] else MEDIUM,
            f"{m}: {hours:.0f} h unplanned downtime in 30 days",
            f"{_named(p, m)} was down unplanned for {hours:.1f} h in the last 30 days, against "
            f"an average of {typical:.1f} h per 30 days over the previous 180 days.",
            [("Machine", _named(p, m)), ("Unplanned downtime, last 30 days", _f(hours, 1, "h")),
             ("Average per 30 days, previous 180 days", _f(typical, 1, "h"))],
            machine_id=str(m), rows=rows, rows_title="Unplanned events in the last 30 days"))
    return out


def eq_02(p: PlantData) -> list[Finding]:
    th = RULES_BY_ID["EQ-02"].thresholds
    ev = p.events[p.events["event_type"].isin(UNPLANNED) &
                  (p.events["start_time"] > p.as_of - pd.Timedelta(days=30)) &
                  (p.events["start_time"] <= p.as_of)]
    out = []
    for m, g in ev.groupby("machine_id"):
        if len(g) < th["min_events"]:
            continue
        cats = g["failure_category"].dropna()
        repeat = cats[cats.duplicated()].unique()
        high = len(g) >= th["high_events"] or len(repeat) > 0
        rows = [{"Event": r.event_id, "Type": r.event_type, "Started": _d(r.start_time),
                 "Downtime": _f(pd.to_numeric(r.downtime_hours, errors="coerce"), 1, "h"),
                 "Failure category": r.failure_category or "—",
                 "Description": r.description or ""}
                for r in g.sort_values("start_time").itertuples()]
        extra = f"; {', '.join(repeat)} more than once" if len(repeat) else ""
        out.append(Finding(
            "EQ-02", "machine", str(m), HIGH if high else MEDIUM,
            f"{m}: {len(g)} breakdowns or repairs in 30 days",
            f"{_named(p, m)} had {len(g)} breakdowns or corrective repairs in the last 30 days"
            f"{extra}.",
            [("Machine", _named(p, m)), ("Events in the last 30 days", str(len(g))),
             ("Repeated failure category", ", ".join(repeat) or "none")],
            machine_id=str(m), rows=rows, rows_title="Events"))
    return out


def eq_03(p: PlantData) -> list[Finding]:
    th = RULES_BY_ID["EQ-03"].thresholds
    e = p.equipment[(p.equipment["equipment_status"] == "Active") &
                    p.equipment["next_maintenance_due"].notna() &
                    (p.equipment["next_maintenance_due"] < p.as_of.normalize())]
    pm = p.events[(p.events["event_type"].isin(("Preventive", "Calibration"))) &
                  (p.events["start_time"] <= p.as_of)].groupby("machine_id")["start_time"].max()
    out = []
    for r in e.itertuples():
        days = (p.as_of.normalize() - r.next_maintenance_due).days
        if r.area in ("Utilities", "Warehouse"):
            prio = LOW
        elif r.machine_type == "Internal Mixer" and days > th["high_days"]:
            prio = HIGH
        else:
            prio = MEDIUM
        lab = r.area == "Laboratory"
        what = "calibration" if lab else "maintenance"
        out.append(Finding(
            "EQ-03", "machine", r.machine_id, prio,
            f"{r.machine_id}: {what} {days} days overdue",
            f"{r.machine_id} ({r.machine_type}) was due for {what} on "
            f"{r.next_maintenance_due:%d %b %Y}, {days} days before the latest production data."
            + (" Results from this instrument since then may need checking." if lab else ""),
            [("Machine", f"{r.machine_id} ({r.machine_type}, {r.area})"),
             ("Last preventive maintenance or calibration", _d(pm.get(r.machine_id))[:11]),
             ("Last maintenance of any kind (incl. repairs)",
              "—" if pd.isna(r.last_maintenance_date) else
              f"{r.last_maintenance_date:%d %b %Y}"),
             ("Due", f"{r.next_maintenance_due:%d %b %Y}"), ("Days overdue", str(days))],
            subject=f"{r.next_maintenance_due:%Y%m%d}", machine_id=r.machine_id,
            team="Laboratory" if lab else None))
    return out


RULE_FUNCTIONS = {
    "PROD-01": prod_01, "PROD-02": prod_02, "ML-ANOM": ml_anom,
    "LAB-01/02": lab_01_02, "LAB-03": lab_03, "LAB-04": lab_04, "LAB-05": lab_05,
    "ML-RISK": ml_risk, "ML-HARD": ml_hard, "INV-01/02": inv_01_02, "INV-03": inv_03,
    "EQ-01": eq_01, "EQ-02": eq_02, "EQ-03": eq_03,
}
