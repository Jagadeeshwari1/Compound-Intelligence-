"""Plain-language wording for model results, kept apart from the page so it can be tested.

Wording rules: estimates are "estimated", "expected" or "likely", never "will be"; nothing is
called approved, rejected, safe or guaranteed; importance is "relies on", never "causes".
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from compound_intelligence.ml.anomaly import PARAM_DECIMALS
from compound_intelligence.ml.features import ModelData, spec_in_force

DRIFT_SPREADS = 1.5   # a recent median this many typical spreads from usual is worth a look


def spec_for_batch(data: ModelData, batch: pd.Series, test_type: str) -> tuple:
    """(lower, upper) limit for a batch: the spec in force on its first test date, or on its
    start date if it has not been tested."""
    lab = data.lab
    hit = lab[(lab["batch_id"] == batch["batch_id"]) & (lab["test_type"] == test_type)]
    if len(hit):
        r = hit.iloc[0]
        return r["lower_limit"], r["upper_limit"]
    probe = pd.DataFrame({"compound_code": [batch["compound_code"]], "test_type": [test_type],
                          "test_date": [pd.Timestamp(batch["start_time"])]})
    r = spec_in_force(probe, data.specs).iloc[0]
    return r["lower_limit"], r["upper_limit"]


def spec_check(pred: float, low: float, high: float, lower, upper) -> tuple[str, str]:
    """Compare the estimate and its range with the spec. Returns (level, sentence) where
    level is ok / watch / act. This is a screening aid, not a pass or fail."""
    has_lo, has_hi = lower is not None and pd.notna(lower), upper is not None and pd.notna(upper)
    if not (has_lo or has_hi):
        return "watch", "No specification is recorded for this compound, so the estimate " \
                        "cannot be compared with limits."
    if (has_hi and pred > upper) or (has_lo and pred < lower):
        side = f"above the upper limit ({upper:g})" if has_hi and pred > upper else \
            f"below the lower limit ({lower:g})"
        return "act", f"The estimate is {side}. The lab result may well be out of spec; " \
                      "consider prioritising this batch for testing."
    if (has_hi and high > upper) or (has_lo and low < lower):
        side = f"upper limit ({upper:g})" if has_hi and high > upper else \
            f"lower limit ({lower:g})"
        return "watch", f"The estimate is inside the spec, but its range reaches past the " \
                        f"{side}. An out-of-spec result is possible."
    return "ok", "The estimate and its whole range are inside the spec. The lab result " \
                 "still decides."


def actual_vs_range(actual, low: float, high: float, unit: str) -> str | None:
    if actual is None or pd.isna(actual):
        return None
    if low <= actual <= high:
        return f"The actual first result ({actual:.1f} {unit}) fell inside the estimate range."
    side = "above" if actual > high else "below"
    gap = actual - high if actual > high else low - actual
    return (f"The actual first result ({actual:.1f} {unit}) was {gap:.1f} {unit} {side} the "
            "estimate range. Something the model does not see may have differed for this "
            "batch.")


def drift_messages(recent: list[dict]) -> list[tuple[str, str]]:
    """(mixer, sentence) for each mixer whose recent readings moved away from usual."""
    out = []
    df = pd.DataFrame(recent)
    if df.empty:
        return out
    for machine, g in df.groupby("machine_id"):
        big = g[g["shift_in_spreads"].abs() >= DRIFT_SPREADS].sort_values(
            "shift_in_spreads", key=np.abs, ascending=False)
        if big.empty:
            continue
        parts = []
        for r in big.itertuples():
            nd = PARAM_DECIMALS.get(r.param, 1)
            parts.append(f"{r.label.lower()} {abs(r.shift):.{nd}f} {r.unit} "
                         f"{'above' if r.shift > 0 else 'below'} its usual "
                         f"{r.usual:.{nd}f} {r.unit}")
        out.append((machine, f"{machine}: over its last 50 batches, " + "; ".join(parts) + "."))
    return out


def stale_data_note(trained_at, last_processed) -> str | None:
    """A note when data was loaded after the models were trained."""
    try:
        t, p = pd.Timestamp(trained_at), pd.Timestamp(last_processed)
    except (TypeError, ValueError):
        return None
    if pd.isna(t) or pd.isna(p) or p <= t:
        return None
    return ("Data has been loaded since these models were trained, so they have not learned "
            "from it. Retrain on the Model details tab to include it.")
