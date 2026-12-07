"""Train the predictive models on the data currently in the database.

Trains the hardness model, the batch quality-risk model (only offered for use if the data
holds enough failures to learn from and test on) and the mixer anomaly detector, saves each
to storage/models and records it in the model register. Takes about half a minute on the
20,000-batch demo. All data is synthetic and illustrative.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from compound_intelligence.db.database import Database  # noqa: E402
from compound_intelligence.ml.training import train_all  # noqa: E402

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--seed", type=int, default=0, help="random seed for the models")
    args = ap.parse_args()
    train_all(Database(), seed=args.seed)
