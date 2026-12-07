"""Check that the demo is ready to present: database, data, models, alerts and speed.

Run before an interview:  python scripts/check_demo.py
Every line says PASS or FAIL with what to do. Exit code 0 means ready. Nothing is changed.
All data is synthetic and illustrative.
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from compound_intelligence.core import config  # noqa: E402
from compound_intelligence.db import alert_store, model_registry  # noqa: E402
from compound_intelligence.db.database import Database, DatabaseError  # noqa: E402

FIX = "python scripts/reset_demo.py   (about 3 minutes)"
results: list[tuple[bool, str, str]] = []


def check(ok: bool, what: str, fix: str = "") -> bool:
    results.append((bool(ok), what, fix))
    return bool(ok)


def main() -> int:
    try:
        db = Database()
    except DatabaseError as exc:
        check(False, f"Database opens ({exc})", FIX)
        return report()
    check(True, f"Database opens ({config.database_url()})")
    batches = db.clean_count("production_batches")
    check(batches >= 1000, f"Production data loaded: {batches:,} batches", FIX)
    if batches == 0:
        return report()
    check(batches >= 10000, "Full demo volume (about 20,000 batches) for realistic figures",
          "python scripts/reset_demo.py   (the 1,000-batch sample also works, but the risk "
          "model is not offered on it)")

    from compound_intelligence.ml import registry
    for target, label in registry.TARGETS.items():
        try:
            row, bundle = registry.load(db, target)
        except registry.ModelIntegrityError as exc:
            check(False, f"Model '{label}': {exc}", "python scripts/train_models.py")
            continue
        if row is None:
            check(False, f"Model '{label}' trained", "python scripts/train_models.py")
        elif bundle is None:
            check(target == "quality_risk",
                  f"Model '{label}' not in use: {row['metrics'].get('reason', '')[:90]}",
                  "python scripts/train_models.py")
        else:
            check(True, f"Model '{label}' in use ({row['model_id']})")
            note = registry.version_note(row)
            if note:
                check(False, note, "python scripts/train_models.py")

    alerts = alert_store.list_alerts(db)
    check(len(alerts) > 0, f"Alert checks have run: {len(alerts)} alerts",
          "python scripts/run_alert_checks.py")
    users = alert_store.users(db)
    check(len(users) > 0, f"Demo users for the Alerts page: {len(users)}", FIX)

    from compound_intelligence.alerts.data import load_plant_data
    from compound_intelligence.overview import executive as ex
    from compound_intelligence.services import operations as ops
    t0 = time.perf_counter()
    od, plant = ops.load_operations_data(db), load_plant_data(db)
    load_s = time.perf_counter() - t0
    t0 = time.perf_counter()
    ov = ex.build(od, plant, alerts, ops.default_filters(od, 30))
    build_s = time.perf_counter() - t0
    check(build_s < 3, f"Executive overview calculates in {build_s:.1f} s "
                       f"(first data load {load_s:.1f} s)")
    check(len(ov.areas) == 7, f"Overview: {ov.headline}")
    reg = model_registry.list_models(db)
    check(not reg.empty, f"Model register: {len(reg)} versions")
    db.close()
    return report()


def report() -> int:
    width = max(len(w) for _, w, _ in results) if results else 0
    for ok, what, fix in results:
        print(f"{'PASS' if ok else 'FAIL'}  {what:<{width}}" + (f"\n      → {fix}" if not ok
                                                               and fix else ""))
    failed = sum(not ok for ok, _, _ in results)
    print("\nReady for the demo." if not failed else f"\n{failed} check(s) failed.")
    print("Before presenting: start the app (streamlit run app.py) and click through each "
          "page once, so the first visit in front of the audience is fast.")
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
