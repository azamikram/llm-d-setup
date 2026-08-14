#!/usr/bin/env python3
"""
===============================================================================
SCRIPT NAME: plot_gc_timelines.py
DESCRIPTION: Plots continuous timeline charts for Go Heap Allocation Rate (MB/s)
             and Process Memory (RSS) over the 5.5-minute experiment window.
===============================================================================
"""

import argparse
import csv
import json
import os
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

def plot_timelines(samples, output_dir, warmup_sec=30.0):
    if not samples:
        print("No samples available to plot.")
        return

    os.makedirs(output_dir, exist_ok=True)

    times_sec = np.array([s.get("relative_time_sec", 0.0) for s in samples])
    times_min = times_sec / 60.0

    alloc_bytes = np.array([s.get("go_memstats_alloc_bytes_total", 0.0) for s in samples])
    rss_mb = np.array([s.get("process_resident_memory_bytes", 0.0) / (1024 * 1024) for s in samples])
    heap_inuse_mb = np.array([s.get("go_memstats_heap_inuse_bytes", 0.0) / (1024 * 1024) for s in samples])
    gc_cpu_pct = np.array([s.get("go_memstats_gc_cpu_fraction", 0.0) * 100.0 for s in samples])

    # Compute instantaneous allocation rate (MB/s) via discrete derivative
    dt = np.diff(times_sec)
    dt[dt <= 0] = 1.0
    d_alloc = np.diff(alloc_bytes) / (1024 * 1024)
    alloc_rate_mb_s = np.insert(d_alloc / dt, 0, 0.0)
    alloc_rate_mb_s = np.clip(alloc_rate_mb_s, 0, None)

    warmup_min = warmup_sec / 60.0

    # 1. Heap Allocation Rate Timeline Plot
    fig, ax = plt.subplots(figsize=(10, 5))
    ax.plot(times_min, alloc_rate_mb_s, color="#1f77b4", linewidth=1.5, label="Heap Allocation Rate")
    ax.axvline(x=warmup_min, color="#d62728", linestyle="--", linewidth=1.5, label=f"Warmup Boundary ({warmup_sec:.0f}s)")
    ax.axvspan(0, warmup_min, color="#d62728", alpha=0.08, label="Warmup Phase (Excluded)")
    ax.set_title("Go Runtime Heap Allocation Rate over Time", fontsize=14, fontweight="bold", pad=12)
    ax.set_xlabel("Elapsed Time (Minutes)", fontsize=12)
    ax.set_ylabel("Allocation Rate (MB/s)", fontsize=12)
    ax.grid(True, linestyle=":", alpha=0.6)
    ax.legend(loc="upper right", framealpha=0.9)
    plt.tight_layout()
    alloc_plot_path = os.path.join(output_dir, "heap_alloc_rate_timeline.png")
    fig.savefig(alloc_plot_path, dpi=200)
    plt.close(fig)
    print(f"  ✅ Saved: {alloc_plot_path}")

    # 2. Process RSS Memory & Heap In-Use Timeline Plot
    fig, ax = plt.subplots(figsize=(10, 5))
    ax.plot(times_min, rss_mb, color="#2ca02c", linewidth=2.0, label="Process RSS Memory (MB)")
    ax.plot(times_min, heap_inuse_mb, color="#9467bd", linewidth=1.5, linestyle="-.", label="Heap In-Use (MB)")
    ax.axvline(x=warmup_min, color="#d62728", linestyle="--", linewidth=1.5, label=f"Warmup Boundary ({warmup_sec:.0f}s)")
    ax.axvspan(0, warmup_min, color="#d62728", alpha=0.08)
    ax.set_title("Memory Stability & Resident Set Size (RSS) over Time", fontsize=14, fontweight="bold", pad=12)
    ax.set_xlabel("Elapsed Time (Minutes)", fontsize=12)
    ax.set_ylabel("Memory (MB)", fontsize=12)
    ax.grid(True, linestyle=":", alpha=0.6)
    ax.legend(loc="lower right", framealpha=0.9)
    plt.tight_layout()
    rss_plot_path = os.path.join(output_dir, "rss_memory_timeline.png")
    fig.savefig(rss_plot_path, dpi=200)
    plt.close(fig)
    print(f"  ✅ Saved: {rss_plot_path}")

    # 3. GC CPU Overhead Timeline Plot
    fig, ax = plt.subplots(figsize=(10, 5))
    ax.plot(times_min, gc_cpu_pct, color="#ff7f0e", linewidth=1.5, label="GC CPU Fraction (%)")
    ax.axvline(x=warmup_min, color="#d62728", linestyle="--", linewidth=1.5)
    ax.axvspan(0, warmup_min, color="#d62728", alpha=0.08)
    ax.set_title("Go Runtime GC CPU Utilization Fraction over Time", fontsize=14, fontweight="bold", pad=12)
    ax.set_xlabel("Elapsed Time (Minutes)", fontsize=12)
    ax.set_ylabel("GC CPU Overhead (%)", fontsize=12)
    ax.grid(True, linestyle=":", alpha=0.6)
    ax.legend(loc="upper right", framealpha=0.9)
    plt.tight_layout()
    gc_plot_path = os.path.join(output_dir, "gc_cpu_overhead_timeline.png")
    fig.savefig(gc_plot_path, dpi=200)
    plt.close(fig)
    print(f"  ✅ Saved: {gc_plot_path}")

def main():
    parser = argparse.ArgumentParser(description="Generate GC & Memory Timeline Plots.")
    parser.add_argument("run_dir", help="Path to experiment run directory containing raw telemetry")
    parser.add_argument("--output-dir", "-o", help="Directory to save generated plots (default: <run_dir>/plots/gc_memory)")
    parser.add_argument("--warmup", type=float, default=30.0, help="Warmup duration in seconds (default: 30)")

    args, unknown = parser.parse_known_args()

    if not HAS_MATPLOTLIB:
        print("❌ Error: matplotlib is required for plotting.", file=sys.stderr)
        sys.exit(1)

    run_dir = os.path.abspath(args.run_dir)
    out_dir = os.path.abspath(args.output_dir) if args.output_dir else os.path.join(run_dir, "plots", "gc_memory")

    # If run_dir is a sweep directory with multiple subdirectories, search for runs
    sub_runs = []
    for root, _, files in os.walk(run_dir):
        if "raw_gc_telemetry.json" in files or "raw_gc_telemetry.csv" in files:
            sub_runs.append(root)

    if not sub_runs:
        print(f"❌ Error: No raw telemetry found in {run_dir}", file=sys.stderr)
        sys.exit(1)

    for r in sub_runs:
        target_out = out_dir if len(sub_runs) == 1 else os.path.join(r, "plots", "gc_memory")
        print(f"📈 Generating GC timelines for: {r} -> {target_out}")
        samples = load_telemetry(r)
        if samples:
            plot_timelines(samples, target_out, warmup_sec=args.warmup)

if __name__ == "__main__":
    main()
