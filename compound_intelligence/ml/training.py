"""Train every predictive model in one go: hardness, quality risk and process anomalies."""
from __future__ import annotations

import time

from compound_intelligence.db import repositories
from compound_intelligence.db.database import Database
from compound_intelligence.ml import anomaly, supervised
from compound_intelligence.ml.features import load_model_data
from compound_intelligence.ml.registry import TrainResult


def train_all(db: Database, seed: int = 0, log=print) -> list[TrainResult]:
    started = time.perf_counter()
    data = load_model_data(db)
    if data.frame.empty:
        raise ValueError("There are no batches in the database. Load data first.")
    log(f"Loaded {len(data.frame):,} batches for modelling.")
    results = []
    for name, fn in (("Hardness", lambda: supervised.train_property_model(db, data, seed)),
                     ("Quality risk", lambda: supervised.train_risk_model(db, data, seed)),
                     ("Process anomalies", lambda: anomaly.train(
                         db, data, repositories.equipment(db, "Internal Mixer"), seed))):
        t0 = time.perf_counter()
        res = fn()
        state = "active" if res.deployed else "not deployed: " + res.summary.get("reason", "")
        log(f"  {name}: {res.model_id} ({state}) in {time.perf_counter() - t0:.1f} s")
        results.append(res)
    db.audit("train_models", "; ".join(f"{r.model_id} deployed={r.deployed}" for r in results))
    log(f"Done in {time.perf_counter() - started:.1f} s.")
    return results
