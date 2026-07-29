#!/usr/bin/env bash
# Shuts down all billable EarlyBird resources.
# Run this at the end of every work session.
#
# Usage: bash scripts/teardown.sh
#
# Terminates EMR clusters, pauses/deletes Redshift, deletes SageMaker endpoints.
# Leaves S3, Glue Catalog, Lambda, API Gateway, Step Functions alone (free tier).

set -euo pipefail

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m'

REGION="${AWS_DEFAULT_REGION:-us-east-1}"

echo ""
echo "EarlyBird Teardown (region: $REGION)"
echo ""

# EMR
echo "[1/3] Checking EMR clusters..."

emr_clusters=$(aws emr list-clusters \
    --region "$REGION" \
    --active \
    --query 'Clusters[?Name==`earlybird-etl`].Id' \
    --output text 2>/dev/null || echo "")

if [ -n "$emr_clusters" ] && [ "$emr_clusters" != "None" ]; then
    for cluster_id in $emr_clusters; do
        echo -e "  ${YELLOW}Terminating EMR cluster: $cluster_id${NC}"
        aws emr terminate-clusters --region "$REGION" --cluster-ids "$cluster_id"
        echo -e "  ${GREEN}Terminated.${NC}"
    done
else
    echo -e "  ${GREEN}No active EMR clusters.${NC}"
fi

# Redshift
echo ""
echo "[2/3] Checking Redshift cluster..."

redshift_status=$(aws redshift describe-clusters \
    --region "$REGION" \
    --cluster-identifier earlybird-wh \
    --query 'Clusters[0].ClusterStatus' \
    --output text 2>/dev/null || echo "not-found")

if [ "$redshift_status" = "not-found" ] || [ "$redshift_status" = "None" ]; then
    echo -e "  ${GREEN}No Redshift cluster found.${NC}"
elif [ "$redshift_status" = "available" ] || [ "$redshift_status" = "resuming" ]; then
    echo -e "  ${YELLOW}Redshift cluster is $redshift_status.${NC}"
    echo ""
    echo "  [p] Pause (keeps data, stops billing, can resume later)"
    echo "  [d] Delete (saves final snapshot, stops billing permanently)"
    echo "  [s] Skip (leave running, ~\$0.25/hr)"
    echo ""
    read -rp "  Choose [p/d/s]: " choice

    case "$choice" in
        p|P)
            echo "  Pausing cluster..."
            aws redshift pause-cluster \
                --region "$REGION" \
                --cluster-identifier earlybird-wh
            echo -e "  ${GREEN}Pause initiated. Billing stops once status is 'paused'.${NC}"
            ;;
        d|D)
            echo "  Deleting cluster (saving snapshot)..."
            aws redshift delete-cluster \
                --region "$REGION" \
                --cluster-identifier earlybird-wh \
                --final-cluster-snapshot-identifier earlybird-wh-final-$(date +%Y%m%d)
            echo -e "  ${GREEN}Deletion initiated. Snapshot saved.${NC}"
            ;;
        s|S)
            echo -e "  ${RED}Skipped. Cluster is still running and billing.${NC}"
            ;;
        *)
            echo -e "  ${RED}Invalid choice. Cluster is still running.${NC}"
            ;;
    esac
elif [ "$redshift_status" = "paused" ]; then
    echo -e "  ${GREEN}Redshift is already paused. No charges.${NC}"
else
    echo -e "  ${YELLOW}Redshift status: $redshift_status${NC}"
fi

# SageMaker
echo ""
echo "[3/3] Checking SageMaker endpoints..."

sm_endpoints=$(aws sagemaker list-endpoints \
    --region "$REGION" \
    --name-contains earlybird \
    --query 'Endpoints[].EndpointName' \
    --output text 2>/dev/null || echo "")

if [ -n "$sm_endpoints" ] && [ "$sm_endpoints" != "None" ]; then
    for ep in $sm_endpoints; do
        echo -e "  ${YELLOW}Deleting endpoint: $ep${NC}"
        aws sagemaker delete-endpoint --region "$REGION" --endpoint-name "$ep"
        echo -e "  ${GREEN}Deleted.${NC}"

        # clean up the matching endpoint config
        if aws sagemaker describe-endpoint-config \
            --region "$REGION" \
            --endpoint-config-name "$ep" &>/dev/null; then
            echo "  Deleting endpoint config: $ep"
            aws sagemaker delete-endpoint-config \
                --region "$REGION" \
                --endpoint-config-name "$ep"
        fi
    done
else
    echo -e "  ${GREEN}No active SageMaker endpoints.${NC}"
fi

# Done
echo ""
echo "Teardown complete."
echo ""
echo "  Safe to leave running (free tier):"
echo "    S3, Glue Catalog, Lambda, API Gateway, Step Functions"
echo ""
echo "  Check your bill: https://us-east-1.console.aws.amazon.com/billing/home"
echo ""