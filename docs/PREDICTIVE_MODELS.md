# Predictive models (Phase 4)

ILLUSTRATIVE SYNTHETIC DATA. These are not actual TCM data, approved specifications or real
compound science.

Compound Intelligence trains three models on the integrated database. They support decisions
and never make them. They do not approve or reject batches, change settings or schedules, or
replace a lab test.

| Capability | What it predicts | Baseline | Advanced models | Chosen by |
|---|---|---|---|---|
| Lab property regression | First **hardness** result (Shore A) of a batch | Compound average | Ridge regression; gradient boosting | Lowest validation MAE |
| Quality-risk classification | Chance a batch **fails at least one first lab test** | Compound failure rate (smoothed) | Logistic regression; gradient boosting | Highest validation average precision, plus an evidence gate |
| Process anomaly detection | Unusual **mixer** readings | Single-reading rule (any reading more than 3.5 robust spreads from usual) | Isolation forest on all readings together | Shown side by side |

Hardness was chosen because almost every batch has a hardness result (about 19,700 in the
demo). It also depends on both the recipe and the process conditions.

## Inputs

All inputs are known when the batch leaves the mixer:
- **Recipe:** compound, polymer type and eight phr loadings from the formulation version.
- **Process:** mixer, shift, batch weight, dump temperature, mix time, rotor speed, ram
  pressure, and energy per kg.
- **Mixer condition:**
  - days since the mixer's last preventive maintenance, counting only maintenance that had
    already started;
  - the mixer's temperature shift: the median of its previous 50 batches minus the median of
    all its earlier batches.

Deliberately excluded (each with its reason in `ml/features.py` and on the page):
- batch status, because it is set from lab results;
- any lab result or test count;
- specification limits and target hardness;
- batch date, operator, order or customer;
- material lot;
- cycle time.

## Preventing leakage

1. **No outcome-derived inputs** (tested).
2. **First results only.** Retests exist because a first result failed, so they are excluded.
   Lab results with a data-quality warning are not used as outcomes.
3. **Time-based split.** The most recent 15% of labelled batches form the test set. Training
   batches must have started before the cutoff *and* had their result known before it. In the
   demo, 79 hardness and 101 risk batches just before the cutoff are dropped for this reason.
4. **Model selection inside the training period only**, with 4 expanding time-ordered folds.
   Later data never trains a model that is scored on earlier data, and the same label-timing
   rule applies inside the folds.
5. **All preprocessing in scikit-learn pipelines**: imputation, scaling and encoding are
   learned from training rows only. Baselines use training data only.
6. **Prediction ranges** come from out-of-fold validation errors, never the test set.
7. **Anomaly thresholds** are set on the reference period (earliest 60% of batches) only.
8. **Backward-looking features.** Mixer-condition inputs use earlier records only (tested by
   changing later data and checking nothing earlier moves).

## Unknown and missing inputs

- **Unseen categories** (a new compound or mixer) are encoded as unknown: the one-hot encoder
  ignores them, and gradient boosting treats them as missing.
- **Missing numbers** are filled with the training median, plus a missing indicator, for the
  linear models; gradient boosting handles gaps natively.
- **Out-of-range numbers** (outside the 1st to 99th percentile seen in training) are flagged.

The page lists every unknown, missing or out-of-range input next to the estimate.

## Uncertainty

- **Hardness:** a split-conformal 90% range (estimate ± the 90th percentile of out-of-fold
  absolute errors). The test period reports how often it held, overall and per mixer.
- **Risk:** probability bands (Low below 5%, Medium 5–20%, High 20% or more; illustrative),
  plus a calibration table of predicted versus observed failure rates.

## Results on the demo data (seed 42, 20,000 batches)

Training covers 2 Dec 2024 to 14 Aug 2025 (16,625 batches); the test period runs 14 Aug to
29 Sep 2025 (2,948 batches). Mixer MIX-02 drifts hot from 24 Jul (planted scenario A), so the
test period contains a process change that is mostly larger than anything seen in training.

**Hardness** (MAE in Shore A):

| Model | Validation MAE | Test MAE | Test R² |
|---|---|---|---|
| Compound average (baseline) | 0.99 | 2.33 | 0.72 |
| Ridge regression (chosen) | 0.98 | 1.69 | 0.88 |
| Gradient boosting | 1.01 | 1.60 | 0.89 |

| Test period | MAE | Average error | Inside the 90% range |
|---|---|---|---|
| MIX-01, MIX-03, MIX-04 | 0.95–0.99 | about +0.05 | 89–91% |
| MIX-02 (drifting) | 4.16 | −4.16 (too low) | 9% |

Where the process is stable, the model is as accurate as the lab noise allows, and its range
holds. On the drifting mixer it under-estimates and says so: inputs are flagged as outside
the training range, and the residual chart shows MIX-02 moving away from zero. Ridge was
chosen on validation; gradient boosting did slightly better on test. The choice was not
revisited, because choosing on the test set would make it a second validation set.

**Quality risk:** the evidence gate passed. That means 19,676 judged batches, 81 failures in
training, 540 in test, one validation fold with at least 10 failures, and a validation
average-precision gain of 0.08 over the baseline (0.05 needed).

| Model | Validation avg. precision | Test avg. precision | Test ROC AUC | Test Brier |
|---|---|---|---|---|
| Compound failure rate (baseline) | 0.04 | 0.19 | 0.52 | 0.18 |
| Logistic regression (chosen) | 0.12 | 0.97 | 0.99 | 0.05 |
| Gradient boosting | 0.06 | 0.58 | 0.84 | 0.17 |

The model put 450 of 535 hardness failures in the High band, and 0 of 3 tensile failures from
the off-grade lot (scenario B), which no input describes. Probabilities run low when
conditions shift: batches predicted at 20–50% failed 82% of the time.

**Anomalies:**

| Detector | Reference period (false alarms) | Maintenance overdue | Not overdue |
|---|---|---|---|
| Single-reading rule | 0.1% | 25% | 0.1% |
| Isolation forest | 1.0% (by design) | 32% | 1.2% |

Measured against the generator's own drift (used only in tests), the isolation forest flags
61% and the rule 54% of MIX-02 batches running 12 °C or more hot, but few below 8 °C. Small sustained
drifts are surfaced instead by the per-mixer "last 50 batches versus usual" messages.

## Honest caveats

- **The temperature-shift input was added after a first run.** That run showed the hardness
  model missing the MIX-02 drift on the test period. Adding the input lowered test MAE from
  2.11 to 1.69, and moved the risk model from "not deployed" (validation gain 0.004) to
  "deployed". It is a generic, leakage-free condition feature, but because the test period
  informed the decision, the test results above are somewhat optimistic. A fresh hold-out
  period, or new data, is needed for an unbiased figure.
- **Most test failures come from one planted cause.** The risk model's high test scores mostly
  reflect learning that cause.
- **Small data:** with the 1,000-batch sample (`--scale 1`) there are too few failures, so the
  risk model is correctly not deployed.
- **Importance is not causation.** Permutation importance on the test set shows what each
  model relies on, not what would change a result.

## Versioning and persistence

- Each training run saves `storage/models/<target>/<target>-vNNN.joblib` and a
  `model_registry` row with the following:
  - algorithm and training rows;
  - fingerprint of the exact training data;
  - inputs and their training ranges;
  - every metric;
  - the file's SHA-256;
  - Python, scikit-learn and pandas versions.
- A new model retires the previous Active one in the same transaction. A partial unique index
  allows only one Active model per target.
- A risk run that fails the gate retires the old model and records the reason.
- On load, the file hash is checked; a missing or altered file is refused. A scikit-learn
  version mismatch is shown as a warning.
- Manual estimates on the page are written to the `predictions` table as an audit trail.
