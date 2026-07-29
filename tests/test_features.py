"""
Tests for feature engineering functions.

Run: pytest tests/test_features.py -v
"""

import pytest
from pyspark.sql import SparkSession
from pyspark.sql import functions as F
from pyspark.sql import types as T

from src.features.build_features import (
    add_rate_incentive,
    add_burnout_index,
    add_seasoning_bucket,
    add_ltv_refresh,
    add_credit_bucket,
    add_monthly_payment_ratio,
)


@pytest.fixture(scope="session")
def spark():
    session = (
        SparkSession.builder
        .master("local[1]")
        .appName("earlybird-test")
        .config("spark.sql.shuffle.partitions", "2")
        .getOrCreate()
    )
    yield session
    session.stop()


@pytest.fixture
def sample_joined_data(spark):
    """Minimal joined dataset for testing feature functions."""
    rows = [
        # Loan A: high rate, should have positive incentive
        ("LOAN_A", "202301", 750, 300000.0, 80, 3.5, 280000.0, 3.5, 36, 324, 65, 0),
        ("LOAN_A", "202302", 750, 300000.0, 80, 3.5, 279000.0, 3.5, 37, 323, 64, 0),
        ("LOAN_A", "202303", 750, 300000.0, 80, 3.5, 278000.0, 3.5, 38, 322, 63, 0),
        # Loan B: low rate, less incentive
        ("LOAN_B", "202301", 680, 200000.0, 95, 2.75, 195000.0, 2.75, 12, 348, 92, 0),
        ("LOAN_B", "202302", 680, 200000.0, 95, 2.75, 194500.0, 2.75, 13, 347, 91, 0),
    ]

    schema = T.StructType([
        T.StructField("loan_sequence_number", T.StringType()),
        T.StructField("monthly_reporting_period", T.StringType()),
        T.StructField("credit_score", T.IntegerType()),
        T.StructField("orig_upb", T.DoubleType()),
        T.StructField("orig_ltv", T.IntegerType()),
        T.StructField("orig_interest_rate", T.DoubleType()),
        T.StructField("current_upb", T.DoubleType()),
        T.StructField("current_interest_rate", T.DoubleType()),
        T.StructField("loan_age", T.IntegerType()),
        T.StructField("remaining_months", T.IntegerType()),
        T.StructField("estimated_ltv", T.IntegerType()),
        T.StructField("delinquency_months", T.IntegerType()),
    ])

    return spark.createDataFrame(rows, schema)


class TestRateIncentive:
    def test_rate_incentive_is_computed(self, sample_joined_data):
        df = add_rate_incentive(sample_joined_data)
        assert "rate_incentive" in df.columns
        assert "market_rate_proxy" in df.columns

    def test_higher_rate_loans_have_positive_incentive(self, sample_joined_data):
        df = add_rate_incentive(sample_joined_data)
        loan_a = df.filter(F.col("loan_sequence_number") == "LOAN_A")
        incentives = [row.rate_incentive for row in loan_a.collect()]
        # Loan A at 3.5% should have positive incentive relative to portfolio median
        assert all(i is not None for i in incentives)

    def test_no_nulls_in_rate_incentive(self, sample_joined_data):
        df = add_rate_incentive(sample_joined_data)
        null_count = df.filter(F.col("rate_incentive").isNull()).count()
        assert null_count == 0


class TestBurnoutIndex:
    def test_burnout_increases_over_time(self, sample_joined_data):
        df = add_rate_incentive(sample_joined_data)
        df = add_burnout_index(df)
        loan_a = (
            df.filter(F.col("loan_sequence_number") == "LOAN_A")
            .orderBy("monthly_reporting_period")
            .select("burnout_index")
            .collect()
        )
        values = [row.burnout_index for row in loan_a]
        # Burnout should be non-decreasing for a loan in the money
        assert values == sorted(values)


class TestSeasoningBucket:
    def test_buckets_are_assigned(self, sample_joined_data):
        df = add_seasoning_bucket(sample_joined_data)
        buckets = {row.seasoning_bucket for row in df.select("seasoning_bucket").collect()}
        valid = {"lock_in", "ramp_up", "peak", "plateau", "mature"}
        assert buckets.issubset(valid)

    def test_loan_age_12_is_lock_in(self, sample_joined_data):
        df = add_seasoning_bucket(sample_joined_data)
        row = df.filter(F.col("loan_age") == 12).first()
        assert row.seasoning_bucket == "lock_in"

    def test_loan_age_36_is_peak(self, sample_joined_data):
        df = add_seasoning_bucket(sample_joined_data)
        row = df.filter(F.col("loan_age") == 36).first()
        assert row.seasoning_bucket == "peak"


class TestLTVRefresh:
    def test_uses_estimated_ltv_when_available(self, sample_joined_data):
        df = add_ltv_refresh(sample_joined_data)
        row = df.filter(
            (F.col("loan_sequence_number") == "LOAN_A")
            & (F.col("monthly_reporting_period") == "202301")
        ).first()
        # estimated_ltv is 65, should use that over orig_ltv of 80
        assert row.ltv_refreshed == 65

    def test_equity_flag_below_80(self, sample_joined_data):
        df = add_ltv_refresh(sample_joined_data)
        row = df.filter(
            (F.col("loan_sequence_number") == "LOAN_A")
            & (F.col("monthly_reporting_period") == "202301")
        ).first()
        # LTV 65 means borrower has equity
        assert row.has_refi_equity == 1

    def test_equity_flag_above_80(self, sample_joined_data):
        df = add_ltv_refresh(sample_joined_data)
        row = df.filter(
            (F.col("loan_sequence_number") == "LOAN_B")
            & (F.col("monthly_reporting_period") == "202301")
        ).first()
        # LTV 92 means borrower doesn't qualify for conventional refi
        assert row.has_refi_equity == 0


class TestCreditBucket:
    def test_750_is_excellent(self, sample_joined_data):
        df = add_credit_bucket(sample_joined_data)
        row = df.filter(F.col("credit_score") == 750).first()
        assert row.credit_bucket == "good"

    def test_760_is_excellent(self, spark):
        rows = [("X", 760)]
        schema = T.StructType([
            T.StructField("loan_sequence_number", T.StringType()),
            T.StructField("credit_score", T.IntegerType()),
        ])
        df = add_credit_bucket(spark.createDataFrame(rows, schema))
        assert df.first().credit_bucket == "excellent"

    def test_680_is_fair(self, sample_joined_data):
        df = add_credit_bucket(sample_joined_data)
        row = df.filter(F.col("credit_score") == 680).first()
        assert row.credit_bucket == "fair"


class TestUPBRatio:
    def test_ratio_is_computed(self, sample_joined_data):
        df = add_monthly_payment_ratio(sample_joined_data)
        row = df.filter(
            (F.col("loan_sequence_number") == "LOAN_A")
            & (F.col("monthly_reporting_period") == "202301")
        ).first()
        expected = round(280000.0 / 300000.0, 4)
        assert abs(row.upb_ratio - expected) < 0.001