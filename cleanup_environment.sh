#!/usr/bin/env bash
set -euo pipefail

NAMESPACE="${1:-prefill-throughput-ns}"
RELEASE_NAME="${2:-custom}"

echo "=================================================================="
echo "🧹 LLM-D ENVIRONMENT CLEANUP"
echo "   Target Namespace: $NAMESPACE"
echo "=================================================================="

# Check if namespace exists
if ! kubectl get namespace "$NAMESPACE" >/dev/null 2>&1; then
  echo "⚠️ Namespace '$NAMESPACE' does not exist. Nothing to clean up."
  exit 0
fi

# 1. Uninstall Helm Release
echo "[1/4] Uninstalling EPP Helm release ('$RELEASE_NAME')..."
if helm list -n "$NAMESPACE" -q | grep -q "^${RELEASE_NAME}$"; then
  helm uninstall "$RELEASE_NAME" -n "$NAMESPACE"
  echo "   ✅ Helm release '$RELEASE_NAME' uninstalled."
else
  echo "   ℹ️ Helm release '$RELEASE_NAME' not found in '$NAMESPACE'."
fi

# 2. Delete Infrastructure & Model Server Deployments
echo "[2/4] Deleting model server deployments and PodMonitoring resources..."
kubectl delete -f configs/infrastructure/vllm-podmonitoring.yaml -n "$NAMESPACE" --ignore-not-found
kubectl delete -f configs/epp/podmonitoring.yaml -n "$NAMESPACE" --ignore-not-found
kubectl delete -f configs/infrastructure/modelserver-deployment.yaml -n "$NAMESPACE" --ignore-not-found

# 3. Delete Benchmark Harness Resources
echo "[3/4] Cleaning up benchmark harness pods and configmaps..."
kubectl delete pod llmdbench-harness-launcher -n "$NAMESPACE" --ignore-not-found
kubectl delete configmap inference-perf-profiles -n "$NAMESPACE" --ignore-not-found

# 4. Delete Namespace
echo "[4/4] Deleting namespace '$NAMESPACE'..."
kubectl delete namespace "$NAMESPACE" --ignore-not-found

echo "=================================================================="
echo "✅ ENVIRONMENT CLEANUP COMPLETE FOR '$NAMESPACE'"
echo "=================================================================="
