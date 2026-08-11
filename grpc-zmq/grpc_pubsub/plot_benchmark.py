#!/usr/bin/env python3
"""Parses gRPC subscriber benchmark logs and visualizes arrival latency metrics.

Extracts microsecond delta arrays from log delimiters (=== BENCHMARK DATA START/END ===),
computes statistical percentiles (Mean, p50, p90, p99, p99.9), and generates:
1. A time-series plot of arrival delta over elapsed experiment time.
2. A log-scale histogram of inter-arrival distribution (jitter).

Usage:
    python3 plot_benchmark.py <path_to_subscriber.log> [output_image_path.png]
"""

import sys
import json
import os
import numpy as np
import matplotlib.pyplot as plt

def parse_log(file_path):
    if not os.path.exists(file_path):
        print(f"Error: File {file_path} not found.")
        sys.exit(1)

    all_blocks = []
    current_block = []
    in_data_block = False

    with open(file_path, "r") as f:
        for line in f:
            if "=== BENCHMARK DATA START ===" in line:
                in_data_block = True
                current_block = []
                continue
            if "=== BENCHMARK DATA END ===" in line:
                in_data_block = False
                if current_block:
                    all_blocks.append(current_block)
                continue
            if in_data_block:
                current_block.append(line.strip())

    if not all_blocks:
        print("Error: No benchmark data found in the log file.")
        sys.exit(1)

    # Select the most recent (last) benchmark run in the log
    latest_block = all_blocks[-1]
    print(f"Found {len(all_blocks)} benchmark run(s) in log. Analyzing the latest run...")

    try:
        raw_data = "".join(latest_block)
        deltas_us = json.loads(raw_data)
    except Exception as e:
        print(f"Error parsing JSON data: {e}")
        sys.exit(1)

    return np.array(deltas_us)

def plot_data(deltas_us, output_path="benchmark_plot.png"):
    # Convert to milliseconds
    deltas_ms = deltas_us / 1000.0

    # Calculate stats
    count = len(deltas_ms)
    mean_val = np.mean(deltas_ms)
    min_val = np.min(deltas_ms)
    max_val = np.max(deltas_ms)
    p50 = np.percentile(deltas_ms, 50)
    p90 = np.percentile(deltas_ms, 90)
    p99 = np.percentile(deltas_ms, 99)
    p999 = np.percentile(deltas_ms, 99.9)

    print(f"=== Benchmark Analysis ({count} samples) ===")
    print(f"  Min Delta: {min_val:.4f} ms")
    print(f"  Max Delta: {max_val:.4f} ms")
    print(f"  Mean Delta: {mean_val:.4f} ms (Target Frequency: {1000.0/mean_val:.2f} Hz)")
    print(f"  p50 (Median): {p50:.4f} ms")
    print(f"  p90 (90th %): {p90:.4f} ms")
    print(f"  p99 (99th %): {p99:.4f} ms")
    print(f"  p99.9 (99.9th %): {p999:.4f} ms")

    # Create Subplots
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(15, 6))

    # 1. Line Plot (Delta over time)
    cumulative_time_ms = np.cumsum(deltas_ms)
    cumulative_time_sec = cumulative_time_ms / 1000.0
    
    # We plot against cumulative time to show actual timeline
    ax1.plot(cumulative_time_sec, deltas_ms, color="#1f77b4", alpha=0.6, linewidth=0.5)
    ax1.axhline(y=mean_val, color="r", linestyle="--", label=f"Mean ({mean_val:.2f} ms)")
    ax1.set_title("Message Delta Over Time")
    ax1.set_xlabel("Elapsed Time (seconds)")
    ax1.set_ylabel("Delta (milliseconds)")
    ax1.grid(True, linestyle=":", alpha=0.6)
    ax1.legend()

    # 2. Histogram (Distribution / Jitter)
    # Use logarithmic scale for Y to see outliers clearly
    n, bins, patches = ax2.hist(deltas_ms, bins=100, color="#2ca02c", alpha=0.7, log=True)
    ax2.axvline(x=mean_val, color="r", linestyle="--", label=f"Mean ({mean_val:.2f} ms)")
    ax2.axvline(x=p99, color="orange", linestyle=":", label=f"p99 ({p99:.2f} ms)")
    ax2.set_title("Delta Distribution (Jitter)")
    ax2.set_xlabel("Delta (milliseconds)")
    ax2.set_ylabel("Frequency (Log Scale)")
    ax2.grid(True, linestyle=":", alpha=0.6)
    ax2.legend()

    plt.suptitle(f"gRPC Client Streaming Benchmark (Total Samples: {count})\nAvg Interval: {mean_val:.3f} ms ({1000.0/mean_val:.1f} Hz)", fontsize=14)
    plt.tight_layout()
    
    plt.savefig(output_path, dpi=300)
    print(f"\nPlot successfully saved to: {output_path}")

def main():
    if len(sys.argv) < 2:
        print("Usage: python3 plot_benchmark.py <path_to_subscriber_log> [output_image_path]")
        sys.exit(1)

    log_file = sys.argv[1]
    output_path = sys.argv[2] if len(sys.argv) > 2 else "benchmark_plot.png"
    
    deltas = parse_log(log_file)
    plot_data(deltas, output_path)

if __name__ == "__main__":
    main()
