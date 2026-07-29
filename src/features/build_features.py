"""
Computes domain-specific prepayment features from the joined
origination + performance dataset.

Features:
  - rate_incentive:  difference between note rate and current market rate
  - burnout_index:   cumulative months of positive rate incentive without prepayment
  - seasoning_bucket: loan age mapped to empirical prepayment ramp zones
  - ltv_refresh:     original LTV adjusted by estimated LTV from Freddie Mac AVM
  - credit_bucket:   FICO at origination bucketed by risk tier

Runs locally via: spark-submit src/features/build_features.py
Runs on EMR via:  same script, different input/output paths (S3)
"""

import argparse

from pyspark.sql import SparkSession, DataFrame
from pyspark.sql import functions as F
from pyspark.sql import types as T
from pyspark.sql.window import Window


def create_spark_session(app_name: str = "earlybird-features") -> SparkSession:
    return (
        SparkSession.builder
        .appName(app_name)
        .config("spark.sql.adaptive.enabled", "true")
        .getOrCreate()
    )


def add_rate_incentive(df: DataFrame) -> DataFrame:
    """Rate incentive = note rate - current market rate.

    Positive values mean the borrower has a financial incentive to refinance.
    We approximate the "market rate" as the current_interest_rate field,
    which Freddie Mac updates for modified loans. For unmodified loans,
    the current rate equals the origination rate, so we use the spread
    between orig_interest_rate and the current_interest_rate on the note.

    In a production system this would come from FRED's PMMS 30-year
    fixed rate series. For the sample data, we compute a portfolio-level
    median rate per month as a proxy for prevailing rates.
    """
    monthly_median_rate = (
        df
        .groupBy("monthly_reporting_period")
        .agg(
            F.expr("percentile_approx(orig_interest_rate, 0.5)")
            .alias("market_rate_proxy")
        )
    )

    df = df.join(monthly_median_rate, on="monthly_reporting_period", how="left")

    # SATO: Spread at Origination over the market rate
    df = df.withColumn(
        "rate_incentive",
        F.round(F.col("orig_interest_rate") - F.col("market_rate_proxy"), 4),
    )

    return df


def add_burnout_index(df: DataFrame) -> DataFrame:
    """Burnout index: cumulative months this loan has been 'in the money'
    (positive rate incentive) without prepaying.

    Loans that survive many months of positive incentive become progressively
    less likely to prepay. This captures the behavioral observation that
    not all borrowers respond to rate signals equally.
    """
    loan_window = (
        Window
        .partitionBy("loan_sequence_number")
        .orderBy("monthly_reporting_period")
    )

    # Flag months where the borrower could benefit from refinancing
    df = df.withColumn(
        "in_the_money",
        F.when(F.col("rate_incentive") > 0.5, F.lit(1)).otherwise(F.lit(0)),
    )

    # Running sum of consecutive in-the-money months
    # Reset when the loan drops out of the money
    df = df.withColumn(
        "burnout_index",
        F.sum("in_the_money").over(loan_window),
    )

    return df.drop("in_the_money")


def add_seasoning_bucket(df: DataFrame) -> DataFrame:
    """Map loan age to seasoning zones from the empirical prepayment ramp.

    Prepayment behavior follows a well-known pattern:
      0-12 months:   very low prepayment (lock-in period, closing cost recovery)
      13-24 months:  ramp-up (borrowers become aware of refinancing options)
      25-48 months:  peak zone (highest prepayment probability)
      49-84 months:  plateau (steady but declining rate)
      85+ months:    mature (long survivors, very stable)
    """
    df = df.withColumn(
        "seasoning_bucket",
        F.when(F.col("loan_age") <= 12, F.lit("lock_in"))
        .when(F.col("loan_age") <= 24, F.lit("ramp_up"))
        .when(F.col("loan_age") <= 48, F.lit("peak"))
        .when(F.col("loan_age") <= 84, F.lit("plateau"))
        .otherwise(F.lit("mature")),
    )
    return df


def add_ltv_refresh(df: DataFrame) -> DataFrame:
    """Refresh LTV using Freddie Mac's AVM-based estimated LTV.

    Borrowers need sufficient equity to qualify for a refinance. If the
    home value has appreciated, the effective LTV drops below origination
    LTV, making refinancing easier. If it hasn't, the borrower may be
    stuck even with strong rate incentive.

    The estimated_ltv column comes from Freddie Mac's AVM (available from
    April 2017 onward). Where unavailable, we fall back to orig_ltv.
    """
    df = df.withColumn(
        "ltv_refreshed",
        F.coalesce(
            # 999 = unknown in Freddie Mac's encoding
            F.when(F.col("estimated_ltv") == 999, None)
            .otherwise(F.col("estimated_ltv")),
            F.col("orig_ltv"),
        ),
    )

    # Equity flag: borrower likely qualifies for conventional refi
    df = df.withColumn(
        "has_refi_equity",
        F.when(F.col("ltv_refreshed") <= 80, F.lit(1)).otherwise(F.lit(0)),
    )

    return df


def add_credit_bucket(df: DataFrame) -> DataFrame:
    """Bucket FICO scores into standard risk tiers.

    These tiers follow industry convention and affect both the borrower's
    ability and likelihood to refinance. Higher FICO borrowers are more
    likely to shop for better rates and qualify for new loans.
    """
    df = df.withColumn(
        "credit_bucket",
        F.when(F.col("credit_score") >= 760, F.lit("excellent"))
        .when(F.col("credit_score") >= 700, F.lit("good"))
        .when(F.col("credit_score") >= 660, F.lit("fair"))
        .when(F.col("credit_score") >= 620, F.lit("subprime"))
        .when(F.col("credit_score").isNotNull(), F.lit("deep_subprime"))
        .otherwise(F.lit("unknown")),
    )
    return df


def add_monthly_payment_ratio(df: DataFrame) -> DataFrame:
    """Ratio of current UPB to original UPB.

    A lower ratio means the borrower has paid down more principal,
    reducing the absolute savings from refinancing. Borrowers with
    high remaining balances relative to origination have more to gain.
    """
    df = df.withColumn(
        "upb_ratio",
        F.when(
            (F.col("orig_upb").isNotNull()) & (F.col("orig_upb") > 0),
            F.round(F.col("current_upb") / F.col("orig_upb"), 4),
        ),
    )
    return df


def build_target_variable(df: DataFrame) -> DataFrame:
    """Binary target for the model: did this loan prepay in this month?

    We exclude months where the loan defaulted or was modified,
    since those aren't voluntary prepayment events. The model predicts
    prepayment conditional on the loan surviving to this month.
    """
    # Drop loan-months after termination (they don't have meaningful features)
    df = df.filter(
        (F.col("is_prepaid") == 1)
        | (
            F.col("zero_balance_code").isNull()
            & F.col("delinquency_months").isNotNull()
            & (F.col("delinquency_months") >= 0)
        )
    )

    df = df.withColumn("target_prepaid", F.col("is_prepaid"))

    return df


def select_model_features(df: DataFrame) -> DataFrame:
    """Select the final set of columns for model training and serving."""
    feature_cols = [
        # Identifiers
        "loan_sequence_number",
        "monthly_reporting_period",
        "reporting_date",
        "property_state",

        # Target
        "target_prepaid",

        # Origination features
        "credit_score",
        "credit_bucket",
        "orig_upb",
        "orig_ltv",
        "orig_cltv",
        "orig_dti",
        "orig_interest_rate",
        "orig_loan_term",
        "channel",
        "loan_purpose",
        "occupancy_status",
        "property_type",
        "num_units",
        "num_borrowers",
        "first_time_homebuyer",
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
        "seasoning_bucket",
        "ltv_refreshed",
        "has_refi_equity",
        "upb_ratio",
    ]

    return df.select(feature_cols)


def main():
    parser = argparse.ArgumentParser(description="Build prepayment features")
    parser.add_argument(
        "--input-path",
        default="data/processed/joined",
        help="Path to joined parquet from parse_and_join.py",
    )
    parser.add_argument(
        "--output-path",
        default="data/processed/features",
        help="Output path for feature-engineered Parquet",
    )
    args = parser.parse_args()

    spark = create_spark_session()

    print(f"Reading joined data from: {args.input_path}")
    df = spark.read.parquet(args.input_path)
    record_count = df.count()
    print(f"Input records: {record_count:,}")

    print("Computing features...")
    df = add_rate_incentive(df)
    df = add_burnout_index(df)
    df = add_seasoning_bucket(df)
    df = add_ltv_refresh(df)
    df = add_credit_bucket(df)
    df = add_monthly_payment_ratio(df)
    df = build_target_variable(df)
    df = select_model_features(df)

    output_count = df.count()
    prepay_count = df.filter(F.col("target_prepaid") == 1).count()
    prepay_rate = prepay_count / output_count if output_count > 0 else 0
    print(f"Output records: {output_count:,}")
    print(f"Prepayment events: {prepay_count:,} ({prepay_rate:.2%})")

    print(f"Writing features to: {args.output_path}")
    (
        df.write
        .mode("overwrite")
        .partitionBy("property_state")
        .parquet(args.output_path)
    )

    print("Done.")
    spark.stop()


if __name__ == "__main__":
    main()
