#!/usr/bin/env bash
set -euo pipefail

# Resolve script directory to support running from anywhere
SETUP_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SETUP_DIR"

PATH_A="${1:-results/length/1780003350/inference-perf_1780003350_bimodal_workload}"
PATH_B="${2:-results/absolute/1780003691/inference-perf_1780003691_bimodal_workload}"

# Extract timestamps dynamically from paths to build unique figures directory
TS_A=$(echo "$PATH_A" | grep -oE '[0-9]{10}' | head -n 1 || echo "runA")
TS_B=$(echo "$PATH_B" | grep -oE '[0-9]{10}' | head -n 1 || echo "runB")

FIGURES_DIR="figures/${TS_A}-${TS_B}"
mkdir -p "$FIGURES_DIR"

echo "📊 Generating request-level comparative scatter plot..."
python3 ./plotting-scripts/plot_scatter_requests.py \
    "$PATH_A/per_request_lifecycle_metrics.json" \
    "$PATH_B/per_request_lifecycle_metrics.json" \
    "$FIGURES_DIR/length-latency.png" \
    "Length" \
    "Absolute"

echo "📊 Generating comparative performance charts..."
python3 ./plotting-scripts/plot_comparison.py \
    "$PATH_A/extracted_ladder_metrics.csv" \
    "$PATH_B/extracted_ladder_metrics.csv" \
    "$FIGURES_DIR/detailed.png" \
    "Length" \
    "Absolute"

echo "📊 Generating console comparative table..."
python3 ./plotting-scripts/compare_experiments.py \
    "$PATH_A/extracted_ladder_metrics.csv" \
    "$PATH_B/extracted_ladder_metrics.csv" \
    "Length" \
    "Absolute" > "$FIGURES_DIR/compare.log"

echo "✅ Comparison complete! Charts and logs saved in: $FIGURES_DIR"
exit 0
