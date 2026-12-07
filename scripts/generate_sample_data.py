"""Generate the illustrative sample CSV files into data/sample/."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from compound_intelligence.core import config  # noqa: E402
from compound_intelligence.data.synthetic import write_csvs  # noqa: E402

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default=str(config.SAMPLE_DATA_DIR))
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()
    counts = write_csvs(Path(args.out), args.seed)
    for k, v in counts.items():
        print(f"{k:24s} {v:6,d} rows")
    print(f"Written to {args.out} (illustrative synthetic data)")
