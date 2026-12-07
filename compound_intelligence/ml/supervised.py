"""Supervised models: hardness prediction (regression) and batch quality risk
(classification).

How every model is chosen and judged:

1. **Time-based split.** The most recent 15% of batches with a result are the test set and
   are touched once, at the end. Training uses only earlier batches whose result was already
   known when the test period began.
2. **Model selection inside the training period** with expanding time-ordered folds
   (train on the past, validate on the next block). The baseline and the advanced models are
   compared on the same folds; the winner is the one with the best average validation score.
3. **The test set** then reports how the chosen model, and every alternative, did on batches
   none of them had seen. The saved model is exactly the one that was tested.

Predictions are estimates from historical patterns. They are never guaranteed outcomes,
never an engineering approval and never a reason to skip a lab test.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.base import clone

from compound_intelligence.db.database import Database
from compound_intelligence.ml import registry
from compound_intelligence.ml.estimators import (
    ALGORITHM_NAMES,
    classification_candidates,
    regression_candidates,
)
from compound_intelligence.ml.evaluation import (
    calibration_table,
    check_inputs,
    classification_metrics,
    conformal_half_width,
    feature_ranges,
    importance,
    regression_metrics,
    risk_band,
)
from compound_intelligence.ml.features import (
    EXCLUDED_INPUTS,
    FEATURES,
    PROPERTY_UNIT,
    ModelData,
    TimeSplit,
    as_categories,
    time_folds,
    time_split,
)
from compound_intelligence.ml.registry import TrainResult

INTERVAL_LEVEL = 0.90
SCALE = (0.0, 100.0)          # Shore A hardness runs from 0 to 100
N_FOLDS = 4

# Minimum evidence before a quality-risk model is trusted (illustrative, documented).
RISK_GATE = {
    "min_labelled_batches": 500,     # batches with a judged first test
    "min_train_failures": 50,        # failed batches the model can learn from
    "min_test_failures": 20,         # failed batches to test it on
    "min_fold_failures": 10,         # a validation fold counts only with this many failures
    "min_ap_gain": 0.05,             # must beat the compound-average baseline by this much
}

PROPERTY_LIMITATIONS = [
    "Learned from synthetic, illustrative data; it says nothing about real compounds.",
    "Estimates the first hardness result only. It does not replace the lab test.",
    "Inputs outside the range seen in the past data (flagged on the page) make the estimate "
    "less reliable; gradient boosting in particular cannot extrapolate beyond that range.",
    "The range is built from past errors. If the process changes, actual results can fall "
    "outside it more often than stated; the test-period coverage shows how often it held.",
    "Important inputs are associations in past data, not proof of cause.",
]

RISK_LIMITATIONS = [
    "Learned from synthetic, illustrative data.",
    "A probability from past patterns, not a verdict: a low risk is no promise of a pass, "
    "and a high risk does not mean the batch failed. Only the lab result decides.",
    "Failures caused by something the inputs do not describe, such as an off-grade material "
    "lot, are largely invisible to this model; use traceability for those.",
    "Trained when failures were rare, so probabilities can be too low when conditions shift; "
    "the table of estimated risk against what really happened shows how far off it was.",
    "Important inputs are associations in past data, not proof of cause.",
]


def _split_info(split: TimeSplit, folds) -> dict:
    tr, te = split.train, split.test
    return {"train_rows": int(len(tr)), "test_rows": int(len(te)),
            "train_from": str(tr["start_time"].min()), "train_to": str(tr["start_time"].max()),
            "cutoff": str(split.cutoff), "test_to": str(te["start_time"].max()),
            "dropped_not_yet_known": int(split.dropped_not_yet_known),
            "validation_folds": len(folds)}


def _fold_scores(candidates, train, y, folds, score_fn, predict_fn, fold_ok=lambda y: True):
    """Validation score of every candidate on every usable fold, plus out-of-fold
    predictions (used for prediction ranges)."""
    out = {}
    for name, est in candidates.items():
        scores, oof = [], []
        for fit_idx, val_idx in folds:
            yv = y.loc[val_idx]
            if y.loc[fit_idx].nunique() < 2:   # e.g. no failures yet: nothing to learn
                continue
            m = clone(est).fit(train.loc[fit_idx, FEATURES], y.loc[fit_idx])
            p = predict_fn(m, train.loc[val_idx, FEATURES])
            oof.append(pd.Series(p, index=val_idx))
            if fold_ok(yv):
                scores.append(score_fn(yv, p))
        out[name] = {"scores": scores, "oof": pd.concat(oof) if oof else pd.Series(dtype=float)}
    return out


def _predict_reg(m, X):
    return m.predict(X)


def _predict_proba(m, X):
    return m.predict_proba(X)[:, 1]


# ------------------------------------------------------------------------- hardness

def train_property_model(db: Database, data: ModelData, seed: int = 0) -> TrainResult:
    frame = data.frame
    split = time_split(frame, "hardness", "hardness_known_at")
    train, test = split.train, split.test
    folds = time_folds(train, "hardness_known_at", N_FOLDS)
    if not folds:
        raise ValueError("Not enough hardness results to train a model")
    y, yt = train["hardness"].astype(float), test["hardness"].astype(float)
    cands = regression_candidates(seed)
    cv = _fold_scores(cands, train, y, folds,
                      lambda a, b: regression_metrics(a, b)["mae"], _predict_reg)
    selected = min(cands, key=lambda n: np.mean(cv[n]["scores"]))

    fitted, rows = {}, []
    for name, est in cands.items():
        fitted[name] = clone(est).fit(train[FEATURES], y)
        tm = regression_metrics(yt, fitted[name].predict(test[FEATURES]))
        rows.append({"name": name, "label": ALGORITHM_NAMES[name],
                     "cv_mae": round(float(np.mean(cv[name]["scores"])), 3),
                     "cv_mae_by_fold": [round(s, 3) for s in cv[name]["scores"]],
                     "test": tm})
    model = fitted[selected]
    oof = cv[selected]["oof"]
    half = conformal_half_width((oof - y.loc[oof.index]).abs(), INTERVAL_LEVEL)
    pred_t = model.predict(test[FEATURES])
    covered = np.abs(pred_t - yt.to_numpy()) <= half
    ranges = feature_ranges(train[FEATURES])
    imp = importance(model, test, yt, "neg_mean_absolute_error", seed)
    summary = {
        "task": "regression", "target_label": f"Hardness ({PROPERTY_UNIT}), first lab result",
        "unit": PROPERTY_UNIT, "selected": selected, "selected_label": ALGORITHM_NAMES[selected],
        "selection_rule": f"Lowest average error (MAE) over {len(folds)} time-ordered "
                          "validation folds inside the training period",
        "candidates": rows, "test": next(r["test"] for r in rows if r["name"] == selected),
        "interval": {"level": INTERVAL_LEVEL, "half_width": round(half, 3),
                     "test_coverage": round(float(covered.mean()), 3)},
        "split": _split_info(split, folds), "importance": imp,
        "excluded_inputs": EXCLUDED_INPUTS, "limitations": PROPERTY_LIMITATIONS,
        "test_predictions": _test_sample(test, pred_t, "hardness"),
        "test_by_mixer": _by_mixer(test, pred_t, half),
    }
    bundle = {"kind": "regression", "model": model, "features": FEATURES, "ranges": ranges,
              "half_width": half, "level": INTERVAL_LEVEL, "summary": summary}
    model_id = registry.save(
        db, "hardness", bundle, algorithm=_algorithm(model, selected),
        training_rows=len(train), snapshot=registry.data_hash(train[["batch_id", *FEATURES,
                                                                     "hardness"]]),
        features=FEATURES, ranges=ranges, metrics=summary, activate=True)
    return TrainResult("hardness", model_id, True, summary)


def _by_mixer(test: pd.DataFrame, pred, half: float) -> list[dict]:
    """Test-period accuracy and range coverage for each mixer: shows where the model holds
    up and where conditions moved away from what it learned."""
    d = pd.DataFrame({"machine_id": test["machine_id"].astype(object).fillna("Not recorded"),
                      "err": np.asarray(pred, float) - test["hardness"].astype(float)})
    rows = []
    for m, g in d.groupby("machine_id"):
        rows.append({"machine_id": str(m), "batches": int(len(g)),
                     "mae": round(float(g["err"].abs().mean()), 3),
                     "bias": round(float(g["err"].mean()), 3),
                     "coverage": round(float((g["err"].abs() <= half).mean()), 3)})
    return rows


def _algorithm(model, name: str) -> str:
    est = model.steps[-1][1] if hasattr(model, "steps") else model
    return type(est).__name__ if name != "baseline" else "CompoundAverage"


def _test_sample(test: pd.DataFrame, pred, target: str) -> list[dict]:
    """Daily averages of actual vs predicted in the test period, for the evaluation chart."""
    d = pd.DataFrame({"day": test["start_time"].dt.floor("D").to_numpy(),
                      "actual": test[target].astype(float).to_numpy(),
                      "predicted": np.asarray(pred, float)})
    g = d.groupby("day").mean().reset_index()
    return [{"day": str(r.day.date()), "actual": round(r.actual, 3),
             "predicted": round(r.predicted, 3)} for r in g.itertuples()]


# --------------------------------------------------------------------- quality risk

def risk_data_check(split: TimeSplit | None, labelled: int, folds_ok: int) -> list[dict]:
    g = RISK_GATE
    train_f = int(split.train["failed_first_test"].sum()) if split else 0
    test_f = int(split.test["failed_first_test"].sum()) if split else 0
    return [
        {"check": "Batches with a judged first lab test", "value": labelled,
         "needed": g["min_labelled_batches"], "ok": labelled >= g["min_labelled_batches"]},
        {"check": "Failed batches to learn from (training period)", "value": train_f,
         "needed": g["min_train_failures"], "ok": train_f >= g["min_train_failures"]},
        {"check": "Failed batches to test on (most recent period)", "value": test_f,
         "needed": g["min_test_failures"], "ok": test_f >= g["min_test_failures"]},
        {"check": f"Earlier periods with at least {g['min_fold_failures']} failures to check "
                  "against",
         "value": folds_ok, "needed": 1, "ok": folds_ok >= 1},
    ]


def train_risk_model(db: Database, data: ModelData, seed: int = 0) -> TrainResult:
    frame = data.frame
    target, known = "failed_first_test", "failed_known_at"
    labelled = int(frame[target].notna().sum())
    split, folds, folds_ok = None, [], 0
    if labelled >= 2:
        split = time_split(frame, target, known)
        folds = time_folds(split.train, known, N_FOLDS)
        y_all = split.train[target]
        folds_ok = sum(int(y_all.loc[v].sum()) >= RISK_GATE["min_fold_failures"]
                       for _, v in folds)
    checks = risk_data_check(split, labelled, folds_ok)
    summary = {"task": "classification", "target_label": "Failed at least one first lab test",
               "gate": RISK_GATE, "data_checks": checks, "excluded_inputs": EXCLUDED_INPUTS,
               "limitations": RISK_LIMITATIONS}
    if split is not None:
        summary["split"] = _split_info(split, folds)
    if not all(c["ok"] for c in checks):
        summary["deployed"] = False
        summary["reason"] = ("Not enough labelled failures to train and test a reliable "
                             "risk model: " + "; ".join(
                                 f"{c['check'].lower()} {c['value']} (needs {c['needed']})"
                                 for c in checks if not c["ok"]))
        return _save_risk(db, None, summary, split, deployed=False)

    train, test = split.train, split.test
    y, yt = train[target].astype(int), test[target].astype(int)
    cands = classification_candidates(seed)
    min_f = RISK_GATE["min_fold_failures"]
    cv = _fold_scores(cands, train, y, folds,
                      lambda a, b: classification_metrics(a, b)["average_precision"],
                      _predict_proba, fold_ok=lambda yv: yv.sum() >= min_f)
    mean_ap = {n: float(np.mean(cv[n]["scores"])) for n in cands}
    selected = max(cands, key=lambda n: mean_ap[n])
    fitted, rows = {}, []
    for name, est in cands.items():
        fitted[name] = clone(est).fit(train[FEATURES], y)
        tm = classification_metrics(yt, fitted[name].predict_proba(test[FEATURES])[:, 1])
        rows.append({"name": name, "label": ALGORITHM_NAMES[name],
                     "cv_average_precision": round(mean_ap[name], 3),
                     "cv_ap_by_fold": [round(s, 3) for s in cv[name]["scores"]],
                     "test": tm})
    gain = mean_ap[selected] - mean_ap["baseline"]
    skill_ok = selected != "baseline" and gain >= RISK_GATE["min_ap_gain"]
    checks.append({"check": "Better than the compound-average baseline (validation average "
                            "precision gain)", "value": round(gain, 3),
                   "needed": RISK_GATE["min_ap_gain"], "ok": bool(skill_ok)})
    model = fitted[selected]
    p_test = model.predict_proba(test[FEATURES])[:, 1]
    summary.update({
        "selected": selected, "selected_label": ALGORITHM_NAMES[selected],
        "selection_rule": f"Highest average precision over the validation folds with at "
                          f"least {min_f} failures",
        "candidates": rows, "test": classification_metrics(yt, p_test),
        "calibration": calibration_table(yt, p_test),
        "caught_by_test_type": _caught_by_test(test, p_test),
        "importance": importance(model, test, yt, "average_precision", seed),
        "deployed": bool(skill_ok),
    })
    if not skill_ok:
        summary["reason"] = ("The models did not beat the simple compound-average baseline by "
                             f"at least {RISK_GATE['min_ap_gain']} average precision on "
                             "validation, so no risk model is offered.")
        return _save_risk(db, None, summary, split, deployed=False)
    return _save_risk(db, model, summary, split, deployed=True)


def _caught_by_test(test: pd.DataFrame, p) -> list[dict]:
    """For failed test batches, the share the model put in the High band, by failing test."""
    d = test.assign(p=np.asarray(p, float))
    d = d[d["failed_first_test"] == 1]
    rows = []
    for t in sorted({x for s in d["failed_tests"] for x in str(s).split(", ") if x}):
        part = d[d["failed_tests"].str.contains(t, regex=False)]
        rows.append({"test_type": t, "failed_batches": int(len(part)),
                     "flagged_high": int((part["p"] >= 0.20).sum())})
    return rows


def _save_risk(db, model, summary, split, deployed: bool) -> TrainResult:
    train = split.train if split is not None else pd.DataFrame(columns=["batch_id", *FEATURES])
    ranges = feature_ranges(train[FEATURES]) if len(train) else {"categorical": {},
                                                                  "numeric": {}}
    cols = ["batch_id", *FEATURES] + (["failed_first_test"] if "failed_first_test" in train
                                      else [])
    bundle = {"kind": "classification", "model": model, "features": FEATURES,
              "ranges": ranges, "summary": summary}
    algo = _algorithm(model, summary.get("selected", "")) if model is not None else \
        "Not deployed"
    model_id = registry.save(
        db, "quality_risk", bundle, algorithm=algo, training_rows=len(train),
        snapshot=registry.data_hash(train[cols]), features=FEATURES, ranges=ranges,
        metrics=summary, activate=deployed, retire_previous=True)
    return TrainResult("quality_risk", model_id, deployed, summary)


# ------------------------------------------------------------------------ predicting

def prepare_inputs(rows: pd.DataFrame) -> pd.DataFrame:
    """Model-ready inputs: every expected column present (blank if not supplied)."""
    X = rows.copy()
    for c in FEATURES:
        if c not in X.columns:
            X[c] = np.nan
    X = as_categories(X[FEATURES])
    for c in FEATURES:
        if c not in ("compound_code", "polymer_type", "machine_id", "shift"):
            X[c] = pd.to_numeric(X[c], errors="coerce").astype(float)
    return X


def _add_checks(out: pd.DataFrame, X: pd.DataFrame, ranges: dict) -> pd.DataFrame:
    checks = [check_inputs(X.loc[i], ranges) for i in X.index]
    out["missing"] = [c["missing"] for c in checks]
    out["unseen"] = [c["unseen"] for c in checks]
    out["outside"] = [c["outside"] for c in checks]
    out["too_far"] = [c["too_far"] for c in checks]
    out["caution"] = [bool(c["unseen"] or c["outside"] or c["missing"]) for c in checks]
    return out


def predict_property(bundle: dict, rows: pd.DataFrame, with_checks: bool = True,
                     refuse_far: bool = False) -> pd.DataFrame:
    """Estimated hardness and its range, with plain-language input warnings per row.

    No estimate is given when it would fall off the 0–100 hardness scale, or (with
    ``refuse_far``, used for values typed in by hand) when an input is far outside the range
    the model learned from."""
    X = prepare_inputs(rows)
    pred = bundle["model"].predict(X)
    half = bundle["half_width"]
    out = pd.DataFrame({"predicted": pred, "low": pred - half, "high": pred + half},
                       index=rows.index)
    if not with_checks:
        return out
    out = _add_checks(out, X, bundle["ranges"])
    # no estimate when an input is far outside the training range, or the result would be
    # off the hardness scale: the model would only be guessing
    far = (out["predicted"] < SCALE[0]) | (out["predicted"] > SCALE[1])
    if refuse_far:
        far |= out["too_far"].map(bool)
    out.loc[far, ["predicted", "low", "high"]] = np.nan
    out["no_estimate"] = far
    out[["low", "high"]] = out[["low", "high"]].clip(*SCALE)
    return out


def predict_risk(bundle: dict, rows: pd.DataFrame, with_checks: bool = True) -> pd.DataFrame:
    """Estimated chance of failing a first lab test, its band and input warnings per row."""
    X = prepare_inputs(rows)
    p = bundle["model"].predict_proba(X)[:, 1]
    out = pd.DataFrame({"probability": p, "band": [risk_band(v) for v in p]},
                       index=rows.index)
    return _add_checks(out, X, bundle["ranges"]) if with_checks else out
