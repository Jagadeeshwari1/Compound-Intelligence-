"""Read and write the model register (``model_registry``) and the prediction log.

A trained model is a file on disk plus one row here describing it: what it predicts, how it
was trained, how well it did on held-out data and where the file is. At most one model per
target is Active (enforced by a partial unique index); training a replacement retires the
previous one in the same transaction, so the register is never left with two or none by
accident.
"""
from __future__ import annotations

import json
import re
from datetime import datetime

import pandas as pd
from sqlalchemy import func, select, update

from compound_intelligence.db.database import Database


def next_version(db: Database, target: str) -> int:
    t = db.app["model_registry"]
    with db.connect() as conn:
        ids = conn.execute(select(t.c.model_id).where(t.c.target == target)).scalars().all()
    nums = [int(m.group(1)) for i in ids if (m := re.search(r"-v(\d+)$", i))]
    return max(nums, default=0) + 1


def register(db: Database, row: dict, activate: bool, retire_previous: bool | None = None
             ) -> None:
    """Insert a model row. With ``activate`` the previous Active model for the target is
    retired and this one becomes Active; otherwise it is stored as a Candidate.
    ``retire_previous`` (default: same as ``activate``) retires the Active model even when the
    new one is not activated, e.g. when the latest data no longer supports a reliable model."""
    t = db.app["model_registry"]
    values = dict(row)
    for key in ("feature_list_json", "feature_ranges_json", "metrics_json"):
        if not isinstance(values[key], str):
            values[key] = json.dumps(values[key], default=str)
    values["status"] = "Active" if activate else "Candidate"
    with db.begin() as conn:
        if activate if retire_previous is None else retire_previous:
            conn.execute(update(t).where(t.c.target == values["target"],
                                         t.c.status == "Active").values(status="Retired"))
        conn.execute(t.insert().values(**values))


def list_models(db: Database, target: str | None = None) -> pd.DataFrame:
    t = db.app["model_registry"]
    stmt = select(t).order_by(t.c.trained_at.desc())
    if target:
        stmt = stmt.where(t.c.target == target)
    with db.connect() as conn:
        return pd.read_sql(stmt, conn)


def active_model(db: Database, target: str) -> dict | None:
    """The Active model row for a target, or the newest Candidate if none is Active (for
    example when the data did not support a reliable model and it was kept for the record).
    JSON columns are decoded."""
    t = db.app["model_registry"]
    with db.connect() as conn:
        row = conn.execute(select(t).where(t.c.target == target, t.c.status == "Active")
                           ).mappings().first()
        if row is None:
            row = conn.execute(select(t).where(t.c.target == target,
                                               t.c.status == "Candidate")
                               .order_by(t.c.trained_at.desc())).mappings().first()
    if row is None:
        return None
    out = dict(row)
    for key in ("feature_list_json", "feature_ranges_json", "metrics_json"):
        out[key.removesuffix("_json")] = json.loads(out[key])
    return out


def record_prediction(db: Database, model_id: str, inputs: dict, value: float, low: float,
                      high: float, out_of_range: bool, batch_id: str | None = None,
                      created_by: str | None = None) -> int:
    """Log a prediction someone asked for (the inputs, the answer and its range)."""
    t = db.app["predictions"]
    with db.begin() as conn:
        res = conn.execute(t.insert().values(
            model_id=model_id, batch_id=batch_id, inputs_json=json.dumps(inputs, default=str),
            predicted_value=float(value), range_low=float(min(low, value)),
            range_high=float(max(high, value)), out_of_range_flag=bool(out_of_range),
            created_by=created_by, created_at=datetime.now().replace(microsecond=0)))
        return int(res.inserted_primary_key[0])


def prediction_count(db: Database) -> int:
    t = db.app["predictions"]
    with db.connect() as conn:
        return int(conn.execute(select(func.count()).select_from(t)).scalar_one())
