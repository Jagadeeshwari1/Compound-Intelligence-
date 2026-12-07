"""Operations and production analytics.

Every number on the Operations dashboard is calculated here from the clean database tables.
Functions take an ``OperationsData`` snapshot and a ``Filters`` set and return DataFrames or
small result objects, so they can be tested without a database or the interface.

Conventions
* A batch counts as *good output* only when its status is Completed.
* Cycle time is end time minus start time. Batches with a missing, negative or longer than
  12-hour cycle are left out of cycle-time figures, and the number left out is reported.
* "Today" is the latest moment in the production data (``as_of``), not the computer clock,
  because the sample data is historical.
* Orders carry the plan. Machine, shift and batch-status filters cannot split an order, so
  they do not apply to plan and order figures; the dashboard says so when they are active.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date, timedelta

import numpy as np
import pandas as pd

from compound_intelligence.core import config
from compound_intelligence.core.kpi_definitions import (
    ACT,
    KPIS,
    NO_DATA,
    ON_TRACK,
    WATCH,
)
from compound_intelligence.db import repositories
from compound_intelligence.db.database import Database
from compound_intelligence.services.filters import Filters

MIXER_TYPE = "Internal Mixer"
MAX_CYCLE_MIN = 12 * 60
PLANNED_EVENTS = ("Preventive", "Calibration", "Inspection")
UNPLANNED_EVENTS = ("Corrective", "Breakdown")
REWORK_SCRAP = ("Rework", "Scrapped")
AT_RISK_DAYS = 7
SHIFT_ORDER = ["A", "B", "C", "Not recorded"]


# ---------------------------------------------------------------------------------------
# Data snapshot
# ---------------------------------------------------------------------------------------

@dataclass
class OperationsData:
    batches: pd.DataFrame
    orders: pd.DataFrame
    events: pd.DataFrame
    mixers: pd.DataFrame
    as_of: pd.Timestamp | None = None

    @property
    def empty(self) -> bool:
        return self.batches.empty

    @property
    def first_day(self) -> date | None:
        return None if self.empty else self.batches["start_time"].min().date()

    @property
    def last_day(self) -> date | None:
        return None if self.as_of is None else self.as_of.date()


def prepare_batches(df: pd.DataFrame) -> pd.DataFrame:
    """Add the derived columns every calculation uses."""
    df = df.copy()
    for col in ("start_time", "end_time"):
        df[col] = pd.to_datetime(df[col], errors="coerce")
    df["batch_weight"] = pd.to_numeric(df["batch_weight"], errors="coerce")
    cycle = (df["end_time"] - df["start_time"]).dt.total_seconds() / 60
    df["cycle_min"] = cycle.where((cycle > 0) & (cycle <= MAX_CYCLE_MIN))
    df["is_good"] = df["batch_status"].eq("Completed")
    df["is_rework_scrap"] = df["batch_status"].isin(REWORK_SCRAP)
    df["good_kg"] = df["batch_weight"].where(df["is_good"], 0.0)
    df["shift"] = df["shift"].fillna("Not recorded")
    df["day"] = df["start_time"].dt.normalize()
    return df


def prepare_events(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    for col in ("start_time", "end_time"):
        df[col] = pd.to_datetime(df[col], errors="coerce")
    down = pd.to_numeric(df["downtime_hours"], errors="coerce")
    duration = (df["end_time"] - df["start_time"]).dt.total_seconds() / 3600
    # a missing downtime falls back to the event's recorded duration, never to a guess
    df["downtime_h"] = down.fillna(duration.where(duration > 0))
    df["kind"] = np.where(df["event_type"].isin(UNPLANNED_EVENTS), "Unplanned", "Planned")
    return df


def build_data(batches: pd.DataFrame, orders: pd.DataFrame, events: pd.DataFrame,
               mixers: pd.DataFrame) -> OperationsData:
    b = prepare_batches(batches)
    machine_ids = sorted(set(mixers["machine_id"].dropna()) | set(b["machine_id"].dropna()))
    ids = pd.DataFrame({"machine_id": pd.Series(machine_ids, dtype="object")})
    mixers = ids.merge(mixers.astype({"machine_id": "object"}), on="machine_id", how="left")
    ev = prepare_events(events)
    ev = ev[ev["machine_id"].isin(machine_ids)]
    o = orders.copy()
    for col in ("order_date", "due_date"):
        o[col] = pd.to_datetime(o[col], errors="coerce")
    o["ordered_quantity"] = pd.to_numeric(o["ordered_quantity"], errors="coerce")
    as_of = None
    if not b.empty:
        as_of = pd.concat([b["start_time"], b["end_time"]]).max().normalize()
    return OperationsData(b, o, ev, mixers, as_of)


def load_operations_data(db: Database) -> OperationsData:
    return build_data(repositories.production_batches(db), repositories.production_orders(db),
                      repositories.maintenance_events(db),
                      repositories.equipment(db, machine_type=MIXER_TYPE))


def default_filters(data: OperationsData, days: int = 30) -> Filters:
    if data.empty:
        return Filters()
    end = data.last_day
    start = max(end - timedelta(days=days - 1), data.first_day)
    return Filters(start=start, end=end)


def _bounded(data: OperationsData, f: Filters) -> Filters:
    """Fill open date bounds from the data so period lengths are always known."""
    if data.empty:
        return f
    return replace(f, start=f.start or data.first_day, end=f.end or data.last_day)


def planned_hours(start: date | None, end: date | None) -> float:
    """Planned production hours of one mixer between two dates (inclusive)."""
    if start is None or end is None or end < start:
        return 0.0
    days = (end - start).days + 1
    full_weeks, rest = divmod(days, 7)
    hours = full_weeks * sum(config.PLANNED_HOURS_BY_WEEKDAY.values())
    for i in range(rest):
        hours += config.PLANNED_HOURS_BY_WEEKDAY[(start + timedelta(days=i)).weekday()]
    return float(hours)


def _scope_machines(data: OperationsData, f: Filters) -> list[str]:
    return list(f.machines) if f.machines else list(data.mixers["machine_id"])


# ---------------------------------------------------------------------------------------
# Order fulfilment
# ---------------------------------------------------------------------------------------

def order_fulfilment(data: OperationsData) -> pd.DataFrame:
    """One row per order: produced quantity, finish date and progress (all batches)."""
    o = data.orders.copy()
    if o.empty:
        return o.assign(produced_kg=[], batches=[], first_batch=[], finished_at=[],
                        progress_pct=[])
    b = data.batches
    good = b[b["is_good"]]
    made = good.groupby("order_id")["good_kg"].sum(min_count=1)
    finish = good.assign(t=good["end_time"].fillna(good["start_time"])) \
        .groupby("order_id")["t"].max()
    first = b.groupby("order_id")["start_time"].min()
    n = b.groupby("order_id")["batch_id"].count()
    o["produced_kg"] = o["order_id"].map(made).fillna(0.0)
    o["batches"] = o["order_id"].map(n).fillna(0).astype(int)
    o["first_batch"] = o["order_id"].map(first)
    o["finished_at"] = o["order_id"].map(finish).where(o["order_status"].eq("Completed"))
    o["progress_pct"] = (o["produced_kg"] / o["ordered_quantity"] * 100).where(
        o["ordered_quantity"] > 0)
    return o


def order_status(data: OperationsData, f: Filters) -> pd.DataFrame:
    """Orders due in the period (plus unfinished orders due later, when the period reaches
    the latest data), each with a delivery state and delay in days."""
    f = _bounded(data, f)
    o = order_fulfilment(data)
    if o.empty:
        return o.assign(delivery_state=[], delay_days=[])
    due_in = f.orders(o)
    later = o[(o["due_date"] > pd.Timestamp(f.end)) &
              ~o["order_status"].isin(["Completed", "Cancelled"])] \
        if f.end is not None and data.last_day is not None and f.end >= data.last_day \
        else o.iloc[0:0]
    if f.compounds and not later.empty:
        later = later[later["compound_code"].isin(f.compounds)]
    out = pd.concat([due_in, later]).drop_duplicates("order_id")
    as_of = data.as_of if data.as_of is not None else pd.Timestamp(f.end or date.today())
    due = out["due_date"]
    done = out["order_status"].eq("Completed")
    cancelled = out["order_status"].eq("Cancelled")
    late_done = done & (out["finished_at"].dt.normalize() > due)
    overdue = ~done & ~cancelled & due.notna() & (due < as_of)
    soon = ~done & ~cancelled & due.notna() & (due >= as_of) & \
        (due <= as_of + pd.Timedelta(days=AT_RISK_DAYS)) & (out["progress_pct"].fillna(0) < 80)
    state = np.select(
        [cancelled, done & due.isna(), late_done, done, overdue, soon,
         out["batches"].eq(0), ~done],
        ["Cancelled", "Delivered (no due date)", "Delivered late", "Delivered on time",
         "Overdue", "At risk", "Not started", "In progress"], default="Unknown")
    out = out.assign(delivery_state=state)
    delay = pd.Series(np.nan, index=out.index)
    delay[late_done] = (out.loc[late_done, "finished_at"].dt.normalize() - due[late_done]).dt.days
    delay[overdue] = (as_of - due[overdue]).dt.days
    out["delay_days"] = delay
    return out.sort_values(["delay_days", "due_date"], ascending=[False, True],
                           na_position="last")


STATE_ORDER = ["Overdue", "At risk", "Delivered late", "In progress", "Not started",
               "Delivered on time", "Delivered (no due date)", "Cancelled"]


def order_state_counts(orders: pd.DataFrame) -> pd.DataFrame:
    if orders.empty:
        return pd.DataFrame(columns=["delivery_state", "orders"])
    counts = orders["delivery_state"].value_counts()
    return pd.DataFrame({"delivery_state": [s for s in STATE_ORDER if s in counts],
                         "orders": [int(counts[s]) for s in STATE_ORDER if s in counts]})


# ---------------------------------------------------------------------------------------
# Period metrics and KPI cards
# ---------------------------------------------------------------------------------------

def period_metrics(data: OperationsData, f: Filters) -> dict:
    """All raw figures for one filtered period. Missing values are counted, not guessed."""
    f = _bounded(data, f)
    b = f.batches(data.batches)
    machines = _scope_machines(data, f)
    ev = f.events(data.events)
    ev = ev[ev["machine_id"].isin(machines)]
    days = f.days or 0
    scheduled_h = planned_hours(f.start, f.end) * len(machines)
    good = b[b["is_good"]]
    cycles = b["cycle_min"].dropna()
    downtime_h = float(ev["downtime_h"].sum()) if not ev.empty else 0.0
    running_h = float(cycles.sum() / 60)

    orders = f.orders(data.orders)
    orders = orders[~orders["order_status"].eq("Cancelled")] if not orders.empty else orders
    planned_kg = float(orders["ordered_quantity"].sum()) if not orders.empty else 0.0
    status = order_status(data, f)
    due = status[status["order_id"].isin(orders["order_id"])] if not status.empty else status
    finished = due[due["delivery_state"].isin(["Delivered on time", "Delivered late"])] \
        if not due.empty else due
    overdue_n = int(due["delivery_state"].eq("Overdue").sum()) if not due.empty else 0
    in_period = finished

    good_kg = float(good["batch_weight"].sum()) if not good.empty else 0.0
    return {
        "days": days, "machines": machines, "batches": len(b), "completed": len(good),
        "good_kg": good_kg, "good_missing_weight": int(good["batch_weight"].isna().sum()),
        "rework_scrap": int(b["is_rework_scrap"].sum()),
        "cycle_mean": float(cycles.mean()) if len(cycles) else None,
        "cycle_median": float(cycles.median()) if len(cycles) else None,
        "cycle_p90": float(cycles.quantile(0.9)) if len(cycles) else None,
        "cycle_n": int(len(cycles)), "cycle_missing": int(len(b) - len(cycles)),
        "planned_kg": planned_kg, "orders_due": len(orders),
        "orders_finished": len(in_period),
        "orders_on_time": int(in_period["delivery_state"].eq("Delivered on time").sum()),
        "orders_late": int(in_period["delivery_state"].eq("Delivered late").sum()),
        "orders_overdue": overdue_n,
        "downtime_h": downtime_h,
        "unplanned_h": float(ev.loc[ev["kind"] == "Unplanned", "downtime_h"].sum()),
        "breakdowns": int(ev["event_type"].eq("Breakdown").sum()),
        "scheduled_h": scheduled_h, "running_h": running_h,
    }


def _pct(num: float, den: float) -> float | None:
    return None if not den else num / den * 100


def kpi_values(m: dict, plan_applies: bool = True) -> dict[str, float | None]:
    has_batches = m["batches"] > 0
    available_h = m["scheduled_h"] - m["downtime_h"]
    return {
        "good_output": m["good_kg"] if has_batches else None,
        "batches_completed": float(m["completed"]) if has_batches else None,
        "plan_attainment": _pct(m["good_kg"], m["planned_kg"]) if plan_applies else None,
        # a late order that is still unfinished counts against on-time delivery too
        "on_time_rate": _pct(m["orders_on_time"], m["orders_finished"] + m["orders_overdue"]),
        "avg_cycle_min": m["cycle_mean"],
        "rework_scrap_rate": _pct(m["rework_scrap"], m["batches"]),
        "downtime_hours": m["downtime_h"] if m["scheduled_h"] else None,
        "availability": max(0.0, 100 - _pct(m["downtime_h"], m["scheduled_h"]))
        if m["scheduled_h"] else None,
        "utilization": _pct(m["running_h"], available_h) if available_h > 0 else None,
    }


@dataclass
class KpiResult:
    key: str
    label: str
    unit: str
    value: float | None
    previous: float | None
    status: str
    definition: str
    formula: str
    note: str = ""
    change_pct: float | None = None

    @property
    def value_text(self) -> str:
        return format_value(self.value, self.unit)

    @property
    def change_text(self) -> str:
        if self.value is None or self.previous is None:
            return "no earlier period to compare"
        if self.previous == 0 and self.unit != "%":
            return f"previous period: {format_value(0.0, self.unit)}"
        if self.unit == "%":
            diff = self.value - self.previous
            return f"{diff:+.1f} pts vs previous period"
        if self.change_pct is None:
            return "no earlier period to compare"
        return f"{self.change_pct:+.0f}% vs previous period"


def format_value(value: float | None, unit: str) -> str:
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return "—"
    if unit == "kg":
        return f"{value / 1000:,.1f} t" if abs(value) >= 1000 else f"{value:,.0f} kg"
    if unit == "%":
        return f"{value:.1f}%"
    if unit == "min":
        return f"{value:.1f} min"
    if unit == "h":
        return f"{value:,.1f} h"
    return f"{value:,.0f}"


# KPIs this module calculates (the registry also holds quality, inventory, equipment,
# predictive and alert KPIs, calculated by compound_intelligence.overview)
OPERATIONS_KPIS = ["good_output", "batches_completed", "plan_attainment", "on_time_rate",
                   "avg_cycle_min", "rework_scrap_rate", "downtime_hours", "availability",
                   "utilization"]
KPI_CARDS = ["good_output", "batches_completed", "plan_attainment", "on_time_rate",
             "avg_cycle_min", "rework_scrap_rate", "downtime_hours", "availability"]


def kpis(data: OperationsData, f: Filters, keys: list[str] | None = None) -> list[KpiResult]:
    f = _bounded(data, f)
    now = period_metrics(data, f)
    prev_f = f.previous_period()
    prev = period_metrics(data, prev_f) if prev_f and data.first_day and \
        prev_f.end >= data.first_day else None
    plan_ok = not f.splits_plan
    cur_v = kpi_values(now, plan_ok)
    prev_v = kpi_values(prev, plan_ok) if prev else {}
    out = []
    for key in keys or KPI_CARDS:
        d = KPIS[key]
        v, p = cur_v[key], prev_v.get(key)
        change = None if v is None or not p else (v - p) / abs(p) * 100
        status = d.status(v, p) if key != "utilization" else (ON_TRACK if v is not None
                                                             else NO_DATA)
        note = ""
        if key == "good_output" and now["good_missing_weight"]:
            note = f"{now['good_missing_weight']} completed batches have no weight recorded " \
                   "and are not counted."
        elif key == "avg_cycle_min" and now["cycle_missing"]:
            note = f"{now['cycle_missing']} batches without a usable start and end time are " \
                   "left out."
        elif key == "plan_attainment" and not plan_ok:
            note = "Not shown: plans are per order, so mixer, shift and status filters " \
                   "cannot be applied to them."
        elif key == "plan_attainment" and now["planned_kg"] == 0:
            note = "No orders are due in this period."
        elif key == "on_time_rate" and now["orders_finished"] + now["orders_overdue"] == 0:
            note = "No orders were due by this date in the period."
        elif key == "on_time_rate" and now["orders_overdue"]:
            note = f"Includes {now['orders_overdue']} unfinished order" \
                   f"{'s' if now['orders_overdue'] > 1 else ''} already past due."
        out.append(KpiResult(key, d.label, d.unit, v, p, status, d.definition, d.formula,
                             note, change))
    return out


# ---------------------------------------------------------------------------------------
# Trends and comparisons
# ---------------------------------------------------------------------------------------

FREQ = {"Day": "D", "Week": "W", "Month": "M"}


def _period_start(s: pd.Series, freq: str) -> pd.Series:
    return pd.to_datetime(s).dt.to_period(freq).dt.start_time


def _all_periods(f: Filters, freq: str) -> pd.DatetimeIndex:
    if f.start is None or f.end is None:
        return pd.DatetimeIndex([])
    return pd.period_range(f.start, f.end, freq=freq).start_time


def planned_vs_actual(data: OperationsData, f: Filters, freq: str = "W") -> pd.DataFrame:
    """Ordered quantity due per period against good output made per period."""
    f = _bounded(data, f)
    cols = ["period", "planned_kg", "actual_kg", "attainment_pct"]
    if data.empty:
        return pd.DataFrame(columns=cols)
    b = f.batches(data.batches)
    actual = b[b["is_good"]].groupby(_period_start(b.loc[b["is_good"], "start_time"], freq)) \
        ["batch_weight"].sum()
    o = f.orders(data.orders)
    o = o[~o["order_status"].eq("Cancelled")]
    planned = o.groupby(_period_start(o["due_date"], freq))["ordered_quantity"].sum() \
        if not o.empty else pd.Series(dtype=float)
    idx = _all_periods(f, freq)
    out = pd.DataFrame({"period": idx})
    out["planned_kg"] = out["period"].map(planned).fillna(0.0)
    out["actual_kg"] = out["period"].map(actual).fillna(0.0)
    out["attainment_pct"] = (out["actual_kg"] / out["planned_kg"] * 100).where(
        out["planned_kg"] > 0)
    return out[cols]


def output_trend(data: OperationsData, f: Filters, freq: str = "W") -> pd.DataFrame:
    """Good output per period and shift (long format), with batch counts."""
    f = _bounded(data, f)
    cols = ["period", "shift", "good_kg", "batches"]
    b = f.batches(data.batches)
    if b.empty:
        return pd.DataFrame(columns=cols)
    b = b.assign(period=_period_start(b["start_time"], freq))
    g = b.groupby(["period", "shift"]).agg(good_kg=("good_kg", "sum"),
                                           batches=("batch_id", "count")).reset_index()
    shifts = [s for s in SHIFT_ORDER if s in set(g["shift"])]
    grid = pd.MultiIndex.from_product([_all_periods(f, freq), shifts],
                                      names=["period", "shift"]).to_frame(index=False)
    g = grid.merge(g, on=["period", "shift"], how="left").fillna({"good_kg": 0, "batches": 0})
    g["batches"] = g["batches"].astype(int)
    return g[cols]


def shift_summary(data: OperationsData, f: Filters) -> pd.DataFrame:
    b = f.batches(data.batches)
    cols = ["shift", "batches", "good_kg", "share_pct", "avg_cycle_min", "rework_scrap_pct"]
    if b.empty:
        return pd.DataFrame(columns=cols)
    g = b.groupby("shift").agg(batches=("batch_id", "count"), good_kg=("good_kg", "sum"),
                               avg_cycle_min=("cycle_min", "mean"),
                               rs=("is_rework_scrap", "sum")).reset_index()
    total = g["good_kg"].sum()
    g["share_pct"] = g["good_kg"] / total * 100 if total else np.nan
    g["rework_scrap_pct"] = g["rs"] / g["batches"] * 100
    g["order"] = g["shift"].map({s: i for i, s in enumerate(SHIFT_ORDER)})
    return g.sort_values("order")[cols]


def machine_comparison(data: OperationsData, f: Filters) -> pd.DataFrame:
    """One row per mixer in scope with output, cycle time, quality, downtime and use."""
    f = _bounded(data, f)
    machines = _scope_machines(data, f)
    cols = ["machine_id", "batches", "good_kg", "share_pct", "avg_cycle_min",
            "median_cycle_min", "rework_scrap_pct", "running_h", "planned_down_h",
            "unplanned_down_h", "downtime_h", "availability_pct", "utilization_pct",
            "next_maintenance_due", "maintenance_overdue_days"]
    if not machines:
        return pd.DataFrame(columns=cols)
    b = f.batches(data.batches)
    ev = f.events(data.events)
    out = pd.DataFrame({"machine_id": machines})
    g = b.groupby("machine_id").agg(
        batches=("batch_id", "count"), good_kg=("good_kg", "sum"),
        avg_cycle_min=("cycle_min", "mean"), median_cycle_min=("cycle_min", "median"),
        rs=("is_rework_scrap", "sum"), cycle_total=("cycle_min", "sum"))
    out = out.merge(g, left_on="machine_id", right_index=True, how="left")
    out[["batches", "good_kg", "rs", "cycle_total"]] = \
        out[["batches", "good_kg", "rs", "cycle_total"]].fillna(0)
    out["batches"] = out["batches"].astype(int)
    total = out["good_kg"].sum()
    out["share_pct"] = out["good_kg"] / total * 100 if total else np.nan
    out["rework_scrap_pct"] = (out["rs"] / out["batches"] * 100).where(out["batches"] > 0)
    out["running_h"] = out["cycle_total"] / 60
    down = ev.pivot_table(index="machine_id", columns="kind", values="downtime_h",
                          aggfunc="sum") if not ev.empty else pd.DataFrame()
    out["planned_down_h"] = out["machine_id"].map(
        down["Planned"] if "Planned" in down else pd.Series(dtype=float)).fillna(0.0)
    out["unplanned_down_h"] = out["machine_id"].map(
        down["Unplanned"] if "Unplanned" in down else pd.Series(dtype=float)).fillna(0.0)
    out["downtime_h"] = out["planned_down_h"] + out["unplanned_down_h"]
    scheduled = planned_hours(f.start, f.end)
    out["availability_pct"] = (100 - out["downtime_h"] / scheduled * 100).clip(lower=0) \
        if scheduled else np.nan
    avail_h = scheduled - out["downtime_h"]
    out["utilization_pct"] = (out["running_h"] / avail_h * 100).where(avail_h > 0)
    info = data.mixers.set_index("machine_id")
    nxt = out["machine_id"].map(info["next_maintenance_due"]) \
        if "next_maintenance_due" in info else pd.Series(pd.NaT, index=out.index)
    out["next_maintenance_due"] = pd.to_datetime(nxt, errors="coerce")
    overdue = (data.as_of - out["next_maintenance_due"]).dt.days if data.as_of is not None \
        else pd.Series(np.nan, index=out.index)
    out["maintenance_overdue_days"] = overdue.where(overdue > 0)
    return out[cols]


SLOW_FACTOR = 1.10   # a mixer is "slow" when its median cycle is at least 10% longer
MIN_BATCHES = 5      # ...than the other mixers' median, judged on at least this many batches


def slow_mixers(data: OperationsData, f: Filters,
                mc: pd.DataFrame | None = None) -> list[tuple[str, float, float]]:
    """Mixers whose median cycle time is at least 10% longer than that of the other mixers.

    Returns (machine_id, its median, the other mixers' median), slowest first.
    """
    mc = machine_comparison(data, f) if mc is None else mc
    busy = mc[mc["batches"] >= MIN_BATCHES].dropna(subset=["median_cycle_min"])
    if len(busy) < 2:
        return []
    b = f.batches(data.batches)
    b = b[b["machine_id"].isin(busy["machine_id"])]
    out = []
    for _, row in busy.iterrows():
        others = b.loc[b["machine_id"] != row["machine_id"], "cycle_min"].median()
        if pd.notna(others) and others > 0 and row["median_cycle_min"] >= others * SLOW_FACTOR:
            out.append((row["machine_id"], float(row["median_cycle_min"]), float(others)))
    return sorted(out, key=lambda t: t[1] / t[2], reverse=True)


def cycle_times(data: OperationsData, f: Filters) -> pd.DataFrame:
    """Valid cycle times of the filtered batches (for distributions)."""
    b = f.batches(data.batches)
    return b.loc[b["cycle_min"].notna(), ["batch_id", "machine_id", "shift", "compound_code",
                                          "start_time", "cycle_min", "mix_time_min"]]


def downtime_events(data: OperationsData, f: Filters) -> pd.DataFrame:
    f = _bounded(data, f)
    ev = f.events(data.events)
    machines = _scope_machines(data, f)
    ev = ev[ev["machine_id"].isin(machines)]
    return ev.sort_values("start_time", ascending=False)[
        ["event_id", "machine_id", "event_type", "kind", "start_time", "end_time",
         "downtime_h", "failure_category", "description"]]


# ---------------------------------------------------------------------------------------
# Plain-English insights
# ---------------------------------------------------------------------------------------

@dataclass
class Insight:
    level: str          # On track | Watch | Act now
    topic: str
    text: str
    evidence: dict = field(default_factory=dict)


def _t(kg: float) -> str:
    return format_value(kg, "kg")


def insights(data: OperationsData, f: Filters) -> list[Insight]:
    """Short statements built only from calculated figures. A statement is made only when
    the data supports it; nothing is generated from wording alone."""
    f = _bounded(data, f)
    out: list[Insight] = []
    if data.empty or f.batches(data.batches).empty:
        return out
    now = period_metrics(data, f)
    prev_f = f.previous_period()
    prev = period_metrics(data, prev_f) if prev_f and prev_f.end >= data.first_day else None

    # 1. Output against the previous period
    per_day = now["good_kg"] / now["days"] if now["days"] else 0
    text = (f"Good output was {_t(now['good_kg'])} over {now['days']} days "
            f"({_t(per_day)} a day) from {now['completed']:,} completed batches.")
    level = ON_TRACK
    if prev and prev["good_kg"] > 0 and prev["batches"] > 0:
        change = (now["good_kg"] - prev["good_kg"]) / prev["good_kg"] * 100
        direction = "more" if change >= 0 else "less"
        text += f" That is {abs(change):.0f}% {direction} than the previous {prev['days']} days."
        level = KPIS["good_output"].status(now["good_kg"], prev["good_kg"])
    out.append(Insight(level, "Output", text, {"good_kg": now["good_kg"]}))

    # 2. Plan attainment
    if not f.splits_plan and now["planned_kg"] > 0:
        att = now["good_kg"] / now["planned_kg"] * 100
        out.append(Insight(
            KPIS["plan_attainment"].status(att), "Plan",
            f"Output covered {att:.0f}% of the {_t(now['planned_kg'])} ordered for "
            f"{now['orders_due']} orders due in the period.", {"attainment_pct": att}))

    # 3. Slowest mixer, judged on the typical (median) batch so that an occasional long wait
    #    does not decide it
    mc = machine_comparison(data, f)
    slow = slow_mixers(data, f, mc)
    if slow:
        m_id, own, others = slow[0]
        gap = own - others
        text = (f"A typical {m_id} batch took {own:.0f} min, {gap:.0f} min "
                f"({gap / others * 100:.0f}%) longer than on the other mixers ({others:.0f} min).")
        if prev:
            pb = prev_f.batches(data.batches)
            before = pb.loc[pb["machine_id"] == m_id, "cycle_min"].median()
            if pd.notna(before) and before > 0:
                rise = (own - before) / before * 100
                if abs(rise) >= 5:
                    text += f" In the previous period it was {before:.0f} min ({rise:+.0f}%)."
        out.append(Insight(WATCH if gap / others < 0.25 else ACT, "Cycle time", text,
                           {"machine_id": m_id, "gap_min": gap}))

    # 4. Overdue maintenance
    od = mc.dropna(subset=["maintenance_overdue_days"]).sort_values(
        "maintenance_overdue_days", ascending=False)
    if not od.empty:
        top = od.iloc[0]
        more = f" ({len(od) - 1} other mixer{'s' if len(od) > 2 else ''} also overdue)" \
            if len(od) > 1 else ""
        out.append(Insight(
            ACT if top["maintenance_overdue_days"] > 30 else WATCH, "Maintenance",
            f"{top['machine_id']} preventive maintenance is "
            f"{int(top['maintenance_overdue_days'])} days overdue (due "
            f"{top['next_maintenance_due']:%d %b %Y}){more}.",
            {"machine_id": top["machine_id"]}))

    # 5. Downtime concentration
    if now["downtime_h"] > 0:
        top = mc.loc[mc["downtime_h"].idxmax()]
        share = top["downtime_h"] / now["downtime_h"] * 100
        text = (f"Mixers were down for {now['downtime_h']:.1f} h in total "
                f"({now['unplanned_h']:.1f} h unplanned).")
        level = KPIS["downtime_hours"].status(now["downtime_h"],
                                              prev["downtime_h"] if prev else None)
        if len(mc) > 1 and share >= 30:
            text += (f" {top['machine_id']} accounts for {top['downtime_h']:.1f} h "
                     f"({share:.0f}%), {top['unplanned_down_h']:.1f} h of it unplanned.")
        out.append(Insight(level, "Downtime", text, {"downtime_h": now["downtime_h"]}))

    # 6. Late and overdue orders
    status = order_status(data, f)
    if not status.empty:
        finished = now["orders_finished"]
        late = status[status["delivery_state"] == "Delivered late"]
        overdue = status[status["delivery_state"] == "Overdue"]
        parts = []
        if finished and now["orders_late"] == 0:
            parts.append(f"All {finished} finished order{'s were' if finished > 1 else ' was'}"
                         " delivered on time")
        elif finished:
            parts.append(f"{now['orders_late']} of {finished} finished orders "
                         f"({now['orders_late'] / finished * 100:.0f}%) were delivered late"
                         + (f", by {late['delay_days'].mean():.1f} days on average"
                            if len(late) else ""))
        if len(overdue):
            worst = overdue.iloc[0]
            parts.append(f"{len(overdue)} unfinished order{'s are' if len(overdue) > 1 else ' is'}"
                         f" past due; the oldest, {worst['order_id']}, is "
                         f"{int(worst['delay_days'])} days overdue")
        if parts:
            vals_ = kpi_values(now)
            rate = KPIS["on_time_rate"].status(vals_["on_time_rate"]) \
                if vals_["on_time_rate"] is not None else ON_TRACK
            serious = len(overdue) >= 3 or (len(overdue) and overdue["delay_days"].max() > 7)
            level = ACT if serious or rate == ACT else \
                (WATCH if len(overdue) or rate == WATCH else ON_TRACK)
            out.append(Insight(level, "Orders", ". ".join(parts) + ".",
                               {"late": now["orders_late"], "overdue": len(overdue)}))

    # 7. Rework and scrap, and where it comes from
    if now["batches"]:
        rate = now["rework_scrap"] / now["batches"] * 100
        text = f"Rework and scrap: {now['rework_scrap']} of {now['batches']:,} batches ({rate:.1f}%)"
        if prev and prev["batches"]:
            prate = prev["rework_scrap"] / prev["batches"] * 100
            text += f", compared with {prate:.1f}% in the previous period"
        text += "."
        b = f.batches(data.batches)
        rs = b[b["is_rework_scrap"]]
        if len(rs) >= 3:
            top_m = rs["machine_id"].value_counts()
            m_share = top_m.iloc[0] / len(rs) * 100
            m_batch_share = (b["machine_id"] == top_m.index[0]).mean() * 100
            if m_share >= 40 and m_share >= 2 * m_batch_share:
                text += (f" {top_m.iloc[0]} of them ({m_share:.0f}%) came from "
                         f"{top_m.index[0]}, which made only {m_batch_share:.0f}% of the "
                         "batches.")
        out.append(Insight(KPIS["rework_scrap_rate"].status(rate), "Quality", text,
                           {"rate_pct": rate}))

    # 8. Shift balance
    ss = shift_summary(data, f)
    ss = ss[ss["shift"] != "Not recorded"]
    if len(ss) >= 2 and ss["good_kg"].sum() > 0:
        low = ss.loc[ss["share_pct"].idxmin()]
        high = ss.loc[ss["share_pct"].idxmax()]
        if high["share_pct"] - low["share_pct"] >= 10:
            out.append(Insight(
                ON_TRACK, "Shifts",
                f"Shift {high['shift']} made the most output ({high['share_pct']:.0f}%) and "
                f"shift {low['shift']} the least ({low['share_pct']:.0f}%)."))

    # 9. Spare capacity
    vals = kpi_values(now)
    if vals["utilization"] is not None:
        u = vals["utilization"]
        note = (" There is little spare capacity." if u >= 85 else
                " There is room for more output." if u < 50 else "")
        out.append(Insight(
            WATCH if u >= 85 else ON_TRACK, "Capacity",
            f"The selected mixers were running batches {u:.0f}% of their available planned "
            f"time ({now['running_h']:,.0f} of {now['scheduled_h'] - now['downtime_h']:,.0f} h)."
            + note))

    # 10. Data completeness
    gaps = []
    if now["cycle_missing"]:
        gaps.append(f"{now['cycle_missing']} batches have no usable start and end time")
    if now["good_missing_weight"]:
        gaps.append(f"{now['good_missing_weight']} completed batches have no weight")
    if gaps:
        out.append(Insight(WATCH, "Data", "; ".join(gaps).capitalize() +
                           ". They are left out of the affected figures, never estimated."))
    order = {ACT: 0, WATCH: 1, ON_TRACK: 2}
    return sorted(out, key=lambda i: order.get(i.level, 3))
