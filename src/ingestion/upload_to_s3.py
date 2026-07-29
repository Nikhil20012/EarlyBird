"""
Uploads raw Freddie Mac files to S3 and triggers the Glue Crawler
to register schemas in the Data Catalog.

Usage: python src/ingestion/upload_to_s3.py
"""

import argparse
import glob
import os
import time

import boto3
import yaml


def load_config(config_path: str = "configs/project_config.yaml") -> dict:
    with open(config_path) as f:
        return yaml.safe_load(f)


def ensure_bucket_exists(s3_client, bucket_name: str, region: str):
    """Create the S3 bucket if it doesn't exist."""
    try:
        s3_client.head_bucket(Bucket=bucket_name)
        print(f"Bucket {bucket_name} already exists")
    except s3_client.exceptions.ClientError:
        print(f"Creating bucket {bucket_name} in {region}...")
        if region == "us-east-1":
            s3_client.create_bucket(Bucket=bucket_name)
        else:
            s3_client.create_bucket(
                Bucket=bucket_name,
                CreateBucketConfiguration={"LocationConstraint": region},
            )
        print(f"Bucket created")


def upload_raw_files(s3_client, bucket: str, prefix: str, local_dir: str):
    """Upload all .txt files from the local raw data directory to S3."""
    pattern = os.path.join(local_dir, "**", "*.txt")
    files = glob.glob(pattern, recursive=True)

    if not files:
        print(f"No .txt files found in {local_dir}")
        return 0

    uploaded = 0
    for filepath in sorted(files):
        # Preserve the vintage folder structure in S3
        # e.g. data/raw/sample_2019/sample_orig_2019.txt
        #   -> raw/freddie-mac/sample_2019/sample_orig_2019.txt
        relative = os.path.relpath(filepath, local_dir)
        s3_key = f"{prefix}{relative}"

        file_size_mb = os.path.getsize(filepath) / (1024 * 1024)
        print(f"  Uploading {relative} ({file_size_mb:.1f} MB) -> s3://{bucket}/{s3_key}")
        s3_client.upload_file(filepath, bucket, s3_key)
        uploaded += 1

    return uploaded


def create_glue_database(glue_client, database_name: str):
    """Create the Glue database if it doesn't exist."""
    try:
        glue_client.get_database(Name=database_name)
        print(f"Glue database {database_name} already exists")
    except glue_client.exceptions.EntityNotFoundException:
        print(f"Creating Glue database {database_name}...")
        glue_client.create_database(
            DatabaseInput={
                "Name": database_name,
                "Description": "EarlyBird mortgage prepayment data catalog",
            }
        )
        print(f"Database created")


def create_and_run_crawler(glue_client, config: dict, bucket: str):
    """Create a Glue Crawler for the raw data and run it."""
    crawler_name = config["glue"]["crawler_name"]
    database_name = config["glue"]["database_name"]
    s3_target = f"s3://{bucket}/{config['s3']['raw_prefix']}"

    try:
        glue_client.get_crawler(Name=crawler_name)
        print(f"Crawler {crawler_name} already exists, updating target...")
        glue_client.update_crawler(
            Name=crawler_name,
            Targets={"S3Targets": [{"Path": s3_target}]},
        )
    except glue_client.exceptions.EntityNotFoundException:
        print(f"Creating crawler {crawler_name}...")
        # The IAM role must exist before running this
        role_name = f"earlybird-glue-role"
        glue_client.create_crawler(
            Name=crawler_name,
            Role=role_name,
            DatabaseName=database_name,
            Targets={"S3Targets": [{"Path": s3_target}]},
            Description="Crawls raw Freddie Mac loan files in S3",
        )
        print(f"Crawler created")

    print(f"Starting crawler {crawler_name}...")
    glue_client.start_crawler(Name=crawler_name)

    # Poll until the crawler finishes
    print("Waiting for crawler to complete...")
    while True:
        response = glue_client.get_crawler(Name=crawler_name)
        state = response["Crawler"]["State"]
        if state == "READY":
            last_status = response["Crawler"].get("LastCrawl", {}).get("Status", "UNKNOWN")
            print(f"Crawler finished with status: {last_status}")
            break
        print(f"  Crawler state: {state}")
        time.sleep(15)


def main():
    parser = argparse.ArgumentParser(description="Upload raw data to S3 and run Glue Crawler")
    parser.add_argument(
        "--local-dir",
        default="data/raw",
        help="Local directory containing raw Freddie Mac files",
    )
    parser.add_argument(
        "--skip-crawler",
        action="store_true",
        help="Skip Glue Crawler (useful if just uploading data)",
    )
    args = parser.parse_args()

    config = load_config()
    region = config["project"]["region"]
    bucket = config["s3"]["bucket_name"]

    if "<YOUR_ACCOUNT_ID>" in bucket:
        account_id = boto3.client("sts").get_caller_identity()["Account"]
        bucket = bucket.replace("<YOUR_ACCOUNT_ID>", account_id)
        print(f"Resolved bucket name: {bucket}")

    s3_client = boto3.client("s3", region_name=region)
    ensure_bucket_exists(s3_client, bucket, region)

    print(f"\nUploading files from {args.local_dir}...")
    count = upload_raw_files(s3_client, bucket, config["s3"]["raw_prefix"], args.local_dir)
    print(f"Uploaded {count} files to s3://{bucket}/{config['s3']['raw_prefix']}")

    if not args.skip_crawler:
        glue_client = boto3.client("glue", region_name=region)
        create_glue_database(glue_client, config["glue"]["database_name"])
        create_and_run_crawler(glue_client, config, bucket)
    else:
        print("\nSkipping Glue Crawler (--skip-crawler flag set)")

    print("\nDone.")


if __name__ == "__main__":
    main()