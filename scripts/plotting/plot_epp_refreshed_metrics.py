#!/usr/bin/env python3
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

def plot_refreshed_metrics(log_path, output_path=None):
    if not os.path.exists(log_path):
        print(f"Error: File not found: {log_path}", file=sys.stderr)
        sys.exit(1)
        
    print(f"Reading EPP logs from: {log_path}...")
    
    # pod_name -> [(relative_time, queue_size)]
    pod_data = defaultdict(list)
    
    # Parse harness.log in the same directory for Stage 0 Start to align timelines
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
            
    raw_entries = []
    # Regex to extract WaitingQueueSize from the Go struct string
    qsize_pattern = re.compile(r'WaitingQueueSize:(\d+)')
    
    with open(log_path, 'r') as f:
        for line in f:
            if '"msg":"Refreshed metrics"' not in line:
                continue
            try:
                entry = json.loads(line)
                ts = entry.get("ts")
                endpoint = entry.get("endpoint", {})
                pod_name = endpoint.get("name")
                updated_str = entry.get("updated", "")
                
                if ts is not None and pod_name and updated_str:
                    # Clean the pod name (remove rank suffix e.g. -rank-0)
                    clean_pod = pod_name.split("-rank-")[0]
                    pod_hash = clean_pod[-5:] if len(clean_pod) >= 5 else clean_pod
                    
                    # Extract WaitingQueueSize from the Go struct string
                    qsize_match = qsize_pattern.search(updated_str)
                    if qsize_match:
                        q_size = int(qsize_match.group(1))
                        raw_entries.append((ts, pod_hash, q_size))
            except json.JSONDecodeError:
                continue
                
    if not raw_entries:
        print("Error: No 'Refreshed metrics' log lines found in EPP log.", file=sys.stderr)
        sys.exit(1)
        
    # Sort chronologically
    raw_entries.sort(key=lambda x: x[0])
    
    # Fallback if start_time not found
    if start_time is None:
        start_time = raw_entries[0][0]
        print(f"Using first EPP log timestamp as baseline: {start_time}")
        
    # Filter data: keep only those during the active benchmark (starting 5s before Stage 0)
    plot_start_ts = start_time - 5
    
    for ts, pod, q_size in raw_entries:
        if ts >= plot_start_ts:
            rel_time = ts - start_time
            pod_data[pod].append((rel_time, q_size))
            
    if not any(pod_data.values()):
        print("Error: No data points found within the active benchmark time window.", file=sys.stderr)
        sys.exit(1)
        
    # Print some statistics about the refreshed metrics logs
    total_logs = len(raw_entries)
    duration = raw_entries[-1][0] - raw_entries[0][0]
    avg_freq = total_logs / duration if duration > 0 else 0
    print(f"Parsed {total_logs} 'Refreshed metrics' logs over {duration:.2f} seconds.")
    print(f"Average global logging frequency: {avg_freq:.2f} Hz ({avg_freq/3:.2f} Hz per pod)")
    
    # Plotting
    plt.figure(figsize=(12, 6))
    
    for pod_hash, points in sorted(pod_data.items()):
        points.sort(key=lambda x: x[0])
        times = [pt[0] for pt in points]
        q_sizes = [pt[1] for pt in points]
        plt.step(times, q_sizes, label=f"Pod {pod_hash}", where='post', alpha=0.8, linewidth=1.5)
        
    ax = plt.gca()
    
    # Add stage markers
    if stage_timings:
        trans = mtransforms.blended_transform_factory(ax.transData, ax.transAxes)
        stages = sorted(stage_timings.keys())
        all_times = [pt[0] for points in pod_data.values() for pt in points]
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
    plt.ylabel("Refreshed Queue Size (WaitingQueueSize)", fontsize=11)
    plt.title(f"EPP Refreshed Queue Depth Over Time - {os.path.basename(run_dir)}", fontsize=12, fontweight='bold')
    plt.grid(True, which="both", ls="-", alpha=0.2)
    plt.legend(loc="upper left")
    
    # Force Y-axis to use integers only
    ax.yaxis.set_major_locator(ticker.MaxNLocator(integer=True))
    
    if output_path is None:
        output_dir = os.path.join(run_dir, "scoring_functions")
        os.makedirs(output_dir, exist_ok=True)
        output_path = os.path.join(output_dir, "epp_refreshed_queue_depth_timeseries.png")
        
    plt.savefig(output_path, dpi=150)
    plt.close()
    print(f"📊 Successfully saved refreshed queue depth plot to: {output_path}")

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python3 plot_epp_refreshed_metrics.py <path_to_epp.log> [output_path]", file=sys.stderr)
        sys.exit(1)
        
    out_path = sys.argv[2] if len(sys.argv) > 2 else None
    plot_refreshed_metrics(sys.argv[1], out_path)
