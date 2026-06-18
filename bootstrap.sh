#!/usr/bin/env bash
# =============================================================================
# bootstrap.sh — One-command deploy for the Splunk + Galileo AI Observability demo
#
# What this does:
#   1. Installs prerequisites (docker, kubectl, k3d, helm) if missing
#   2. Creates a k3d cluster with a local image registry (port 9999)
#   3. Installs Splunk OTel Collector via Helm
#   4. Builds and pushes travel-planner + load-gen Docker images
#   5. Creates k8s secrets (bedrock-api, galileo-api)
#   6. Deploys to the travel-agent namespace
#   7. Waits for rollout and prints next steps
#
# Tested on: Ubuntu 22.04 LTS (t3.xlarge / m5.2xlarge EC2)
#
# REQUIRED environment variables:
#   SPLUNK_ACCESS_TOKEN   — Splunk Observability ingest token
#   SPLUNK_REALM          — e.g. us1
#   GALILEO_API_KEY       — Galileo API key
#   AWS_ACCESS_KEY_ID     — AWS STS credentials (bedrock-inference-role)
#   AWS_SECRET_ACCESS_KEY
#   AWS_SESSION_TOKEN     — Required (role uses temporary STS credentials)
#
# OPTIONAL environment variables:
#   INSTANCE_PREFIX   — Short label stamped on OTel env + Galileo log stream
#                       Default: derived from hostname (e.g. "galileo-ip-10-0")
#   SPLUNK_REALM      — Default: us1
#   CLUSTER_NAME      — Default: ${INSTANCE_PREFIX}-cluster
#   REGISTRY_PORT     — Default: 9999
#   BEDROCK_MODEL_ID  — Default: Splunk's Claude Sonnet 4.6 inference profile ARN
#
# Usage:
#   export SPLUNK_ACCESS_TOKEN=... SPLUNK_REALM=us1 GALILEO_API_KEY=...
#   export AWS_ACCESS_KEY_ID=... AWS_SECRET_ACCESS_KEY=... AWS_SESSION_TOKEN=...
#   bash bootstrap.sh
#
# Re-running bootstrap.sh is safe — it skips already-created resources.
# =============================================================================

set -euo pipefail

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
INSTANCE_PREFIX="${INSTANCE_PREFIX:-galileo-$(hostname -s | tr '[:upper:]' '[:lower:]' | sed 's/[^a-z0-9]/-/g' | cut -c1-12)}"
SPLUNK_REALM="${SPLUNK_REALM:-us1}"
CLUSTER_NAME="${CLUSTER_NAME:-${INSTANCE_PREFIX}-cluster}"
REGISTRY_PORT="${REGISTRY_PORT:-9999}"
REGISTRY="localhost:${REGISTRY_PORT}"
NAMESPACE="travel-agent"
BEDROCK_MODEL_ID="${BEDROCK_MODEL_ID:-arn:aws:bedrock:us-west-2:387769110234:application-inference-profile/fky19kpnw2m7}"
OTEL_ENV="agentic-ai-galileo-${INSTANCE_PREFIX}"
GALILEO_LOG_STREAM="travel-planner-galileo-${INSTANCE_PREFIX}"
GALILEO_CONSOLE_URL="https://console.multitenant.galileocloud.io"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# ---------------------------------------------------------------------------
# Validate required vars
# ---------------------------------------------------------------------------
required_vars=(SPLUNK_ACCESS_TOKEN GALILEO_API_KEY AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN)
missing=()
for var in "${required_vars[@]}"; do
  [[ -z "${!var:-}" ]] && missing+=("$var")
done
if [[ ${#missing[@]} -gt 0 ]]; then
  echo "ERROR: Missing required environment variables: ${missing[*]}"
  echo "       See bootstrap.sh header for details."
  exit 1
fi

echo "============================================================"
echo " Splunk + Galileo AI Observability Demo — Bootstrap"
echo "============================================================"
echo " Instance prefix  : $INSTANCE_PREFIX"
echo " Cluster          : $CLUSTER_NAME"
echo " OTel environment : $OTEL_ENV"
echo " Galileo stream   : $GALILEO_LOG_STREAM"
echo " Splunk realm     : $SPLUNK_REALM"
echo " Registry         : $REGISTRY (port $REGISTRY_PORT)"
echo "============================================================"
echo ""

# ---------------------------------------------------------------------------
# Helper: install tool if missing (Ubuntu/Debian only)
# ---------------------------------------------------------------------------
install_if_missing() {
  local tool=$1 install_cmd=$2
  if command -v "$tool" &>/dev/null; then
    echo "  $tool: $(command -v $tool) — already installed"
  else
    echo "  Installing $tool..."
    eval "$install_cmd"
  fi
}

# ---------------------------------------------------------------------------
# Step 1: Prerequisites
# ---------------------------------------------------------------------------
echo "[1/7] Checking prerequisites..."
install_if_missing docker \
  "curl -fsSL https://get.docker.com | sh && sudo usermod -aG docker \$USER && newgrp docker"
install_if_missing kubectl \
  "curl -Lo /usr/local/bin/kubectl https://dl.k8s.io/release/\$(curl -sL https://dl.k8s.io/release/stable.txt)/bin/linux/amd64/kubectl && chmod +x /usr/local/bin/kubectl"
install_if_missing k3d \
  "curl -s https://raw.githubusercontent.com/k3d-io/k3d/main/install.sh | bash"
install_if_missing helm \
  "curl https://raw.githubusercontent.com/helm/helm/main/scripts/get-helm-3 | bash"

# ---------------------------------------------------------------------------
# Step 2: k3d cluster + local registry
# ---------------------------------------------------------------------------
echo ""
echo "[2/7] Creating k3d cluster: $CLUSTER_NAME..."

if k3d cluster list 2>/dev/null | grep -q "^${CLUSTER_NAME}"; then
  echo "  Cluster $CLUSTER_NAME already exists — skipping creation."
else
  # Check if registry port is already in use
  if k3d registry list 2>/dev/null | grep -q ":${REGISTRY_PORT}"; then
    echo "  Registry on port $REGISTRY_PORT already exists — reusing."
  else
    k3d registry create "${INSTANCE_PREFIX}-registry" --port "${REGISTRY_PORT}"
  fi

  k3d cluster create "$CLUSTER_NAME" \
    --registry-use "k3d-${INSTANCE_PREFIX}-registry:${REGISTRY_PORT}" \
    --agents 2 \
    --wait
fi

k3d kubeconfig merge "$CLUSTER_NAME" --kubeconfig-merge-default --kubeconfig-switch-context
echo "  Cluster ready."
kubectl get nodes

# ---------------------------------------------------------------------------
# Step 3: Splunk OTel Collector
# ---------------------------------------------------------------------------
echo ""
echo "[3/7] Installing Splunk OTel Collector..."

helm repo add splunk-otel-collector-chart https://signalfx.github.io/splunk-otel-collector-chart 2>/dev/null || true
helm repo update

# IMPORTANT: k8s/otel-values.yaml sets two critical overrides:
#   1. send_otlp_histograms: true — needed for histogram metrics to reach Splunk
#   2. receivers list in traces pipeline — prevents Helm from dropping otlp receiver
#      when custom exporter config is added
helm upgrade --install splunk-otel-collector \
  splunk-otel-collector-chart/splunk-otel-collector \
  --values "${SCRIPT_DIR}/k8s/otel-values.yaml" \
  --set splunkObservability.accessToken="${SPLUNK_ACCESS_TOKEN}" \
  --set splunkObservability.realm="${SPLUNK_REALM}" \
  --set clusterName="${CLUSTER_NAME}" \
  --wait --timeout=5m

echo "  Collector deployed."

# ---------------------------------------------------------------------------
# Step 4: Build and push Docker images
# ---------------------------------------------------------------------------
echo ""
echo "[4/7] Building Docker images..."

# Travel planner: opentelemetry-instrument wraps the Flask app
# The CMD is: opentelemetry-instrument python main.py
# opentelemetry-instrument os.execl()s into Python, so Python becomes PID 1 —
# this is expected and OTel IS running (check PYTHONPATH in /proc/1/environ)
docker build -t "${REGISTRY}/agentic-ai-app:galileo" "${SCRIPT_DIR}/app"
docker push "${REGISTRY}/agentic-ai-app:galileo"
echo "  travel-planner image pushed."

docker build -t "${REGISTRY}/agentic-ai-app:load-gen" "${SCRIPT_DIR}/load-gen"
docker push "${REGISTRY}/agentic-ai-app:load-gen"
echo "  load-gen image pushed."

# ---------------------------------------------------------------------------
# Step 5: k8s namespace and secrets
# ---------------------------------------------------------------------------
echo ""
echo "[5/7] Creating namespace and secrets..."

kubectl apply -f "${SCRIPT_DIR}/k8s/namespace.yaml"

# AWS STS session tokens expire every few hours.
# Use demo-scripts/refresh_creds.sh to update without full redeploy.
kubectl create secret generic bedrock-api \
  --from-literal=aws-access-key-id="${AWS_ACCESS_KEY_ID}" \
  --from-literal=aws-secret-access-key="${AWS_SECRET_ACCESS_KEY}" \
  --from-literal=aws-session-token="${AWS_SESSION_TOKEN}" \
  -n "$NAMESPACE" \
  --dry-run=client -o yaml | kubectl apply -f -
echo "  bedrock-api secret created."

kubectl create secret generic galileo-api \
  --from-literal=galileo-api-key="${GALILEO_API_KEY}" \
  -n "$NAMESPACE" \
  --dry-run=client -o yaml | kubectl apply -f -
echo "  galileo-api secret created."

# ---------------------------------------------------------------------------
# Step 6: Deploy travel planner and load generator
# ---------------------------------------------------------------------------
echo ""
echo "[6/7] Deploying travel planner and load generator..."

# Substitute instance-specific values into the ConfigMap placeholders
sed \
  -e "s/agentic-ai-galileo-INSTANCE/${OTEL_ENV}/g" \
  -e "s/travel-planner-galileo-INSTANCE/${GALILEO_LOG_STREAM}/g" \
  "${SCRIPT_DIR}/k8s/travel-planner.yaml" | kubectl apply -f -

kubectl apply -f "${SCRIPT_DIR}/k8s/load-gen.yaml"
echo "  Manifests applied."

# ---------------------------------------------------------------------------
# Step 7: Wait for rollout
# ---------------------------------------------------------------------------
echo ""
echo "[7/7] Waiting for rollout..."

kubectl rollout status deployment/travel-planner-galileo -n "$NAMESPACE" --timeout=120s
kubectl rollout status deployment/travel-load-gen -n "$NAMESPACE" --timeout=60s

# ---------------------------------------------------------------------------
# Done — print next steps
# ---------------------------------------------------------------------------
echo ""
echo "============================================================"
echo " Bootstrap complete!"
echo "============================================================"
echo ""
echo " Pods:"
echo "   kubectl -n travel-agent get pods"
echo ""
echo " App logs (watch for 'Travel plan completed successfully'):"
echo "   kubectl -n travel-agent logs -l app=travel-planner-galileo -f"
echo ""
echo " Load gen logs (watch for 'OK in Xs'):"
echo "   kubectl -n travel-agent logs -l app=travel-load-gen -f"
echo ""
echo " Galileo console:"
echo "   ${GALILEO_CONSOLE_URL}"
echo "   Project:    splunk-galileo-demo"
echo "   Log stream: ${GALILEO_LOG_STREAM}"
echo ""
echo " Splunk APM:"
echo "   https://app.${SPLUNK_REALM}.signalfx.com/#/apm"
echo "   Environment: ${OTEL_ENV}"
echo "   Service:     travel-planner"
echo ""
echo " IMPORTANT — Refresh AWS creds before demoing (STS tokens expire):"
echo "   bash demo-scripts/refresh_creds.sh <KEY_ID> <SECRET> <SESSION_TOKEN>"
echo ""
echo " Demo scenarios (run from EC2):"
echo "   python3 demo-scripts/scenario_bad_prompt.py status"
echo "   python3 demo-scripts/scenario_bad_prompt.py apply    # Scenario A"
echo "   python3 demo-scripts/scenario_slow_model.py apply    # Scenario B"
echo "============================================================"
