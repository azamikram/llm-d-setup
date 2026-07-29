#!/usr/bin/env python3
"""
===============================================================================
SCRIPT NAME: plot_epp_refresh_interval.py
DESCRIPTION: Generates refresh interval distribution histograms and timeline plots
             for EPP pod metric updates.

REQUIRED INPUT DATA:
  - <run_dir>/epp.log: EPP JSON logs containing 'Refreshed metrics' events.
  - <run_dir>/harness.log: Optional harness log to align zero-second timestamp.

CLI USAGE:
  python3 scripts/plotting/plot_epp_refresh_interval.py <run_dir_or_epp_log> [--output-dir OUT_DIR]

TECHNICAL DETAILS:
  - X-Axis: Relative Benchmark Time (sec) / Refresh Interval Delta (ms)
  - Y-Axis: Refresh Interval (ms) / Frequency Count
  - Details: Computes time deltas (ts[i] - ts[i-1]) per pod endpoint to measure
             EPP polling stability and jitter.
===============================================================================
"""
import argparse
import json
import os
import sys
import re
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.ticker as ticker
import matplotlib.transforms as mtransforms
from collections import defaultdict
import datetime
import calendar

def plot_refresh_interval(log_path, output_path=None):
    if os.path.isdir(log_path):
        log_path = os.path.join(log_path, "epp.log")
    if not os.path.exists(log_path):
        print(f"Error: File not found: {log_path}", file=sys.stderr)
        return
        
    print(f"Reading EPP logs from: {log_path}...")
    
    # pod_name -> [timestamps]
    pod_timestamps = defaultdict(list)
    
    # Parse harness.log for Stage 0 Start to align timelines
    run_dir = os.path.dirname(log_path)
    harness_log = os.path.join(run_dir, "harness.log")
    start_time = None
    stage_timings = {}
    
    if os.path.exists(harness_log):
        start_pattern = re.compile(r'^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}).*Stage (\d+) - run started')
        end_pattern = re.compile(r'^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}).*Stage (\d+) - run completed')
        
        try:
            with open(harness_log, 'r') as file:
                for line in file:
                    start_match = start_pattern.search(line)
                    if start_match:
                        dt_str, stage_str = start_match.groups()
                        dt = datetime.datetime.strptime(dt_str, "%Y-%m-%d %H:%M:%S")
                        epoch = calendar.timegm(dt.utctimetuple())
                        stage_timings[int(stage_str)] = {"start": epoch}
                        
                    end_match = end_pattern.search(line)
                    if end_match:
                        dt_str, stage_str = end_match.groups()
                        dt = datetime.datetime.strptime(dt_str, "%Y-%m-%d %H:%M:%S")
                        epoch = calendar.timegm(dt.utctimetuple())
                        if int(stage_str) in stage_timings:
                            stage_timings[int(stage_str)]["end"] = epoch
            if stage_timings:
                start_time = min(st["start"] for st in stage_timings.values() if "start" in st)
                print(f"Detected benchmark start time from harness.log: {start_time}")
        except Exception as e:
            print(f"Warning: Failed to parse harness.log: {e}", file=sys.stderr)
            
    with open(log_path, 'r') as f:
        for line in f:
            if 'Refreshed metrics' not in line:
                continue
            try:
                entry = json.loads(line)
                ts = entry.get("ts")
                endpoint = entry.get("endpoint", {})
                pod_name = endpoint.get("name")
                
                if ts is not None and pod_name:
                    clean_pod = pod_name.split("-rank-")[0]
                    pod_hash = clean_pod[-5:] if len(clean_pod) >= 5 else clean_pod
                    pod_timestamps[pod_hash].append(ts)
            except json.JSONDecodeError:
                continue
                
    if not pod_timestamps:
        print("Error: No 'Refreshed metrics' log lines found in EPP log.", file=sys.stderr)
        sys.exit(1)
        
    # Sort timestamps for each pod chronologically
    for pod in pod_timestamps:
        pod_timestamps[pod].sort()
        
    # Fallback if start_time not found
    if start_time is None:
        start_time = min(ts[0] for ts in pod_timestamps.values() if ts)
        print(f"Using first EPP log timestamp as baseline: {start_time}")
        
    # Filter data: keep only delta-T calculations that completed during the active benchmark
    plot_start_ts = start_time - 5
    
    # pod_name -> [(relative_time, delta_t_ms)]
    pod_deltas = defaultdict(list)
    
    for pod_hash, timestamps in pod_timestamps.items():
        for i in range(1, len(timestamps)):
            prev_ts = timestamps[i-1]
            curr_ts = timestamps[i]
            
            if curr_ts >= plot_start_ts:
                rel_time = curr_ts - start_time
                delta_ms = (curr_ts - prev_ts) * 1000.0
                pod_deltas[pod_hash].append((rel_time, delta_ms))
                
    if not any(pod_deltas.values()):
        print("Error: No delta-T data points found within the active benchmark window.", file=sys.stderr)
        sys.exit(1)
        
    # Plotting
    plt.figure(figsize=(12, 6))
    
    for pod_hash, points in sorted(pod_deltas.items()):
        points.sort(key=lambda x: x[0])
        times = [pt[0] for pt in points]
        deltas = [pt[1] for pt in points]
        # Standard line plot to visualize interval jitter over time
        plt.plot(times, deltas, label=f"Pod {pod_hash}", alpha=0.7, linewidth=1.0, marker='o', markersize=2)
        
    ax = plt.gca()
    
    # Add stage markers
    if stage_timings:
        trans = mtransforms.blended_transform_factory(ax.transData, ax.transAxes)
        stages = sorted(stage_timings.keys())
        all_times = [pt[0] for points in pod_deltas.values() for pt in points]
        last_time = max(all_times) if all_times else 0
        
        for stage in stages:
            st = stage_timings[stage]
            if "start" in st:
                t_start = st["start"] - start_time
                if 0 <= t_start <= last_time:
                    ax.axvline(x=t_start, color='gray', linestyle='--', alpha=0.5)
                    ax.text(t_start + 1.0, 0.95, f"S{stage}", transform=trans, rotation=90, 
                             verticalalignment='top', fontsize=8, color='gray')
            if "end" in st:
                t_end = st["end"] - start_time
                if 0 <= t_end <= last_time:
                    ax.axvline(x=t_end, color='lightgray', linestyle=':', alpha=0.5)
                    
    plt.xlabel("Time (seconds since benchmark start)", fontsize=11)
    plt.ylabel("Refresh Interval / Delta-T (milliseconds)", fontsize=11)
    plt.title(f"EPP Metrics Refresh Interval (Jitter) Over Time - {os.path.basename(run_dir)}", fontsize=12, fontweight='bold')
    plt.grid(True, which="both", ls="-", alpha=0.2)
    plt.legend(loc="upper left")
    
    # Smart Y-Axis scaling & Statistics: calculate metrics in pure Python
    all_deltas = [pt[1] for points in pod_deltas.values() for pt in points]
    if all_deltas:
        sorted_deltas = sorted(all_deltas)
        min_delta = sorted_deltas[0]
        max_delta = sorted_deltas[-1]
        mean_delta = sum(sorted_deltas) / len(sorted_deltas)
        p99_idx = int(len(sorted_deltas) * 0.99)
        p99 = sorted_deltas[p99_idx] if sorted_deltas else 100
        
        print("\n⏱️  Refresh Interval (Delta-T) Statistics (Active Phase):")
        print(f"  - Minimum Interval: {min_delta:.3f} ms")
        print(f"  - Average Interval: {mean_delta:.2f} ms")
        print(f"  - 99th Percentile:  {p99:.2f} ms")
        print(f"  - Maximum Interval: {max_delta:.2f} ms")
        print(f"  - Total Samples:    {len(all_deltas)}")
        
        # Set limit to 1.2x the 99th percentile, with a minimum cap of 100ms
        plt.ylim(0, max(100, p99 * 1.2))
        print(f"\nApplied Y-axis cap at {max(100, p99 * 1.2):.1f}ms on the plot.")
        
    if output_path is None:
        output_dir = os.path.join(run_dir, "plots", "epp")
        os.makedirs(output_dir, exist_ok=True)
        output_path = os.path.join(output_dir, "epp_refresh_interval_jitter.png")
    elif os.path.isdir(output_path):
        output_dir = output_path
        os.makedirs(output_dir, exist_ok=True)
        output_path = os.path.join(output_dir, "epp_refresh_interval_jitter.png")
    else:
        os.makedirs(os.path.dirname(output_path), exist_ok=True)
        
    plt.savefig(output_path, dpi=150)
    plt.close()
    print(f"📊 Successfully saved refresh interval jitter plot to: {output_path}")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Plot EPP refresh interval jitter.")
    parser.add_argument("run_dir", help="Path to run directory or epp.log file")
    parser.add_argument("--output-dir", "-o", default=None, help="Output directory")
    args, unknown = parser.parse_known_args()
    
    target = args.run_dir
    log_file = os.path.join(target, "epp.log") if os.path.isdir(target) else target
    out_dir = args.output_dir if args.output_dir else (os.path.join(target, "plots", "epp") if os.path.isdir(target) else os.path.dirname(target))
    plot_refresh_interval(log_file, out_dir)
