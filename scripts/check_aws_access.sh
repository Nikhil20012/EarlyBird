#!/usr/bin/env bash
# Checks AWS CLI config and verifies access to each service used by EarlyBird.
# Run this before starting any infrastructure work.
#
# Usage: bash scripts/check_aws_access.sh

set -euo pipefail

GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[1;33m'
NC='\033[0m'

pass_count=0
fail_count=0
warn_count=0

pass()  { echo -e "  ${GREEN}PASS${NC}  $1"; ((pass_count++)); }
fail()  { echo -e "  ${RED}FAIL${NC}  $1"; ((fail_count++)); }
warn()  { echo -e "  ${YELLOW}WARN${NC}  $1"; ((warn_count++)); }

echo ""
echo "EarlyBird - AWS Access Check"
echo ""

# Prerequisites
echo "[1/3] Checking prerequisites..."
echo ""

if command -v aws &> /dev/null; then
    cli_version=$(aws --version 2>&1 | head -1)
    pass "AWS CLI installed: $cli_version"
else
    fail "AWS CLI not found. Install: https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html"
    echo ""
    echo "Cannot continue without AWS CLI. Exiting."
    exit 1
fi

if command -v python3 &> /dev/null; then
    py_version=$(python3 --version 2>&1)
    pass "Python3 installed: $py_version"
else
    warn "Python3 not found. You need Python 3.10+ for this project."
fi

# Credentials
echo ""
echo "[2/3] Checking AWS credentials..."
echo ""

if aws sts get-caller-identity &> /dev/null; then
    account_id=$(aws sts get-caller-identity --query 'Account' --output text 2>/dev/null)
    arn=$(aws sts get-caller-identity --query 'Arn' --output text 2>/dev/null)
    region=$(aws configure get region 2>/dev/null || echo "not set")

    pass "Credentials valid"
    echo "        Account:  $account_id"
    echo "        Identity: $arn"
    echo "        Region:   $region"

    if [ "$region" = "not set" ]; then
        warn "No default region. Run: aws configure set region us-east-1"
    elif [ "$region" != "us-east-1" ]; then
        warn "Region is $region. us-east-1 is cheapest for Redshift/EMR."
    fi
else
    fail "AWS credentials not configured or expired."
    echo "        Run 'aws configure' to set up credentials."
    echo ""
    echo "Cannot continue without valid credentials. Exiting."
    exit 1
fi

# Service access (read-only calls only)
echo ""
echo "[3/3] Testing service access..."
echo ""

if aws s3 ls &> /dev/null; then
    bucket_count=$(aws s3 ls 2>/dev/null | wc -l | tr -d ' ')
    pass "S3 - can list buckets ($bucket_count found)"
else
    fail "S3 - cannot list buckets. Check s3:ListAllMyBuckets permission."
fi

if aws glue get-databases --max-results 1 &> /dev/null; then
    pass "Glue Data Catalog - can read databases"
else
    fail "Glue - cannot access Data Catalog. Check glue:GetDatabases permission."
fi

if aws emr list-clusters --max-items 1 &> /dev/null; then
    pass "EMR - can list clusters"
else
    fail "EMR - cannot list clusters. Check elasticmapreduce:ListClusters permission."
fi

if aws redshift describe-clusters --max-records 1 &> /dev/null; then
    pass "Redshift - can describe clusters"
else
    fail "Redshift - cannot describe clusters. Check redshift:DescribeClusters permission."
fi

if aws sagemaker list-endpoints --max-results 1 &> /dev/null; then
    pass "SageMaker - can list endpoints"
else
    fail "SageMaker - cannot list endpoints. Check sagemaker:ListEndpoints permission."
fi

if aws stepfunctions list-state-machines --max-results 1 &> /dev/null; then
    pass "Step Functions - can list state machines"
else
    fail "Step Functions - cannot list state machines. Check states:ListStateMachines permission."
fi

if aws lambda list-functions --max-items 1 &> /dev/null; then
    pass "Lambda - can list functions"
else
    fail "Lambda - cannot list functions. Check lambda:ListFunctions permission."
fi

if aws apigateway get-rest-apis --limit 1 &> /dev/null; then
    pass "API Gateway - can list REST APIs"
else
    fail "API Gateway - cannot list APIs. Check apigateway:GET permission."
fi

if aws iam list-roles --max-items 1 &> /dev/null; then
    pass "IAM - can list roles (needed for service role creation)"
else
    warn "IAM - cannot list roles. You may need help creating service roles."
fi

# Results
echo ""
echo -e "  ${GREEN}Passed:${NC}   $pass_count"
echo -e "  ${RED}Failed:${NC}   $fail_count"
echo -e "  ${YELLOW}Warnings:${NC} $warn_count"
echo ""

if [ "$fail_count" -eq 0 ]; then
    echo -e "  ${GREEN}All required services accessible. Ready to build.${NC}"
else
    echo -e "  ${RED}Fix the failures above before proceeding.${NC}"
    echo ""
    echo "  For a personal project, the quickest fix is attaching the"
    echo "  AdministratorAccess managed policy to your IAM user temporarily."
fi
echo ""