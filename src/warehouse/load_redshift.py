"""
Connects to Redshift, runs the DDL to create the star schema,
and loads data from S3 using COPY commands.

Usage: python src/warehouse/load_redshift.py --password <REDSHIFT_PASSWORD>
"""

import argparse
from pathlib import Path

import psycopg2
import yaml


def load_config(config_path: str = "configs/project_config.yaml") -> dict:
    with open(config_path) as f:
        return yaml.safe_load(f)


def get_connection(config: dict, password: str):
    """Open a connection to the Redshift cluster."""
    rs = config["redshift"]
    conn = psycopg2.connect(
        host=f"{rs['cluster_identifier']}.{config['project']['region']}.redshift.amazonaws.com",
        port=rs["port"],
        dbname=rs["database_name"],
        user=rs["master_username"],
        password=password,
    )
    conn.autocommit = True
    return conn


def run_ddl(conn, ddl_path: str = "src/warehouse/ddl.sql"):
    """Execute the DDL script to create tables and views."""
    ddl = Path(ddl_path).read_text()

    # Split on semicolons and run each statement separately.
    # Skip empty statements and comments-only blocks.
    statements = [s.strip() for s in ddl.split(";") if s.strip()]

    cursor = conn.cursor()
    for i, stmt in enumerate(statements):
        # Skip pure comment blocks
        lines = [l for l in stmt.split("\n") if l.strip() and not l.strip().startswith("--")]
        if not lines:
            continue

        try:
            cursor.execute(stmt)
            print(f"  Statement {i+1}: OK")
        except psycopg2.Error as e:
            print(f"  Statement {i+1}: FAILED - {e.pgerror.strip()}")

    cursor.close()
    print(f"DDL complete ({len(statements)} statements)")


def load_table_from_s3(
    conn,
    table_name: str,
    s3_path: str,
    iam_role: str,
    file_format: str = "PARQUET",
):
    """Run a COPY command to load data from S3 into a Redshift table."""
    sql = f"""
        COPY {table_name}
        FROM '{s3_path}'
        IAM_ROLE '{iam_role}'
        FORMAT AS {file_format};
    """
    cursor = conn.cursor()
    try:
        print(f"  Loading {table_name} from {s3_path}...")
        cursor.execute(sql)
        print(f"  {table_name}: loaded")
    except psycopg2.Error as e:
        print(f"  {table_name}: FAILED - {e.pgerror.strip()}")
    cursor.close()


def verify_counts(conn, tables: list[str]):
    """Print row counts for each table to verify the load."""
    cursor = conn.cursor()
    print("\nRow counts:")
    for table in tables:
        try:
            cursor.execute(f"SELECT COUNT(*) FROM {table}")
            count = cursor.fetchone()[0]
            print(f"  {table}: {count:,}")
        except psycopg2.Error:
            print(f"  {table}: not found or empty")
    cursor.close()


def main():
    parser = argparse.ArgumentParser(description="Load data into Redshift")
    parser.add_argument("--password", required=True, help="Redshift master password")
    parser.add_argument("--iam-role", required=True, help="IAM role ARN for Redshift S3 access")
    parser.add_argument("--skip-ddl", action="store_true", help="Skip DDL creation")
    parser.add_argument("--skip-load", action="store_true", help="Skip data loading")
    args = parser.parse_args()

    config = load_config()
    bucket = config["s3"]["bucket_name"]

    print("Connecting to Redshift...")
    conn = get_connection(config, args.password)
    print("Connected")

    if not args.skip_ddl:
        print("\nRunning DDL...")
        run_ddl(conn)

    if not args.skip_load:
        print("\nLoading data from S3...")

        load_table_from_s3(
            conn,
            "fact_loan_features",
            f"s3://{bucket}/{config['s3']['features_prefix']}",
            args.iam_role,
        )

        load_table_from_s3(
            conn,
            "fact_monthly_performance",
            f"s3://{bucket}/{config['s3']['processed_prefix']}joined/",
            args.iam_role,
        )

    verify_counts(conn, [
        "dim_loan",
        "dim_property",
        "dim_seller_servicer",
        "dim_date",
        "fact_monthly_performance",
        "fact_loan_features",
    ])

    conn.close()
    print("\nDone.")


if __name__ == "__main__":
    main()