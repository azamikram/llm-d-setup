#!/usr/bin/env python3
"""
===============================================================================
SCRIPT NAME: plot_gc_sweep_scaling.py
DESCRIPTION: Plots scaling curves comparing HTTP Polling across metric update
             intervals against the fixed ZMQ Streaming baseline for:
             1. Heap Allocation Rate (MB/s)
             2. GC CPU Overhead (%)
             3. GC Cycle Frequency (/min)
===============================================================================
"""

import argparse
import csv
import json
import os
import re
import sys
import numpy as np

try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    HAS_MATPLOTLIB = True
except ImportError:
    HAS_MATPLOTLIB = False

def parse_runs_from_dir(sweep_dir):
    """Parses gc_metrics.json files or gc_summary_table.csv from sweep_dir."""
    http_runs = {}
    zmq_metrics = None

    # Check for gc_summary_table.csv first
    csv_table = os.path.join(sweep_dir, "gc_summary_table.csv")
    if os.path.exists(csv_table):
        try:
            with open(csv_table, 'r') as f:
                reader = csv.DictReader(f)
                for row in reader:
                    strat = row.get("Strategy", "")
                    interv_str = row.get("Update Interval", "")
                    m_int = re.search(r'(\d+)', interv_str)
                    interv_val = int(m_int.group(1)) if m_int else 50
                    
                    data = {
                        "alloc_rate_mb_s": float(row.get("Alloc Rate (MB/s)", 0)),
                        "gc_cycles_per_min": float(row.get("GC Cycles (/min)", 0)),
                        "gc_cpu_fraction_pct": float(row.get("GC CPU Fraction (%)", "0").replace("%", "")),
                        "total_cpu_cores": float(row.get("Total CPU (Cores)", 0)),
                        "rss_mb": float(row.get("RSS (MB)", 0))
                    }
                    if "zmq" in strat.lower():
                        zmq_metrics = data
                    else:
                        http_runs[interv_val] = data
        except Exception as e:
            print(f"Warning: Failed to parse {csv_table}: {e}", file=sys.stderr)

    # Fallback to scanning subdirectories for gc_metrics.json
    if not http_runs and not zmq_metrics:
        for root, _, files in os.walk(sweep_dir):
            if "gc_metrics.json" in files:
                try:
                    with open(os.path.join(root, "gc_metrics.json"), 'r') as f:
                        data = json.load(f)
                    if "zmq" in root.lower():
                        zmq_metrics = data
                    else:
                        m = re.search(r'interval_(\d+)', root)
                        if m:
                            http_runs[int(m.group(1))] = data
                except Exception as e:
                    print(f"Warning: Failed to load gc_metrics.json in {root}: {e}", file=sys.stderr)

    return http_runs, zmq_metrics

def main():
    parser = argparse.ArgumentParser(description="Plot GC Scaling Comparison Curves.")
    parser.add_argument("sweep_dir", nargs="?", help="Path to sweep directory containing GC metrics")
    parser.add_argument("--sweep-dir", help="Path to sweep directory (alternative to positional argument)")
    parser.add_argument("--output-dir", "-o", help="Directory to save generated plots")

    args, unknown = parser.parse_known_args()

    if not HAS_MATPLOTLIB:
        print("❌ Error: matplotlib is required for plotting.", file=sys.stderr)
        sys.exit(1)

    sweep_dir_path = args.sweep_dir or os.getcwd()
    sweep_dir = os.path.abspath(sweep_dir_path)
    out_dir = os.path.abspath(args.output_dir) if args.output_dir else os.path.join(sweep_dir, "plots", "gc_memory")
    os.makedirs(out_dir, exist_ok=True)

    http_runs, zmq_metrics = parse_runs_from_dir(sweep_dir)

    if not http_runs and not zmq_metrics:
        print(f"❌ Error: No GC sweep metrics found in {sweep_dir}", file=sys.stderr)
        sys.exit(1)

    sorted_intervals = sorted(http_runs.keys())
    intervals_x = np.array(sorted_intervals)

    # Helper plotting function
    def plot_curve(metric_key, y_label, title, filename):
        fig, ax = plt.subplots(figsize=(9, 5.5))
        
        if len(sorted_intervals) > 0:
            y_vals = [http_runs[i].get(metric_key, 0.0) for i in sorted_intervals]
            ax.plot(intervals_x, y_vals, marker='o', linewidth=2.0, color="#1f77b4", label="HTTP Polling (Pull)")
            for x, y in zip(intervals_x, y_vals):
                ax.annotate(f"{y:.2f}", (x, y), textcoords="offset points", xytext=(0, 8), ha='center', fontsize=9, fontweight="bold")

        if zmq_metrics and metric_key in zmq_metrics:
            zmq_val = zmq_metrics[metric_key]
            ax.scatter([50], [zmq_val], color="#2ca02c", marker="*", s=220, zorder=6, label=f"ZMQ Streaming ({zmq_val:.2f})")
            ax.annotate(f"{zmq_val:.2f}", (50, zmq_val), textcoords="offset points", xytext=(0, -15), ha='center', fontsize=9, fontweight="bold", color="#1b6e1b")

        ax.set_title(title, fontsize=13, fontweight="bold", pad=12)
        ax.set_xlabel("Polling Interval (ms)", fontsize=11)
        ax.set_ylabel(y_label, fontsize=11)
        ax.set_xticks(sorted_intervals if len(sorted_intervals) > 0 else [6, 25, 50, 200, 500])
        ax.grid(True, linestyle=":", alpha=0.6)
        ax.legend(loc="upper right", framealpha=0.9)
        plt.tight_layout()

        out_path = os.path.join(out_dir, filename)
        fig.savefig(out_path, dpi=200)
        plt.close(fig)
        print(f"  ✅ Saved: {out_path}")

    # 1. Allocation Rate vs Polling Interval
    plot_curve(
        "alloc_rate_mb_s",
        "Heap Allocation Rate (MB/s)",
        "Heap Allocation Rate vs. Polling Interval (HTTP Polling vs. ZMQ Streaming)",
        "alloc_rate_vs_interval.png"
    )

    # 2. GC CPU Overhead vs Polling Interval
    plot_curve(
        "gc_cpu_fraction_pct",
        "GC CPU Overhead (%)",
        "GC CPU Utilization Fraction vs. Polling Interval",
        "gc_cpu_overhead_vs_interval.png"
    )

    # 3. GC Frequency vs Polling Interval
    plot_curve(
        "gc_cycles_per_min",
        "GC Frequency (Cycles / min)",
        "GC Cycle Frequency vs. Polling Interval",
        "gc_frequency_vs_interval.png"
    )

    # 4. Total CPU Overhead vs Polling Interval
    plot_curve(
        "total_cpu_cores",
        "Total CPU (Cores)",
        "EPP Total CPU Core Utilization vs. Polling Interval",
        "total_cpu_vs_interval.png"
    )

if __name__ == "__main__":
    main()
