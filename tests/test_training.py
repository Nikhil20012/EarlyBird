"""
Tests for training pipeline logic.

Run: pytest tests/test_training.py -v
"""

import json
from pathlib import Path

import pandas as pd
import pytest

from src.training.train import (
    encode_categoricals,
    temporal_split,
    CATEGORICAL_COLS,
)


@pytest.fixture
def sample_feature_df():
    """Small dataframe mimicking the feature parquet output."""
    return pd.DataFrame({
        "loan_sequence_number": ["A", "A", "A", "B", "B", "B"],
        "monthly_reporting_period": ["202301", "202302", "202506", "202301", "202302", "202507"],
        "target_prepaid": [0, 0, 1, 0, 0, 0],
        "credit_score": [750, 750, 750, 680, 680, 680],
        "orig_ltv": [80, 80, 80, 95, 95, 95],
        "orig_dti": [35, 35, 35, 42, 42, 42],
        "loan_age": [36, 37, 41, 12, 13, 18],
        "channel": ["R", "R", "R", "C", "C", "C"],
        "loan_purpose": ["P", "P", "P", "N", "N", "N"],
        "occupancy_status": ["P", "P", "P", "P", "P", "P"],
        "property_type": ["SF", "SF", "SF", "CO", "CO", "CO"],
        "first_time_homebuyer": ["N", "N", "N", "Y", "Y", "Y"],
        "seasoning_bucket": ["peak", "peak", "peak", "lock_in", "ramp_up", "ramp_up"],
        "credit_bucket": ["good", "good", "good", "fair", "fair", "fair"],
        "property_state": ["CA", "CA", "CA", "TX", "TX", "TX"],
    })


class TestTemporalSplit:
    def test_split_respects_cutoff(self, sample_feature_df):
        train, test = temporal_split(sample_feature_df, "202506")
        # Periods <= 202506 go to train
        assert all(train["monthly_reporting_period"] <= "202506")
        # Periods > 202506 go to test
        assert all(test["monthly_reporting_period"] > "202506")

    def test_no_data_lost_in_split(self, sample_feature_df):
        train, test = temporal_split(sample_feature_df, "202506")
        assert len(train) + len(test) == len(sample_feature_df)

    def test_split_with_no_test_data(self, sample_feature_df):
        # Cutoff after all data
        train, test = temporal_split(sample_feature_df, "203001")
        assert len(train) == len(sample_feature_df)
        assert len(test) == 0


class TestEncodeCategoricals:
    def test_all_categoricals_are_encoded(self, sample_feature_df):
        df, encoders = encode_categoricals(sample_feature_df, fit=True)
        for col in CATEGORICAL_COLS:
            if col in df.columns:
                assert df[col].dtype in ("int64", "int32"), f"{col} should be integer after encoding"

    def test_encoders_are_returned(self, sample_feature_df):
        _, encoders = encode_categoricals(sample_feature_df, fit=True)
        assert len(encoders) > 0
        assert "channel" in encoders

    def test_reuse_encoders_on_new_data(self, sample_feature_df):
        _, encoders = encode_categoricals(sample_feature_df.copy(), fit=True)

        # New data with same categories
        new_df = sample_feature_df.head(2).copy()
        encoded_df, _ = encode_categoricals(new_df, encoders=encoders, fit=False)

        for col in CATEGORICAL_COLS:
            if col in encoded_df.columns:
                assert encoded_df[col].dtype in ("int64", "int32")

    def test_unknown_category_handled(self, sample_feature_df):
        _, encoders = encode_categoricals(sample_feature_df.copy(), fit=True)

        # New data with an unseen category
        new_df = pd.DataFrame({
            "channel": ["Z"],  # never seen in training
            "loan_purpose": ["P"],
            "occupancy_status": ["P"],
            "property_type": ["SF"],
            "first_time_homebuyer": ["N"],
            "seasoning_bucket": ["peak"],
            "credit_bucket": ["good"],
            "property_state": ["CA"],
        })
        encoded_df, _ = encode_categoricals(new_df, encoders=encoders, fit=False)
        # Should not raise, unknown maps to "unknown"
        assert len(encoded_df) == 1


class TestModelArtifacts:
    """Verify that training produces the expected output files."""

    def test_model_file_exists(self):
        assert Path("models/xgb_prepayment.json").exists(), "Run train.py before running this test"

    def test_metrics_file_valid_json(self):
        path = Path("models/metrics.json")
        if not path.exists():
            pytest.skip("Run train.py first")
        metrics = json.loads(path.read_text())
        assert "roc_auc" in metrics
        assert "pr_auc" in metrics
        assert 0 <= metrics["roc_auc"] <= 1

    def test_feature_importance_file(self):
        path = Path("models/feature_importance.csv")
        if not path.exists():
            pytest.skip("Run train.py first")
        df = pd.read_csv(path)
        assert "feature" in df.columns
        assert "gain" in df.columns
        assert len(df) > 0

    def test_label_encoders_file(self):
        path = Path("models/label_encoders.json")
        if not path.exists():
            pytest.skip("Run train.py first")
        encoders = json.loads(path.read_text())
        assert "channel" in encoders
        assert isinstance(encoders["channel"], list)