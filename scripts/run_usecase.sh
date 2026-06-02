#!/usr/bin/env bash
set -euo pipefail

# Resolve script and workspace directories
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
WORKSPACE_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

# Load project-level env config if it exists to set defaults
if [ -f "$WORKSPACE_ROOT/configs/project.env" ]; then
  echo "ℹ️ Loading defaults from configs/project.env"
  source "$WORKSPACE_ROOT/configs/project.env"
fi

# Default Constants (can be overridden by flags or env vars)
NAMESPACE="${NAMESPACE:-sample-ns}"
RELEASE_NAME="${RELEASE_NAME:-custom}"
GAIE_VERSION="${GAIE_VERSION:-v1.5.0}"
PROJECT="${PROJECT:-}" # Optional GCP Project for GMP metrics
WORKLOAD_CONFIG="$WORKSPACE_ROOT/configs/workloads/bimodal.yaml"
RUN_HARNESS_SCRIPT="$WORKSPACE_ROOT/scripts/run_harness.sh"
RESULTS_ROOT_DIR="$WORKSPACE_ROOT/results"

function show_usage {
  echo "Usage: $0 -u <usecase-name> [options]"
  echo "  Runs EPP with a specific config and sends a workload to it."
  echo "  Options:"
  echo "    -u/--usecase      Name of the usecase (expects configs/epp/values-<usecase>.yaml)"
  echo "    -c/--config       Path to the workload config file (default: $WORKLOAD_CONFIG)"
  echo "    -n/--namespace    Kubernetes namespace (default: $NAMESPACE)"
  echo "    -r/--release      Helm release name (default: $RELEASE_NAME)"
  echo "    -v/--version      GAIE Helm chart version (default: $GAIE_VERSION)"
  echo "    -p/--project      GCP Project ID (required for extracting EPP/Prometheus metrics)"
  echo "    -h/--help         Show this help."
  exit 1
}

USECASE=""
CONFIG_FILE=""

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
    -n|--namespace)
      NAMESPACE="$2"
      shift
      ;;
    -r|--release)
      RELEASE_NAME="$2"
      shift
      ;;
    -v|--version)
      GAIE_VERSION="$2"
      shift
      ;;
    -p|--project)
      PROJECT="$2"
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

# Use default config if not provided
if [ -z "$CONFIG_FILE" ]; then
  CONFIG_FILE="$WORKLOAD_CONFIG"
fi

VALUES_FILE="$WORKSPACE_ROOT/configs/epp/values-${USECASE}.yaml"

if [ ! -f "$VALUES_FILE" ]; then
  echo "Error: Config values file not found at: $VALUES_FILE"
  exit 1
fi

echo "=================================================================="
echo "🚀 USE CASE: $USECASE"
echo "   Using EPP values: $VALUES_FILE"
echo "   Using Workload config: $CONFIG_FILE"
echo "   Namespace: $NAMESPACE"
echo "   Release Name: $RELEASE_NAME"
echo "   GAIE Version: $GAIE_VERSION"
if [ -n "$PROJECT" ]; then
  echo "   GCP Project: $PROJECT"
fi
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
$RUN_HARNESS_SCRIPT -c "$TMP_CONFIG" -o "$OUTPUT_DIR"

# Cleanup workload config
rm -f "$TMP_CONFIG"

# Reorganize files: Move them from the nested inference-perf_* folder to the parent folder (EXPERIMENT_ID folder)
# This keeps the results folder flat (results/<usecase>/<experiment_id>/stage_0_...)
NESTED_FOLDER=$(find "${OUTPUT_DIR}/${EXPERIMENT_ID}" -mindepth 1 -maxdepth 1 -type d -name "inference-perf_*" | head -n 1)
if [ -n "$NESTED_FOLDER" ]; then
  echo "ℹ️ Reorganizing results: Moving files from $NESTED_FOLDER up to parent..."
  find "$NESTED_FOLDER" -mindepth 1 -maxdepth 1 -exec mv -t "${OUTPUT_DIR}/${EXPERIMENT_ID}/" {} +
  rmdir "$NESTED_FOLDER"
fi

RUN_FOLDER="${OUTPUT_DIR}/${EXPERIMENT_ID}"

# 4. Automatically Extract Metrics into CSVs
echo "=================================================================="
echo "📊 EXTRACTING EXPERIMENT METRICS"
echo "=================================================================="

if [ -d "$RUN_FOLDER" ]; then
  echo "   Using run folder: $RUN_FOLDER"
  
  # Extract Poisson metrics (GCP project is optional)
  EXTRACT_POISSON_ARGS=("$RUN_FOLDER" --namespace "$NAMESPACE")
  if [ -n "$PROJECT" ]; then
    EXTRACT_POISSON_ARGS+=("--project" "$PROJECT")
  fi
  echo "   Running extract_poisson.py..."
  python3 "$WORKSPACE_ROOT/scripts/metrics/extract_poisson.py" "${EXTRACT_POISSON_ARGS[@]}" > "$RUN_FOLDER/extract_poisson.log" 2>&1
  
  # Extract EPP metrics (Requires GCP project)
  if [ -n "$PROJECT" ]; then
    echo "   Running extract_epp.py..."
    python3 "$WORKSPACE_ROOT/scripts/metrics/extract_epp.py" "$RUN_FOLDER" --project "$PROJECT" --namespace "$NAMESPACE" > "$RUN_FOLDER/extract_epp.log" 2>&1
    echo "✅ Metrics successfully extracted to CSV inside your run folder!"
  else
    echo "⚠️ Warning: GCP Project not specified. Skipping EPP metrics extraction (extract_epp.py)."
    echo "   (Client-side metrics were still extracted by extract_poisson.py)"
  fi
else
  echo "❌ Error: Run folder does not exist: $RUN_FOLDER"
  exit 1
fi

echo "[4/4] Complete! Results are saved in local directory: $OUTPUT_DIR"

