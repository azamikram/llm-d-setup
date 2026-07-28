#!/usr/bin/env bash
set -euo pipefail

USE_ZMQ="false"
INTERVALS="50"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --zmq)
      USE_ZMQ="true"
      shift
      ;;
    --intervals)
      INTERVALS="$2"
      shift 2
      ;;
    *)
      echo "Unknown option: $1"
      echo "Usage: $0 [--zmq] [--intervals <list>]"
      exit 1
      ;;
  esac
done

if [ "$USE_ZMQ" = "true" ]; then
  BASE_CONFIG="configs/epp/values-zmq-metrics.yaml"
else
  BASE_CONFIG="configs/epp/values-metric_refresh.yaml"
fi

SWEEP_OUTPUT=$(python3 run_interval_sweep.py \
    --base-epp-config "$BASE_CONFIG" \
    --workload-config configs/workloads/spike_shared_prefix.yaml \
    --namespace refresh-ns \
    --capture-epp-logs \
    --intervals "$INTERVALS" | tee /dev/tty)

SWEEP_DIR=$(echo "$SWEEP_OUTPUT" | grep -oP 'Results Saved In: \K\S+' | head -n1 || echo "")
if [ -n "$SWEEP_DIR" ] && [ -d "$SWEEP_DIR" ]; then
    python3 generate_plots.py --run-dir "$SWEEP_DIR" --plots sweeps
fi

