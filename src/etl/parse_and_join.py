"""
Parses Freddie Mac pipe-delimited origination and performance files,
applies basic data quality rules, joins them on loan sequence number,
and writes the result as partitioned Parquet.

Runs locally via: spark-submit src/etl/parse_and_join.py
Runs on EMR via:  same script, different input/output paths (S3)
"""

import argparse
import sys
from pathlib import Path

from pyspark.sql import SparkSession, DataFrame
from pyspark.sql import functions as F
from pyspark.sql import types as T


# Freddie Mac origination file schema (32 columns, pipe-delimited, no header)
# Mapped from the January 2026 SFLLD User Guide
ORIG_SCHEMA = T.StructType([
    T.StructField("credit_score", T.IntegerType()),
    T.StructField("first_payment_date", T.StringType()),
    T.StructField("first_time_homebuyer", T.StringType()),
    T.StructField("maturity_date", T.StringType()),
    T.StructField("msa", T.StringType()),
    T.StructField("mi_pct", T.IntegerType()),
    T.StructField("num_units", T.IntegerType()),
    T.StructField("occupancy_status", T.StringType()),
    T.StructField("orig_cltv", T.IntegerType()),
    T.StructField("orig_dti", T.IntegerType()),
    T.StructField("orig_upb", T.DoubleType()),
    T.StructField("orig_ltv", T.IntegerType()),
    T.StructField("orig_interest_rate", T.DoubleType()),
    T.StructField("channel", T.StringType()),
    T.StructField("ppm_flag", T.StringType()),
    T.StructField("amortization_type", T.StringType()),
    T.StructField("property_state", T.StringType()),
    T.StructField("property_type", T.StringType()),
    T.StructField("postal_code", T.StringType()),
    T.StructField("loan_sequence_number", T.StringType()),
    T.StructField("loan_purpose", T.StringType()),
    T.StructField("orig_loan_term", T.IntegerType()),
    T.StructField("num_borrowers", T.IntegerType()),
    T.StructField("seller_name", T.StringType()),
    T.StructField("servicer_name", T.StringType()),
    T.StructField("super_conforming_flag", T.StringType()),
    T.StructField("pre_relief_refi_seq", T.StringType()),
    T.StructField("special_eligibility_program", T.StringType()),
    T.StructField("relief_refinance_indicator", T.StringType()),
    T.StructField("property_valuation_method", T.StringType()),
    T.StructField("io_indicator", T.StringType()),
    T.StructField("mi_cancellation_indicator", T.StringType()),
])

# Freddie Mac monthly performance file schema (32 columns, pipe-delimited, no header)
PERF_SCHEMA = T.StructType([
    T.StructField("loan_sequence_number", T.StringType()),
    T.StructField("monthly_reporting_period", T.StringType()),
    T.StructField("current_upb", T.DoubleType()),
    T.StructField("delinquency_status", T.StringType()),
    T.StructField("loan_age", T.IntegerType()),
    T.StructField("remaining_months", T.IntegerType()),
    T.StructField("defect_settlement_date", T.StringType()),
    T.StructField("modification_flag", T.StringType()),
    T.StructField("zero_balance_code", T.StringType()),
    T.StructField("zero_balance_date", T.StringType()),
    T.StructField("current_interest_rate", T.DoubleType()),
    T.StructField("current_non_interest_bearing_upb", T.DoubleType()),
    T.StructField("ddlpi", T.StringType()),
    T.StructField("mi_recoveries", T.DoubleType()),
    T.StructField("net_sale_proceeds", T.StringType()),
    T.StructField("non_mi_recoveries", T.DoubleType()),
    T.StructField("total_expenses", T.DoubleType()),
    T.StructField("legal_costs", T.DoubleType()),
    T.StructField("maintenance_costs", T.DoubleType()),
    T.StructField("taxes_and_insurance", T.DoubleType()),
    T.StructField("misc_expenses", T.DoubleType()),
    T.StructField("actual_loss", T.DoubleType()),
    T.StructField("cumulative_modification_cost", T.DoubleType()),
    T.StructField("step_modification_flag", T.StringType()),
    T.StructField("payment_deferral_flag", T.StringType()),
    T.StructField("estimated_ltv", T.IntegerType()),
    T.StructField("zero_balance_removal_upb", T.DoubleType()),
    T.StructField("delinquent_accrued_interest", T.DoubleType()),
    T.StructField("delinquency_due_to_disaster", T.StringType()),
    T.StructField("borrower_assistance_status", T.StringType()),
    T.StructField("current_month_mod_cost", T.DoubleType()),
    T.StructField("interest_bearing_upb", T.DoubleType()),
])


def create_spark_session(app_name: str = "earlybird-etl") -> SparkSession:
    return (
        SparkSession.builder
        .appName(app_name)
        .config("spark.sql.adaptive.enabled", "true")
        .getOrCreate()
    )


def read_pipe_delimited(
    spark: SparkSession,
    path: str,
    schema: T.StructType,
) -> DataFrame:
    """Read a pipe-delimited text file with a known schema.

    Freddie Mac files have no header row and use | as the delimiter.
    Some performance files have a trailing pipe, which Spark handles
    as an extra null column. We read with the defined schema and let
    Spark drop anything beyond the expected column count.
    """
    return (
        spark.read
        .option("delimiter", "|")
        .option("header", "false")
        .option("mode", "PERMISSIVE")
        .schema(schema)
        .csv(path)
    )


def clean_origination(df: DataFrame) -> DataFrame:
    """Replace Freddie Mac sentinel values with nulls so they don't
    pollute downstream aggregations or model training."""
    return (
        df
        # 9999 means credit score not available
        .withColumn(
            "credit_score",
            F.when(F.col("credit_score") == 9999, None)
            .otherwise(F.col("credit_score"))
        )
        # 999 means DTI not available
        .withColumn(
            "orig_dti",
            F.when(F.col("orig_dti") == 999, None)
            .otherwise(F.col("orig_dti"))
        )
        # 999 means LTV not available
        .withColumn(
            "orig_ltv",
            F.when(F.col("orig_ltv") == 999, None)
            .otherwise(F.col("orig_ltv"))
        )
        .withColumn(
            "orig_cltv",
            F.when(F.col("orig_cltv") == 999, None)
            .otherwise(F.col("orig_cltv"))
        )
        # 999 means MI % not available; 0 means no MI
        .withColumn(
            "mi_pct",
            F.when(F.col("mi_pct") == 999, None)
            .otherwise(F.col("mi_pct"))
        )
        # 99 means num_units not available
        .withColumn(
            "num_units",
            F.when(F.col("num_units") == 99, None)
            .otherwise(F.col("num_units"))
        )
        # 99 means num_borrowers not available
        .withColumn(
            "num_borrowers",
            F.when(F.col("num_borrowers") == 99, None)
            .otherwise(F.col("num_borrowers"))
        )
        # Parse origination date from first payment date (YYYYMM)
        .withColumn(
            "origination_date",
            F.to_date(F.col("first_payment_date"), "yyyyMM")
        )
    )


def clean_performance(df: DataFrame) -> DataFrame:
    """Clean performance records and parse dates."""
    return (
        df
        .withColumn(
            "reporting_date",
            F.to_date(F.col("monthly_reporting_period"), "yyyyMM")
        )
        # Standardize delinquency to integer (RA = REO Acquisition gets mapped to -1)
        .withColumn(
            "delinquency_months",
            F.when(F.col("delinquency_status") == "RA", F.lit(-1))
            .when(F.col("delinquency_status") == "", None)
            .otherwise(F.col("delinquency_status").cast(T.IntegerType()))
        )
        # Flag: did this loan prepay in this period?
        # Zero balance code 01 = Prepaid or Matured (Voluntary Payoff)
        .withColumn(
            "is_prepaid",
            F.when(F.col("zero_balance_code") == "01", F.lit(1))
            .otherwise(F.lit(0))
        )
        # Flag: did this loan default in this period?
        # Codes 02, 03, 09, 15, 16 are various default/disposition events
        .withColumn(
            "is_defaulted",
            F.when(
                F.col("zero_balance_code").isin("02", "03", "09", "15", "16"),
                F.lit(1),
            )
            .otherwise(F.lit(0))
        )
    )


def join_orig_perf(
    orig: DataFrame,
    perf: DataFrame,
) -> DataFrame:
    """Join origination to performance on loan sequence number.

    Result is one row per loan per month. We only carry forward the
    origination fields needed for feature engineering and model training.
    Keeping the full origination record would bloat the dataset.
    """
    orig_cols = [
        "loan_sequence_number",
        "credit_score",
        "first_time_homebuyer",
        "msa",
        "mi_pct",
        "num_units",
        "occupancy_status",
        "orig_cltv",
        "orig_dti",
        "orig_upb",
        "orig_ltv",
        "orig_interest_rate",
        "channel",
        "property_state",
        "property_type",
        "postal_code",
        "loan_purpose",
        "orig_loan_term",
        "num_borrowers",
        "seller_name",
        "servicer_name",
        "origination_date",
    ]

    perf_cols = [
        "loan_sequence_number",
        "monthly_reporting_period",
        "reporting_date",
        "current_upb",
        "delinquency_status",
        "delinquency_months",
        "loan_age",
        "remaining_months",
        "modification_flag",
        "zero_balance_code",
        "zero_balance_date",
        "current_interest_rate",
        "estimated_ltv",
        "interest_bearing_upb",
        "is_prepaid",
        "is_defaulted",
    ]

    orig_subset = orig.select(orig_cols)
    perf_subset = perf.select(perf_cols)

    return perf_subset.join(
        orig_subset,
        on="loan_sequence_number",
        how="inner",
    )


def main():
    parser = argparse.ArgumentParser(description="Parse and join Freddie Mac loan data")
    parser.add_argument(
        "--orig-path",
        default="data/raw/*/sample_orig_*.txt",
        help="Glob path to origination files",
    )
    parser.add_argument(
        "--perf-path",
        default="data/raw/*/sample_perf_*.txt",  
        help="Glob path to performance files",
    )
    parser.add_argument(
        "--output-path",
        default="data/processed/joined",
        help="Output path for joined Parquet files",
    )
    args = parser.parse_args()

    spark = create_spark_session()

    print(f"Reading origination data from: {args.orig_path}")
    orig_raw = read_pipe_delimited(spark, args.orig_path, ORIG_SCHEMA)
    orig = clean_origination(orig_raw)
    orig_count = orig.count()
    print(f"Origination records: {orig_count:,}")

    print(f"Reading performance data from: {args.perf_path}")
    perf_raw = read_pipe_delimited(spark, args.perf_path, PERF_SCHEMA)
    perf = clean_performance(perf_raw)
    perf_count = perf.count()
    print(f"Performance records: {perf_count:,}")

    print("Joining origination and performance data...")
    joined = join_orig_perf(orig, perf)
    joined_count = joined.count()
    print(f"Joined records: {joined_count:,}")

    # Repartition to a small number of files for local runs.
    # On EMR we partition by property_state for S3 query performance.
    print(f"Writing joined data to: {args.output_path}")
    (
        joined
        .repartition(8)
        .write
        .mode("overwrite")
        .parquet(args.output_path)
    )

    print("Done.")
    spark.stop()


if __name__ == "__main__":
    main()
