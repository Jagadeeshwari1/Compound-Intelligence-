"""Rebuild the demo from scratch in one command.

1. Deletes the demo SQLite database (preserved upload files are kept).
2. Generates the illustrative CSVs (fixed seed, so the demo is repeatable). The default
   scale of 20 gives about 20,000 batches, enough for the four mixers to run about two
   thirds of their planned time, like a real plant; --scale 1 gives the small sample in
   data/sample (about 1,000 batches) and loads in about 10 seconds.
3. Loads every file through the full pipeline, in dependency order.
4. Adds the fictional demo users.
5. Trains the predictive models (skip with --no-train).
6. Runs the alert checks.

All data is synthetic and illustrative.
"""
import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from compound_intelligence.alerts.engine import run_checks  # noqa: E402
from compound_intelligence.core import config  # noqa: E402
from compound_intelligence.data.pipeline import Pipeline  # noqa: E402
from compound_intelligence.data.synthetic import seed_demo_users, write_csvs  # noqa: E402
from compound_intelligence.db.database import Database  # noqa: E402
from compound_intelligence.ml.training import train_all  # noqa: E402


def delete_sqlite_file(url: str) -> None:
    if not url.startswith("sqlite:///") or ":memory:" in url:
        raise SystemExit(f"reset_demo only rebuilds a local SQLite file, not {url}")
    path = Path(url.replace("sqlite:///", "", 1))
    for p in (path, path.with_name(path.name + "-wal"), path.with_name(path.name + "-shm")):
        p.unlink(missing_ok=True)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seed", type=int, default=42, help="random seed (default 42)")
    ap.add_argument("--scale", type=int, default=20,
                    help="data volume: 1 = about 1,000 batches; 20 (default) = about 20,000")
    ap.add_argument("--dir", default=None,
                    help="where to write the CSVs (default: storage/demo_data, or data/sample "
                         "for --scale 1)")
    ap.add_argument("--no-train", action="store_true",
                    help="do not train the predictive models after loading")
    args = ap.parse_args()
    if args.dir is None:
        args.dir = str(config.SAMPLE_DATA_DIR if args.scale == 1
                       else config.storage_dir() / "demo_data")

    started = time.perf_counter()
    url = config.database_url()
    delete_sqlite_file(url)
    for f in config.models_dir().glob("*/*.joblib"):   # models belong to the old data
        f.unlink()
    print(f"Deleted the demo database ({url}) and its trained models.")

    counts = write_csvs(Path(args.dir), args.seed, args.scale)
    print(f"Generated {sum(counts.values()):,} rows (seed {args.seed}, scale {args.scale}) in "
          f"{args.dir}. Loading them takes about {max(10, sum(counts.values()) // 900)} s.")

    db = Database(url)
    ok = True
    for s in Pipeline(db).load_directory(Path(args.dir), uploaded_by="reset_demo.py"):
        ok &= s.succeeded
        print(f"  [{s.status}] {s.dataset}: {s.message}")
        for n in s.notes:
            print("     note:", n)
    print(f"Added {seed_demo_users(db)} demo users.")
    if not args.no_train:
        print("Training the predictive models…")
        train_all(db, log=lambda m: print("  " + m))
    print("Running the alert checks…")
    print("  " + run_checks(db, actor="reset_demo.py").message())
    print(f"Done in {time.perf_counter() - started:.0f} s. "
          f"See {Path(args.dir) / 'PLANTED_SCENARIOS.md'} for what the data contains.")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
