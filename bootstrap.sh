#!/usr/bin/env bash
# =============================================================================
# bootstrap.sh — One-command deploy for the Splunk + Galileo AI Observability demo
#
# What this does:
#   1. Creates a k3d cluster with a local image registry
#   2. Installs Splunk OTel Collector (Helm)
#   3. Builds and pushes the travel planner and load generator Docker images
#   4. Creates k8s secrets for Bedrock and Galileo credentials
#   5. Deploys the travel planner and load generator to the travel-agent namespace
#
# Prerequisites (installed automatically if missing on Ubuntu/Debian):
#   docker, kubectl, helm, k3d
#
# Required environment variables:
#   SPLUNK_ACCESS_TOKEN   — Splunk Observability ingest token
#   SPLUNK_REALM          — e.g. us1
#   GALILEO_API_KEY       — Galileo API key
#   AWS_ACCESS_KEY_ID     — AWS temporary credentials (bedrock-inference-role)
#   AWS_SECRET_ACCESS_KEY
#   AWS_SESSION_TOKEN
#
# Optional:
#   INSTANCE_PREFIX       — Short label for this instance (default: auto-generated)
#   SPLUNK_REALM          — default: us1
#   CLUSTER_NAME          — default: ${INSTANCE_PREFIX}-cluster
#   REGISTRY_PORT         — default: 9999
#   BEDROCK_MODEL_ID      — default: application inference profile ARN
#
# Usage:
#   export SPLUNK_ACCESS_TOKEN=...
#   export SPLUNK_REALM=us1
#   export GALILEO_API_KEY=...
#   export AWS_ACCESS_KEY_ID=...
#   export AWS_SECRET_ACCESS_KEY=...
#   export AWS_SESSION_TOKEN=...
#   bash bootstrap.sh
# =============================================================================

set -euo pipefail

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
INSTANCE_PREFIX="${INSTANCE_PREFIX:-galileo-$(hostname -s | tr '[:upper:]' '[:lower:]' | cut -c1-8)}"
SPLUNK_REALM="${SPLUNK_REALM:-us1}"
CLUSTER_NAME="${CLUSTER_NAME:-${INSTANCE_PREFIX}-cluster}"
REGISTRY_PORT="${REGISTRY_PORT:-9999}"
REGISTRY="localhost:${REGISTRY_PORT}"
NAMESPACE="travel-agent"
BEDROCK_MODEL_ID="${BEDROCK_MODEL_ID:-arn:aws:bedrock:us-west-2:387769110234:application-inference-profile/fky19kpnw2m7}"
OTEL_ENV="agentic-ai-galileo-${INSTANCE_PREFIX}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# ---------------------------------------------------------------------------
# Validate required vars
# ---------------------------------------------------------------------------
required_vars=(SPLUNK_ACCESS_TOKEN GALILEO_API_KEY AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN)
for var in "${required_vars[@]}"; do
  if [[ -z "${!var:-}" ]]; then
    echo "ERROR: Required environment variable $var is not set."
    exit 1
  fi
done

echo "============================================================"
echo " Splunk + Galileo AI Observability Demo — Bootstrap"
echo "============================================================"
echo " Instance prefix : $INSTANCE_PREFIX"
echo " Cluster name    : $CLUSTER_NAME"
echo " Registry        : $REGISTRY"
echo " OTel env        : $OTEL_ENV"
echo " Splunk realm    : $SPLUNK_REALM"
echo "============================================================"
echo ""

# ---------------------------------------------------------------------------
# Helper: install tool if missing
# ---------------------------------------------------------------------------
install_if_missing() {
  local tool=$1
  local install_cmd=$2
  if ! command -v "$tool" &>/dev/null; then
    echo "Installing $tool..."
    eval "$install_cmd"
  else
    echo "$tool already installed."
  fi
}

# ---------------------------------------------------------------------------
# Step 1: Prerequisites
# ---------------------------------------------------------------------------
echo "[1/7] Checking prerequisites..."

install_if_missing docker "curl -fsSL https://get.docker.com | sh && sudo usermod -aG docker \$USER && newgrp docker"
install_if_missing kubectl "curl -Lo /usr/local/bin/kubectl https://dl.k8s.io/release/\$(curl -sL https://dl.k8s.io/release/stable.txt)/bin/linux/amd64/kubectl && chmod +x /usr/local/bin/kubectl"
install_if_missing k3d "curl -s https://raw.githubusercontent.com/k3d-io/k3d/main/install.sh | bash"
install_if_missing helm "curl https://raw.githubusercontent.com/helm/helm/main/scripts/get-helm-3 | bash"

# ---------------------------------------------------------------------------
# Step 2: k3d cluster + local registry
# ---------------------------------------------------------------------------
echo ""
echo "[2/7] Creating k3d cluster: $CLUSTER_NAME..."

if k3d cluster list | grep -q "$CLUSTER_NAME"; then
  echo "  Cluster $CLUSTER_NAME already exists — skipping."
else
  k3d registry create "${INSTANCE_PREFIX}-registry" --port "${REGISTRY_PORT}"
  k3d cluster create "$CLUSTER_NAME" \
    --registry-use "k3d-${INSTANCE_PREFIX}-registry:${REGISTRY_PORT}" \
    --agents 2
fi

k3d kubeconfig merge "$CLUSTER_NAME" --kubeconfig-merge-default --kubeconfig-switch-context
kubectl cluster-info

# ---------------------------------------------------------------------------
# Step 3: Splunk OTel Collector
# ---------------------------------------------------------------------------
echo ""
echo "[3/7] Installing Splunk OTel Collector..."

helm repo add splunk-otel-collector-chart https://signalfx.github.io/splunk-otel-collector-chart
helm repo update

helm upgrade --install splunk-otel-collector \
  splunk-otel-collector-chart/splunk-otel-collector \
  --values "${SCRIPT_DIR}/k8s/otel-values.yaml" \
  --set splunkObservability.accessToken="${SPLUNK_ACCESS_TOKEN}" \
  --set splunkObservability.realm="${SPLUNK_REALM}" \
  --set clusterName="${CLUSTER_NAME}" \
  --wait --timeout=5m

# ---------------------------------------------------------------------------
# Step 4: Build and push Docker images
# ---------------------------------------------------------------------------
echo ""
echo "[4/7] Building Docker images..."

docker build -t "${REGISTRY}/agentic-ai-app:galileo" "${SCRIPT_DIR}/app"
docker push "${REGISTRY}/agentic-ai-app:galileo"

docker build -t "${REGISTRY}/agentic-ai-app:load-gen" "${SCRIPT_DIR}/load-gen"
docker push "${REGISTRY}/agentic-ai-app:load-gen"

# ---------------------------------------------------------------------------
# Step 5: k8s namespace and secrets
# ---------------------------------------------------------------------------
echo ""
echo "[5/7] Creating namespace and secrets..."

kubectl apply -f "${SCRIPT_DIR}/k8s/namespace.yaml"

kubectl create secret generic bedrock-api \
  --from-literal=aws-access-key-id="${AWS_ACCESS_KEY_ID}" \
  --from-literal=aws-secret-access-key="${AWS_SECRET_ACCESS_KEY}" \
  --from-literal=aws-session-token="${AWS_SESSION_TOKEN}" \
  -n "$NAMESPACE" \
  --dry-run=client -o yaml | kubectl apply -f -

kubectl create secret generic galileo-api \
  --from-literal=galileo-api-key="${GALILEO_API_KEY}" \
  -n "$NAMESPACE" \
  --dry-run=client -o yaml | kubectl apply -f -

# ---------------------------------------------------------------------------
# Step 6: Apply k8s manifests (with instance-specific values)
# ---------------------------------------------------------------------------
echo ""
echo "[6/7] Deploying travel planner and load generator..."

# Patch ConfigMap values with the actual instance prefix
sed \
  -e "s/agentic-ai-galileo-INSTANCE/${OTEL_ENV}/g" \
  -e "s/travel-planner-galileo-INSTANCE/travel-planner-galileo-${INSTANCE_PREFIX}/g" \
  "${SCRIPT_DIR}/k8s/travel-planner.yaml" | kubectl apply -f -

kubectl apply -f "${SCRIPT_DIR}/k8s/load-gen.yaml"

# ---------------------------------------------------------------------------
# Step 7: Wait for rollout
# ---------------------------------------------------------------------------
echo ""
echo "[7/7] Waiting for rollout..."

kubectl rollout status deployment/travel-planner-galileo -n "$NAMESPACE" --timeout=120s
kubectl rollout status deployment/travel-load-gen -n "$NAMESPACE" --timeout=60s

# ---------------------------------------------------------------------------
# Done
# ---------------------------------------------------------------------------
echo ""
echo "============================================================"
echo " Bootstrap complete!"
echo "============================================================"
echo ""
echo " Travel planner:  kubectl -n travel-agent get pods"
echo " App logs:        kubectl -n travel-agent logs -l app=travel-planner-galileo -f"
echo " Load gen logs:   kubectl -n travel-agent logs -l app=travel-load-gen -f"
echo ""
echo " Galileo console: https://console.multitenant.galileocloud.io"
echo "   Project:       splunk-galileo-demo"
echo "   Log stream:    travel-planner-galileo-${INSTANCE_PREFIX}"
echo ""
echo " Demo scenarios:"
echo "   python3 demo-scripts/scenario_bad_prompt.py apply   # quality degradation"
echo "   python3 demo-scripts/scenario_slow_model.py apply   # latency spike"
echo ""
echo " Refresh AWS creds before demo:"
echo "   bash demo-scripts/refresh_creds.sh <KEY_ID> <SECRET> <SESSION_TOKEN>"
echo "============================================================"
