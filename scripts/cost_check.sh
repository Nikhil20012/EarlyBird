#!/usr/bin/env bash
# Shows which EarlyBird resources are currently running and costing money.
#
# Usage: bash scripts/cost_check.sh

set -euo pipefail

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m'

REGION="${AWS_DEFAULT_REGION:-us-east-1}"

echo ""
echo "EarlyBird Cost Check (region: $REGION)"
echo ""

billing=0

# EMR
emr_count=$(aws emr list-clusters \
    --region "$REGION" \
    --active \
    --query 'length(Clusters)' \
    --output text 2>/dev/null || echo "0")

if [ "$emr_count" != "0" ] && [ "$emr_count" != "None" ]; then
    echo -e "  ${RED}EMR: $emr_count active cluster(s) - ~\$0.27/hr each${NC}"
    billing=1
else
    echo -e "  ${GREEN}EMR: no active clusters${NC}"
fi

# Redshift
rs_status=$(aws redshift describe-clusters \
    --region "$REGION" \
    --cluster-identifier earlybird-wh \
    --query 'Clusters[0].ClusterStatus' \
    --output text 2>/dev/null || echo "not-found")

if [ "$rs_status" = "available" ]; then
    echo -e "  ${RED}Redshift: running - ~\$0.25/hr${NC}"
    billing=1
elif [ "$rs_status" = "paused" ]; then
    echo -e "  ${GREEN}Redshift: paused (no charge)${NC}"
elif [ "$rs_status" = "not-found" ] || [ "$rs_status" = "None" ]; then
    echo -e "  ${GREEN}Redshift: no cluster exists${NC}"
else
    echo -e "  ${YELLOW}Redshift: status is '$rs_status'${NC}"
fi

# SageMaker
sm_count=$(aws sagemaker list-endpoints \
    --region "$REGION" \
    --name-contains earlybird \
    --query 'length(Endpoints)' \
    --output text 2>/dev/null || echo "0")

if [ "$sm_count" != "0" ] && [ "$sm_count" != "None" ]; then
    echo -e "  ${RED}SageMaker: $sm_count endpoint(s) - ~\$0.07/hr each${NC}"
    billing=1
else
    echo -e "  ${GREEN}SageMaker: no active endpoints${NC}"
fi

# S3 (not a billing concern, just informational)
s3_exists=$(aws s3 ls 2>/dev/null | grep -c "earlybird" || echo "0")
if [ "$s3_exists" != "0" ]; then
    echo -e "  ${GREEN}S3: bucket exists (pennies, safe to leave)${NC}"
else
    echo -e "  ${GREEN}S3: no earlybird bucket${NC}"
fi

echo ""
if [ "$billing" -eq 1 ]; then
    echo -e "  ${RED}You have resources actively billing.${NC}"
    echo -e "  ${RED}Run 'bash scripts/teardown.sh' to shut them down.${NC}"
else
    echo -e "  ${GREEN}All clear. Nothing is actively billing.${NC}"
fi
echo ""