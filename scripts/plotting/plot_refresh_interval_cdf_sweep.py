#!/usr/bin/env python3
"""
===============================================================================
SCRIPT NAME: plot_refresh_interval_cdf_sweep.py
DESCRIPTION: Plots empirical CDF curves comparing EPP metric refresh interval latencies
             across sweep directories.

REQUIRED INPUT DATA:
  - <sweep_dir>/<run_subdir>/epp.log: EPP JSON log files for each sweep iteration.

CLI USAGE:
  python3 scripts/plotting/plot_refresh_interval_cdf_sweep.py <sweep_dir> [--output-dir OUT_DIR]

TECHNICAL DETAILS:
  - X-Axis: Refresh Interval (milliseconds)
  - Y-Axis: Cumulative Distribution Probability (0.0 to 1.0)
  - Details: Extracts refresh timestamp deltas per pod endpoint and plots comparative CDFs.
===============================================================================
"""
import argparse
import os
import json
import re
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker as ticker
from collections import defaultdict
import datetime
import calendar

# Parse function to extract deltas from a single run directory
def extract_deltas_from_run(run_dir):
    log_path = os.path.join(run_dir, "epp.log")
    harness_log = os.path.join(run_dir, "harness.log")
    
    if not os.path.exists(log_path):
        return []
        
    start_time = None
    stage_timings = {}
    if os.path.exists(harness_log):
        start_pattern = re.compile(r'^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}).*Stage (\d+) - run started')
        try:
            with open(harness_log, 'r') as file:
                for line in file:
                    match = start_pattern.search(line)
                    if match:
                        dt_str, stage_str = match.groups()
                        dt = datetime.datetime.strptime(dt_str, "%Y-%m-%d %H:%M:%S")
                        epoch = calendar.timegm(dt.utctimetuple())
                        stage_timings[int(stage_str)] = epoch
            if stage_timings:
                start_time = min(stage_timings.values())
        except Exception as e:
            pass

    pod_timestamps = defaultdict(list)
    try:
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
    except Exception as e:
        return []

    if not pod_timestamps:
        return []

    for pod in pod_timestamps:
        pod_timestamps[pod].sort()

    if start_time is None:
        start_time = min(ts[0] for ts in pod_timestamps.values() if ts)
        
    plot_start_ts = start_time - 5

    all_deltas = []
    for pod_hash, timestamps in pod_timestamps.items():
        for i in range(1, len(timestamps)):
            prev_ts = timestamps[i-1]
            curr_ts = timestamps[i]
            if curr_ts >= plot_start_ts:
                delta_ms = (curr_ts - prev_ts) * 1000.0
                all_deltas.append(delta_ms)
                
    return all_deltas

def main():
    parser = argparse.ArgumentParser(description="Plot combined EPP refresh interval CDF for a sweep.")
    parser.add_argument("--sweep-dir", required=True, help="Path to the sweep output directory")
    parser.add_argument("--output", help="Path to save the output plot.")
    parser.add_argument("--output-dir", "-o", default=None, help="Output directory for generated plot.")
    args = parser.parse_args()
    
    sweep_dir = args.sweep_dir
    if not os.path.isdir(sweep_dir):
        print(f"Error: Sweep directory not found: {sweep_dir}")
        return
        
    # Find all interval directories
    interval_dirs = []
    pattern = re.compile(r'^interval_(\d+)$')
    for entry in os.listdir(sweep_dir):
        entry_path = os.path.join(sweep_dir, entry)
        if os.path.isdir(entry_path):
            match = pattern.match(entry)
            if match:
                interval_dirs.append({
                    "interval": int(match.group(1)),
                    "path": entry_path,
                    "label": f"{match.group(1)}ms"
                })
                
    if not interval_dirs:
        print(f"No interval directories found in {sweep_dir}")
        return
        
    # Sort by interval descending (consistent with previous plots)
    interval_dirs.sort(key=lambda x: x["interval"], reverse=True)
    
    # Color palette
    colormap = matplotlib.colormaps["tab10"]
    
    plt.figure(figsize=(10, 6))
    
    has_data = False
    for idx, item in enumerate(interval_dirs):
        print(f"Extracting refresh intervals for {item['label']}...")
        deltas = extract_deltas_from_run(item["path"])
        if not deltas:
            print(f"  No data found for {item['label']}.")
            continue
            
        has_data = True
        sorted_deltas = np.sort(deltas)
        cdf = np.arange(1, len(sorted_deltas) + 1) / len(sorted_deltas)
        
        color = colormap(idx % 10)
        plt.plot(sorted_deltas, cdf, label=item["label"], color=color, linewidth=2.5, alpha=0.9)
        print(f"  Extracted {len(deltas)} samples (p95: {np.percentile(deltas, 95):.1f}ms).")
        
    if not has_data:
        print("No refresh interval data found in any run. Skipping plot generation.")
        return
        
    ax = plt.gca()
    ax.set_xscale('log')
    ax.xaxis.set_major_formatter(ticker.FormatStrFormatter('%g'))
    ax.grid(True, which="both", ls="--", alpha=0.3)
    
    plt.title("EPP Metrics Refresh Interval (Jitter) CDF Comparison", fontsize=12, fontweight='bold')
    plt.xlabel("Refresh Interval / Delta-T (milliseconds, Log Scale)", fontsize=11)
    plt.ylabel("Cumulative Probability", fontsize=11)
    plt.legend(loc="lower right", fontsize=10)
    plt.tight_layout()
    
    output_filename = os.path.basename(args.output) if args.output else "epp_refresh_interval_cdf_comparison.png"
    if args.output_dir:
        output_path = os.path.join(args.output_dir, output_filename)
    elif args.output and os.path.isabs(args.output):
        output_path = args.output
    else:
        output_path = os.path.join(sweep_dir, "plots", "sweeps", output_filename)
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
        
    plt.savefig(output_path, dpi=150)
    plt.close()
    print(f"\n📊 Sweep refresh interval CDF comparison saved to: {output_path}")

if __name__ == "__main__":
    main()
