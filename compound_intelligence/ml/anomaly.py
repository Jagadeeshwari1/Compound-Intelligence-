"""Mixer process anomaly detection.

"Unusual" is judged against each mixer's own history: every process reading is compared with
that mixer's typical value (median) and typical spread (median absolute deviation) during a
**reference period**, the earliest 60% of batches. Mixers run at different temperatures, so a
reading that is normal for one can be unusual for another.

Two detectors are compared:

* **Baseline rule:** a batch is unusual if any single reading is more than 3.5 typical
  spreads from the mixer's usual value.
* **Isolation forest:** looks at all readings together, so a batch that is a little high on
  temperature, mix time and energy at once can stand out even when no single reading is
  extreme. Its alarm threshold is set so that about 1% of reference batches are flagged.

There is no lab "answer" for anomalies, so the page shows how often each detector flags
batches in the reference period (false alarms by construction) and how flag rates compare
for batches mixed while the mixer's maintenance was overdue, using the maintenance records.
An unusual batch is a prompt to look, not evidence of a fault.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest

from compound_intelligence.db.database import Database
from compound_intelligence.ml import registry
from compound_intelligence.ml.features import ModelData

PARAMS = ["dump_temperature", "mix_time_min", "energy_per_kg", "rotor_speed_rpm",
          "ram_pressure_bar"]
PARAM_LABELS = {"dump_temperature": "Dump temperature", "mix_time_min": "Mix time",
                "energy_per_kg": "Energy per kg", "rotor_speed_rpm": "Rotor speed",
                "ram_pressure_bar": "Ram pressure"}
PARAM_UNITS = {"dump_temperature": "°C", "mix_time_min": "min", "energy_per_kg": "kWh/kg",
               "rotor_speed_rpm": "rpm", "ram_pressure_bar": "bar"}
PARAM_DECIMALS = {"dump_temperature": 1, "mix_time_min": 1, "energy_per_kg": 3,
                  "rotor_speed_rpm": 0, "ram_pressure_bar": 1}
REFERENCE_FRACTION = 0.60
Z_LIMIT = 3.5
REFERENCE_ALARM_RATE = 0.01
MIN_REFERENCE_BATCHES = 30
RECENT_BATCHES = 50
LIMITATIONS = [
    "Learned from synthetic, illustrative data.",
    "Unusual means different from the mixer's own reference period, not wrong. Check the "
    "batch and the mixer before acting.",
    "If the reference period itself contained a problem, that problem looks normal.",
    "Readings that are missing are treated as typical, so a batch with gaps can be missed.",
    "About 1 in 100 normal batches is flagged by design (the reference alarm rate).",
]


def reference_period(frame: pd.DataFrame) -> tuple[pd.DataFrame, pd.Timestamp]:
    b = frame[frame["machine_id"].notna()].sort_values(["start_time", "batch_id"])
    if b.empty:
        raise ValueError("No batches to learn from")
    end = b["start_time"].iloc[min(len(b) - 1, int(len(b) * REFERENCE_FRACTION))]
    return b[b["start_time"] < end], end


def reference_stats(ref: pd.DataFrame) -> dict:
    """Per mixer and reading: typical value (median), typical spread (1.4826 × MAD, so it
    matches a standard deviation for bell-shaped data) and the number of batches."""
    stats = {}
    for machine, g in ref.groupby("machine_id"):
        if len(g) < MIN_REFERENCE_BATCHES:
            continue
        stats[str(machine)] = {}
        for p in PARAMS:
            s = pd.to_numeric(g[p], errors="coerce").dropna()
            if s.empty:
                continue
            med = float(s.median())
            scale = float(1.4826 * (s - med).abs().median())
            if not scale > 0:
                scale = float(s.std()) if s.std() > 0 else 1e-3
            stats[str(machine)][p] = {"median": med, "scale": scale, "n": int(len(s))}
    return stats


def robust_z(df: pd.DataFrame, stats: dict) -> pd.DataFrame:
    z = pd.DataFrame(np.nan, index=df.index, columns=PARAMS)
    for machine, st in stats.items():
        rows = df["machine_id"] == machine
        for p, s in st.items():
            z.loc[rows, p] = (pd.to_numeric(df.loc[rows, p], errors="coerce") - s["median"]) \
                / s["scale"]
    return z


def score(bundle: dict, df: pd.DataFrame, all_reasons: bool = False) -> pd.DataFrame:
    """Anomaly score, both detectors' flags and a plain-language reason. Reasons are written
    for flagged batches (or every batch with ``all_reasons``)."""
    stats = bundle["stats"]
    z = robust_z(df, stats)
    known = df["machine_id"].astype(str).isin(stats.keys())
    s = pd.Series(np.nan, index=df.index)
    if known.any():
        s[known] = -bundle["forest"].score_samples(z[known].fillna(0.0).to_numpy())
    out = pd.DataFrame({
        "anomaly_score": s,
        "flag_forest": (s > bundle["threshold"]) & known,
        "flag_rule": (z.abs() > Z_LIMIT).any(axis=1) & known,
        "no_reference": ~known,
        "missing_readings": z.isna().sum(axis=1).where(known, 0).astype(int),
    }, index=df.index)
    for p in PARAMS:
        out[f"z_{p}"] = z[p]
    want = out["flag_forest"] | out["flag_rule"] | all_reasons
    out["reason"] = ""
    out.loc[~known, "reason"] = "No reference history for this mixer"
    for i in out.index[want & known]:
        out.at[i, "reason"] = _reason(df.loc[i], z.loc[i], stats)
    return out


def _reason(row: pd.Series, z: pd.Series, stats: dict) -> str:
    st = stats[str(row["machine_id"])]
    parts = []
    for p in z.abs().sort_values(ascending=False).index[:3]:
        if pd.isna(z[p]) or abs(z[p]) < 2 or p not in st:
            continue
        diff = float(row[p]) - st[p]["median"]
        nd = PARAM_DECIMALS[p]
        parts.append(f"{PARAM_LABELS[p]} {abs(diff):.{nd}f} {PARAM_UNITS[p]} "
                     f"{'above' if diff > 0 else 'below'} usual "
                     f"({st[p]['median']:.{nd}f} {PARAM_UNITS[p]})")
    return "; ".join(parts) if parts else "Readings close to usual"


def overdue_mask(frame: pd.DataFrame, equipment: pd.DataFrame) -> pd.Series:
    """True for batches mixed after the mixer's maintenance due date (equipment register)."""
    due = equipment.set_index("machine_id")["next_maintenance_due"]
    due = pd.to_datetime(frame["machine_id"].map(due), errors="coerce")
    return (frame["start_time"] > due).fillna(False).astype(bool)


def recent_drift(df: pd.DataFrame, stats: dict, n: int = RECENT_BATCHES) -> list[dict]:
    """For each mixer, how its last ``n`` batches compare with its reference period."""
    rows = []
    for machine, g in df.sort_values("start_time").groupby("machine_id"):
        st = stats.get(str(machine))
        if not st:
            continue
        last = g.tail(n)
        for p, s in st.items():
            v = pd.to_numeric(last[p], errors="coerce").median()
            if pd.isna(v):
                continue
            rows.append({"machine_id": str(machine), "param": p,
                         "label": PARAM_LABELS[p], "unit": PARAM_UNITS[p],
                         "usual": round(s["median"], 4), "recent": round(float(v), 4),
                         "shift": round(float(v) - s["median"], 4),
                         "shift_in_spreads": round((float(v) - s["median"]) / s["scale"], 2)})
    return rows


def _rates(flags: pd.Series, mask: pd.Series) -> dict:
    n = int(mask.sum())
    return {"batches": n, "flagged": int((flags & mask).sum()),
            "rate": round(float((flags & mask).sum() / n), 4) if n else None}


def fit(frame: pd.DataFrame, equipment: pd.DataFrame, seed: int = 0) -> tuple[dict, dict]:
    """Fit the detector on the reference period and evaluate it. Returns (bundle, summary)."""
    ref, ref_end = reference_period(frame)
    stats = reference_stats(ref)
    if not stats:
        raise ValueError("No mixer has enough reference batches")
    ref_known = ref[ref["machine_id"].astype(str).isin(stats.keys())]
    z_ref = robust_z(ref_known, stats).fillna(0.0).to_numpy()
    forest = IsolationForest(n_estimators=300, max_samples=min(512, len(z_ref)),
                             random_state=seed).fit(z_ref)
    ref_scores = -forest.score_samples(z_ref)
    threshold = float(np.quantile(ref_scores, 1 - REFERENCE_ALARM_RATE))
    bundle = {"kind": "anomaly", "stats": stats, "forest": forest, "threshold": threshold,
              "params": PARAMS, "reference_end": str(ref_end)}

    scored = score(bundle, frame)
    in_ref = frame["start_time"] < ref_end
    after = ~in_ref
    overdue = overdue_mask(frame, equipment)
    evaluation = []
    for key, label in (("flag_rule", "Single-reading rule (baseline)"),
                       ("flag_forest", "Isolation forest")):
        f = scored[key]
        evaluation.append({
            "detector": label, "key": key,
            "reference_period": _rates(f, in_ref),
            "after_reference": _rates(f, after),
            "maintenance_overdue": _rates(f, after & overdue),
            "maintenance_not_overdue": _rates(f, after & ~overdue),
        })
    summary = {
        "task": "anomaly", "target_label": "Unusual mixer process readings",
        "selected": "isolation_forest", "selected_label": "Isolation forest",
        "baseline_label": "Single-reading rule (more than 3.5 typical spreads)",
        "params": [PARAM_LABELS[p] for p in PARAMS],
        "reference": {"from": str(ref["start_time"].min()), "to": str(ref_end),
                      "batches": int(len(ref_known)), "mixers": sorted(stats)},
        "threshold": round(threshold, 4), "reference_alarm_rate": REFERENCE_ALARM_RATE,
        "z_limit": Z_LIMIT, "evaluation": evaluation,
        "recent_drift": recent_drift(frame, stats),
        "limitations": LIMITATIONS,
    }
    bundle["summary"] = summary
    return bundle, summary


def train(db: Database, data: ModelData, equipment: pd.DataFrame, seed: int = 0
          ) -> registry.TrainResult:
    bundle, summary = fit(data.frame, equipment, seed)
    ref, _ = reference_period(data.frame)
    ranges = {"stats": bundle["stats"], "threshold": bundle["threshold"]}
    model_id = registry.save(
        db, "process_anomaly", bundle, algorithm="IsolationForest",
        training_rows=summary["reference"]["batches"],
        snapshot=registry.data_hash(ref[["batch_id", "machine_id", *PARAMS]]),
        features=PARAMS, ranges=ranges, metrics=summary, activate=True)
    return registry.TrainResult("process_anomaly", model_id, True, summary)
