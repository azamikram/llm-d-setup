#!/usr/bin/env python3
"""
===============================================================================
SCRIPT NAME: plot_epp_backend_state_updates.py
DESCRIPTION: Plots model server backend state updates (Waiting Queue Size,
             Running Requests, KV Cache Usage %, Prefill Tokens, Batch Latency)
             captured by EPP over time.

REQUIRED INPUT DATA:
  - <run_dir>/epp.log: EPP JSON logs matching REFRESH_METRICS_LOG_MSG ("Refreshed metrics").
  - <run_dir>/harness.log: Optional harness log to align zero-second timestamp.

CLI USAGE:
  python3 scripts/plotting/plot_epp_backend_state_updates.py <run_dir_or_epp_log> [--output-dir OUT_DIR]

TECHNICAL DETAILS:
  - Log Target Substring: Filtered via module constant REFRESH_METRICS_LOG_MSG.
  - Metric Definitions: Extracted dynamically using top-level METRICS_CONFIG table.
  - X-Axis: Relative Benchmark Time (sec)
  - Y-Axis: Metric Value (Count / Percent / Milliseconds)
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

# Target log message substring for filtering EPP metric updates
REFRESH_METRICS_LOG_MSG = "Refreshed metrics"

# Top-level list of supported metrics and their extraction specifications
METRICS_CONFIG = [
    {
        "key": "WaitingQueueSize",
        "title": "Waiting Queue Size",
        "filename": "epp_refreshed_queue_depth_timeseries.png",
        "pattern": re.compile(r'WaitingQueueSize:(\d+)'),
        "type": int,
        "integer_y": True,
    },
    {
        "key": "RunningRequestsSize",
        "title": "Running Requests",
        "filename": "epp_refreshed_running_requests_timeseries.png",
        "pattern": re.compile(r'RunningRequestsSize:(\d+)'),
        "type": int,
        "integer_y": True,
    },
    {
        "key": "KVCacheUsagePercent",
        "title": "KV Cache Usage (%)",
        "filename": "epp_refreshed_kv_cache_usage_timeseries.png",
        "pattern": re.compile(r'KVCacheUsagePercent:([\d.eE+-]+)'),
        "type": float,
        "scale": 100.0,
        "integer_y": False,
    },
    {
        "key": "NumPrefillComputedTokens",
        "title": "Num Prefill Computed Tokens",
        "filename": "epp_refreshed_num_prefill_computed_tokens_timeseries.png",
        "pattern": re.compile(r'NumPrefillComputedTokens:(\d+)'),
        "type": int,
        "integer_y": True,
    },
    {
        "key": "NumPrefillCachedTokens",
        "title": "Num Prefill Cached Tokens",
        "filename": "epp_refreshed_num_prefill_cached_tokens_timeseries.png",
        "pattern": re.compile(r'NumPrefillCachedTokens:(\d+)'),
        "type": int,
        "integer_y": True,
    },
    {
        "key": "NumPrefillTotalTokens",
        "title": "Num Prefill Total Tokens",
        "filename": "epp_refreshed_num_prefill_total_tokens_timeseries.png",
        "pattern": re.compile(r'NumPrefillTotalTokens:(\d+)'),
        "type": int,
        "integer_y": True,
    },
    {
        "key": "BatchExecutionLatencyMs",
        "title": "Batch Execution Latency (ms)",
        "filename": "epp_refreshed_batch_execution_latency_ms_timeseries.png",
        "pattern": re.compile(r'BatchExecutionLatencyMs:([\d.eE+-]+)'),
        "type": float,
        "integer_y": False,
    },
]

def plot_refreshed_metrics(log_path, output_path=None):
    if os.path.isdir(log_path):
        log_path = os.path.join(log_path, "epp.log")
    if not os.path.exists(log_path):
        print(f"Error: File not found: {log_path}", file=sys.stderr)
        return
        
    print(f"Reading EPP logs from: {log_path}...")
    
    # pod_name -> {metric_key: [(relative_time, value)]}
    pod_metric_data = defaultdict(lambda: defaultdict(list))
    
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
    
    with open(log_path, 'r') as f:
        for line in f:
            if REFRESH_METRICS_LOG_MSG not in line:
                continue
            try:
                entry = json.loads(line)
                ts = entry.get("ts")
                endpoint = entry.get("endpoint", {})
                pod_name = endpoint.get("name")
                updated_str = entry.get("updated", "")
                
                if ts is not None and pod_name and updated_str:
                    clean_pod = pod_name.split("-rank-")[0]
                    pod_hash = clean_pod[-5:] if len(clean_pod) >= 5 else clean_pod
                    
                    extracted_values = {}
                    for m_cfg in METRICS_CONFIG:
                        key = m_cfg["key"]
                        match = m_cfg["pattern"].search(updated_str)
                        if match:
                            val = m_cfg["type"](match.group(1))
                            if "scale" in m_cfg:
                                val *= m_cfg["scale"]
                            extracted_values[key] = val
                        else:
                            extracted_values[key] = None
                    
                    raw_entries.append((ts, pod_hash, extracted_values))
            except json.JSONDecodeError:
                continue
                
    if not raw_entries:
        print("Error: No 'Refreshed metrics' log lines found in EPP log.", file=sys.stderr)
        sys.exit(1)
        
    raw_entries.sort(key=lambda x: x[0])
    
    if start_time is None:
        start_time = raw_entries[0][0]
        print(f"Using first EPP log timestamp as baseline: {start_time}")
        
    plot_start_ts = start_time - 5
    
    for ts, pod, values in raw_entries:
        if ts >= plot_start_ts:
            rel_time = ts - start_time
            for key, val in values.items():
                if val is not None:
                    pod_metric_data[key][pod].append((rel_time, val))
                    
    total_logs = len(raw_entries)
    duration = raw_entries[-1][0] - raw_entries[0][0]
    avg_freq = total_logs / duration if duration > 0 else 0
    print(f"Parsed {total_logs} 'Refreshed metrics' logs over {duration:.2f} seconds.")
    print(f"Average global logging frequency: {avg_freq:.2f} Hz ({avg_freq/3:.2f} Hz per pod)")
    
    output_dir = output_path if (output_path and os.path.isdir(output_path)) else (os.path.dirname(output_path) if output_path else os.path.join(run_dir, "plots", "epp"))
    os.makedirs(output_dir, exist_ok=True)

    for m_cfg in METRICS_CONFIG:
        key = m_cfg["key"]
        metric_title = m_cfg["title"]
        filename = m_cfg["filename"]
        integer_y = m_cfg["integer_y"]

        pod_data = pod_metric_data[key]
        if not pod_data or not any(len(pts) > 0 for pts in pod_data.values()):
            print(f"⚠️ Warning: No log data found for '{metric_title}' ({key}). Skipping plot.", file=sys.stderr)
            continue

        sorted_pods = sorted(pod_data.keys())
        cmap = matplotlib.colormaps["tab10"]
        pod_colors = {pod: cmap(i % 10) for i, pod in enumerate(sorted_pods)}
        all_times = [pt[0] for points in pod_data.values() for pt in points]
        last_time = max(all_times) if all_times else 0

        plt.figure(figsize=(12, 6))
        ax = plt.gca()

        has_non_zero = False
        for pod in sorted_pods:
            pts = sorted(pod_data[pod], key=lambda x: x[0])
            times = [pt[0] for pt in pts]
            vals = [pt[1] for pt in pts]
            if any(v > 0 for v in vals):
                has_non_zero = True
            color = pod_colors[pod]
            plt.step(times, vals, label=f"Pod {pod}", where='post', alpha=0.8, linewidth=1.5, color=color)

        if stage_timings:
            trans = mtransforms.blended_transform_factory(ax.transData, ax.transAxes)
            stages = sorted(stage_timings.keys())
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
        plt.ylabel(metric_title, fontsize=11)
        plt.title(f"EPP Refreshed {metric_title} Over Time - {os.path.basename(run_dir)}", fontsize=12, fontweight='bold')
        plt.grid(True, which="both", ls="-", alpha=0.2)
        plt.legend(loc="upper left")

        if integer_y:
            ax.yaxis.set_major_locator(ticker.MaxNLocator(integer=True))

        target_file = output_path if (output_path and filename in output_path) else os.path.join(output_dir, filename)
        plt.savefig(target_file, dpi=150)
        plt.close()
        print(f"📊 Successfully saved {metric_title} plot to: {target_file}")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Plot EPP backend state updates.")
    parser.add_argument("run_dir", help="Path to run directory or epp.log file")
    parser.add_argument("--output-dir", "-o", default=None, help="Output directory")
    args, unknown = parser.parse_known_args()
    
    target = args.run_dir
    log_file = os.path.join(target, "epp.log") if os.path.isdir(target) else target
    out_dir = args.output_dir if args.output_dir else (os.path.join(target, "plots", "epp") if os.path.isdir(target) else os.path.dirname(target))
    plot_refreshed_metrics(log_file, out_dir)
