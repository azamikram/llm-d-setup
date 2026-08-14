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
CAPTURE_EPP_LOGS="false"
CAPTURE_GC_TELEMETRY="false"

function show_usage {
  echo "Usage: $0 -u <usecase-name> [options]"
  echo "  Runs EPP with a specific config and sends a workload to it."
  echo "  Options:"
  echo "    -u/--usecase          Name of the usecase (expects configs/epp/values-<usecase>.yaml)"
  echo "    -b/--base-config      Optional name or path of the base EPP config to merge with"
  echo "    -w/--workload-config  Path to the workload config file (default: $WORKLOAD_CONFIG)"
  echo "    -n/--namespace        Kubernetes namespace (default: $NAMESPACE)"
  echo "    -r/--release          Helm release name (default: $RELEASE_NAME)"
  echo "    -v/--version          GAIE Helm chart version (default: $GAIE_VERSION)"
  echo "    -p/--project          GCP Project ID (required for extracting EPP/Prometheus metrics)"
  echo "    -l/--capture-epp-logs Capture EPP logs during the run (default: false)"
  echo "    -g/--capture-gc-telemetry Capture 1Hz EPP Go runtime GC & heap telemetry (default: false)"
  echo "    -o/--output-dir       Custom exact output directory for results (overrides default structure)"
  echo "    --skip-deploy         Skip EPP deployment and restart (assume already deployed)"
  echo "    -h/--help             Show this help."
  exit 1
}

USECASE=""
BASE_CONFIG=""
CONFIG_FILE=""
SKIP_DEPLOY="false"
CUSTOM_OUTPUT_DIR=""

while [[ $# -gt 0 ]]; do
  key="$1"
  case $key in
    -u|--usecase)
      USECASE="$2"
      shift
      ;;
    -b|--base-config)
      BASE_CONFIG="$2"
      shift
      ;;
    -w|--workload-config|-c|--config)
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
    -l|--capture-epp-logs)
      CAPTURE_EPP_LOGS="true"
      ;;
    -g|--capture-gc-telemetry)
      CAPTURE_GC_TELEMETRY="true"
      ;;
    -o|--output-dir)
      CUSTOM_OUTPUT_DIR="$2"
      shift
      ;;
    --skip-deploy)
      SKIP_DEPLOY="true"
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

# Resolve EPP Usecase values file
VALUES_FILE="$WORKSPACE_ROOT/configs/epp/values-${USECASE}.yaml"
if [ ! -f "$VALUES_FILE" ]; then
  echo "Error: Config values file not found at: $VALUES_FILE"
  exit 1
fi

# Resolve EPP Base values file (optional)
BASE_VALUES_FILE=""
if [ -n "$BASE_CONFIG" ]; then
  if [[ "$BASE_CONFIG" == *".yaml"* ]] || [[ "$BASE_CONFIG" == *"/"* ]]; then
    BASE_VALUES_FILE="$BASE_CONFIG"
  else
    BASE_VALUES_FILE="$WORKSPACE_ROOT/configs/epp/values-${BASE_CONFIG}.yaml"
  fi
  
  if [ ! -f "$BASE_VALUES_FILE" ]; then
    echo "Error: Base config values file not found at: $BASE_VALUES_FILE"
    exit 1
  fi
fi

echo "=================================================================="
echo "🚀 USE CASE: $USECASE"
if [ -n "$BASE_VALUES_FILE" ]; then
  echo "   Using EPP base values: $BASE_VALUES_FILE"
fi
echo "   Using EPP values:      $VALUES_FILE"
echo "   Using Workload config: $CONFIG_FILE"
echo "   Namespace:             $NAMESPACE"
echo "   Release Name:          $RELEASE_NAME"
echo "   GAIE Version:          $GAIE_VERSION"
if [ -n "$PROJECT" ]; then
  echo "   GCP Project:           $PROJECT"
fi
echo "=================================================================="

# Check if namespace exists
if ! kubectl get namespace "${NAMESPACE}" >/dev/null 2>&1; then
  echo "❌ Error: Namespace '${NAMESPACE}' does not exist."
  exit 1
fi

# 1. Upgrade/Install EPP Helm Chart and Restart
if [ "$SKIP_DEPLOY" = "false" ]; then
  HELM_ARGS=(
    upgrade --install "${RELEASE_NAME}"
    oci://registry.k8s.io/gateway-api-inference-extension/charts/standalone
  )
  
  if [ -n "$BASE_VALUES_FILE" ]; then
    HELM_ARGS+=("-f" "$BASE_VALUES_FILE")
  fi
  
  HELM_ARGS+=(
    "-f" "$VALUES_FILE"
    "-n" "${NAMESPACE}"
    "--version" "${GAIE_VERSION}"
  )

  echo "[1/5] Upgrading/Installing EPP Standalone Helm release..."
  helm "${HELM_ARGS[@]}"

  # 2. Restart Deployment to ensure config is loaded
  echo "[2/5] Force restarting EPP deployment to load new plugins..."
  kubectl rollout restart "deployment/${RELEASE_NAME}-epp" -n ${NAMESPACE}
  kubectl rollout status "deployment/${RELEASE_NAME}-epp" -n ${NAMESPACE} --timeout=10m
  echo "      Waiting 15s for GKE service endpoints to stabilize..."
  sleep 15
else
  echo "[1/5] & [2/5] Skipped EPP deployment (using existing deployment)"
fi

# 2.5 Wait for vLLM Backends to be fully ready (all replicas ready)
echo "[2.5/5] Verifying backend model server capacity..."
VLLM_DEPLOYMENT=$(kubectl get deployment -n ${NAMESPACE} -l llm-d.ai/role=decode -o jsonpath='{.items[0].metadata.name}' 2>/dev/null || echo "")

if [ -n "$VLLM_DEPLOYMENT" ]; then
  TARGET_REPLICAS=$(kubectl get deployment ${VLLM_DEPLOYMENT} -n ${NAMESPACE} -o jsonpath='{.spec.replicas}' 2>/dev/null || echo 0)
  TARGET_REPLICAS=${TARGET_REPLICAS:-0}
  
  if [ "$TARGET_REPLICAS" -gt 0 ]; then
    echo "   Target capacity: $TARGET_REPLICAS replicas for deployment '$VLLM_DEPLOYMENT'"
    while true; do
      READY_REPLICAS=$(kubectl get deployment ${VLLM_DEPLOYMENT} -n ${NAMESPACE} -o jsonpath='{.status.readyReplicas}' 2>/dev/null || echo 0)
      READY_REPLICAS=${READY_REPLICAS:-0}
      
      if [ "$READY_REPLICAS" -eq "$TARGET_REPLICAS" ]; then
        echo "✅ All $TARGET_REPLICAS replicas are ready and healthy!"
        break
      else
        echo "   ⏳ Waiting for vLLM backends to scale up... ($READY_REPLICAS/$TARGET_REPLICAS replicas ready). Retrying in 10s..."
        sleep 10
      fi
    done
  else
    echo "⚠️ Warning: Target replicas for '$VLLM_DEPLOYMENT' is 0. Skipping capacity verification."
  fi
else
  echo "⚠️ Warning: Could not detect vLLM decode deployment by label 'llm-d.ai/role=decode'. Skipping capacity verification."
fi

# 3. Run Workload
if [ -n "$CUSTOM_OUTPUT_DIR" ]; then
  OUTPUT_DIR="$CUSTOM_OUTPUT_DIR"
  echo "[3/5] Running workload and saving to custom output dir: $OUTPUT_DIR"
else
  OUTPUT_DIR="$WORKSPACE_ROOT/results/$NAMESPACE/$USECASE"
  echo "[3/5] Running workload and saving to: $OUTPUT_DIR"
fi
mkdir -p "$OUTPUT_DIR"

# Export dynamic environment variables for envsubst
export IP=$(kubectl get service ${RELEASE_NAME}-epp -n ${NAMESPACE} -o jsonpath='{.spec.clusterIP}')
export NAMESPACE
export BENCHMARK_PVC="${BENCHMARK_PVC:-}"
if [ -z "${BENCHMARK_PVC}" ]; then
  echo "⚠️  Warning: BENCHMARK_PVC is not set. The harness will use emptyDir (local node storage)."
  echo "   If the GKE node is recreated or upgraded during the run, all results will be LOST."
  echo "   For long-running benchmarks, it is highly recommended to use a PVC."
fi

MAX_ATTEMPTS=2
ATTEMPT=1
SUCCESS=false

while [ $ATTEMPT -le $MAX_ATTEMPTS ]; do
  if [ $MAX_ATTEMPTS -gt 1 ]; then
    echo -e "\n🔄 --- Workload Run Attempt $ATTEMPT of $MAX_ATTEMPTS ---"
  fi

  export EXPERIMENT_ID="${EXPERIMENT_ID:-$(date +%s)}"
  if [ -n "$CUSTOM_OUTPUT_DIR" ]; then
    RUN_FOLDER="$CUSTOM_OUTPUT_DIR"
  else
    RUN_FOLDER="${OUTPUT_DIR}/${EXPERIMENT_ID}"
  fi
  
  # Resolve environment variables in config file using envsubst
  TMP_CONFIG=$(mktemp -t workload-config-XXXXXXXX.yaml)
  echo "   Resolving config placeholders using envsubst..."
  envsubst < "$CONFIG_FILE" > "$TMP_CONFIG"
  
  # Create the run folder early so we can save EPP logs to it
  mkdir -p "$RUN_FOLDER"

  # Find the EPP pod name to stream its logs (only if capturing logs or GC telemetry)
  EPP_POD=""
  EPP_LOG_PID=""
  GC_TEL_PID=""
  if [ "$CAPTURE_EPP_LOGS" = "true" ] || [ "$CAPTURE_GC_TELEMETRY" = "true" ]; then
    # Matches any pod name containing '-epp-', excluding those that are terminating (have a deletionTimestamp)
    EPP_POD=$(kubectl get pods -n "$NAMESPACE" -o jsonpath='{range .items[*]}{.metadata.name}{" "}{.metadata.deletionTimestamp}{"\n"}{end}' | awk '$2=="" {print $1}' | grep -E -- '-epp-[a-z0-9]+-[a-z0-9]+$' | head -n 1 || echo "")
  fi

  if [ "$CAPTURE_EPP_LOGS" = "true" ]; then
    if [ -n "$EPP_POD" ]; then
      echo "   🎬 Starting live EPP log stream from pod '$EPP_POD'..."
      # Stream EPP logs in the background and redirect to the experiment folder
      kubectl logs "$EPP_POD" -n "$NAMESPACE" -c epp -f > "$RUN_FOLDER/epp.log" 2>&1 &
      EPP_LOG_PID=$!
    else
      echo "⚠️  Warning: Could not find EPP pod. EPP logs will NOT be captured for this run."
    fi
  else
    echo "ℹ️  EPP log capture is disabled (use -l/--capture-epp-logs to enable)."
  fi

  if [ "$CAPTURE_GC_TELEMETRY" = "true" ]; then
    if [ -n "$EPP_POD" ]; then
      echo "   📡 Starting live 1Hz GC telemetry scraper on pod '$EPP_POD'..."
      python3 "$WORKSPACE_ROOT/scripts/metrics/collect_gc_telemetry.py" --pod "$EPP_POD" --namespace "$NAMESPACE" --output-dir "$RUN_FOLDER" > "$RUN_FOLDER/collect_gc_telemetry.log" 2>&1 &
      GC_TEL_PID=$!
    else
      echo "⚠️  Warning: Could not find EPP pod. GC telemetry will NOT be captured."
    fi
  fi

  # Run workload with resolved config
  echo "   Launching workload harness..."
  set +e
  $RUN_HARNESS_SCRIPT -c "$TMP_CONFIG" -o "$OUTPUT_DIR"
  HARNESS_STATUS=$?
  set -e
  
  # Stop EPP log stream if it was started
  if [ -n "$EPP_LOG_PID" ]; then
    echo "   🛑 Stopping EPP log stream..."
    kill "$EPP_LOG_PID" 2>/dev/null || true
    wait "$EPP_LOG_PID" 2>/dev/null || true
    echo "✅ EPP logs successfully saved to: $RUN_FOLDER/epp.log"
  fi

  # Stop GC telemetry scraper if it was started
  if [ -n "$GC_TEL_PID" ]; then
    echo "   🛑 Stopping GC telemetry scraper..."
    kill -TERM "$GC_TEL_PID" 2>/dev/null || true
    wait "$GC_TEL_PID" 2>/dev/null || true
    echo "✅ GC telemetry successfully captured in: $RUN_FOLDER"
  fi
  
  # Cleanup workload config
  rm -f "$TMP_CONFIG"
  
  if [ $HARNESS_STATUS -ne 0 ]; then
    echo "❌ Error: Harness script failed with exit code: $HARNESS_STATUS"
    exit $HARNESS_STATUS
  fi

  # Reorganize files: Move them from all nested inference-perf_* folders to the parent folder (EXPERIMENT_ID folder)
  # This keeps the results folder flat (results/<usecase>/<experiment_id>/stage_0_...)
  # Wait a bit for files to be written and synced in PVC if needed
  sleep 5
  # Reorganize files: Move them to RUN_FOLDER and flatten the structure
  # The files could be in RUN_FOLDER/EXPERIMENT_ID/inference-perf_* (if CUSTOM_OUTPUT_DIR was used)
  # or in RUN_FOLDER/inference-perf_* (default case)
  TARGET_SEARCH_DIR="${RUN_FOLDER}"
  USING_CUSTOM_DIR="false"
  
  if [ -n "$CUSTOM_OUTPUT_DIR" ] && [ -d "${RUN_FOLDER}/${EXPERIMENT_ID}" ]; then
    TARGET_SEARCH_DIR="${RUN_FOLDER}/${EXPERIMENT_ID}"
    USING_CUSTOM_DIR="true"
  fi
  
  echo "ℹ️ Searching for results in: $TARGET_SEARCH_DIR"
  find "${TARGET_SEARCH_DIR}" -mindepth 1 -maxdepth 1 -type d -name "inference-perf_*" | while read -r NESTED_FOLDER; do
    if [ -n "$NESTED_FOLDER" ]; then
      echo "ℹ️ Reorganizing results: Moving files from $NESTED_FOLDER up to $RUN_FOLDER..."
      find "$NESTED_FOLDER" -mindepth 1 -maxdepth 1 -exec mv -t "${RUN_FOLDER}/" {} +
      rmdir "$NESTED_FOLDER"
    fi
  done
  
  # Clean up the extra timestamp directory if we used a custom output dir
  if [ "$USING_CUSTOM_DIR" = "true" ]; then
    rmdir "${TARGET_SEARCH_DIR}" 2>/dev/null || true
  fi

  # Copy the configs used to the run folder for reproducibility
  if [ -d "$RUN_FOLDER" ]; then
    if [ -f "$CONFIG_FILE" ]; then
      echo "ℹ️ Copying workload config to results as workload-conf.yaml"
      cp "$CONFIG_FILE" "$RUN_FOLDER/workload-conf.yaml"
    fi
    if [ -f "$VALUES_FILE" ]; then
      echo "ℹ️ Copying EPP config to results as epp-conf.yaml"
      cp "$VALUES_FILE" "$RUN_FOLDER/epp-conf.yaml"
    fi
  fi
  
  # Run validation
  if [ -n "$PROJECT" ] && [ -d "$RUN_FOLDER" ]; then
    echo "=================================================================="
    echo "🔍 RUNNING EXPERIMENT VALIDATION"
    echo "=================================================================="
    set +e
    python3 "$WORKSPACE_ROOT/scripts/metrics/validate_run.py" "$RUN_FOLDER" --project "$PROJECT" --namespace "$NAMESPACE"
    VALIDATION_STATUS=$?
    set -e
    
    if [ $VALIDATION_STATUS -eq 0 ]; then
      echo "✅ Run validation passed (HEALTHY)."
      SUCCESS=true
      break
    elif [ $VALIDATION_STATUS -eq 2 ]; then
      echo "⚠️ Run validation warnings (DEGRADED but stable). Proceeding with this run..."
      SUCCESS=true
      break
    elif [ $VALIDATION_STATUS -eq 1 ]; then
      echo "❌ Run validation failed (UNSTABLE - preemption detected)."
      if [ $ATTEMPT -lt $MAX_ATTEMPTS ]; then
        echo "🔄 Discarding results for run $EXPERIMENT_ID and retrying in 30s..."
        rm -rf "$RUN_FOLDER"
        sleep 30
        ATTEMPT=$((ATTEMPT + 1))
      else
        echo "❌ Maximum attempts reached. Saving failed run results for debugging."
        break
      fi
    else
      echo "⚠️ Warning: Validation script exited with unexpected code: $VALIDATION_STATUS. Proceeding anyway."
      SUCCESS=true
      break
    fi
  else
    # If no project (GMP) or folder doesn't exist, skip validation and proceed
    SUCCESS=true
    break
  fi
done

if [ "$SUCCESS" = "false" ]; then
  echo "❌ Error: Workload run failed validation after $MAX_ATTEMPTS attempts."
  exit 3
fi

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
  
  # 4.5. Automatically Analyze EPP Logs (if captured)
  if [ "$CAPTURE_EPP_LOGS" = "true" ] && [ -f "$RUN_FOLDER/epp.log" ]; then
    echo "   Running analyze_epp_logs.py..."
    python3 "$WORKSPACE_ROOT/scripts/analyze_epp_logs.py" "$RUN_FOLDER/epp.log" --output-dir "$RUN_FOLDER" > "$RUN_FOLDER/analyze_epp_logs.log" 2>&1
    echo "✅ EPP routing analysis successfully saved to: $RUN_FOLDER/routing_analysis.txt"
  fi

  # 4.6. Automatically Extract GC & Heap Metrics (if captured)
  if [ -f "$RUN_FOLDER/raw_gc_telemetry.json" ] || [ -f "$RUN_FOLDER/raw_gc_telemetry.csv" ]; then
    echo "   Running extract_gc_metrics.py..."
    python3 "$WORKSPACE_ROOT/scripts/metrics/extract_gc_metrics.py" "$RUN_FOLDER" > "$RUN_FOLDER/extract_gc_metrics.log" 2>&1
    echo "✅ GC metrics successfully extracted to: $RUN_FOLDER/gc_metrics.json"
  fi
else
  echo "❌ Error: Run folder does not exist: $RUN_FOLDER"
  exit 1
fi

echo "[5/5] Complete! Results are saved in local directory: $OUTPUT_DIR"

