#!/usr/bin/env bash
set -euo pipefail

# Constants
NAMESPACE="sample-ns"
RELEASE_NAME="custom"
GAIE_VERSION="v1.5.0"
WORKLOAD_CONFIG="/usr/local/google/home/azamikram/llm-d-setup/data-gen-config.yaml"
RUN_ONLY_SCRIPT="/usr/local/google/home/azamikram/llm-d-setup/run_only.sh"
RESULTS_ROOT_DIR="/usr/local/google/home/azamikram/llm-d-setup/results"

function show_usage {
  echo "Usage: $0 -u <usecase-name> [options]"
  echo "  Runs EPP with a specific config and sends a workload to it."
  echo "  Options:"
  echo "    -u/--usecase   Name of the use case (e.g. 'maxscore' or 'weightedrandom')."
  echo "                   Expects a values file 'values-<usecase>.yaml' in the setup directory."
  echo "    -c/--config    Path to the workload config file (default: $WORKLOAD_CONFIG)."
  echo "    -h/--help      Show this help."
  exit 1
}

USECASE=""
CONFIG_FILE="$WORKLOAD_CONFIG"

while [[ $# -gt 0 ]]; do
  key="$1"
  case $key in
    -u|--usecase)
      USECASE="$2"
      shift
      ;;
    -c|--config)
      CONFIG_FILE="$2"
      shift
      ;;
    -h|--help)
      show_usage
      ;;
    *)
      echo "Unknown option: $key"
      show_usage
      ;;
  esac
  shift
done

if [ -z "$USECASE" ]; then
  echo "Error: --usecase is required."
  show_usage
fi

SETUP_DIR="$(cd "$(dirname "$0")" && pwd)"
VALUES_FILE="$SETUP_DIR/values-${USECASE}.yaml"

if [ ! -f "$VALUES_FILE" ]; then
  echo "Error: Config values file not found at: $VALUES_FILE"
  exit 1
fi

echo "=================================================================="
echo "🚀 USE CASE: $USECASE"
echo "   Using EPP values: $VALUES_FILE"
echo "   Using Workload config: $CONFIG_FILE"
echo "=================================================================="

# 1. Upgrade EPP Helm Chart
echo "[1/4] Upgrading EPP Standalone Helm release..."
helm upgrade ${RELEASE_NAME} \
    oci://registry.k8s.io/gateway-api-inference-extension/charts/standalone \
    -f "$VALUES_FILE" \
    -n ${NAMESPACE} \
    --version ${GAIE_VERSION}

# 2. Restart Deployment to ensure config is loaded
echo "[2/4] Force restarting EPP deployment to load new plugins..."
kubectl rollout restart "deployment/${RELEASE_NAME}-epp" -n ${NAMESPACE}
kubectl rollout status "deployment/${RELEASE_NAME}-epp" -n ${NAMESPACE} --timeout=10m
echo "      Waiting 15s for GKE service endpoints to stabilize..."
sleep 15

# 3. Run Workload
OUTPUT_DIR="$RESULTS_ROOT_DIR/$USECASE"
echo "[3/4] Running workload and saving to: $OUTPUT_DIR"
mkdir -p "$OUTPUT_DIR"

# Export dynamic environment variables for envsubst
export IP=$(kubectl get service ${RELEASE_NAME}-epp -n ${NAMESPACE} -o jsonpath='{.spec.clusterIP}')
export NAMESPACE
export BENCHMARK_PVC="${BENCHMARK_PVC:-}"
export EXPERIMENT_ID=$(date +%s)

# Resolve environment variables in config file using envsubst
TMP_CONFIG=$(mktemp -t workload-config-XXXXXXXX.yaml)
echo "   Resolving config placeholders using envsubst..."
envsubst < "$CONFIG_FILE" > "$TMP_CONFIG"

# Run workload with resolved config
$RUN_ONLY_SCRIPT -c "$TMP_CONFIG" -o "$OUTPUT_DIR"

# Cleanup
rm -f "$TMP_CONFIG"

# 4. Automatically Extract Metrics into CSVs
echo "=================================================================="
echo "📊 EXTRACTING EXPERIMENT METRICS"
echo "=================================================================="
RUN_FOLDER=$(find "${OUTPUT_DIR}/${EXPERIMENT_ID}" -mindepth 1 -maxdepth 1 -type d -name "inference-perf_*" | head -n 1)

if [ -n "$RUN_FOLDER" ]; then
  echo "   Found run folder: $RUN_FOLDER"
  echo "   Running extract_poisson_metrics.py..."
  python3 "$SETUP_DIR/extract_poisson_metrics.py" "$RUN_FOLDER" --project bobzetian-gke-dev --namespace "$NAMESPACE" > "$RUN_FOLDER/extract_poisson.log" 2>&1
  python3 "$SETUP_DIR/extract_epp_metrics.py" "$RUN_FOLDER" --project bobzetian-gke-dev --namespace "$NAMESPACE" > "$RUN_FOLDER/extract_epp.log" 2>&1
  echo "✅ Metrics successfully extracted to CSV inside your run folder!"
else
  echo "⚠️ Warning: Could not find the inference-perf run folder inside ${OUTPUT_DIR}/${EXPERIMENT_ID} to extract metrics."
fi

echo "[4/4] Complete! Results are saved in local directory: $OUTPUT_DIR"
