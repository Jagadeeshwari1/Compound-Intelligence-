"""Load every illustrative sample CSV through the full pipeline (command-line alternative
to the 'Load sample data' button)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from compound_intelligence.core import config  # noqa: E402
from compound_intelligence.data.pipeline import Pipeline  # noqa: E402
from compound_intelligence.db.database import Database  # noqa: E402

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dir", default=str(config.SAMPLE_DATA_DIR))
    ap.add_argument("--reset", action="store_true", help="clear the database first")
    args = ap.parse_args()
    db = Database()
    if args.reset:
        db.reset(actor="load_sample_data.py")
    for s in Pipeline(db).load_directory(Path(args.dir), uploaded_by="load_sample_data.py"):
        print(f"[{s.status}] {s.dataset}: {s.message}")
        for n in s.notes:
            print("   note:", n)
