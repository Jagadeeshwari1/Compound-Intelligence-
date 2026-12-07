"""Rebuild the demo from scratch in one command.

1. Deletes the demo SQLite database (preserved upload files are kept).
2. Regenerates the illustrative sample CSVs (fixed seed, so the demo is repeatable).
3. Loads every file through the full pipeline, in dependency order.
4. Adds the fictional demo users.

All data is synthetic and illustrative.
"""
import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from compound_intelligence.core import config  # noqa: E402
from compound_intelligence.data.pipeline import Pipeline  # noqa: E402
from compound_intelligence.data.synthetic import seed_demo_users, write_csvs  # noqa: E402
from compound_intelligence.db.database import Database  # noqa: E402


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
    ap.add_argument("--dir", default=str(config.SAMPLE_DATA_DIR),
                    help="where to write the sample CSVs")
    args = ap.parse_args()

    started = time.perf_counter()
    url = config.database_url()
    delete_sqlite_file(url)
    print(f"Deleted the demo database ({url}).")

    counts = write_csvs(Path(args.dir), args.seed)
    print(f"Generated {sum(counts.values()):,} sample rows with seed {args.seed} in {args.dir}.")

    db = Database(url)
    ok = True
    for s in Pipeline(db).load_directory(Path(args.dir), uploaded_by="reset_demo.py"):
        ok &= s.succeeded
        print(f"  [{s.status}] {s.dataset}: {s.message}")
        for n in s.notes:
            print("     note:", n)
    print(f"Added {seed_demo_users(db)} demo users.")
    print(f"Done in {time.perf_counter() - started:.0f} s. "
          f"See {Path(args.dir) / 'PLANTED_SCENARIOS.md'} for what the data contains.")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
