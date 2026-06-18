#!/usr/bin/env bash
# Refresh AWS Bedrock temporary credentials in the travel-planner k8s secret.
# Run this before a demo if credentials are about to expire.
#
# Usage:
#   ./refresh_creds.sh <AWS_ACCESS_KEY_ID> <AWS_SECRET_ACCESS_KEY> <AWS_SESSION_TOKEN>

set -euo pipefail

if [[ $# -ne 3 ]]; then
  echo "Usage: $0 <AWS_ACCESS_KEY_ID> <AWS_SECRET_ACCESS_KEY> <AWS_SESSION_TOKEN>"
  exit 1
fi

AWS_ACCESS_KEY_ID="$1"
AWS_SECRET_ACCESS_KEY="$2"
AWS_SESSION_TOKEN="$3"
NAMESPACE="travel-agent"
DEPLOYMENT="travel-planner-galileo"

echo "Updating bedrock-api secret..."
kubectl create secret generic bedrock-api \
  --from-literal=aws-access-key-id="$AWS_ACCESS_KEY_ID" \
  --from-literal=aws-secret-access-key="$AWS_SECRET_ACCESS_KEY" \
  --from-literal=aws-session-token="$AWS_SESSION_TOKEN" \
  -n "$NAMESPACE" \
  --dry-run=client -o yaml | kubectl apply -f -

echo "Restarting travel-planner deployment..."
kubectl rollout restart "deployment/$DEPLOYMENT" -n "$NAMESPACE"
kubectl rollout status "deployment/$DEPLOYMENT" -n "$NAMESPACE" --timeout=90s

echo "Done. Fresh credentials are live."
