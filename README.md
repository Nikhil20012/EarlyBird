<div align="center">

# 🏦 EarlyBird

**Mortgage prepayment risk modeling on AWS with Freddie Mac loan-level data**

[![Python](https://img.shields.io/badge/Python-3.10+-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![Amazon S3](https://img.shields.io/badge/Amazon_S3-Data_Lake-569A31?style=flat-square&logo=amazons3&logoColor=white)](https://aws.amazon.com/s3/)
[![AWS Glue](https://img.shields.io/badge/AWS_Glue-Data_Catalog-FF9900?style=flat-square&logo=amazonaws&logoColor=white)](https://aws.amazon.com/glue/)
[![Amazon EMR](https://img.shields.io/badge/Amazon_EMR-PySpark_ETL-232F3E?style=flat-square&logo=amazonaws&logoColor=white)](https://aws.amazon.com/emr/)
[![Amazon Redshift](https://img.shields.io/badge/Amazon_Redshift-Star_Schema-8C4FFF?style=flat-square&logo=amazonredshift&logoColor=white)](https://aws.amazon.com/redshift/)
[![Amazon SageMaker](https://img.shields.io/badge/SageMaker-Model_Training-FF9900?style=flat-square&logo=amazonaws&logoColor=white)](https://aws.amazon.com/sagemaker/)
[![AWS Step Functions](https://img.shields.io/badge/Step_Functions-Orchestration-FF4F8B?style=flat-square&logo=amazonaws&logoColor=white)](https://aws.amazon.com/step-functions/)
[![AWS Lambda](https://img.shields.io/badge/AWS_Lambda-Serving-FF9900?style=flat-square&logo=awslambda&logoColor=white)](https://aws.amazon.com/lambda/)
[![API Gateway](https://img.shields.io/badge/API_Gateway-REST_API-FF4F8B?style=flat-square&logo=amazonapigateway&logoColor=white)](https://aws.amazon.com/api-gateway/)
[![XGBoost](https://img.shields.io/badge/XGBoost-Classification-FF6600?style=flat-square&logo=xgboost&logoColor=white)](https://xgboost.readthedocs.io/)
[![License](https://img.shields.io/badge/License-MIT-green?style=flat-square)](LICENSE)

`IN PROGRESS`

</div>

---

End-to-end AWS ML pipeline for mortgage prepayment prediction.

Ingests Freddie Mac loan-level origination and monthly performance data into
S3, catalogs it with Glue, runs PySpark ETL on EMR to join and engineer
domain-specific features, loads a star schema into Redshift, trains an XGBoost
model on SageMaker, serves predictions through Lambda + API Gateway, and
orchestrates the full pipeline with Step Functions.

## Problem

When interest rates fall, mortgage borrowers refinance early. This kills
expected yield for anyone holding mortgage-backed securities. Accurately
forecasting which loans will prepay (and when) is a core problem on
fixed-income trading desks, at insurance companies managing asset-liability
mismatches, and at the GSEs themselves.

EarlyBird models the borrower's embedded refinancing option: given a loan's
characteristics, current market conditions, and payment history, how likely
is this borrower to pay off early in the next period?

## What makes this different

Generic loan default models predict a binary outcome from origination
features. EarlyBird models prepayment as a survival-conditional problem
with domain features that MBS analysts actually use:

- **Rate incentive (SATO):** spread between the borrower's note rate and the
  prevailing market rate. This is the primary driver of refinancing behavior.
- **Burnout index:** cumulative months a loan has been "in the money" to
  refinance but hasn't. Loans that survive repeated incentive periods become
  progressively less likely to prepay.
- **Seasoning curve:** months since origination mapped to the empirical
  prepayment ramp. New loans rarely prepay; probability peaks around month
  20-40, then stabilizes.
- **LTV refresh:** original LTV adjusted by Freddie Mac's AVM-based
  estimated LTV. Borrowers need sufficient equity to qualify for a refinance.
- **Credit migration proxy:** origination FICO binned by vintage cohort to
  approximate current creditworthiness without updated bureau pulls.

These features are the language of prepayment modeling in fixed income, not
generic feature engineering applied to financial data.

## Architecture

Two data streams feed the pipeline: loan origination snapshots (one record per
loan at funding) and monthly performance updates (one record per loan per month
until termination). The origination-to-performance join and feature engineering
justify distributed processing on EMR, while the analytical star schema in
Redshift serves both the model training query and downstream BI.

```
Freddie Mac Files (pipe-delimited, ~50K loans/vintage)
        |
     S3 raw landing zone
        |
     Glue Crawler + Data Catalog (schema discovery)
        |
     EMR Spark job
        |-- join origination + monthly performance
        |-- data quality (null FICO, servicer transfers, status corrections)
        |-- feature engineering (rate incentive, burnout, seasoning,
        |   LTV refresh, credit migration)
        |
     S3 processed zone (Parquet)
        |
     Redshift COPY
        |-- dim_loan, dim_property, dim_geography
        |-- dim_seller_servicer, dim_date
        |-- fact_monthly_performance
        |-- fact_loan_features (model-ready)
        |
     SageMaker
        |-- XGBoost training on fact_loan_features
        |-- model artifact -> S3
        |-- endpoint deployment
        |
     Lambda + API Gateway
        |-- /predict (loan characteristics + market rate -> prepayment prob)
        |-- /health
        |
     Step Functions orchestrates end to end:
        S3 check -> Glue Crawler -> EMR job -> Redshift load
                  -> SageMaker train -> endpoint update
```

## Tech stack

| Tool | Role | Why this over alternatives |
|---|---|---|
| Amazon S3 | Data lake (raw + processed zones) | Durable object storage, native integration with every downstream service |
| AWS Glue | Schema discovery + Data Catalog | Shared metastore for EMR and Redshift Spectrum without managing a Hive server |
| Amazon EMR | PySpark ETL (join, clean, feature engineering) | Full Spark cluster control for iterative feature jobs; Glue ETL is better for simpler transforms |
| Amazon Redshift | Analytical warehouse (star schema) | Columnar MPP for analytical queries across millions of loan-months; RDS would bottleneck on full scans |
| Amazon SageMaker | Model training + endpoint hosting | Managed training instances with spot pricing; built-in model registry and endpoint deployment |
| AWS Step Functions | Pipeline orchestration | Native AWS service coordination with retries and error handling; no separate Airflow cluster to manage |
| AWS Lambda | Prediction API handler | Serverless, scales to zero, sub-second cold starts for lightweight inference |
| API Gateway | REST API layer | Managed HTTPS endpoint with throttling and API keys |
| XGBoost | Prepayment classification | Industry standard for tabular financial data; exact greedy splits suit moderate dataset size; native scale_pos_weight handles class imbalance without resampling |

## Model results

Trained on ~6.1M loan-month records (through June 2025), tested on ~777K
records (July 2025 onward). The target is binary: will this loan prepay
next month?

| Metric | Value |
|---|---|
| ROC AUC | 0.618 |
| PR AUC | 0.014 |
| Training positive rate | 1.00% |
| Test positive rate | 0.37% |
| Imbalance ratio | 98.8:1 |

The modest AUC reflects the rate regime shift between training data (which
includes the 2020-2021 refinancing boom at historically low rates) and the
test period (2025-2026, when rates are significantly higher and prepayment
volume has dropped). This is a well-known challenge in production prepayment
models and the reason MBS desks retrain quarterly.

**Feature importance (top 10 by gain):**

| Rank | Feature | Gain |
|---|---|---|
| 1 | market_rate_proxy | 51,499 |
| 2 | current_interest_rate | 35,976 |
| 3 | orig_interest_rate | 16,043 |
| 4 | loan_age | 15,918 |
| 5 | remaining_months | 11,537 |
| 6 | upb_ratio | 8,048 |
| 7 | seasoning_bucket | 6,524 |
| 8 | rate_incentive | 6,240 |
| 9 | orig_upb | 5,485 |
| 10 | orig_loan_term | 5,068 |

Rate-related features dominate (positions 1-3, 8), followed by seasoning
effects (4, 5, 7) and balance dynamics (6, 9). This is consistent with how
fixed-income analysts think about prepayment risk.

## Dataset

[Freddie Mac Single-Family Loan-Level Dataset](https://freddiemac.com/research/datasets/sf-loanlevel-dataset)
(sample files). Free registration at the
[Clarity Portal](https://claritydownload.fmapps.freddiemac.com/CRT/#/sflld).

| Aspect | Detail |
|---|---|
| Coverage | Fixed-rate mortgages purchased/guaranteed by Freddie Mac, 1999-2025 |
| Sample size | ~50,000 loans per origination vintage |
| Vintages used | 2019, 2020, 2021 (~150K loans) |
| Performance records | Monthly updates from origination through termination |
| Observation volume | 6,989,525 loan-month records across selected vintages |
| Key origination fields | FICO, LTV, DTI, interest rate, loan amount, property type, state, MSA |
| Key performance fields | Current balance, delinquency status, zero balance code (prepay/default/maturity), monthly reporting period |
| Format | Pipe-delimited text, separate origination and performance files per vintage |

## Project structure

```
earlybird/
├── configs/
│   └── project_config.yaml       AWS region, S3 bucket, cluster params
├── docs/
│   ├── folder_guide.md           Detailed description of each directory
│   └── data_dictionary.md        Freddie Mac field reference (32 orig + 32 perf columns)
├── notebooks/                     EDA and prototyping (not part of the pipeline)
├── scripts/
│   ├── check_aws_access.sh       Verify CLI config and service permissions
│   ├── teardown.sh               Kill all billable resources in one shot
│   └── cost_check.sh             Show what is currently running and billing
├── src/
│   ├── ingestion/
│   │   └── upload_to_s3.py       Upload raw files to S3, trigger Glue Crawler
│   ├── etl/
│   │   └── parse_and_join.py     PySpark: parse pipe-delimited files, join orig + perf
│   ├── features/
│   │   └── build_features.py     PySpark: rate incentive, burnout, seasoning, LTV refresh
│   ├── warehouse/
│   │   ├── ddl.sql               Redshift star schema (5 dims, 2 facts, 2 views)
│   │   └── load_redshift.py      Run DDL and COPY data from S3 into Redshift
│   ├── training/
│   │   └── train.py              XGBoost with temporal split and scale_pos_weight
│   ├── serving/
│   │   └── lambda_handler.py     /predict and /health endpoints
│   └── orchestration/
│       └── state_machine.json    Step Functions pipeline definition
├── tests/
│   ├── conftest.py               Path setup for imports
│   ├── test_features.py          14 tests: rate incentive, burnout, seasoning, LTV, credit
│   ├── test_lambda_handler.py    13 tests: risk tiers, encoding, API routing, error handling
│   └── test_training.py          11 tests: temporal split, encoders, model artifacts
├── requirements.txt
├── LICENSE
└── README.md
```

See [docs/folder_guide.md](docs/folder_guide.md) for details on each directory.

## Setup

### Prerequisites

- AWS account with access to S3, Glue, EMR, Redshift, SageMaker, Step Functions, Lambda, API Gateway
- AWS CLI v2 configured with appropriate credentials
- Python 3.10+
- Freddie Mac sample data downloaded from the Clarity portal

### Quick start

```bash
cd earlybird

# check AWS access across all required services
bash scripts/check_aws_access.sh

# set up Python environment
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### Run locally

```bash
# Step 1: Parse and join origination + performance data
spark-submit --driver-memory 4g --conf spark.sql.shuffle.partitions=8 \
  src/etl/parse_and_join.py

# Step 2: Engineer prepayment features
spark-submit --driver-memory 4g --conf spark.sql.shuffle.partitions=8 \
  src/features/build_features.py

# Step 3: Train XGBoost model
python src/training/train.py

# Step 4: Test the prediction API locally
python src/serving/lambda_handler.py
```

## Cost estimate

Designed to run within $5-15 total on AWS, using Free Tier where available.

| Service | Estimated cost | Notes |
|---|---|---|
| S3 | Free | Well under 5GB free tier |
| Glue Data Catalog | Free | Under 1M objects |
| EMR | ~$2-4 | m5.xlarge, 1-2 hours |
| Redshift | ~$3-5 | dc2.large on-demand, spin down after use |
| SageMaker | ~$2-3 | ml.m5.xlarge training instance |
| Lambda | Free | Under 1M requests |
| API Gateway | Free | Under 1M calls |
| Step Functions | Free | Under 4,000 state transitions |

Billing safety scripts included: `scripts/teardown.sh` shuts down all paid
resources, `scripts/cost_check.sh` shows what is currently billing.

## Build progress

- [x] Project structure and repo setup
- [x] AWS access verification script
- [x] Billing safety scripts (teardown + cost check)
- [x] Freddie Mac data download (2019, 2020, 2021 sample vintages)
- [x] PySpark ETL: parse pipe-delimited files, join origination + performance (6.99M records)
- [x] Feature engineering: rate incentive, burnout, seasoning, LTV refresh, credit bucket
- [x] XGBoost training with temporal split and class imbalance handling
- [x] Lambda prediction handler (tested locally)
- [x] Redshift star schema DDL (5 dims, 2 facts, 2 analytical views)
- [x] Redshift load script (DDL runner + S3 COPY)
- [x] S3 ingestion script with Glue Crawler trigger
- [x] Step Functions state machine definition
- [x] Data dictionary (Freddie Mac field reference)
- [x] Unit and integration tests (38 passing)
- [ ] S3 upload and Glue Crawler deployment
- [ ] EMR cluster deployment
- [ ] Redshift cluster creation and data load
- [ ] SageMaker training job
- [ ] Lambda + API Gateway deployment
- [ ] Step Functions deployment

## Author

**Nikhil Bharadwaj Yellapragada**
<br>
MS Data Analytics Engineering, Northeastern University

[![LinkedIn](https://img.shields.io/badge/-LinkedIn-0A66C2?style=flat-square&logo=linkedin&logoColor=white)](https://www.linkedin.com/in/nikhil-bharadwaj-yellapragada-48321a211/)
[![Email](https://img.shields.io/badge/-Email-D14836?style=flat-square&logo=gmail&logoColor=white)](mailto:yellapragada.n@northeastern.edu)
[![GitHub](https://img.shields.io/badge/-GitHub-181717?style=flat-square&logo=github&logoColor=white)](https://github.com/Nikhil20012)

## License

MIT. See [LICENSE](LICENSE) for details.