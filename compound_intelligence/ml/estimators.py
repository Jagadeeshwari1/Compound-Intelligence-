"""The candidate models: a simple baseline and two more advanced models for each task.

Baselines answer "how well can we do without a model?":
* hardness: the average first hardness result of the same compound in the training period;
* quality risk: the share of the same compound's batches that failed a first test.

Every candidate is a scikit-learn Pipeline, so imputation, scaling and encoding are learned
from the training rows only and applied unchanged to anything predicted later.

Unseen categories (a new compound, a mixer the model never saw) are encoded as "unknown"
rather than raising an error: the one-hot encoder ignores them and the gradient-boosting
encoder treats them as missing. Missing numbers are filled with the training median, and a
"was missing" indicator is added for the linear models; gradient boosting handles gaps
natively. The prediction page still tells the user which inputs were unknown or missing.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, ClassifierMixin, RegressorMixin, TransformerMixin
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingClassifier, HistGradientBoostingRegressor
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression, RidgeCV
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, OrdinalEncoder, StandardScaler

from compound_intelligence.ml.features import CATEGORICAL, NUMERIC

ALGORITHM_NAMES = {
    "baseline": "Compound average (baseline)",
    "linear": "Linear model",
    "boosting": "Gradient boosting",
}


class GroupMeanRegressor(RegressorMixin, BaseEstimator):
    """Predicts the training average of the target for the row's group (e.g. compound);
    rows from a group never seen in training get the overall training average."""

    def __init__(self, group: str = "compound_code"):
        self.group = group

    def fit(self, X: pd.DataFrame, y):
        y = pd.Series(np.asarray(y, dtype=float), index=X.index)
        self.overall_ = float(y.mean())
        self.means_ = y.groupby(X[self.group].astype(object)).mean().to_dict()
        return self

    def predict(self, X: pd.DataFrame):
        return np.array([self.means_.get(g, self.overall_)
                         for g in X[self.group].astype(object)], dtype=float)


class GroupRateClassifier(ClassifierMixin, BaseEstimator):
    """Predicts the training failure rate of the row's group, shrunk towards the overall rate
    (``prior_weight`` pseudo-batches) so small groups do not get extreme rates."""

    def __init__(self, group: str = "compound_code", prior_weight: float = 20.0):
        self.group = group
        self.prior_weight = prior_weight

    def fit(self, X: pd.DataFrame, y):
        y = pd.Series(np.asarray(y, dtype=float), index=X.index)
        self.classes_ = np.array([0, 1])
        self.overall_ = float(y.mean())
        g = y.groupby(X[self.group].astype(object)).agg(["sum", "count"])
        w = self.prior_weight
        self.rates_ = ((g["sum"] + w * self.overall_) / (g["count"] + w)).to_dict()
        return self

    def predict_proba(self, X: pd.DataFrame):
        p = np.array([self.rates_.get(g, self.overall_)
                      for g in X[self.group].astype(object)], dtype=float)
        return np.column_stack([1 - p, p])

    def predict(self, X: pd.DataFrame):
        return (self.predict_proba(X)[:, 1] >= 0.5).astype(int)


class EmptyColumnGuard(TransformerMixin, BaseEstimator):
    """Keeps missing numbers missing (gradient boosting handles them), except a column that
    was entirely empty in training, which becomes a constant 0 so it carries no signal
    (for example a trend input that needs more history than a small training set has)."""

    def fit(self, X, y=None):
        X = np.asarray(X, dtype=float)
        self.empty_ = np.isnan(X).all(axis=0) if len(X) else np.ones(X.shape[1], bool)
        return self

    def transform(self, X):
        X = np.array(X, dtype=float, copy=True)
        X[:, self.empty_] = 0.0
        return X


def _linear_preprocessor() -> ColumnTransformer:
    cat = Pipeline([("fill", SimpleImputer(strategy="constant", fill_value="Not recorded")),
                    ("onehot", OneHotEncoder(handle_unknown="ignore"))])
    num = Pipeline([("fill", SimpleImputer(strategy="median", add_indicator=True,
                                           keep_empty_features=True)),
                    ("scale", StandardScaler())])
    return ColumnTransformer([("cat", cat, CATEGORICAL), ("num", num, NUMERIC)])


def _tree_preprocessor() -> ColumnTransformer:
    cat = OrdinalEncoder(handle_unknown="use_encoded_value", unknown_value=np.nan,
                         encoded_missing_value=np.nan)
    return ColumnTransformer([("cat", cat, CATEGORICAL), ("num", EmptyColumnGuard(), NUMERIC)])


def _categorical_mask() -> list[bool]:
    return [True] * len(CATEGORICAL) + [False] * len(NUMERIC)


def regression_candidates(seed: int = 0) -> dict[str, BaseEstimator]:
    return {
        "baseline": GroupMeanRegressor(),
        "linear": Pipeline([("prep", _linear_preprocessor()),
                            ("model", RidgeCV(alphas=np.logspace(-2, 3, 12)))]),
        "boosting": Pipeline([("prep", _tree_preprocessor()),
                              ("model", HistGradientBoostingRegressor(
                                  max_iter=300, learning_rate=0.06, max_leaf_nodes=31,
                                  min_samples_leaf=20, l2_regularization=1.0,
                                  categorical_features=_categorical_mask(),
                                  early_stopping=False, random_state=seed))]),
    }


def classification_candidates(seed: int = 0) -> dict[str, BaseEstimator]:
    return {
        "baseline": GroupRateClassifier(),
        "linear": Pipeline([("prep", _linear_preprocessor()),
                            ("model", LogisticRegression(C=0.5, max_iter=3000))]),
        "boosting": Pipeline([("prep", _tree_preprocessor()),
                              ("model", HistGradientBoostingClassifier(
                                  max_iter=250, learning_rate=0.05, max_leaf_nodes=15,
                                  min_samples_leaf=30, l2_regularization=1.0,
                                  categorical_features=_categorical_mask(),
                                  early_stopping=False, random_state=seed))]),
    }
