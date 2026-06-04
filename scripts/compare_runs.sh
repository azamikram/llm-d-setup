#!/usr/bin/env bash
set -euo pipefail

# Resolve script and workspace directories
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
WORKSPACE_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
PLOTTING_DIR="$WORKSPACE_ROOT/scripts/plotting"

function show_usage {
  local exit_code="${1:-1}"
  echo "Usage: $0 <path-to-run-a> <path-to-run-b> [options]"
  echo "  Compares two experiment runs and generates comparative plots."
  echo "  Arguments:"
  echo "    <path-to-run-a>   Path to the first run's inference-perf results folder."
  echo "    <path-to-run-b>   Path to the second run's inference-perf results folder."
  echo "  Options:"
  echo "    -o/--output-dir   Directory to save comparison results (default: results/comparisons/<ts_a>_vs_<ts_b>)"
  echo "    --label-a         Label for Run A in plots (default: Run A)"
  echo "    --label-b         Label for Run B in plots (default: Run B)"
  echo "    --no-split        Disable Short/Long request splits in CDF plots."
  echo "    -h/--help         Show this help."
  exit "$exit_code"
}

if [[ "${1:-}" == "-h" ]] || [[ "${1:-}" == "--help" ]]; then
  show_usage 0
fi

if [ $# -lt 2 ]; then
  echo "Error: Missing required arguments."
  show_usage 1
fi

PATH_A="$1"
PATH_B="$2"
shift 2

# Parse options
OUTPUT_DIR=""
LABEL_A="Run A"
LABEL_B="Run B"
NO_SPLIT=false

while [[ $# -gt 0 ]]; do
  key="$1"
  case $key in
    -o|--output-dir)
      OUTPUT_DIR="$2"
      shift
      ;;
    --label-a)
      LABEL_A="$2"
      shift
      ;;
    --label-b)
      LABEL_B="$2"
      shift
      ;;
    --no-split)
      NO_SPLIT=true
      ;;
    -h|--help)
      show_usage 0
      ;;
    *)
      echo "Unknown option: $key"
      show_usage 1
      ;;
  esac
  shift
done

# Verify input paths exist
if [ ! -d "$PATH_A" ]; then
  echo "Error: Run A path does not exist: $PATH_A"
  exit 1
fi
if [ ! -d "$PATH_B" ]; then
  echo "Error: Run B path does not exist: $PATH_B"
  exit 1
fi

# Extract timestamps dynamically from paths to build default figures directory if not provided
if [ -z "$OUTPUT_DIR" ]; then
  TS_A=$(echo "$PATH_A" | grep -oE '[0-9]{10}' | head -n 1 || echo "runA")
  TS_B=$(echo "$PATH_B" | grep -oE '[0-9]{10}' | head -n 1 || echo "runB")
  OUTPUT_DIR="$WORKSPACE_ROOT/results/comparisons/${TS_A}_vs_${TS_B}"
fi

FIGURES_DIR="$OUTPUT_DIR/figures"
LOG_DIR="$OUTPUT_DIR"

mkdir -p "$FIGURES_DIR"

echo "=================================================================="
echo "📊 COMPARISON CONFIGURATION"
echo "   Run A Path:  $PATH_A"
echo "   Run A Label: $LABEL_A"
echo "   Run B Path:  $PATH_B"
echo "   Run B Label: $LABEL_B"
echo "   Output Dir:  $OUTPUT_DIR"
echo "=================================================================="

# Check if required files exist in run folders
if [ ! -f "$PATH_A/per_request_lifecycle_metrics.json" ] || [ ! -f "$PATH_B/per_request_lifecycle_metrics.json" ]; then
  echo "⚠️ Warning: per_request_lifecycle_metrics.json missing from one or both run folders. Skipping scatter and CDF plots."
else
  echo "📊 Generating request-level comparative scatter plot..."
  python3 "$PLOTTING_DIR/plot_request_scatter.py" \
      "$PATH_A/per_request_lifecycle_metrics.json" \
      "$PATH_B/per_request_lifecycle_metrics.json" \
      "$FIGURES_DIR/length-latency.png" \
      "$LABEL_A" \
      "$LABEL_B"

  echo "📊 Generating comparative request latency CDF step curves..."
  PLOT_CDF_ARGS=(
    "$PATH_A/per_request_lifecycle_metrics.json"
    "$FIGURES_DIR/latency-cdfs.png"
    --json-b "$PATH_B/per_request_lifecycle_metrics.json"
    --label-a "$LABEL_A"
    --label-b "$LABEL_B"
  )
  if [ "$NO_SPLIT" = true ]; then
    PLOT_CDF_ARGS+=("--no-split")
  fi
  python3 "$PLOTTING_DIR/plot_latency_cdf.py" "${PLOT_CDF_ARGS[@]}"
fi

if [ ! -f "$PATH_A/extracted_ladder_metrics.csv" ] || [ ! -f "$PATH_B/extracted_ladder_metrics.csv" ]; then
  echo "⚠️ Warning: extracted_ladder_metrics.csv missing from one or both run folders. Skipping detailed comparison charts."
else
  echo "📊 Generating comparative performance charts..."
  PLOT_LADDER_ARGS=(
      "$PATH_A/extracted_ladder_metrics.csv"
      "$PATH_B/extracted_ladder_metrics.csv"
      "$FIGURES_DIR/detailed.png"
      "$LABEL_A"
      "$LABEL_B"
  )
  if [ -f "$PATH_A/extracted_epp_metrics.csv" ]; then
    PLOT_LADDER_ARGS+=("--epp-csv-a" "$PATH_A/extracted_epp_metrics.csv")
  fi
  if [ -f "$PATH_B/extracted_epp_metrics.csv" ]; then
    PLOT_LADDER_ARGS+=("--epp-csv-b" "$PATH_B/extracted_epp_metrics.csv")
  fi
  python3 "$PLOTTING_DIR/plot_latency_by_qps.py" "${PLOT_LADDER_ARGS[@]}"

  TABLE_ARGS=(
      "$PATH_A/extracted_ladder_metrics.csv"
      "$PATH_B/extracted_ladder_metrics.csv"
      "$LABEL_A"
      "$LABEL_B"
  )
  if [ -f "$PATH_A/extracted_epp_metrics.csv" ]; then
    TABLE_ARGS+=("--epp-csv-a" "$PATH_A/extracted_epp_metrics.csv")
  fi
  if [ -f "$PATH_B/extracted_epp_metrics.csv" ]; then
    TABLE_ARGS+=("--epp-csv-b" "$PATH_B/extracted_epp_metrics.csv")
  fi
  python3 "$PLOTTING_DIR/generate_comparison_table.py" "${TABLE_ARGS[@]}" > "$LOG_DIR/compare.log"

  if [ -f "$PATH_A/per_request_lifecycle_metrics.json" ] && [ -f "$PATH_B/per_request_lifecycle_metrics.json" ]; then
    echo -e "\n==================================================================" >> "$LOG_DIR/compare.log"
    echo "  CACHE METRICS COMPARISON (Prompt Tokens)" >> "$LOG_DIR/compare.log"
    echo -e "==================================================================\n" >> "$LOG_DIR/compare.log"
    python3 "$WORKSPACE_ROOT/scripts/metrics/compare_cache.py" \
        "$PATH_A/per_request_lifecycle_metrics.json" \
        "$PATH_B/per_request_lifecycle_metrics.json" \
        --label-a "$LABEL_A" \
        --label-b "$LABEL_B" >> "$LOG_DIR/compare.log"
  fi
fi

echo "=================================================================="
echo "✅ Comparison complete! Results saved in: $OUTPUT_DIR"
echo "=================================================================="

