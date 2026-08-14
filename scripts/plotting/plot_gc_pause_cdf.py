#!/usr/bin/env python3
"""
===============================================================================
SCRIPT NAME: plot_gc_pause_cdf.py
DESCRIPTION: Generates Empirical Cumulative Distribution Function (CDF) plots
             for Go runtime Garbage Collection (STW) pause durations.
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

def load_telemetry(run_dir):
    json_path = os.path.join(run_dir, "raw_gc_telemetry.json")
    if os.path.exists(json_path):
        try:
            with open(json_path, 'r') as f:
                return json.load(f)
        except Exception as e:
            print(f"Warning: Failed to read {json_path}: {e}", file=sys.stderr)

    csv_path = os.path.join(run_dir, "raw_gc_telemetry.csv")
    if os.path.exists(csv_path):
        records = []
        try:
            with open(csv_path, 'r') as f:
                reader = csv.DictReader(f)
                for r in reader:
                    parsed_r = {}
                    for k, v in r.items():
                        try:
                            parsed_r[k] = float(v)
                        except (ValueError, TypeError):
                            parsed_r[k] = v
                    records.append(parsed_r)
            return records
        except Exception as e:
            print(f"Warning: Failed to read {csv_path}: {e}", file=sys.stderr)
    return None

def extract_pause_quantiles(samples, warmup_sec=30.0):
    """Extracts pause duration samples (in ms) from steady-state samples."""
    steady = [s for s in samples if s.get("relative_time_sec", 0.0) >= warmup_sec]
    if not steady:
        steady = samples

    pauses_ms = []
    for s in steady:
        for q_key in ["go_gc_duration_seconds_q0", "go_gc_duration_seconds_q0.25",
                      "go_gc_duration_seconds_q0.5", "go_gc_duration_seconds_q0.75",
                      "go_gc_duration_seconds_q1"]:
            val = s.get(q_key)
            if val is not None and val > 0:
                pauses_ms.append(float(val) * 1000.0)

    return sorted(pauses_ms)

def main():
    parser = argparse.ArgumentParser(description="Plot GC Pause Duration Empirical CDFs.")
    parser.add_argument("sweep_dir", nargs="?", help="Path to sweep directory containing run subdirectories")
    parser.add_argument("--sweep-dir", help="Path to sweep directory (alternative to positional argument)")
    parser.add_argument("--output-dir", "-o", help="Directory to save generated plots")
    parser.add_argument("--warmup", type=float, default=30.0, help="Warmup duration in seconds (default: 30)")

    args, unknown = parser.parse_known_args()

    if not HAS_MATPLOTLIB:
        print("❌ Error: matplotlib is required for plotting.", file=sys.stderr)
        sys.exit(1)

    sweep_dir_path = args.sweep_dir or os.getcwd()
    sweep_dir = os.path.abspath(sweep_dir_path)
    out_dir = os.path.abspath(args.output_dir) if args.output_dir else os.path.join(sweep_dir, "plots", "gc_memory")
    os.makedirs(out_dir, exist_ok=True)

    # Discover runs
    run_curves = {}
    for root, _, files in os.walk(sweep_dir):
        if "raw_gc_telemetry.json" in files or "raw_gc_telemetry.csv" in files:
            samples = load_telemetry(root)
            if not samples:
                continue

            pauses = extract_pause_quantiles(samples, warmup_sec=args.warmup)
            if not pauses:
                continue

            label = os.path.basename(root)
            if "zmq" in root.lower():
                label = "ZMQ Streaming (Baseline 50ms)"
            elif "interval_6" in root:
                label = "HTTP Polling (6ms)"
            elif "interval_25" in root:
                label = "HTTP Polling (25ms)"
            elif "interval_50" in root:
                label = "HTTP Polling (50ms)"
            elif "interval_200" in root:
                label = "HTTP Polling (200ms)"
            elif "interval_500" in root:
                label = "HTTP Polling (500ms)"

            run_curves[label] = pauses

    if not run_curves:
        print(f"❌ Error: No GC pause data found in {sweep_dir}", file=sys.stderr)
        sys.exit(1)

    fig, ax = plt.subplots(figsize=(9, 6))

    color_map = {
        "HTTP Polling (6ms)": "#d62728",
        "HTTP Polling (25ms)": "#ff7f0e",
        "HTTP Polling (50ms)": "#bcbd22",
        "HTTP Polling (200ms)": "#1f77b4",
        "HTTP Polling (500ms)": "#17becf",
        "ZMQ Streaming (Baseline 50ms)": "#2ca02c"
    }

    # Filter to priority curves if present (6ms, 200ms, ZMQ) or plot all
    for label, pauses in sorted(run_curves.items()):
        pauses_arr = np.array(pauses)
        y = np.linspace(0.0, 1.0, len(pauses_arr))
        color = color_map.get(label, None)
        linestyle = "--" if "ZMQ" in label else "-"
        linewidth = 2.2 if ("6ms" in label or "200ms" in label or "ZMQ" in label) else 1.2
        ax.plot(pauses_arr, y, label=label, color=color, linestyle=linestyle, linewidth=linewidth)

    ax.set_title("Go GC Pause Duration Cumulative Distribution (CDF)", fontsize=14, fontweight="bold", pad=12)
    ax.set_xlabel("GC Pause Duration (ms)", fontsize=12)
    ax.set_ylabel("Cumulative Probability (0.0 to 1.0)", fontsize=12)
    ax.grid(True, linestyle=":", alpha=0.6)
    ax.legend(loc="lower right", framealpha=0.9)
    plt.tight_layout()

    out_file = os.path.join(out_dir, "gc_pause_duration_cdf.png")
    fig.savefig(out_file, dpi=200)
    plt.close(fig)
    print(f"  ✅ Saved: {out_file}")

if __name__ == "__main__":
    main()
