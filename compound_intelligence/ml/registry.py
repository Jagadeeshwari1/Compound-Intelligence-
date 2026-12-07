"""Saving and loading trained models.

Each model is one joblib file under ``storage/models/<target>/<model_id>.joblib`` holding the
fitted pipeline and everything needed to use and explain it (inputs, training ranges,
evaluation, prediction-range width, versions). Its SHA-256 is recorded in the model register
and checked on every load, so a file that was changed or swapped is refused.

joblib files can run code when loaded, so the app only loads files it wrote itself and whose
hash matches the register. Never load model files from elsewhere.
"""
from __future__ import annotations

import hashlib
import platform
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import joblib
import pandas as pd
import sklearn

from compound_intelligence.core import config
from compound_intelligence.db import model_registry
from compound_intelligence.db.database import Database

TARGETS = {
    "hardness": "Hardness (first lab result)",
    "quality_risk": "Batch quality risk",
    "process_anomaly": "Mixer process anomalies",
}


@dataclass
class TrainResult:
    target: str
    model_id: str
    deployed: bool
    summary: dict


class ModelIntegrityError(RuntimeError):
    """The model file is missing or does not match the hash in the model register."""


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def data_hash(df: pd.DataFrame) -> str:
    """Fingerprint of the exact training rows, so a model can be tied to its data."""
    hashed = pd.util.hash_pandas_object(df.reset_index(drop=True), index=False)
    return hashlib.sha256(hashed.to_numpy().tobytes()).hexdigest()


def environment() -> dict:
    return {"python": platform.python_version(), "scikit_learn": sklearn.__version__,
            "pandas": pd.__version__}


def save(db: Database, target: str, bundle: dict, *, algorithm: str, training_rows: int,
         snapshot: str, features: list[str], ranges: dict, metrics: dict,
         activate: bool, retire_previous: bool | None = None) -> str:
    """Write the model file and its register row. Returns the new model id."""
    version = model_registry.next_version(db, target)
    model_id = f"{target}-v{version:03d}"
    folder = config.models_dir() / target
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{model_id}.joblib"
    trained_at = datetime.now().replace(microsecond=0)
    bundle = dict(bundle, model_id=model_id, target=target, version=version,
                  trained_at=trained_at.isoformat(), environment=environment())
    joblib.dump(bundle, path, compress=3)
    metrics = dict(metrics, sha256=sha256_file(path), version=version,
                   environment=bundle["environment"])
    model_registry.register(db, {
        "model_id": model_id, "target": target, "algorithm": algorithm[:32],
        "trained_at": trained_at, "training_rows": int(training_rows),
        "data_snapshot_hash": snapshot, "feature_list_json": features,
        "feature_ranges_json": ranges, "metrics_json": metrics,
        "artifact_path": str(path.relative_to(config.storage_dir())),
    }, activate=activate, retire_previous=retire_previous)
    return model_id


def load(db: Database, target: str) -> tuple[dict | None, dict | None]:
    """The current model for a target: (register row, bundle). (None, None) if never trained.
    A register row whose model was not deployed (not enough reliable data) comes back with
    bundle None. Raises ModelIntegrityError if the file is missing or altered."""
    row = model_registry.active_model(db, target)
    if row is None:
        return None, None
    if row["status"] != "Active":
        return row, None
    path = config.storage_dir() / row["artifact_path"]
    if not path.exists():
        raise ModelIntegrityError(f"The model file for {row['model_id']} is missing. "
                                  "Retrain the models.")
    if sha256_file(path) != row["metrics"].get("sha256"):
        raise ModelIntegrityError(f"The model file for {row['model_id']} does not match the "
                                  "model register and was not loaded. Retrain the models.")
    return row, joblib.load(path)


def version_note(row: dict) -> str | None:
    """A warning if the model was trained with a different scikit-learn version."""
    trained = row["metrics"].get("environment", {}).get("scikit_learn")
    if trained and trained != sklearn.__version__:
        return (f"Trained with scikit-learn {trained}; this app runs {sklearn.__version__}. "
                "Retrain to be safe.")
    return None
