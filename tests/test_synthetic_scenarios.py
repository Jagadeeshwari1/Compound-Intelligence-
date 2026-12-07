"""Step 3: the synthetic data carries documented relationships and two planted scenarios.

These tests read the generator's output directly (no database) so they are fast, and check
that the effects the demo relies on are really in the data, across more than one seed.
"""
import statistics

import pytest

from compound_intelligence.data import synthetic as syn
from compound_intelligence.data.synthetic import Generator, expected_properties


@pytest.fixture(scope="module", params=[42, 7])
def gen(request):
    g = Generator(request.param)
    g.build()
    return g


def first_tests(g, test_type):
    """First tests of a type as generated (before injected problems rename fields)."""
    rows = [x for x in g.data.tables["lab_tests"]
            if x.get("_batch") and not x["_retest"] and x["_type"] == test_type]
    return list({x["test_id"]: x for x in rows}.values())   # drop injected copies


def spec_of(g, x):
    on = x["_batch"]["_start"].date()
    return g.spec_for(g.data.tables["spec_limits"], x["_batch"]["compound_code"],
                      x["_type"], on)


# ---------------------------------------------------------------- property model

def test_hardness_follows_recipe(gen):
    rows = first_tests(gen, "Hardness")
    cb = [x["_batch"]["_form"]["_recipe"]["carbon_black_phr"] for x in rows]
    hard = [x["_value"] for x in rows]
    assert statistics.correlation(cb, hard) > 0.6


@pytest.mark.parametrize("test_type", ["Tensile Strength", "Mooney Viscosity",
                                       "Elongation at Break", "Cure Time t90"])
def test_other_properties_follow_the_model(gen, test_type):
    """Measured results track the model's expected value for their recipe."""
    rows = [x for x in first_tests(gen, test_type) if x["batch_id"] not in gen.bad_batches
            and x["_batch"]["_drift"] == 0]
    expected = [x["_batch"]["_form"]["_expected"][test_type] for x in rows]
    assert statistics.correlation(expected, [x["_value"] for x in rows]) > 0.7


def test_formulation_target_matches_its_recipe(gen):
    for f in gen.data.tables["formulations"]:
        if "_recipe" not in f or f["target_hardness_shore_a"] == "":
            continue
        exp = expected_properties(f["_recipe"], f["polymer_type"])["Hardness"]
        assert abs(float(f["target_hardness_shore_a"]) - exp) <= 0.5


def test_baseline_quality_is_realistic(gen):
    tested = {x["batch_id"] for x in gen.data.tables["lab_tests"] if x.get("_batch")}
    fpy = 1 - len(gen.failed_batches) / len(tested)
    assert 0.93 <= fpy <= 0.99


# ---------------------------------------------------------------- spec limits

def test_every_compound_has_all_six_specs(gen):
    specs = [s for s in gen.data.tables["spec_limits"] if not s["spec_id"].startswith("SPEC-9")]
    by_compound = {}
    for s in specs:
        by_compound.setdefault(s["compound_code"], set()).add(s["test_type"])
    assert len(by_compound) == 20
    assert all(v == set(syn.TEST_TYPES) for v in by_compound.values())
    tightened = [s for s in specs if s["effective_from"] == "2025-06-01"]
    assert len(tightened) == 4


# ---------------------------------------------------------------- scenario A

def test_mix02_missed_its_maintenance(gen):
    events = [e for e in gen.data.tables["maintenance_events"] if "_start" in e
              and e["machine_id"] == syn.SCENARIO_A_MIXER]
    planned = [e for e in events if e["event_type"] == "Preventive"]
    assert max(e["_start"].date() for e in planned) == syn.SCENARIO_A_LAST_PM
    breakdowns = sorted(e["_start"] for e in events if e["event_type"] == "Breakdown")
    assert len(breakdowns) >= 3 and (breakdowns[-1] - breakdowns[-3]).days <= 30
    mix02 = next(e for e in gen.data.tables["equipment"]
                 if e["machine_id"] == syn.SCENARIO_A_MIXER)
    assert mix02["next_maintenance_due"] == syn.SCENARIO_A_DUE.isoformat()


def test_mix02_dump_temperature_and_hardness_drift(gen):
    batches = [b for b in gen.data.tables["production_batches"]
               if "_start" in b and b["machine_id"] == syn.SCENARIO_A_MIXER]
    before = [b["_temp"] for b in batches if b["_drift"] == 0]
    after = [b["_temp"] for b in batches if b["_drift"] >= 10]
    assert statistics.mean(after) - statistics.mean(before) > 8
    drifted = {b["batch_id"] for b in batches if b["_drift"] > 0}
    failing = drifted & gen.failed_batches
    assert len(failing) >= 8
    others = [b for b in gen.data.tables["production_batches"]
              if "_start" in b and b["machine_id"] != syn.SCENARIO_A_MIXER]
    assert all(b["_drift"] == 0 for b in others)


# ---------------------------------------------------------------- scenario B

def test_bad_lot_is_released_and_shared(gen):
    sc = gen.data.scenarios["B"]
    lot = next(lt for lt in gen.data.tables["inventory_lots"] if lt["lot_id"] == sc["lot_id"])
    assert lot["qc_status"] == "Released" and lot["material_category"] == "Carbon Black"
    assert sc["batches"] >= 8 and len(sc["compounds"]) >= 2 and len(sc["mixers"]) >= 2


def test_bad_lot_explains_the_low_tensile_results(gen):
    rows = first_tests(gen, "Tensile Strength")
    lot_rows = [x for x in rows if x["_batch"]["batch_id"] in gen.bad_batches]
    low = [x for x in lot_rows if x["_value"] < spec_of(gen, x)["_lo"]]
    assert len(lot_rows) == gen.data.scenarios["B"]["batches"]   # every lot batch tested
    assert len(low) / len(lot_rows) >= 0.8
    rest = [x for x in rows if x["_batch"]["batch_id"] not in gen.bad_batches]
    rest_low = [x for x in rest if x["_value"] < spec_of(gen, x)["_lo"]]
    assert len(rest_low) / len(rest) < 0.05


# ---------------------------------------------------------------- consistency

def test_equipment_summary_derived_from_events(gen):
    injected = {i["record_key"] for i in gen.data.injected if i["dataset"] == "equipment"}
    events = {}
    for e in gen.data.tables["maintenance_events"]:
        if "_end" in e:   # group by the original machine: injection relabels one event
            events.setdefault(e["_machine"], []).append(e)
    checked = 0
    for m in gen.data.tables["equipment"]:
        if m["machine_id"] in injected or m["machine_id"] not in events:
            continue
        last = max(ev["_end"] for ev in events[m["machine_id"]])
        assert m["last_maintenance_date"] == last.date().isoformat(), m["machine_id"]
        checked += 1
    assert checked > 80


def test_same_seed_gives_identical_files(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    syn.write_csvs(a, seed=3)
    syn.write_csvs(b, seed=3)
    for f in sorted(a.glob("*")):
        assert f.read_bytes() == (b / f.name).read_bytes(), f.name
    assert "LOT-" in (a / "PLANTED_SCENARIOS.md").read_text()


def test_demo_users_seeded_once(db):
    assert syn.seed_demo_users(db) == len(syn.DEMO_USERS)
    assert syn.seed_demo_users(db) == 0
    roles = set(db.read_df("app_users")["role"])
    assert {"Quality", "Maintenance", "R&D", "Management"} <= roles


# ---------------------------------------------------------------- mixer scheduling

def _check_schedule(g):
    from datetime import timedelta

    from compound_intelligence.core import config
    batches = list({b["batch_id"]: b for b in g.data.tables["production_batches"]
                    if "_start" in b}.values())
    events = [e for e in g.data.tables["maintenance_events"] if "_start" in e]
    for m in g.mixers:
        mine = sorted((b for b in batches if b["machine_id"] == m["machine_id"]),
                      key=lambda b: b["_start"])
        downs = [(e["_start"], e["_end"]) for e in events if e["_machine"] == m["machine_id"]]
        for a, b in zip(mine, mine[1:], strict=False):
            assert b["_start"] >= a["_end"], (a["batch_id"], b["batch_id"])   # no overlap
        for b in mine:
            assert syn.open_at(b["_start"]) == b["_start"]                   # in the week
            assert b["_end"] <= syn.week_close(b["_start"])
            assert not any(s < b["_end"] and e > b["_start"] for s, e in downs), b["batch_id"]
    # the generator's production week matches the hours the dashboard plans with
    t, opened = syn.open_at(syn.datetime(2025, 1, 6)), 0
    while t < syn.datetime(2025, 1, 13):
        if syn.open_at(t) == t:
            opened += 1
        t += timedelta(hours=1)
    assert opened == sum(config.PLANNED_HOURS_BY_WEEKDAY.values())
    return batches


def test_batches_never_overlap_and_respect_the_week(gen):
    batches = _check_schedule(gen)
    assert len(batches) == 1000


def test_data_ends_on_the_last_production_day(gen):
    last = max(b["_start"] for b in gen.data.tables["production_batches"] if "_start" in b)
    assert gen.data_end == last.date()
    assert all(e["_start"].date() <= gen.data_end
               for e in gen.data.tables["maintenance_events"] if "_start" in e)


def test_demo_scale_keeps_mixers_realistically_busy():
    """At the demo scale the four mixers run about two thirds of their planned time."""
    from compound_intelligence.services.operations import planned_hours
    g = Generator(42, scale=20)
    g.build()
    batches = _check_schedule(g)
    assert len(batches) == 20_000
    first = min(b["_start"] for b in batches).date()
    planned = planned_hours(first, g.data_end) * len(g.mixers)
    down = sum(float(e["downtime_hours"]) for e in g.data.tables["maintenance_events"]
               if "_start" in e and e["machine_id"].startswith("MIX"))
    running = sum((b["_end"] - b["_start"]).total_seconds() / 3600 for b in batches)
    assert 0.55 <= running / (planned - down) <= 0.80
    ids = [b["batch_id"] for b in batches]
    assert len(set(ids)) == len(ids)


def test_scale_must_be_positive():
    with pytest.raises(ValueError):
        Generator(1, scale=0)


def test_expected_properties_stay_inside_typical_ranges(gen):
    """A clean recipe must not trigger range warnings: only planted problems and injected
    errors should."""
    from compound_intelligence.core.schemas import LAB_TEST_SPECS
    for c in gen.compounds:
        for test, value in c["expected"].items():
            _, _, _, low, high = LAB_TEST_SPECS[test]
            assert low <= value <= high, (c["compound_code"], test, round(value, 3))


def test_event_downtime_never_exceeds_its_recorded_duration(gen):
    injected = {i["record_key"] for i in gen.data.injected
                if i["dataset"] == "maintenance_events"}
    for e in gen.data.tables["maintenance_events"]:
        if "_start" not in e or e["event_id"] in injected:
            continue
        minutes = (e["_end"] - e["_start"]).total_seconds() / 60
        assert float(e["downtime_hours"]) <= minutes / 60 + 1e-9, e["event_id"]
