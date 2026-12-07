"""Model scoring, prediction ranges, feature importance and input checks.

Wording rule for everything this module feeds to the page: importance measures how much a
model's accuracy depends on an input. It is an association in historical data, not proof
that changing the input would change the result.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd
from sklearn.inspection import permutation_importance
from sklearn.metrics import (
    average_precision_score,
    brier_score_loss,
    mean_absolute_error,
    r2_score,
    roc_auc_score,
)

from compound_intelligence.ml.features import CATEGORICAL, FEATURE_LABELS, FEATURES, NUMERIC


def _num(v: float) -> str:
    """Readable number for messages: one decimal (none for large values)."""
    return f"{v:,.0f}" if abs(v) >= 1000 else f"{v:.1f}"


def _round(x: float, nd: int = 3) -> float | None:
    return None if x is None or not np.isfinite(x) else round(float(x), nd)


# ------------------------------------------------------------------------------ metrics

def regression_metrics(y, pred) -> dict:
    y, pred = np.asarray(y, float), np.asarray(pred, float)
    err = pred - y
    return {"rows": int(len(y)), "mae": _round(mean_absolute_error(y, pred)),
            "rmse": _round(math.sqrt(np.mean(err ** 2))),
            "r2": _round(r2_score(y, pred)) if len(y) > 1 else None,
            "bias": _round(err.mean()),
            "within_2": _round(np.mean(np.abs(err) <= 2.0))}


RISK_BANDS = ((0.20, "High"), (0.05, "Medium"), (0.0, "Low"))   # illustrative thresholds


def risk_band(p: float) -> str:
    if p is None or not np.isfinite(p):
        return "Unknown"
    return next(label for cut, label in RISK_BANDS if p >= cut)


def classification_metrics(y, p) -> dict:
    y, p = np.asarray(y, int), np.asarray(p, float)
    pos = int(y.sum())
    both = 0 < pos < len(y)
    high = p >= RISK_BANDS[0][0]
    caught = int((high & (y == 1)).sum())
    return {"rows": int(len(y)), "failures": pos, "failure_rate": _round(y.mean()),
            "average_precision": _round(average_precision_score(y, p)) if both else None,
            "roc_auc": _round(roc_auc_score(y, p)) if both else None,
            "brier": _round(brier_score_loss(y, p, pos_label=1)) if len(y) else None,
            "high_band_batches": int(high.sum()),
            "high_band_precision": _round(caught / high.sum()) if high.sum() else None,
            "high_band_recall": _round(caught / pos) if pos else None}


def calibration_table(y, p, bins=(0, 0.05, 0.2, 0.5, 1.0)) -> list[dict]:
    """Predicted vs observed failure rate per probability band (how honest the risk is)."""
    df = pd.DataFrame({"y": np.asarray(y, int), "p": np.asarray(p, float)})
    df["band"] = pd.cut(df["p"], bins=list(bins), include_lowest=True)
    out = []
    for band, g in df.groupby("band", observed=True):
        out.append({"band": f"{band.left:.0%}–{band.right:.0%}", "batches": int(len(g)),
                    "avg_predicted": _round(g["p"].mean()),
                    "observed": _round(g["y"].mean())})
    return out


# ------------------------------------------------------------------ prediction ranges

def conformal_half_width(abs_residuals, level: float = 0.9) -> float:
    """Split-conformal half-width: with residuals from data the model did not train on, about
    ``level`` of new results fall within prediction ± half-width, *if* the future resembles
    those residuals. The test set reports how often that held."""
    r = np.sort(np.asarray(abs_residuals, float))
    r = r[np.isfinite(r)]
    if len(r) == 0:
        return float("nan")
    k = min(len(r), math.ceil((len(r) + 1) * level))
    return float(r[k - 1])


# ---------------------------------------------------------------- feature importance

def importance(model, X: pd.DataFrame, y, scoring: str, seed: int = 0,
               repeats: int = 5) -> list[dict]:
    """Permutation importance on held-out data, per original input (a whole categorical
    input is shuffled at once). ``drop`` is how much the score worsens when that input's
    values are shuffled between batches; near zero means the model barely uses it."""
    res = permutation_importance(model, X[FEATURES], y, scoring=scoring, n_repeats=repeats,
                                 random_state=seed, n_jobs=1)
    rows = [{"feature": f, "label": FEATURE_LABELS[f], "drop": _round(m, 4),
             "spread": _round(s, 4)}
            for f, m, s in zip(FEATURES, res.importances_mean, res.importances_std,
                               strict=True)]
    return sorted(rows, key=lambda r: -(r["drop"] or 0))


# ------------------------------------------------------------------------ input checks

def feature_ranges(X: pd.DataFrame) -> dict:
    """What the model saw in training: the values of each category and the spread of each
    number. Used to warn when a prediction is asked for outside that experience."""
    out = {"categorical": {}, "numeric": {}}
    for c in CATEGORICAL:
        out["categorical"][c] = sorted(str(v) for v in X[c].dropna().unique())
    for c in NUMERIC:
        s = pd.to_numeric(X[c], errors="coerce").dropna()
        out["numeric"][c] = ({"min": _round(s.min(), 4), "p01": _round(s.quantile(.01), 4),
                              "median": _round(s.median(), 4), "p99": _round(s.quantile(.99), 4),
                              "max": _round(s.max(), 4)} if len(s) else None)
    return out


# An input more than this many training-range widths beyond the range gets no estimate: the
# model would only be extrapolating (a linear model can return impossible values there).
FAR_FACTOR = 0.5


def check_inputs(row: pd.Series, ranges: dict) -> dict[str, list[str]]:
    """Plain-language warnings for one input row: missing values, categories the model never
    saw, and numbers outside the range seen in training (1st to 99th percentile)."""
    missing, unseen, outside, too_far = [], [], [], []
    for c in CATEGORICAL:
        v = row.get(c)
        if v is None or (isinstance(v, float) and np.isnan(v)) or str(v).strip() == "":
            missing.append(FEATURE_LABELS[c])
        elif str(v) not in set(ranges["categorical"].get(c, [])):
            unseen.append(f"{FEATURE_LABELS[c]} {v}")
    for c in NUMERIC:
        v = pd.to_numeric(pd.Series([row.get(c)]), errors="coerce").iloc[0]
        r = ranges["numeric"].get(c)
        if pd.isna(v):
            missing.append(FEATURE_LABELS[c])
        elif r and (v < r["p01"] or v > r["p99"]):
            outside.append(f"{FEATURE_LABELS[c]} {_num(v)} (training range "
                           f"{_num(r['p01'])}–{_num(r['p99'])})")
            width = max(r["p99"] - r["p01"], abs(r["median"]) * 0.1, 1e-6)
            if v < r["p01"] - FAR_FACTOR * width or v > r["p99"] + FAR_FACTOR * width:
                too_far.append(f"{FEATURE_LABELS[c]} {_num(v)}")
    return {"missing": missing, "unseen": unseen, "outside": outside, "too_far": too_far}
