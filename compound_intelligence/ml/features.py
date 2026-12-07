"""Model inputs and outcomes, built so that no model can see the answer in advance.

One row per batch. **Inputs** are only things known when the batch leaves the mixer: the
recipe, the mixer and shift, the recorded process conditions, and how long ago the mixer had
preventive maintenance (counted from maintenance that had *already started*). **Outcomes**
come from the laboratory, which tests a batch hours or days later.

Leakage rules (each one has a test in tests/test_ml.py):

* Nothing decided or measured after mixing is an input: not the batch status (set from the
  lab results), not any lab result, not how many tests were run, not the spec limits.
* The hardness outcome is the **first** hardness result. Retests are excluded because a
  batch is retested *because* its first result failed, which would bias the outcome.
* A lab result with a data-quality warning is not used as an outcome.
* Each outcome carries the time it became known (``*_known_at``). The time-based split only
  trains on outcomes that were known before the test period starts.
* Machine-level features look backwards only: days since maintenance uses ``merge_asof``
  with ``direction="backward"``, and the temperature shift uses earlier batches only.
* Batch dates are not inputs: the model would memorise periods instead of learning
  conditions, and every future batch would be outside the range it saw.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from compound_intelligence.db import repositories
from compound_intelligence.db.database import Database

PROPERTY_TEST = "Hardness"
PROPERTY_UNIT = "Shore A"

CATEGORICAL = ["compound_code", "polymer_type", "machine_id", "shift"]
RECIPE = ["carbon_black_phr", "filler_phr", "plasticizer_oil_phr", "zinc_oxide_phr",
          "stearic_acid_phr", "sulfur_phr", "accelerator_phr", "antioxidant_phr"]
PROCESS = ["batch_weight", "dump_temperature", "mix_time_min", "rotor_speed_rpm",
           "ram_pressure_bar", "energy_per_kg", "days_since_pm", "temp_shift"]
NUMERIC = RECIPE + PROCESS
FEATURES = CATEGORICAL + NUMERIC

# Physically possible values for typed-in inputs (the data specification's hard limits for
# process readings; recipe loadings in phr).
INPUT_LIMITS = {
    "batch_weight": (1.0, 1000.0), "dump_temperature": (0.0, 250.0),
    "mix_time_min": (0.1, 120.0), "rotor_speed_rpm": (1.0, 200.0),
    "ram_pressure_bar": (0.0, 20.0), "energy_per_kg": (0.0, 5.0),
    "days_since_pm": (0.0, 3650.0), "temp_shift": (-50.0, 50.0),
    **{c: (0.0, 300.0) for c in RECIPE},
}

FEATURE_LABELS = {
    "compound_code": "Compound", "polymer_type": "Polymer type", "machine_id": "Mixer",
    "shift": "Shift", "carbon_black_phr": "Carbon black (phr)",
    "filler_phr": "Mineral filler (phr)", "plasticizer_oil_phr": "Plasticizer oil (phr)",
    "zinc_oxide_phr": "Zinc oxide (phr)", "stearic_acid_phr": "Stearic acid (phr)",
    "sulfur_phr": "Sulfur (phr)", "accelerator_phr": "Accelerator (phr)",
    "antioxidant_phr": "Antioxidant (phr)", "batch_weight": "Batch weight (kg)",
    "dump_temperature": "Dump temperature (°C)", "mix_time_min": "Mix time (min)",
    "rotor_speed_rpm": "Rotor speed (rpm)", "ram_pressure_bar": "Ram pressure (bar)",
    "energy_per_kg": "Mixing energy per kg (kWh/kg)",
    "days_since_pm": "Days since mixer preventive maintenance",
    "temp_shift": "Mixer temperature shift (°C, recent vs history)",
}

# Columns that exist in the data but are deliberately NOT model inputs, with the reason.
EXCLUDED_INPUTS = {
    "Batch status": "Set from the lab results, so it would give the answer away.",
    "Any lab result, retest or number of tests": "Measured after the batch is made "
        "(the thing being predicted, or a consequence of it).",
    "Specification limits and target hardness": "Acceptance criteria, not measurements; "
        "the model would learn to repeat the specification.",
    "Batch date": "Lets a model memorise periods instead of conditions; every future batch "
        "would be outside the dates it learned from.",
    "Operator": "A personal identifier. Predictions should not be used to judge people.",
    "Order and customer": "Commercial details with no physical link to compound properties.",
    "Material lot": "Lot quality is not measured in the data, and every new lot would be "
        "unknown to the model. Use lot traceability for lot problems.",
    "Cycle time": "Includes waiting for materials or the mill, which is logistics, not "
        "mixing (see the Operations page).",
}


@dataclass
class ModelData:
    """Everything the models need, as one batch-level table plus lookups for the page."""

    frame: pd.DataFrame          # one row per batch: features, outcomes, times
    lab: pd.DataFrame            # first results per batch and test, with the spec in force
    specs: pd.DataFrame          # all specification lines
    formulations: pd.DataFrame


def _num(s: pd.Series) -> pd.Series:
    return pd.to_numeric(s, errors="coerce").astype(float)


def as_categories(df: pd.DataFrame) -> pd.DataFrame:
    """Categorical inputs as plain Python objects with NaN for blanks (what scikit-learn's
    encoders expect, whatever string dtype pandas chose)."""
    out = df.copy()
    for col in CATEGORICAL:
        if col in out.columns:
            vals = out[col].astype(object)
            out[col] = vals.where(pd.notna(vals) & (vals.astype(str).str.strip() != ""),
                                  np.nan)
    return out


def days_since_preventive(batches: pd.DataFrame, events: pd.DataFrame) -> pd.Series:
    """Days from the mixer's most recent preventive maintenance that started *before* the
    batch started. NaN when the data holds no earlier preventive maintenance."""
    out = pd.Series(np.nan, index=batches.index, dtype=float)
    pm = events[events["event_type"] == "Preventive"][["machine_id", "start_time"]].dropna()
    left = batches[["machine_id", "start_time"]].dropna().reset_index()
    if pm.empty or left.empty:
        return out
    left = left.sort_values("start_time")
    right = pm.rename(columns={"start_time": "pm_start"}).sort_values("pm_start")
    merged = pd.merge_asof(left, right, left_on="start_time", right_on="pm_start",
                           by="machine_id", direction="backward", allow_exact_matches=False)
    days = (merged["start_time"] - merged["pm_start"]).dt.total_seconds() / 86400
    out.loc[merged["index"].to_numpy()] = days.to_numpy()
    return out


TREND_WINDOW = 50


def temperature_shift(batches: pd.DataFrame) -> pd.Series:
    """How far a mixer's dump temperature has moved lately: the median of its previous
    ``TREND_WINDOW`` batches minus the median of all its earlier batches. Uses only batches
    that started before this one (the current batch is excluded), so it is known at mixing
    time and describes the mixer's condition rather than this batch."""
    out = pd.Series(np.nan, index=batches.index, dtype=float)
    ordered = batches.sort_values(["start_time", "batch_id"])
    for _, g in ordered.groupby("machine_id"):
        prev = g["dump_temperature"].shift(1)
        recent = prev.rolling(TREND_WINDOW, min_periods=TREND_WINDOW // 2).median()
        history = prev.expanding(min_periods=TREND_WINDOW).median()
        out.loc[g.index] = (recent - history).to_numpy()
    return out


def spec_in_force(results: pd.DataFrame, specs: pd.DataFrame) -> pd.DataFrame:
    """Attach the lower and upper limit valid on each result's test date (blank if none)."""
    res = results.copy()
    res["lower_limit"] = np.nan
    res["upper_limit"] = np.nan
    if res.empty or specs.empty:
        return res
    sp = specs.copy()
    sp["effective_from"] = pd.to_datetime(sp["effective_from"], errors="coerce")
    sp["effective_to"] = pd.to_datetime(sp["effective_to"], errors="coerce")
    m = res.reset_index().merge(sp[["compound_code", "test_type", "lower_limit", "upper_limit",
                                    "effective_from", "effective_to"]],
                                on=["compound_code", "test_type"], how="inner",
                                suffixes=("_x", ""))
    day = m["test_date"].dt.normalize()
    ok = (m["effective_from"] <= day) & (m["effective_to"].isna() | (m["effective_to"] >= day))
    m = m[ok].sort_values("effective_from").drop_duplicates("index", keep="last")
    res.loc[m["index"], "lower_limit"] = _num(m["lower_limit"]).to_numpy()
    res.loc[m["index"], "upper_limit"] = _num(m["upper_limit"]).to_numpy()
    return res


def first_results(lab: pd.DataFrame, batches: pd.DataFrame, specs: pd.DataFrame
                  ) -> pd.DataFrame:
    """The first result of each test type for each batch, with the spec in force and whether
    it was out of spec. Retests (later results of the same test) are dropped."""
    if lab.empty:
        cols = ["batch_id", "test_type", "test_date", "result_value", "needs_review",
                "compound_code", "lower_limit", "upper_limit", "out_of_spec"]
        return pd.DataFrame(columns=cols)
    first = (lab.sort_values(["test_date", "test_id"])
             .drop_duplicates(["batch_id", "test_type"], keep="first").copy())
    first["result_value"] = _num(first["result_value"])
    first = first.merge(batches[["batch_id", "compound_code"]], on="batch_id", how="inner")
    first = spec_in_force(first, specs)
    v, lo, hi = first["result_value"], first["lower_limit"], first["upper_limit"]
    has_spec = lo.notna() | hi.notna()
    out = (lo.notna() & (v < lo)) | (hi.notna() & (v > hi))
    first["out_of_spec"] = np.where(has_spec & v.notna(), out, np.nan)
    return first.reset_index(drop=True)


def build_frame(batches: pd.DataFrame, forms: pd.DataFrame, lab: pd.DataFrame,
                specs: pd.DataFrame, events: pd.DataFrame) -> ModelData:
    b = batches.copy()
    for col in ("batch_weight", "dump_temperature", "mix_time_min", "rotor_speed_rpm",
                "ram_pressure_bar", "energy_kwh"):
        b[col] = _num(b[col])
    b["start_time"] = pd.to_datetime(b["start_time"], errors="coerce")
    b = b[b["start_time"].notna()]
    weight = b["batch_weight"].where(b["batch_weight"] > 0)
    b["energy_per_kg"] = b["energy_kwh"] / weight
    b["days_since_pm"] = days_since_preventive(b, events)
    b["temp_shift"] = temperature_shift(b)

    f = forms[["formulation_id", "polymer_type", *RECIPE]].copy()
    for col in RECIPE:
        f[col] = _num(f[col])
    b = b.merge(f, on="formulation_id", how="left")

    lab = lab.copy()
    lab["test_date"] = pd.to_datetime(lab["test_date"], errors="coerce")
    first = first_results(lab, b, specs)
    usable = first[~first["needs_review"].astype(bool) & first["result_value"].notna()]

    hard = usable[usable["test_type"] == PROPERTY_TEST].set_index("batch_id")
    b["hardness"] = b["batch_id"].map(hard["result_value"])
    b["hardness_known_at"] = b["batch_id"].map(hard["test_date"])

    judged = usable[usable["out_of_spec"].notna()]
    if judged.empty:
        b["failed_first_test"] = np.nan
        b["failed_known_at"] = pd.NaT
        b["failed_tests"] = ""
    else:
        g = judged.groupby("batch_id")
        failed = g["out_of_spec"].max().astype(float)
        b["failed_first_test"] = b["batch_id"].map(failed)
        b["failed_known_at"] = b["batch_id"].map(g["test_date"].max())
        names = (judged[judged["out_of_spec"] == 1].groupby("batch_id")["test_type"]
                 .agg(lambda s: ", ".join(sorted(s))))
        b["failed_tests"] = b["batch_id"].map(names).fillna("")
    b = as_categories(b).sort_values(["start_time", "batch_id"]).reset_index(drop=True)
    return ModelData(frame=b, lab=first, specs=specs, formulations=forms)


def load_model_data(db: Database) -> ModelData:
    return build_frame(repositories.batch_process(db), repositories.formulations(db),
                       repositories.lab_results(db), repositories.spec_limits(db),
                       repositories.maintenance_events(db))


# --------------------------------------------------------------------------- splitting

@dataclass
class TimeSplit:
    """A chronological train/test split. ``cutoff`` is the first moment of the test period."""

    train: pd.DataFrame
    test: pd.DataFrame
    cutoff: pd.Timestamp
    dropped_not_yet_known: int   # training-period batches whose result came after cutoff


def time_split(frame: pd.DataFrame, target: str, known_at: str,
               test_fraction: float = 0.15) -> TimeSplit:
    """Most recent ``test_fraction`` of labelled batches (by start time) become the test set.

    Training batches must also have had their outcome *known* before the cutoff, as on the
    day a model trained at the cutoff would really have been built."""
    labelled = frame[frame[target].notna()].sort_values(["start_time", "batch_id"])
    if len(labelled) < 2:
        raise ValueError("Not enough batches with a result to split")
    pos = min(len(labelled) - 1, max(1, int(round(len(labelled) * (1 - test_fraction)))))
    cutoff = labelled["start_time"].iloc[pos]
    before = labelled[labelled["start_time"] < cutoff]
    train = before[before[known_at] < cutoff]
    test = labelled[labelled["start_time"] >= cutoff]
    return TimeSplit(train=train, test=test, cutoff=cutoff,
                     dropped_not_yet_known=len(before) - len(train))


def time_folds(train: pd.DataFrame, known_at: str, n_folds: int = 4
               ) -> list[tuple[pd.Index, pd.Index]]:
    """Expanding-window folds for model selection inside the training period: fold k trains
    on everything before block k (whose outcome was known by then) and validates on block
    k. Later data never trains a model that is scored on earlier data."""
    t = train.sort_values(["start_time", "batch_id"])
    blocks = np.array_split(np.arange(len(t)), n_folds + 1)
    folds = []
    for k in range(1, n_folds + 1):
        val = t.iloc[blocks[k]]
        if val.empty:
            continue
        start = val["start_time"].iloc[0]
        fit = t[(t["start_time"] < start) & (t[known_at] < start)]
        if len(fit) >= 10:
            folds.append((fit.index, val.index))
    return folds
