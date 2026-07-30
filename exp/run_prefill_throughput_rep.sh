#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
WORKSPACE_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

REPS=5
USECASES=("static" "dynamic")
TIMESTAMP=$(date +%Y%m%d_%H%M%S)

while [[ $# -gt 0 ]]; do
  case "$1" in
    -r|--reps)
      REPS="$2"
      shift 2
      ;;
    -t|--timestamp)
      TIMESTAMP="$2"
      shift 2
      ;;
    -u|--usecase|--usecases)
      IFS=' ' read -r -a USECASES <<< "$2"
      shift 2
      ;;
    -h|--help)
      echo "Usage: $0 [options]"
      echo "  Options:"
      echo "    -r, --reps <count>        Number of repetitions per usecase (default: 5)"
      echo "    -u, --usecases <list>     Space-separated list of usecases (default: \"static dynamic\")"
      echo "    -t, --timestamp <string>  Custom timestamp folder name (default: YYYYMMDD_HHMMSS)"
      echo "    -h, --help                Show this help message"
      exit 0
      ;;
    *)
      echo "Error: Unknown option: $1"
      exit 1
      ;;
  esac
done

BASE_RESULTS_DIR="$WORKSPACE_ROOT/results/prefill-throughput-ns/rep/$TIMESTAMP"

echo "=================================================================="
echo "🚀 Starting Prefill Throughput Repeated Experiment"
echo "   Timestamp:    $TIMESTAMP"
echo "   Repetitions:  $REPS"
echo "   Use cases:    ${USECASES[*]}"
echo "   Results dir:  $BASE_RESULTS_DIR"
echo "=================================================================="

for usecase in "${USECASES[@]}"; do
  for ((n=1; n<=REPS; n++)); do
    RUN_TARGET_DIR="$BASE_RESULTS_DIR/$usecase/$n"
    echo ""
    echo "------------------------------------------------------------------"
    echo "▶️ Execution [$usecase] Run $n of $REPS"
    echo "   Saving to: $RUN_TARGET_DIR"
    echo "------------------------------------------------------------------"
    
    mkdir -p "$RUN_TARGET_DIR"
    
    bash "$SCRIPT_DIR/prefill_throughput_exp.sh" \
      -u "$usecase" \
      -o "$RUN_TARGET_DIR"
      
    echo "✅ Completed [$usecase] Run $n/$REPS"
  done
done

echo "=================================================================="
echo "🎉 All repeated benchmark runs completed!"
echo "   All results saved under: $BASE_RESULTS_DIR"
echo "=================================================================="
