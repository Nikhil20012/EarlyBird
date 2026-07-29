"""
Trains an XGBoost binary classifier to predict monthly mortgage prepayment.

Uses a temporal train/test split (not random) because in production you
always predict the future from the past. Handles the ~0.9% prepayment
rate via scale_pos_weight.

Outputs:
  - models/xgb_prepayment.json  (model artifact)
  - models/metrics.json         (evaluation metrics)
  - models/feature_importance.csv

Usage: python src/training/train.py
"""

import json
import os
from pathlib import Path

import numpy as np
import pandas as pd
import xgboost as xgb
from sklearn.metrics import (
    roc_auc_score,
    average_precision_score,
    classification_report,
    confusion_matrix,
)
from sklearn.preprocessing import LabelEncoder


FEATURE_COLS = [
    # Origination features
    "credit_score",
    "orig_upb",
    "orig_ltv",
    "orig_cltv",
    "orig_dti",
    "orig_interest_rate",
    "orig_loan_term",
    "num_units",
    "num_borrowers",
    "mi_pct",

    # Time-varying features
    "loan_age",
    "remaining_months",
    "current_upb",
    "current_interest_rate",
    "delinquency_months",

    # Engineered features
    "rate_incentive",
    "market_rate_proxy",
    "burnout_index",
    "ltv_refreshed",
    "has_refi_equity",
    "upb_ratio",
]

# Categorical columns that need encoding
CATEGORICAL_COLS = [
    "channel",
    "loan_purpose",
    "occupancy_status",
    "property_type",
    "first_time_homebuyer",
    "seasoning_bucket",
    "credit_bucket",
    "property_state",
]

TARGET_COL = "target_prepaid"

# Temporal split: train on earlier months, test on later months.
# This mirrors how the model would be used in production.
# Using mid-2025 as cutoff so the test set (late 2025-2026) still
# has enough data while the training set covers the full rate cycle
# from low rates (2020-2021) through the hiking cycle (2022-2024).
TRAIN_CUTOFF = "202506"


def load_and_prepare_data(features_path: str) -> pd.DataFrame:
    """Load parquet features, shift target to fix leakage, and clean nulls.

    The raw target marks the month prepayment HAPPENED, but in that row
    current_upb is already 0 (the loan is gone). In production we predict
    prepayment BEFORE it happens, using last month's features. So we shift
    the target back by one month: each row's target becomes "will this loan
    prepay next month?" Features stay as-is since they represent the
    current state, which is what we'd have at prediction time.
    """
    df = pd.read_parquet(features_path)

    # Sort so the lead/shift is correct per loan
    df = df.sort_values(["loan_sequence_number", "monthly_reporting_period"])

    # Shift target: "will this loan prepay next month?"
    df["target_prepaid"] = (
        df.groupby("loan_sequence_number")["target_prepaid"]
        .shift(-1)
        .fillna(0)
        .astype(int)
    )

    # Drop the last row per loan (no next-month target available)
    # and drop the original termination rows where UPB=0
    df = df[df["current_upb"] > 0]

    # Drop rows missing key numeric features
    required = [TARGET_COL, "credit_score", "orig_ltv", "orig_dti", "loan_age"]
    df = df.dropna(subset=required)

    return df


def encode_categoricals(
    df: pd.DataFrame,
    encoders: dict | None = None,
    fit: bool = True,
) -> tuple[pd.DataFrame, dict]:
    """Label-encode categorical columns. Returns the dataframe and encoder dict.

    In production the encoders from training are reused at serving time
    to handle unseen categories gracefully.
    """
    if encoders is None:
        encoders = {}

    for col in CATEGORICAL_COLS:
        if col not in df.columns:
            continue

        df[col] = df[col].fillna("unknown").astype(str)

        if fit:
            le = LabelEncoder()
            # Include "unknown" in the vocabulary so unseen categories
            # at serving time can map to it
            all_values = list(df[col].unique())
            if "unknown" not in all_values:
                all_values.append("unknown")
            le.fit(all_values)
            df[col] = le.transform(df[col])
            encoders[col] = le
        else:
            le = encoders[col]
            known = set(le.classes_)
            df[col] = df[col].apply(lambda x: x if x in known else "unknown")
            df[col] = le.transform(df[col])

    return df, encoders


def temporal_split(
    df: pd.DataFrame,
    cutoff: str,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Split by monthly_reporting_period. Train <= cutoff, test > cutoff."""
    train = df[df["monthly_reporting_period"] <= cutoff].copy()
    test = df[df["monthly_reporting_period"] > cutoff].copy()
    return train, test


def train_model(
    X_train: pd.DataFrame,
    y_train: pd.Series,
    X_test: pd.DataFrame,
    y_test: pd.Series,
) -> xgb.XGBClassifier:
    """Train XGBoost with parameters tuned for imbalanced prepayment data."""
    neg_count = (y_train == 0).sum()
    pos_count = (y_train == 1).sum()
    imbalance_ratio = neg_count / pos_count

    print(f"Train set: {len(y_train):,} rows, {pos_count:,} positives ({pos_count/len(y_train):.2%})")
    print(f"Test set:  {len(y_test):,} rows, {(y_test==1).sum():,} positives ({(y_test==1).sum()/len(y_test):.2%})")
    print(f"Imbalance ratio: {imbalance_ratio:.1f}:1")

    model = xgb.XGBClassifier(
        n_estimators=500,
        max_depth=5,
        learning_rate=0.03,
        subsample=0.7,
        colsample_bytree=0.7,
        scale_pos_weight=imbalance_ratio,
        min_child_weight=10,
        gamma=1.0,
        reg_alpha=0.5,
        reg_lambda=2.0,
        eval_metric="aucpr",
        early_stopping_rounds=30,
        random_state=42,
        n_jobs=-1,
    )

    model.fit(
        X_train, y_train,
        eval_set=[(X_test, y_test)],
        verbose=25,
    )

    return model


def evaluate_model(
    model: xgb.XGBClassifier,
    X_test: pd.DataFrame,
    y_test: pd.Series,
) -> dict:
    """Compute classification metrics. Focus on AUC-PR since the data is
    heavily imbalanced and we care more about ranking than raw accuracy."""
    y_prob = model.predict_proba(X_test)[:, 1]
    y_pred = model.predict(X_test)

    roc_auc = roc_auc_score(y_test, y_prob)
    pr_auc = average_precision_score(y_test, y_prob)
    cm = confusion_matrix(y_test, y_pred)

    metrics = {
        "roc_auc": round(roc_auc, 4),
        "pr_auc": round(pr_auc, 4),
        "confusion_matrix": cm.tolist(),
        "test_size": len(y_test),
        "test_positive_rate": round((y_test == 1).mean(), 4),
    }

    print(f"\nROC AUC:    {roc_auc:.4f}")
    print(f"PR AUC:     {pr_auc:.4f}")
    print(f"\nConfusion matrix:")
    print(cm)
    print(f"\n{classification_report(y_test, y_pred, target_names=['no_prepay', 'prepay'])}")

    return metrics


def save_feature_importance(
    model: xgb.XGBClassifier,
    feature_names: list[str],
    output_path: str,
):
    """Save feature importance ranked by gain."""
    importance = model.get_booster().get_score(importance_type="gain")

    rows = []
    for fname, gain in importance.items():
        rows.append({"feature": fname, "gain": round(gain, 2)})

    imp_df = pd.DataFrame(rows).sort_values("gain", ascending=False)
    imp_df.to_csv(output_path, index=False)
    print(f"\nTop 10 features by gain:")
    print(imp_df.head(10).to_string(index=False))


def main():
    features_path = "data/processed/features"
    output_dir = Path("models")
    output_dir.mkdir(exist_ok=True)

    print("Loading feature data...")
    df = load_and_prepare_data(features_path)
    print(f"Loaded {len(df):,} records")

    print("\nEncoding categorical features...")
    df, encoders = encode_categoricals(df, fit=True)

    all_features = FEATURE_COLS + CATEGORICAL_COLS
    available = [c for c in all_features if c in df.columns]

    print(f"\nSplitting on temporal cutoff: {TRAIN_CUTOFF}")
    train_df, test_df = temporal_split(df, TRAIN_CUTOFF)

    X_train = train_df[available].fillna(0)
    y_train = train_df[TARGET_COL]
    X_test = test_df[available].fillna(0)
    y_test = test_df[TARGET_COL]

    print("\nTraining XGBoost...")
    model = train_model(X_train, y_train, X_test, y_test)

    print("\nEvaluating...")
    metrics = evaluate_model(model, X_test, y_test)

    # Save artifacts
    model_path = str(output_dir / "xgb_prepayment.json")
    model.save_model(model_path)
    print(f"\nModel saved to {model_path}")

    metrics_path = str(output_dir / "metrics.json")
    with open(metrics_path, "w") as f:
        json.dump(metrics, f, indent=2)
    print(f"Metrics saved to {metrics_path}")

    save_feature_importance(
        model, available,
        str(output_dir / "feature_importance.csv"),
    )

    # Save encoder mapping for serving
    encoder_map = {}
    for col, le in encoders.items():
        encoder_map[col] = le.classes_.tolist()
    with open(str(output_dir / "label_encoders.json"), "w") as f:
        json.dump(encoder_map, f, indent=2)
    print(f"Label encoders saved to {output_dir / 'label_encoders.json'}")


if __name__ == "__main__":
    main()