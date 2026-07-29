# Folder Guide

## configs/

AWS configuration files: S3 bucket names, Redshift cluster parameters, EMR cluster specs, SageMaker training settings. Anything that changes between environments lives here. Secrets (passwords, keys) go in `configs/secrets.yaml` which is gitignored.

## docs/

Project documentation. Architecture decision records, the Freddie Mac data dictionary, and this guide.

## notebooks/

Jupyter notebooks for exploratory data analysis and prototyping. These are scratch work and are not part of the production pipeline. Useful for understanding the Freddie Mac data layout, testing feature engineering ideas, and validating model behavior before wiring things into EMR/SageMaker.

## scripts/

One-off helper scripts. AWS access checker, environment setup, data download instructions, Redshift cluster spin-up/spin-down. These are operational tools, not pipeline code.

## src/ingestion/

Uploads raw Freddie Mac pipe-delimited files to the S3 landing zone and triggers the Glue Crawler to register schemas in the Data Catalog. This is the entry point of the pipeline.

## src/etl/

PySpark jobs that run on EMR. Joins origination records with monthly performance records, handles data quality (null FICO scores, missing servicer transfers, loan status corrections), and produces clean intermediate tables. The heavy lifting of the pipeline happens here.

## src/features/

Feature engineering logic, kept separate from the ETL join/clean step for clarity. Computes domain-specific features: rate incentive, burnout index, seasoning position, refreshed LTV, geographic risk scores. Output goes to the feature mart in Redshift.

## src/warehouse/

Redshift DDL scripts for the star schema (dimension and fact tables), COPY commands to load data from S3, and any analytical views or materialized views used by downstream consumers.

## src/training/

SageMaker training script and entry point. Defines the XGBoost model, hyperparameter configuration, evaluation metrics (AUC, calibration), and model artifact packaging.

## src/serving/

Lambda function that loads the trained model artifact and handles prediction requests from API Gateway. Takes loan characteristics and current market rate as input, returns prepayment probability and risk tier.

## src/orchestration/

AWS Step Functions state machine definition (JSON/YAML). Defines the DAG: S3 check -> Glue Crawler -> EMR job -> Redshift load -> SageMaker training -> endpoint update. Includes error handling and retry logic.

## tests/

Unit tests for feature engineering logic, integration tests for the ETL pipeline, and validation tests for model input/output contracts.