#!/usr/bin/env python3
"""
===============================================================================
SCRIPT NAME: plot_throughput_latency_sweep.py
DESCRIPTION: Plots a 2x3 throughput vs latency grid (TTFT / E2E vs request rate /
             token throughput) for sweep comparisons.

REQUIRED INPUT DATA:
  - <sweep_dir>/<run_subdir>/extract_poisson.csv: CSV files for each sweep iteration.

CLI USAGE:
  python3 scripts/plotting/plot_throughput_latency_sweep.py <sweep_dir> [--metric ttft|e2e] [--output-dir OUT_DIR]

TECHNICAL DETAILS:
  - X-Axis: Request Rate / Token Throughput
  - Y-Axis: Latency Percentiles (P50, P90, P99)
  - Details: Formats 2x3 grid subplots comparing throughput-latency trade-offs.
===============================================================================
"""
import argparse
import os
import sys
import csv
import glob
import re

try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    HAS_MATPLOTLIB = True
except ImportError:
    HAS_MATPLOTLIB = False

def read_csv(path):
    data = []
    if not os.path.exists(path):
        return data
    try:
        with open(path, 'r') as f:
            reader = csv.DictReader(f)
            for row in reader:
                parsed_row = {}
                for k, v in row.items():
                    clean_k = k.strip() if k else ""
                    clean_v = v.strip() if v else ""
                    try:
                        parsed_row[clean_k] = float(clean_v)
                    except ValueError:
                        parsed_row[clean_k] = clean_v
                data.append(parsed_row)
    except Exception as e:
        print(f"Error reading CSV {path}: {e}", file=sys.stderr)
    return data

def main():
    if not HAS_MATPLOTLIB:
        print("Error: matplotlib is required for this script.", file=sys.stderr)
        sys.exit(1)

    parser = argparse.ArgumentParser(
        description="Generate a configurable throughput-latency plot (e.g., 1x3, 2x3) from a sweep run."
    )
    parser.add_argument(
        "--sweep-dir",
        required=True,
        help="Path to the sweep output directory containing interval_* subfolders."
    )
    parser.add_argument(
        "--latency-metric",
        default="E2E",
        choices=["E2E", "TTFT", "TPOT"],
        help="Latency metric to plot on Y-axis (default: E2E)"
    )
    parser.add_argument(
        "--percentiles",
        default="p50,p90",
        help="Comma-separated list of percentiles to plot as rows, e.g., 'p90' (1x3) or 'p50,p90' (2x3) (default: p50,p90)"
    )
    parser.add_argument(
        "--output",
        help="Output filename for the generated plot. If omitted, defaults to <metric>_throughput_latency_<layout>.png."
    )
    parser.add_argument(
        "--output-dir", "-o",
        default=None,
        help="Output directory for generated plot."
    )

    args = parser.parse_args()

    # Parse percentiles
    percentiles = [p.strip().lower() for p in args.percentiles.split(",")]
    for p in percentiles:
        if p not in ["p50", "p90", "p99", "p95"]:
            print(f"Error: Unsupported percentile '{p}'. Must be from: p50, p90, p95, p99", file=sys.stderr)
            sys.exit(1)

    # Find all interval directories
    pattern = os.path.join(args.sweep_dir, "interval_*")
    interval_dirs = glob.glob(pattern)
    
    if not interval_dirs:
        print(f"Error: No interval_* directories found in {args.sweep_dir}", file=sys.stderr)
        sys.exit(1)

    datasets = {}
    
    for d in interval_dirs:
        dirname = os.path.basename(d)
        match = re.match(r'^interval_(\d+)$', dirname)
        if not match:
            continue
        interval = int(match.group(1))
        
        csv_path = os.path.join(d, "extracted_ladder_metrics.csv")
        if not os.path.exists(csv_path):
            print(f"Warning: {csv_path} not found, skipping.", file=sys.stderr)
            continue
            
        data = read_csv(csv_path)
        # Check if there are any stages > 0
        has_post_warmup = any(int(r.get("Stage", -1)) > 0 for r in data)
        
        # Filter out warmup (Stage 0) only if post-warmup stages exist
        stages = [r for r in data if int(r.get("Stage", -1)) > 0 or (int(r.get("Stage", -1)) == 0 and not has_post_warmup)]
        stages.sort(key=lambda x: x.get("Target QPS", 0.0))
        
        if stages:
            datasets[interval] = stages

    if not datasets:
        print("Error: No data could be loaded.", file=sys.stderr)
        sys.exit(1)

    sorted_intervals = sorted(list(datasets.keys()))
    
    # Setup plot grid dynamically based on number of percentiles
    num_rows = len(percentiles)
    fig, axes = plt.subplots(num_rows, 3, figsize=(18, 5 * num_rows), sharex='col', squeeze=False)
    
    metric_label = args.latency_metric
    unit = "seconds" if args.latency_metric in ["E2E", "TTFT"] else "ms"
    
    layout_str = f"{num_rows}x3"
    fig.suptitle(f"{metric_label} Latency vs Throughput Sweep ({layout_str}) - {os.path.basename(args.sweep_dir.rstrip('/'))}", fontsize=16, y=0.98 if num_rows > 1 else 1.02)

    # Colormaps for intervals
    cmap = plt.get_cmap("tab10")
    colors = {interval: cmap(i % 10) for i, interval in enumerate(sorted_intervals)}

    # Map metric to CSV column names
    metric_map = {
        "E2E": {
            "p50": "E2E p50 (s)",
            "p90": "E2E p90 (s)",
            "p95": "E2E p95 (s)",
            "p99": "E2E p99 (s)"
        },
        "TTFT": {
            "p50": "TTFT p50 (s)",
            "p90": "TTFT p90 (s)",
            "p95": "TTFT p95 (s)",
            "p99": "TTFT p99 (s)"
        },
        "TPOT": {
            "p50": "TPOT p50 (ms)",
            "p90": "TPOT p90 (ms)",
            "p95": "TPOT p95 (ms)",
            "p99": "TPOT p99 (ms)"
        }
    }

    for row_idx, pct in enumerate(percentiles):
        col_name = metric_map[args.latency_metric][pct]
        row_label = pct.upper()
        
        for interval in sorted_intervals:
            stages = datasets[interval]
            color = colors[interval]
            label = f"{interval}ms"
            
            # Extract rates
            input_rates = [r.get("Input t/s", 0.0) for r in stages]
            output_rates = [r.get("Output t/s", 0.0) for r in stages]
            total_rates = [r.get("Total t/s", 0.0) for r in stages]
            
            # Extract latencies
            latency = [r.get(col_name, 0.0) for r in stages]
            
            # Plot vs Rates (Cols 0, 1, 2)
            axes[row_idx, 0].plot(input_rates, latency, "o-", color=color, label=label)
            axes[row_idx, 1].plot(output_rates, latency, "s-", color=color, label=label)
            axes[row_idx, 2].plot(total_rates, latency, "d-", color=color, label=label)

        # Set row labels (Y labels on the first column of each row)
        axes[row_idx, 0].set_ylabel(f"{row_label} {metric_label} ({unit})", fontsize=12)
        
        # Add grid to all panels
        for col_idx in range(3):
            axes[row_idx, col_idx].grid(True, alpha=0.3)
            # Show legend on the first column of each row
            if col_idx == 0:
                axes[row_idx, col_idx].legend(title="Refresh Interval", loc="upper left", fontsize=8)

    # Set column titles (only on the top row)
    axes[0, 0].set_title(f"{metric_label} vs Input Token Rate", fontsize=14)
    axes[0, 1].set_title(f"{metric_label} vs Output Token Rate", fontsize=14)
    axes[0, 2].set_title(f"{metric_label} vs Total Token Rate", fontsize=14)

    # Set X labels (only on the bottom row)
    bottom_row = num_rows - 1
    axes[bottom_row, 0].set_xlabel("Input Tokens/sec", fontsize=12)
    axes[bottom_row, 1].set_xlabel("Output Tokens/sec", fontsize=12)
    axes[bottom_row, 2].set_xlabel("Total Tokens/sec", fontsize=12)

    plt.tight_layout()
    
    # Resolve output path
    output_filename = args.output
    if not output_filename:
        pct_str = "_".join(percentiles)
        output_filename = f"{args.latency_metric.lower()}_throughput_latency_{pct_str}.png"
        
    if args.output_dir:
        output_path = os.path.join(args.output_dir, os.path.basename(output_filename))
    elif os.path.isabs(output_filename):
        output_path = output_filename
    else:
        output_path = os.path.join(args.sweep_dir, "plots", "sweeps", output_filename)
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
        
    plt.savefig(output_path, dpi=150, bbox_inches="tight")
    plt.close()
    print(f"🎉 Successfully generated {layout_str} {metric_label} throughput-latency plot at: {output_path}")

if __name__ == "__main__":
    main()
