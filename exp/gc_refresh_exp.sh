#!/usr/bin/env bash
set -euo pipefail

# ==============================================================================
# SCRIPT NAME: gc_refresh_exp.sh
# DESCRIPTION: Orchestrates Garbage Collection & Heap Allocation benchmark sweep
#              comparing HTTP Polling across intervals vs. ZMQ Streaming baseline.
# ==============================================================================

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WORKSPACE_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

NAMESPACE="${NAMESPACE:-refresh-ns}"
RELEASE="${RELEASE_NAME:-custom}"
WORKLOAD="${WORKLOAD:-configs/workloads/gc_warmup_steady.yaml}"
HTTP_INTERVALS="6,25,50,200,500"
ZMQ_INTERVAL="50"
RUN_HTTP="true"
RUN_ZMQ="true"
RUN_PLOTS="true"
OUTPUT_DIR=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --namespace|-n)
      NAMESPACE="$2"
      shift 2
      ;;
    --release|-r)
      RELEASE="$2"
      shift 2
      ;;
    --workload|-w)
      WORKLOAD="$2"
      shift 2
      ;;
    --http-intervals)
      HTTP_INTERVALS="$2"
      shift 2
      ;;
    --zmq-interval)
      ZMQ_INTERVAL="$2"
      shift 2
      ;;
    --output-dir|-o)
      OUTPUT_DIR="$2"
      shift 2
      ;;
    --skip-http)
      RUN_HTTP="false"
      shift
      ;;
    --skip-zmq)
      RUN_ZMQ="false"
      shift
      ;;
    --skip-plots)
      RUN_PLOTS="false"
      shift
      ;;
    *)
      echo "Unknown option: $1"
      echo "Usage: $0 [--namespace <ns>] [--release <rel>] [--workload <yaml>] [--http-intervals <list>] [--zmq-interval <int>] [--output-dir <dir>] [--skip-http] [--skip-zmq] [--skip-plots]"
      exit 1
      ;;
  esac
done

TIMESTAMP=$(date +%s)
if [ -z "$OUTPUT_DIR" ]; then
  SWEEP_ROOT="$WORKSPACE_ROOT/results/$NAMESPACE/gc_sweeps_$TIMESTAMP"
else
  SWEEP_ROOT="$OUTPUT_DIR"
fi

mkdir -p "$SWEEP_ROOT"

echo "=================================================================="
echo "🧪 GO RUNTIME GC & HEAP ALLOCATION EXPERIMENT SUITE"
echo "   Namespace:        $NAMESPACE"
echo "   Release:          $RELEASE"
echo "   Workload:         $WORKLOAD"
echo "   HTTP Intervals:   $HTTP_INTERVALS"
echo "   ZMQ Interval:     $ZMQ_INTERVAL (Fixed Baseline)"
echo "   Output Root Dir:  $SWEEP_ROOT"
echo "=================================================================="

# 1. Execute HTTP Polling Sweep
if [ "$RUN_HTTP" = "true" ]; then
  echo -e "\n📡 [1/2] Executing HTTP Polling Sweep across intervals ($HTTP_INTERVALS ms)..."
  python3 "$WORKSPACE_ROOT/run_interval_sweep.py" \
      --base-epp-config "configs/epp/values-metric_refresh.yaml" \
      --workload-config "$WORKLOAD" \
      --namespace "$NAMESPACE" \
      --release "$RELEASE" \
      --capture-gc-telemetry \
      --capture-epp-logs \
      --intervals "$HTTP_INTERVALS" \
      --output-dir "$SWEEP_ROOT/http_polling"
fi

# 2. Execute ZMQ Streaming Baseline Run
if [ "$RUN_ZMQ" = "true" ]; then
  echo -e "\n⚡ [2/2] Executing ZMQ Streaming Baseline run ($ZMQ_INTERVAL ms)..."
  python3 "$WORKSPACE_ROOT/run_interval_sweep.py" \
      --base-epp-config "configs/epp/values-zmq-metrics.yaml" \
      --workload-config "$WORKLOAD" \
      --namespace "$NAMESPACE" \
      --release "$RELEASE" \
      --capture-gc-telemetry \
      --capture-epp-logs \
      --intervals "$ZMQ_INTERVAL" \
      --output-dir "$SWEEP_ROOT/zmq_streaming"
fi

# 3. Extract & Compile Unified GC Summary Table
echo -e "\n📊 Compiling Unified GC Benchmark Summary Table..."
python3 "$WORKSPACE_ROOT/scripts/metrics/extract_gc_metrics.py" "$SWEEP_ROOT"

# 4. Generate GC & Memory Plots
if [ "$RUN_PLOTS" = "true" ]; then
  echo -e "\n📈 Generating GC & Memory Timeline, CDF, and Scaling Plots..."
  python3 "$WORKSPACE_ROOT/generate_plots.py" --run-dir "$SWEEP_ROOT" --plots gc_memory
fi

echo -e "\n=================================================================="
echo "✅ GC BENCHMARK EXPERIMENT PIPELINE COMPLETE!"
echo "   Results & Plots: $SWEEP_ROOT"
echo "=================================================================="
