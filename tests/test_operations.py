"""Operations analytics: KPI calculations, filtering, missing values and empty selections.

The first part uses a tiny hand-built dataset whose every figure can be checked by hand.
The second part runs on the full sample database and checks the figures against an
independent SQL query and against each other.
"""
from dataclasses import replace
from datetime import date

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import text

from compound_intelligence.core.kpi_definitions import ACT, KPIS, NO_DATA, ON_TRACK, WATCH
from compound_intelligence.services import operations as ops
from compound_intelligence.services.filters import Filters

T = pd.Timestamp


def _batch(bid, machine, compound, shift, start, end, weight, status, order):
    return dict(batch_id=bid, order_id=order, compound_code=compound, compound_name=compound,
                formulation_id="F", machine_id=machine, machine_name=machine, shift=shift,
                operator_id="OP", start_time=T(start), end_time=T(end) if end else pd.NaT,
                batch_weight=weight, dump_temperature=140.0, mix_time_min=5.0,
                energy_kwh=50.0, batch_status=status, needs_review=False)


@pytest.fixture
def data() -> ops.OperationsData:
    batches = pd.DataFrame([
        _batch("B1", "MIX-01", "CMP-1", "A", "2025-01-10 08:00", "2025-01-10 08:40", 200,
               "Completed", "PO-1"),
        _batch("B2", "MIX-01", "CMP-1", "B", "2025-01-11 15:00", "2025-01-11 15:50", 300,
               "Completed", "PO-1"),
        _batch("B3", "MIX-02", "CMP-2", "A", "2025-01-12 09:00", "2025-01-12 10:00", 250,
               "Rework", "PO-2"),
        _batch("B4", "MIX-02", "CMP-2", "C", "2025-01-12 23:00", None, 150,
               "Completed", "PO-2"),                                # no end time
        _batch("B6", "MIX-01", "CMP-2", "A", "2025-01-13 08:00", "2025-01-13 08:45", np.nan,
               "Completed", "PO-2"),                                # no weight
        _batch("B5", "MIX-02", "CMP-2", "A", "2025-01-08 08:00", "2025-01-08 08:30", 100,
               "Completed", "PO-0"),                                # previous period
    ])
    orders = pd.DataFrame([
        dict(order_id="PO-1", customer_code="C1", customer_name="One", compound_code="CMP-1",
             ordered_quantity=500.0, order_date=T("2025-01-01"), due_date=T("2025-01-12"),
             priority="Normal", order_status="Completed"),
        dict(order_id="PO-2", customer_code="C1", customer_name="One", compound_code="CMP-2",
             ordered_quantity=600.0, order_date=T("2025-01-01"), due_date=T("2025-01-12"),
             priority="High", order_status="Completed"),
        dict(order_id="PO-3", customer_code="C2", customer_name="Two", compound_code="CMP-1",
             ordered_quantity=400.0, order_date=T("2025-01-02"), due_date=T("2025-01-11"),
             priority="Normal", order_status="In Progress"),
        dict(order_id="PO-4", customer_code="C2", customer_name="Two", compound_code="CMP-1",
             ordered_quantity=999.0, order_date=T("2025-01-02"), due_date=T("2025-01-12"),
             priority="Low", order_status="Cancelled"),
        dict(order_id="PO-0", customer_code="C2", customer_name="Two", compound_code="CMP-2",
             ordered_quantity=100.0, order_date=T("2025-01-01"), due_date=T("2025-01-08"),
             priority="Normal", order_status="Completed"),
    ])
    events = pd.DataFrame([
        dict(event_id="E1", machine_id="MIX-02", event_type="Breakdown",
             start_time=T("2025-01-11 10:00"), end_time=T("2025-01-11 14:00"),
             downtime_hours=4.0, failure_category="Sensor", description=""),
        dict(event_id="E2", machine_id="MIX-01", event_type="Preventive",
             start_time=T("2025-01-12 06:00"), end_time=T("2025-01-12 08:00"),
             downtime_hours=np.nan, failure_category=None, description=""),  # -> 2 h
        dict(event_id="E3", machine_id="MIX-01", event_type="Preventive",
             start_time=T("2025-01-07 06:00"), end_time=T("2025-01-07 07:00"),
             downtime_hours=1.0, failure_category=None, description=""),
    ])
    mixers = pd.DataFrame([
        dict(machine_id="MIX-01", machine_name="Mixer 1", machine_type="Internal Mixer",
             area="Mixing", equipment_status="Active", last_maintenance_date=T("2025-01-12"),
             next_maintenance_due=T("2025-02-01"), rated_capacity_kg=300.0),
        dict(machine_id="MIX-02", machine_name="Mixer 2", machine_type="Internal Mixer",
             area="Mixing", equipment_status="Active", last_maintenance_date=T("2024-11-01"),
             next_maintenance_due=T("2025-01-01"), rated_capacity_kg=300.0),
    ])
    return ops.build_data(batches, orders, events, mixers)


PERIOD = Filters(start=date(2025, 1, 10), end=date(2025, 1, 13))


def kpi(data, f, key):
    return next(k for k in ops.kpis(data, f) if k.key == key)


# ---------------------------------------------------------------- KPI arithmetic

def test_as_of_is_the_latest_production_moment(data):
    assert data.as_of == T("2025-01-13")
    assert ops.default_filters(data, days=4) == PERIOD


def test_period_metrics_by_hand(data):
    m = ops.period_metrics(data, PERIOD)
    assert m["batches"] == 5 and m["completed"] == 4
    assert m["good_kg"] == 650                     # B6 has no weight: not counted
    assert m["good_missing_weight"] == 1
    assert m["rework_scrap"] == 1
    assert m["cycle_mean"] == pytest.approx((40 + 50 + 60 + 45) / 4)
    assert m["cycle_n"] == 4 and m["cycle_missing"] == 1
    assert m["planned_kg"] == 1500                 # cancelled order excluded
    assert m["orders_finished"] == 2 and m["orders_on_time"] == 1 and m["orders_late"] == 1
    assert m["orders_overdue"] == 1                # PO-3: past due, unfinished
    assert m["downtime_h"] == 6                    # E2 falls back to its 2 h duration
    assert m["unplanned_h"] == 4 and m["breakdowns"] == 1
    assert m["scheduled_h"] == 48 * 2              # Fri 24 + Sat 6 + Sun 0 + Mon 18, 2 mixers
    assert m["running_h"] == pytest.approx(195 / 60)


def test_kpi_values_by_hand(data):
    v = {k.key: k.value for k in ops.kpis(data, PERIOD, ops.OPERATIONS_KPIS)}
    assert v["good_output"] == 650
    assert v["batches_completed"] == 4
    assert v["plan_attainment"] == pytest.approx(650 / 1500 * 100)
    assert v["on_time_rate"] == pytest.approx(100 / 3)   # PO-1 on time; PO-2 late; PO-3 overdue
    assert v["avg_cycle_min"] == pytest.approx(48.75)
    assert v["rework_scrap_rate"] == 20
    assert v["downtime_hours"] == 6
    assert v["availability"] == pytest.approx(100 - 6 / 96 * 100)
    assert v["utilization"] == pytest.approx((195 / 60) / (96 - 6) * 100)


def test_previous_period_comparison(data):
    out = kpi(data, PERIOD, "good_output")
    assert out.previous == 100                     # only B5 falls in 6–9 Jan
    assert out.change_pct == pytest.approx(550)
    assert out.change_text == "+550% vs previous period"
    rate = kpi(data, PERIOD, "rework_scrap_rate")
    assert rate.previous == 0 and rate.change_text == "+20.0 pts vs previous period"


def test_zero_previous_value_is_described():
    k = ops.KpiResult("downtime_hours", "Downtime", "h", 6.0, 0.0, ON_TRACK, "", "")
    assert k.change_text == "previous period: 0.0 h"


def test_on_time_note_mentions_overdue_orders(data):
    assert "1 unfinished order already past due" in kpi(data, PERIOD, "on_time_rate").note


def test_missing_values_are_reported_in_notes(data):
    assert "1 completed batches have no weight" in kpi(data, PERIOD, "good_output").note
    assert "1 batches without a usable start and end time" in \
        kpi(data, PERIOD, "avg_cycle_min").note


def test_cycle_time_outside_limits_is_not_used():
    df = pd.DataFrame([_batch("X", "M", "C", "A", "2025-01-01 08:00", "2025-01-01 07:00", 1,
                              "Completed", "O"),
                       _batch("Y", "M", "C", "A", "2025-01-01 08:00", "2025-01-01 21:00", 1,
                              "Completed", "O"),
                       _batch("Z", "M", "C", None, "2025-01-01 08:00", "2025-01-01 08:30", 1,
                              "Completed", "O")])
    out = ops.prepare_batches(df)
    assert out["cycle_min"].isna().tolist() == [True, True, False]   # negative, >12 h, ok
    assert out.loc[2, "shift"] == "Not recorded"


# ---------------------------------------------------------------- orders

def test_order_delivery_states_and_delays(data):
    st = ops.order_status(data, PERIOD).set_index("order_id")
    assert st.loc["PO-1", "delivery_state"] == "Delivered on time"
    assert st.loc["PO-2", "delivery_state"] == "Delivered late"
    assert st.loc["PO-2", "delay_days"] == 1
    assert st.loc["PO-3", "delivery_state"] == "Overdue"
    assert st.loc["PO-3", "delay_days"] == 2      # 13 Jan (as of) − 11 Jan
    assert st.loc["PO-4", "delivery_state"] == "Cancelled"
    assert "PO-0" not in st.index                 # due before the period
    assert st.loc["PO-1", "progress_pct"] == 100
    counts = ops.order_state_counts(ops.order_status(data, PERIOD))
    assert list(counts["delivery_state"])[:2] == ["Overdue", "Delivered late"]


def test_unfinished_orders_due_later_are_listed_when_period_reaches_today(data):
    later = data.orders.iloc[[2]].assign(order_id="PO-9", due_date=T("2025-01-16"))
    data.orders = pd.concat([data.orders, later], ignore_index=True)
    st = ops.order_status(data, PERIOD).set_index("order_id")
    assert st.loc["PO-9", "delivery_state"] == "At risk"   # due in 3 days, nothing made
    early = Filters(start=date(2025, 1, 10), end=date(2025, 1, 11))
    assert "PO-9" not in ops.order_status(data, early)["order_id"].tolist()


# ---------------------------------------------------------------- comparisons and trends

def test_machine_comparison_by_hand(data):
    mc = ops.machine_comparison(data, PERIOD).set_index("machine_id")
    assert mc.loc["MIX-01", "batches"] == 3 and mc.loc["MIX-02", "batches"] == 2
    assert mc.loc["MIX-01", "good_kg"] == 500 and mc.loc["MIX-02", "good_kg"] == 150
    assert mc["share_pct"].sum() == pytest.approx(100)
    assert mc.loc["MIX-01", "avg_cycle_min"] == pytest.approx(45)
    assert mc.loc["MIX-02", "avg_cycle_min"] == 60
    assert mc.loc["MIX-02", "rework_scrap_pct"] == 50
    assert mc.loc["MIX-01", "planned_down_h"] == 2 and mc.loc["MIX-02", "unplanned_down_h"] == 4
    assert mc.loc["MIX-02", "availability_pct"] == pytest.approx(100 - 4 / 48 * 100)
    assert mc.loc["MIX-02", "maintenance_overdue_days"] == 12
    assert pd.isna(mc.loc["MIX-01", "maintenance_overdue_days"])


def test_trends_add_up_to_the_kpis(data):
    pva = ops.planned_vs_actual(data, PERIOD, "D")
    assert len(pva) == 4                                       # one row per day, gaps filled
    assert pva["actual_kg"].sum() == 650 and pva["planned_kg"].sum() == 1500
    assert pva.set_index("period").loc[T("2025-01-12"), "planned_kg"] == 1100
    trend = ops.output_trend(data, PERIOD, "D")
    assert trend["good_kg"].sum() == 650 and trend["batches"].sum() == 5
    assert set(trend["shift"]) == {"A", "B", "C"}
    ss = ops.shift_summary(data, PERIOD).set_index("shift")
    assert ss.loc["A", "batches"] == 3 and ss["share_pct"].sum() == pytest.approx(100)


# ---------------------------------------------------------------- filters

@pytest.mark.parametrize("f, batches", [
    (Filters(start=date(2025, 1, 12), end=date(2025, 1, 12)), {"B3", "B4"}),   # inclusive
    (replace(PERIOD, machines=("MIX-01",)), {"B1", "B2", "B6"}),
    (replace(PERIOD, compounds=("CMP-2",)), {"B3", "B4", "B6"}),
    (replace(PERIOD, shifts=("A",)), {"B1", "B3", "B6"}),
    (replace(PERIOD, statuses=("Rework",)), {"B3"}),
    (Filters(), {"B1", "B2", "B3", "B4", "B5", "B6"}),
])
def test_filters_select_the_right_batches(data, f, batches):
    assert set(f.batches(data.batches)["batch_id"]) == batches


def test_machine_filter_limits_downtime_and_hides_plan(data):
    f = Filters(start=PERIOD.start, end=PERIOD.end, machines=("MIX-01",))
    m = ops.period_metrics(data, f)
    assert m["downtime_h"] == 2 and m["scheduled_h"] == 48
    plan = kpi(data, f, "plan_attainment")
    assert plan.value is None and plan.status == NO_DATA and "per order" in plan.note
    assert f.splits_plan and not PERIOD.splits_plan


def test_compound_filter_applies_to_orders(data):
    f = Filters(start=PERIOD.start, end=PERIOD.end, compounds=("CMP-2",))
    assert ops.period_metrics(data, f)["planned_kg"] == 600
    assert set(ops.order_status(data, f)["order_id"]) == {"PO-2"}


def test_previous_period_and_description():
    prev = PERIOD.previous_period()
    assert (prev.start, prev.end) == (date(2025, 1, 6), date(2025, 1, 9))
    assert Filters().previous_period() is None
    assert Filters(machines=("MIX-01",)).describe() == "mixers: MIX-01"
    assert Filters().describe() == "all data"


def test_empty_selection_is_handled_everywhere(data):
    f = Filters(start=PERIOD.start, end=PERIOD.end, compounds=("CMP-999",))
    results = ops.kpis(data, f, ops.OPERATIONS_KPIS)
    by = {k.key: k for k in results}
    assert by["good_output"].value is None and by["good_output"].status == NO_DATA
    assert by["good_output"].value_text == "—"
    assert by["avg_cycle_min"].value is None
    assert ops.insights(data, f) == []
    assert ops.output_trend(data, f).empty
    assert ops.cycle_times(data, f).empty
    assert ops.shift_summary(data, f).empty
    assert ops.machine_comparison(data, f)["batches"].sum() == 0
    assert ops.planned_vs_actual(data, f)["actual_kg"].sum() == 0


def test_no_data_at_all():
    empty = ops.build_data(
        pd.DataFrame(columns=list(_batch("x", "", "", "", "2025-01-01", None, 0, "", "")
                                  .keys())),
        pd.DataFrame(columns=["order_id", "customer_code", "customer_name", "compound_code",
                              "ordered_quantity", "order_date", "due_date", "priority",
                              "order_status"]),
        pd.DataFrame(columns=["event_id", "machine_id", "event_type", "start_time",
                              "end_time", "downtime_hours", "failure_category",
                              "description"]),
        pd.DataFrame(columns=["machine_id", "next_maintenance_due"]))
    assert empty.empty and empty.as_of is None
    f = ops.default_filters(empty)
    assert f == Filters()
    assert all(k.value is None or k.value == 0 for k in ops.kpis(empty, f))
    assert ops.insights(empty, f) == []


# ---------------------------------------------------------------- insights and statuses

def test_insights_quote_the_calculated_numbers(data):
    texts = {i.topic: i.text for i in ops.insights(data, PERIOD)}
    assert "650 kg over 4 days" in texts["Output"]
    assert "550% more than the previous 4 days" in texts["Output"]
    assert "43% of the 1.5 t ordered for 3 orders" in texts["Plan"]
    assert "MIX-02 preventive maintenance is 12 days overdue" in texts["Maintenance"]
    assert "1 of 2 finished orders (50%) were delivered late" in texts["Orders"]
    assert "PO-3, is 2 days overdue" in texts["Orders"]
    assert "1 of 5 batches (20.0%)" in texts["Quality"]
    assert "have no weight" in texts["Data"]
    levels = [i.level for i in ops.insights(data, PERIOD)]
    assert levels == sorted(levels, key={ACT: 0, WATCH: 1, ON_TRACK: 2}.get)


@pytest.mark.parametrize("key, value, previous, expected", [
    ("on_time_rate", 97, None, ON_TRACK), ("on_time_rate", 90, None, WATCH),
    ("on_time_rate", 80, None, ACT), ("rework_scrap_rate", 2, None, ON_TRACK),
    ("rework_scrap_rate", 4, None, WATCH), ("rework_scrap_rate", 7, None, ACT),
    ("good_output", 97, 100, ON_TRACK), ("good_output", 90, 100, WATCH),
    ("good_output", 80, 100, ACT), ("avg_cycle_min", 106, 100, WATCH),
    ("avg_cycle_min", 111, 100, ACT), ("avg_cycle_min", 90, 100, ON_TRACK),
    ("good_output", None, 100, NO_DATA), ("downtime_hours", 10, 0, ON_TRACK),
])
def test_kpi_status_rules(key, value, previous, expected):
    assert KPIS[key].status(value, previous) == expected


@pytest.mark.parametrize("start, end, hours", [
    (date(2025, 1, 6), date(2025, 1, 12), 120),     # Monday to Sunday: one production week
    (date(2025, 1, 6), date(2025, 1, 6), 18),       # Monday from 06:00
    (date(2025, 1, 11), date(2025, 1, 12), 6),      # weekend: Saturday until 06:00
    (date(2025, 1, 6), date(2025, 2, 2), 480),      # four weeks
    (date(2025, 1, 10), date(2025, 1, 9), 0),       # end before start
    (None, date(2025, 1, 9), 0),
])
def test_planned_hours(start, end, hours):
    assert ops.planned_hours(start, end) == hours


def test_value_formatting():
    assert ops.format_value(1530, "kg") == "1.5 t"
    assert ops.format_value(650, "kg") == "650 kg"
    assert ops.format_value(48.75, "min") == "48.8 min"
    assert ops.format_value(None, "%") == "—"
    assert ops.format_value(float("nan"), "h") == "—"


# ---------------------------------------------------------------- on the sample database

@pytest.fixture(scope="module")
def sample(tmp_path_factory):
    import os

    from compound_intelligence.data.pipeline import Pipeline
    from compound_intelligence.data.synthetic import write_csvs
    from compound_intelligence.db.database import Database
    base = tmp_path_factory.mktemp("ops")
    old = os.environ.get("CI_STORAGE_DIR")
    os.environ["CI_STORAGE_DIR"] = str(base / "storage")
    try:
        write_csvs(base / "csv", seed=42)
        db = Database(f"sqlite:///{base}/ops.db")
        Pipeline(db).load_directory(base / "csv")
        yield db, ops.load_operations_data(db)
    finally:
        if old is None:
            os.environ.pop("CI_STORAGE_DIR", None)
        else:
            os.environ["CI_STORAGE_DIR"] = old


def test_good_output_matches_an_independent_sql_query(sample):
    db, data = sample
    f = ops.default_filters(data, days=90)
    with db.connect() as c:
        expected = c.execute(text(
            "SELECT COALESCE(SUM(batch_weight), 0), COUNT(*) FROM clean_production_batches "
            "WHERE batch_status = 'Completed' AND date(start_time) BETWEEN :a AND :b"),
            {"a": f.start.isoformat(), "b": f.end.isoformat()}).one()
    out = kpi(data, f, "good_output")
    assert out.value == pytest.approx(expected[0])
    assert kpi(data, f, "batches_completed").value == expected[1]


def test_totals_agree_across_views(sample):
    _, data = sample
    f = ops.default_filters(data, days=90)
    total = kpi(data, f, "good_output").value
    assert ops.machine_comparison(data, f)["good_kg"].sum() == pytest.approx(total)
    assert ops.output_trend(data, f, "W")["good_kg"].sum() == pytest.approx(total)
    assert ops.shift_summary(data, f)["good_kg"].sum() == pytest.approx(total)
    assert ops.planned_vs_actual(data, f, "W")["actual_kg"].sum() == pytest.approx(total)
    st = ops.order_status(data, f)
    assert st["delivery_state"].isin(ops.STATE_ORDER).all()


def test_each_mixer_filter_is_a_subset(sample):
    _, data = sample
    f = ops.default_filters(data, days=90)
    total = ops.period_metrics(data, f)["batches"]
    parts = sum(ops.period_metrics(data, Filters(start=f.start, end=f.end, machines=(m,)))
                ["batches"] for m in data.mixers["machine_id"])
    assert parts == total


def test_scenario_a_shows_up_in_the_last_30_days(sample):
    _, data = sample
    topics = {i.topic: i for i in ops.insights(data, ops.default_filters(data))}
    assert topics["Cycle time"].evidence["machine_id"] == "MIX-02"
    assert topics["Maintenance"].evidence["machine_id"] == "MIX-02"


def test_orders_insight_when_nothing_was_late(data):
    data.orders.loc[data.orders["order_id"] == "PO-2", "due_date"] = T("2025-01-13")
    text_ = next(i.text for i in ops.insights(data, PERIOD) if i.topic == "Orders")
    assert text_.startswith("All 2 finished orders were delivered on time")
