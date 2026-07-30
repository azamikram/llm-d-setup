#!/usr/bin/env bash
set -euo pipefail

TARGET_CASE="static"
OUTPUT_DIR=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    -u|--usecase)
      TARGET_CASE="$2"
      shift 2
      ;;
    -o|--output-dir)
      OUTPUT_DIR="$2"
      shift 2
      ;;
    *)
      echo "Error: Unknown option: $1"
      exit 1
      ;;
  esac
done

case "$TARGET_CASE" in
  static)
    USECASE_NAME="static-prefill"
    LABEL="Static"
    ;;
  dynamic)
    USECASE_NAME="dynamic-prefill"
    LABEL="Dynamic"
    ;;
  *)
    echo "Error: Invalid usecase '$TARGET_CASE'. Supported options: static, dynamic"
    exit 1
    ;;
esac

echo "Running prefill throughput benchmark: usecase '$USECASE_NAME' (Label: $LABEL)"

# Ensure vLLM metrics scraping is enabled in namespace
kubectl apply -f configs/infrastructure/vllm-podmonitoring.yaml -n prefill-throughput-ns 2>/dev/null || true

EXTRA_ARGS=()
if [ -n "$OUTPUT_DIR" ]; then
  EXTRA_ARGS+=("-o" "$OUTPUT_DIR")
fi

RUN_OUTPUT=$(bash scripts/run_usecase.sh \
    -b default \
    -u "$USECASE_NAME" \
    -w configs/workloads/code_generation_k.yaml \
    -n prefill-throughput-ns \
    -l \
    "${EXTRA_ARGS[@]}" | tee /dev/tty)

RUN_DIR=$(echo "$RUN_OUTPUT" | grep -oP 'Results are saved in local directory: \K\S+' | head -n1 || echo "")
if [ -n "$RUN_DIR" ] && [ -d "$RUN_DIR" ]; then
    python3 generate_plots.py --run-dir "$RUN_DIR" --plots throughput latency epp scoring
fi
