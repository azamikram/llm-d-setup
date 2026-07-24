#!/usr/bin/env bash
set -euo pipefail

NAMESPACE="${1:-prefill-throughput-ns}"

echo "=================================================================="
echo "🚀 LLM-D ENVIRONMENT SETUP"
echo "   Target Namespace: $NAMESPACE"
echo "=================================================================="

# 1. Create Namespace
echo "[1/4] Ensuring namespace '$NAMESPACE' exists..."
kubectl create namespace "$NAMESPACE" --dry-run=client -o yaml | kubectl apply -f -

# 2. Setup HuggingFace Token Secret
echo "[2/4] Setting up HuggingFace token secret ('llm-d-hf-token')..."
if kubectl get secret llm-d-hf-token -n "$NAMESPACE" >/dev/null 2>&1; then
  echo "   ✅ Secret 'llm-d-hf-token' already exists in '$NAMESPACE'."
elif kubectl get secret llm-d-hf-token -n default >/dev/null 2>&1; then
  echo "   📋 Copying 'llm-d-hf-token' from default namespace..."
  kubectl get secret llm-d-hf-token -n default -o json \
    | jq 'del(.metadata.namespace, .metadata.uid, .metadata.resourceVersion, .metadata.creationTimestamp)' \
    | kubectl apply -n "$NAMESPACE" -f -
  echo "   ✅ Secret successfully copied to '$NAMESPACE'."
elif [ -n "${HF_TOKEN:-}" ]; then
  echo "   🔑 Creating 'llm-d-hf-token' secret from \$HF_TOKEN..."
  kubectl create secret generic llm-d-hf-token \
    --from-literal=hf_token="$HF_TOKEN" \
    -n "$NAMESPACE"
  echo "   ✅ Secret created."
else
  echo "   ⚠️ Warning: Could not find existing secret in 'default' or \$HF_TOKEN env var."
  echo "      If models require HF authentication, set \$HF_TOKEN and re-run."
fi

# 3. Deploy Model Server Instances
echo "[3/4] Deploying model server instances..."
kubectl apply -f configs/infrastructure/modelserver-deployment.yaml -n "$NAMESPACE"
echo "   ⏳ Waiting for vLLM decode deployment rollout..."
kubectl rollout status deployment/optimized-baseline-nvidia-gpu-vllm-decode -n "$NAMESPACE" --timeout=10m
echo "   ✅ Model server deployment is healthy and ready!"

# 4. Deploy & Verify GMP PodMonitoring
echo "[4/4] Configuring Google Managed Prometheus (GMP) PodMonitoring..."
kubectl apply -f configs/infrastructure/vllm-podmonitoring.yaml -n "$NAMESPACE"
kubectl apply -f configs/epp/podmonitoring.yaml -n "$NAMESPACE"

echo "   🔍 Verifying PodMonitoring resources in '$NAMESPACE':"
kubectl get podmonitoring -n "$NAMESPACE"

echo "=================================================================="
echo "✅ ENVIRONMENT SETUP COMPLETE FOR '$NAMESPACE'"
echo "=================================================================="
