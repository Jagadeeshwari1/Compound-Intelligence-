"""The Executive Overview: one status per business area, the reasons behind it, and the
records underneath every number.

Every figure is calculated here from the clean database, through the same functions the
detailed pages use. Production and efficiency KPIs come from services.operations (the
Operations page). Quality, inventory, equipment and predictive figures use the same rules as
the alerts and the models. Definitions and thresholds come from core.kpi_definitions, so a
KPI means the same thing on every page.

Scope:
* **Period figures** follow the global date and compound filters and are compared with the
  previous period of the same length.
* **Status figures** (inventory, overdue maintenance, open alerts) describe the situation as
  at the latest data. They do not depend on the period, and they are not split by compound.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

import numpy as np
import pandas as pd

from compound_intelligence.alerts.data import PlantData
from compound_intelligence.alerts.rules import stock_table
from compound_intelligence.core.kpi_definitions import (
    ACT,
    INFORMATIVE,
    KPI_AREAS,
    KPIS,
    NO_DATA,
    ON_TRACK,
    WATCH,
)
from compound_intelligence.db.app_tables import OPEN_STATUSES
from compound_intelligence.services import operations as ops
from compound_intelligence.services.filters import Filters
from compound_intelligence.services.operations import KpiResult, OperationsData

STATUS_RANK = {ACT: 0, WATCH: 1, ON_TRACK: 2, NO_DATA: 3}
AREA_PAGES = {"Production": "Operations", "Quality": "Alerts", "Efficiency": "Operations",
              "Inventory": "Alerts", "Equipment": "Operations", "Predictive": "Predictions",
              "Alerts": "Alerts"}
AREA_ALERT_CATEGORY = {"Quality": "Laboratory", "Inventory": "Inventory"}
UNPLANNED = ("Breakdown", "Corrective")
PRODUCTION_AREAS = ("Mixing", "Finishing", "Laboratory")
RECENT_UNTESTED_DAYS = 3


@dataclass
class Area:
    name: str
    status: str
    sentence: str
    kpis: list[KpiResult]
    scope: str                      # what the figures cover
    page: str                       # where to look in detail


@dataclass
class Overview:
    areas: list[Area]
    attention: list[tuple[str, str, str]]     # (status, area, sentence)
    filters: Filters
    as_of: pd.Timestamp | None
    generated_at: datetime = field(default_factory=lambda: datetime.now().replace(
        microsecond=0))

    @property
    def area(self) -> dict[str, Area]:
        return {a.name: a for a in self.areas}

    @property
    def needs_action(self) -> list[Area]:
        return [a for a in self.areas if a.status == ACT]

    @property
    def headline(self) -> str:
        act = [a.name.lower() for a in self.areas if a.status == ACT]
        watch = [a.name.lower() for a in self.areas if a.status == WATCH]
        n = len(self.areas)
        if not act and not watch:
            return f"All {n} areas are on track."
        parts = []
        if act:
            parts.append(f"{len(act)} of {n} areas need action ({_join(act)})")
        if watch:
            parts.append(f"{len(watch)} worth watching ({_join(watch)})")
        return "; ".join(parts) + "."


def _join(words: list[str]) -> str:
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]


# ------------------------------------------------------------------------- KPI helper

def result(key: str, value, previous=None, note: str = "") -> KpiResult:
    d = KPIS[key]
    value = None if value is None or (isinstance(value, float) and np.isnan(value)) else \
        float(value)
    previous = None if previous is None or (isinstance(previous, float) and
                                            np.isnan(previous)) else float(previous)
    if key in INFORMATIVE:
        status = ON_TRACK if value is not None else NO_DATA
    else:
        status = d.status(value, previous)
    change = None if value is None or not previous else (value - previous) / abs(previous) * 100
    return KpiResult(key, d.label, d.unit, value, previous, status, d.definition, d.formula,
                     note, change)


def worst(results: list[KpiResult]) -> str:
    judged = [r.status for r in results if r.key not in INFORMATIVE and r.status != NO_DATA]
    return min(judged, key=STATUS_RANK.get) if judged else NO_DATA


def target_text(key: str) -> str:
    d = KPIS[key]
    if key in INFORMATIVE:
        return "for information"
    if d.mode == "target" and d.good_direction == "down" and d.watch == 0:
        return "should be 0"
    unit = "" if d.unit not in ("%", "kg", "h", "min") else (d.unit if d.unit == "%" else
                                                            " " + d.unit)
    if d.mode == "target":
        sign = "≥" if d.good_direction == "up" else "≤"
        return f"on track at {sign} {d.watch:g}{unit}"
    return f"watch if {d.watch:g}% worse than the previous period"


# ------------------------------------------------------------------------- selections

def in_period(df: pd.DataFrame, f: Filters, col: str = "start_time") -> pd.DataFrame:
    if df.empty:
        return df
    day = pd.to_datetime(df[col]).dt.date
    keep = pd.Series(True, index=df.index)
    if f.start:
        keep &= day >= f.start
    if f.end:
        keep &= day <= f.end
    if f.compounds and "compound_code" in df:
        keep &= df["compound_code"].isin(f.compounds)
    return df[keep]


def bounded(od: OperationsData, f: Filters) -> Filters:
    """The filters with an open start or end replaced by the data's first or last day."""
    from dataclasses import replace
    return replace(f, start=f.start or od.first_day, end=f.end or od.last_day)


# ------------------------------------------------------------------------- the areas

OPS_KEYS = KPI_AREAS["Production"] + KPI_AREAS["Efficiency"] + ["rework_scrap_rate",
                                                                  "downtime_hours"]


def _tested(p: PlantData) -> pd.Series:
    """Batch ids that have any lab result (as a pandas column, so isin stays fast)."""
    return p.lab_all["batch_id"].drop_duplicates()


def production(od: OperationsData, f: Filters, ok: dict | None = None) -> Area:
    ok = ok or {r.key: r for r in ops.kpis(od, f, OPS_KEYS)}
    k = {key: ok[key] for key in KPI_AREAS["Production"]}
    g, pa, ot = k["good_output"], k["plan_attainment"], k["on_time_rate"]
    sentence = (f"{g.value_text} of good output ({g.change_text}); plan attainment "
                f"{pa.value_text}, orders on time {ot.value_text}.")
    return Area("Production", worst(list(k.values())), sentence, list(k.values()),
                "Batches started and orders due in the period, for the selected compounds.",
                "Operations")


def _quality_values(p: PlantData, f: Filters) -> dict:
    b = in_period(p.batches, f)
    judged = b["failed_first_test"].dropna()
    old = b[b["start_time"] <= p.as_of - pd.Timedelta(days=RECENT_UNTESTED_DAYS)]
    tested = old["batch_id"].isin(_tested(p))
    return {"first_pass_yield": (1 - judged.mean()) * 100 if len(judged) else None,
            "oos_batches": float(judged.sum()) if len(judged) else None,
            "lab_coverage": tested.mean() * 100 if len(old) else None,
            "judged": len(judged)}


def quality(od: OperationsData, p: PlantData, f: Filters, ok: dict | None = None) -> Area:
    now = _quality_values(p, f)
    prev_f = f.previous_period()
    prev = _quality_values(p, prev_f) if prev_f else {}
    rework = (ok or {r.key: r for r in ops.kpis(od, f, ["rework_scrap_rate"])})[
        "rework_scrap_rate"]
    res = [result("first_pass_yield", now["first_pass_yield"], prev.get("first_pass_yield"),
                  f"{now['judged']:,} batches judged against a spec."),
           result("oos_batches", now["oos_batches"], prev.get("oos_batches")),
           rework,
           result("lab_coverage", now["lab_coverage"], prev.get("lab_coverage"))]
    fpy, oos = res[0], res[1]
    sentence = (f"{fpy.value_text} of tested batches passed first time; "
                f"{oos.value_text} batches had an out-of-spec first result "
                f"({oos.change_text}).") if fpy.value is not None else \
        "No lab results for batches in this period."
    return Area("Quality", worst(res), sentence, res,
                "First lab results of batches started in the period, for the selected "
                "compounds.", "Alerts")


def efficiency(od: OperationsData, f: Filters, ok: dict | None = None) -> Area:
    ok = ok or {r.key: r for r in ops.kpis(od, f, OPS_KEYS)}
    k = {key: ok[key] for key in KPI_AREAS["Efficiency"]}
    a, u, c = k["availability"], k["utilization"], k["avg_cycle_min"]
    sentence = (f"Mixers were available {a.value_text} of planned time and running "
                f"{u.value_text} of the time they were available; average cycle "
                f"{c.value_text}.")
    return Area("Efficiency", worst(list(k.values())), sentence, list(k.values()),
                "All mixers, planned production hours in the period.", "Operations")


def inventory(p: PlantData) -> Area:
    st = stock_table(p)
    cover = st.dropna(subset=["days_of_cover", "lead_time_days"])
    short = cover[cover["days_of_cover"] < cover["lead_time_days"]]
    critical = short[short["days_of_cover"] < short["lead_time_days"] / 2]
    lots = p.lots.copy()
    lots["quantity_on_hand"] = pd.to_numeric(lots["quantity_on_hand"], errors="coerce")
    expired = lots[(lots["qc_status"] == "Released") & (lots["received_date"] <= p.as_of) &
                   (lots["expiry_date"] <= p.as_of)]["quantity_on_hand"].sum()
    names = ", ".join(short.sort_values("days_of_cover")["material_code"].head(3))
    res = [result("materials_short", len(short), note=names),
           result("materials_critical", len(critical),
                  note=", ".join(critical["material_code"])),
           result("expired_stock_kg", expired)]
    if len(short):
        low = short.sort_values("days_of_cover").iloc[0]
        sentence = (f"{len(short)} material{'s' if len(short) > 1 else ''} below lead-time "
                    f"cover; lowest is {low['material_code']} with about "
                    f"{low['days_of_cover']:.0f} days of stock against a "
                    f"{low['lead_time_days']:.0f}-day lead time.")
    else:
        sentence = "Every material in use covers its supplier lead time."
    return Area("Inventory", worst(res), sentence, res,
                "Stock as at the latest data, all materials (not split by compound).",
                "Alerts")


def _overdue(p: PlantData) -> pd.DataFrame:
    e = p.equipment
    return e[(e["equipment_status"] == "Active") & e["area"].isin(PRODUCTION_AREAS) &
             e["next_maintenance_due"].notna() &
             (e["next_maintenance_due"] < p.as_of.normalize())]


def equipment(od: OperationsData, p: PlantData, f: Filters, ok: dict | None = None) -> Area:
    down = (ok or {r.key: r for r in ops.kpis(od, f, ["downtime_hours"])})["downtime_hours"]
    ev = p.events[p.events["event_type"].isin(UNPLANNED)]
    now = len(in_period(ev, Filters(start=f.start, end=f.end)))
    prev_f = f.previous_period()
    prev = len(in_period(ev, Filters(start=prev_f.start, end=prev_f.end))) if prev_f else None
    overdue = _overdue(p)
    res = [down, result("unplanned_events", now, prev),
           result("maintenance_overdue", len(overdue),
                  note=", ".join(overdue["machine_id"].head(5)))]
    over = f"; {len(overdue)} overdue for maintenance ({', '.join(overdue['machine_id'][:3])})" \
        if len(overdue) else "; no production equipment overdue for maintenance"
    sentence = (f"{down.value_text} of mixer downtime and {now} breakdowns or repairs in the "
                f"period{over}.")
    return Area("Equipment", worst(res), sentence, res,
                "Downtime: mixers in the period. Breakdowns: all equipment in the period. "
                "Overdue: as at the latest data.", "Operations")


def _predictive_values(p: PlantData, f: Filters) -> dict:
    b = in_period(p.batches, f)
    out = {"anomaly_share": None, "hardness_off_estimate": None, "high_risk_untested": None,
           "worst_mixer": None}
    if "anomaly_score" in b:
        s = b[b["anomaly_score"].notna()]
        if len(s):
            out["anomaly_share"] = s["flag_forest"].mean() * 100
            by = s.groupby("machine_id")["flag_forest"].mean()
            out["worst_mixer"] = (by.idxmax(), by.max() * 100)
    if "h_low" in b:
        h = b[b["hardness"].notna() & b["h_low"].notna()]
        if len(h):
            out["hardness_off_estimate"] = ((h["hardness"] < h["h_low"]) |
                                            (h["hardness"] > h["h_high"])).mean() * 100
    if "risk" in b:
        untested = b[~b["batch_id"].isin(_tested(p))]
        out["high_risk_untested"] = float((untested["risk"] >= 0.20).sum())
    return out


def predictive(p: PlantData, f: Filters) -> Area:
    now = _predictive_values(p, f)
    prev_f = f.previous_period()
    prev = _predictive_values(p, prev_f) if prev_f else {}
    notes = {"anomaly_share": "process_anomaly", "hardness_off_estimate": "hardness",
             "high_risk_untested": "quality_risk"}
    res = []
    for key, target in notes.items():
        note = "" if target in p.models else \
            "Model not available: " + p.model_notes.get(target, "not trained.")
        res.append(result(key, now[key], prev.get(key), note))
    parts = []
    if now["anomaly_share"] is not None:
        parts.append(f"{now['anomaly_share']:.1f}% of batches looked unusual (about 1% "
                     "expected)")
        if now["worst_mixer"] and now["worst_mixer"][1] >= 5:
            parts.append(f"most on {now['worst_mixer'][0]} ({now['worst_mixer'][1]:.0f}%)")
    if now["hardness_off_estimate"] is not None:
        parts.append(f"{now['hardness_off_estimate']:.0f}% of hardness results were outside "
                     "the model's expected range")
    sentence = ("; ".join(parts) + ".") if parts else "No active models yet."
    sentence = sentence[0].upper() + sentence[1:]
    return Area("Predictive", worst(res), sentence, res,
                "Batches started in the period, for the selected compounds, scored by the "
                "active models. Estimates, not measurements.", "Predictions")


def alerts_area(alerts: pd.DataFrame) -> Area:
    a = alerts if alerts is not None else pd.DataFrame(columns=["status", "priority",
                                                                 "assigned_team"])
    open_ = a[a["status"].isin(OPEN_STATUSES)]
    investigating = int((open_["status"] == "Investigating").sum())
    res = [result("open_alerts", len(open_),
                  note=f"{investigating} under investigation"),
           result("high_open_alerts", int((open_["priority"] == "High").sum())),
           result("unassigned_alerts", int(open_["assigned_team"].isna().sum()))]
    sentence = (f"{len(open_)} open alerts, {res[1].value_text} high priority, "
                f"{res[2].value_text} not yet assigned to a team; {investigating} under "
                "investigation.") if len(a) else "No alert checks have run yet."
    return Area("Alerts", worst(res), sentence, res,
                "All open alerts now, every category (not split by compound).", "Alerts")


# ------------------------------------------------------------------------- overview

def build(od: OperationsData, p: PlantData, alerts: pd.DataFrame, f: Filters) -> Overview:
    f = bounded(od, f)
    ok = {r.key: r for r in ops.kpis(od, f, OPS_KEYS)}     # one pass for all ops figures
    areas = [production(od, f, ok), quality(od, p, f, ok), efficiency(od, f, ok),
             inventory(p), equipment(od, p, f, ok), predictive(p, f), alerts_area(alerts)]
    attention: list[tuple[str, str, str]] = []
    for a in areas:
        for r in a.kpis:
            if r.status == ACT:
                extra = f" ({r.note})" if r.note and r.unit in ("materials", "machines") else ""
                why = r.change_text if KPIS[r.key].mode == "change" else target_text(r.key)
                attention.append((ACT, a.name, f"{r.label}: {r.value_text}{extra}, {why}."))
    if alerts is not None and len(alerts):
        top = alerts[alerts["status"].isin(OPEN_STATUSES) & (alerts["priority"] == "High")]
        for r in top.sort_values("detected_at").head(3).itertuples():
            attention.append((ACT, "Alerts", f"{r.alert_id}: {r.title}."))
    return Overview(areas=areas, attention=attention[:8], filters=f, as_of=p.as_of)


# ------------------------------------------------------------------------- drill-down

def _fmt_time(s: pd.Series) -> pd.Series:
    return pd.to_datetime(s).dt.strftime("%d %b %Y %H:%M")


def records(area: str, od: OperationsData, p: PlantData, alerts: pd.DataFrame,
            f: Filters) -> list[tuple[str, pd.DataFrame]]:
    """The records behind an area's numbers, as (title, table) pairs ready to show or
    download."""
    f = bounded(od, f)
    if area == "Production":
        b = f.batches(od.batches)
        return [("Batches in the period", pd.DataFrame({
            "Batch": b["batch_id"], "Started": _fmt_time(b["start_time"]),
            "Compound": b["compound_code"], "Mixer": b["machine_id"], "Shift": b["shift"],
            "Weight (kg)": b["batch_weight"], "Status": b["batch_status"],
            "Cycle (min)": b["cycle_min"].round(1)}).sort_values("Started", ascending=False)),
            ("Orders due in the period and unfinished orders due later", _orders(od, f))]
    if area == "Quality":
        b = in_period(p.batches, f)
        lab = p.model.lab.merge(b[["batch_id", "machine_id", "start_time"]], on="batch_id")
        # the same results the KPI counts: first results, no data-quality warning
        lab = lab[(lab["out_of_spec"] == 1) & ~lab["needs_review"].astype(bool)].sort_values(
            "start_time", ascending=False)
        return [("Out-of-spec first results", pd.DataFrame({
            "Batch": lab["batch_id"], "Started": _fmt_time(lab["start_time"]),
            "Compound": lab["compound_code"], "Mixer": lab["machine_id"],
            "Test": lab["test_type"], "Result": lab["result_value"],
            "Lower limit": lab["lower_limit"], "Upper limit": lab["upper_limit"],
            "Tested": _fmt_time(lab["test_date"])})),
            ("First-pass yield by compound", _fpy_by(b, "compound_code", "Compound")),
            ("First-pass yield by mixer", _fpy_by(b, "machine_id", "Mixer"))]
    if area == "Efficiency":
        mc = ops.machine_comparison(od, f)
        return [("Mixers", pd.DataFrame({
            "Mixer": mc["machine_id"], "Batches": mc["batches"],
            "Good output (kg)": mc["good_kg"].round(0),
            "Share of output (%)": mc["share_pct"].round(1),
            "Average cycle (min)": mc["avg_cycle_min"].round(1),
            "Typical cycle (min)": mc["median_cycle_min"].round(1),
            "Rework and scrap (%)": mc["rework_scrap_pct"].round(1),
            "Running (h)": mc["running_h"].round(1),
            "Downtime (h)": mc["downtime_h"].round(1),
            "Availability (%)": mc["availability_pct"].round(1),
            "Utilization (%)": mc["utilization_pct"].round(1),
            "Maintenance overdue (days)": mc["maintenance_overdue_days"]}))]
    if area == "Inventory":
        st = stock_table(p).sort_values("days_of_cover")
        return [("Stock by material", pd.DataFrame({
            "Material": st["material_code"], "Name": st["material_name"],
            "Usable stock (kg)": st["usable_kg"].round(0),
            "Use per day (kg)": st["use_per_day_kg"].round(0),
            "Days of cover": st["days_of_cover"].round(1),
            "Lead time (days)": st["lead_time_days"],
            "Below lead time": (st["days_of_cover"] < st["lead_time_days"]).map(
                {True: "yes", False: "no"}),
            "Reorder point (kg)": st["reorder_point_kg"],
            "In quarantine (kg)": st["quarantine_kg"].round(0)}))]
    if area == "Equipment":
        ev = in_period(p.events, Filters(start=f.start, end=f.end)).sort_values(
            "start_time", ascending=False)
        od_ = _overdue(p)
        return [("Maintenance events in the period", pd.DataFrame({
            "Event": ev["event_id"], "Machine": ev["machine_id"], "Type": ev["event_type"],
            "Started": _fmt_time(ev["start_time"]),
            "Downtime (h)": pd.to_numeric(ev["downtime_hours"], errors="coerce"),
            "Failure category": ev["failure_category"], "Description": ev["description"]})),
            ("Overdue for maintenance (as at the latest data)", pd.DataFrame({
                "Machine": od_["machine_id"], "Type": od_["machine_type"],
                "Area": od_["area"],
                "Due": od_["next_maintenance_due"].dt.strftime("%d %b %Y"),
                "Days overdue": (p.as_of.normalize() - od_["next_maintenance_due"]).dt.days}))]
    if area == "Predictive":
        b = in_period(p.batches, f)
        out = []
        if "flag_forest" in b:
            fl = b[b["flag_forest"].fillna(False).astype(bool)].sort_values(
                "start_time", ascending=False)
            out.append(("Batches flagged as unusual", pd.DataFrame({
                "Batch": fl["batch_id"], "Started": _fmt_time(fl["start_time"]),
                "Mixer": fl["machine_id"], "Compound": fl["compound_code"],
                "Unusualness score": fl["anomaly_score"].round(3),
                "What was unusual": fl["reason"]})))
        if "risk" in b:
            un = b[~b["batch_id"].isin(_tested(p)) & (b["risk"] >= 0.2)]
            out.append(("Untested batches with estimated risk of 20% or more", pd.DataFrame({
                "Batch": un["batch_id"], "Started": _fmt_time(un["start_time"]),
                "Mixer": un["machine_id"], "Compound": un["compound_code"],
                "Estimated risk (%)": (un["risk"] * 100).round(0)})))
        if "h_pred" in b:
            h = b[b["hardness"].notna() & b["h_low"].notna()]
            h = h[(h["hardness"] < h["h_low"]) | (h["hardness"] > h["h_high"])]
            out.append(("Hardness results outside the expected range", pd.DataFrame({
                "Batch": h["batch_id"], "Started": _fmt_time(h["start_time"]),
                "Mixer": h["machine_id"], "Compound": h["compound_code"],
                "Estimate": h["h_pred"].round(1), "Range low": h["h_low"].round(1),
                "Range high": h["h_high"].round(1), "Actual": h["hardness"]})))
        return out
    if area == "Alerts":
        a = alerts[alerts["status"].isin(OPEN_STATUSES)] if len(alerts) else alerts
        if a.empty:
            return [("Open alerts", pd.DataFrame())]
        return [("Open alerts", pd.DataFrame({
            "Alert": a["alert_id"], "Priority": a["priority"], "Category": a["category"],
            "What": a["title"], "Record": a["entity_id"], "Rule": a["rule_id"],
            "Team": a["assigned_team"].fillna(a["suggested_team"] + " (suggested)"),
            "Status": a["status"], "Detected": _fmt_time(a["detected_at"])}))]
    raise KeyError(area)


def _orders(od: OperationsData, f: Filters) -> pd.DataFrame:
    o = ops.order_status(od, f)
    if o.empty:
        return pd.DataFrame()
    return pd.DataFrame({"Order": o["order_id"], "Customer": o.get("customer_name"),
                         "Compound": o["compound_code"],
                         "Due": pd.to_datetime(o["due_date"]).dt.strftime("%d %b %Y"),
                         "Ordered (kg)": o["ordered_quantity"],
                         "Delivery state": o["delivery_state"],
                         "Days late": o.get("delay_days")})


def _fpy_by(b: pd.DataFrame, col: str, label: str) -> pd.DataFrame:
    j = b[b["failed_first_test"].notna()]
    if j.empty:
        return pd.DataFrame()
    g = j.groupby(col)["failed_first_test"].agg(["count", "sum"])
    return pd.DataFrame({label: g.index, "Batches judged": g["count"].astype(int),
                         "Out of spec": g["sum"].astype(int),
                         "First-pass yield (%)": ((1 - g["sum"] / g["count"]) * 100).round(1)}
                        ).sort_values("First-pass yield (%)")


# ------------------------------------------------------------------------- trends

def weekly_trends(od: OperationsData, p: PlantData, f: Filters, freq: str) -> pd.DataFrame:
    """Good output and first-pass yield per period, for the overview charts."""
    f = bounded(od, f)
    out = ops.output_trend(od, f, freq)
    good = out.groupby("period", as_index=False)["good_kg"].sum() if len(out) else \
        pd.DataFrame(columns=["period", "good_kg"])
    b = in_period(p.batches, f)
    j = b[b["failed_first_test"].notna()].copy()
    if len(j):
        j["period"] = ops._period_start(j["start_time"], freq)
        fpy = j.groupby("period", as_index=False).agg(
            fpy=("failed_first_test", lambda s: (1 - s.mean()) * 100),
            judged=("failed_first_test", "size"))
    else:
        fpy = pd.DataFrame(columns=["period", "fpy", "judged"])
    return good.merge(fpy, on="period", how="outer").sort_values("period")
