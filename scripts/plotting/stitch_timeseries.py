#!/usr/bin/env python3
"""
===============================================================================
SCRIPT NAME: stitch_timeseries.py
DESCRIPTION: Combines metrics across multi-stage experiment runs into a single
             unified timeseries visualization.

REQUIRED INPUT DATA:
  - <run_dir>/harness.log: Stage timing and execution timestamps across stages.

CLI USAGE:
  python3 scripts/plotting/stitch_timeseries.py <run_dir> [--output-dir OUT_DIR]

TECHNICAL DETAILS:
  - Category: Helper / Stitching Utility
  - Details: Stitches separate stage metric windows into a continuous time axis.
===============================================================================
"""
import argparse
import os
import sys
import datetime
import re

# Add current directory to path to import plot_metric_timeseries
sys.path.append(os.path.dirname(os.path.realpath(__file__)))

try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    HAS_MATPLOTLIB = True
except ImportError:
    HAS_MATPLOTLIB = False

try:
    from plot_metric_timeseries import gmp_query_range, parse_log_for_timings, get_pod_mapping
    HAS_HELPERS = True
except ImportError as e:
    HAS_HELPERS = False
    HELPERS_ERROR = e

def determine_run_window(results_dir, stage_timings):
    if stage_timings:
        stages = sorted(stage_timings.keys())
        first_stage = stages[0]
        last_stage = stages[-1]
        
        start_time = stage_timings[first_stage].get("start")
        end_time = stage_timings[last_stage].get("end")
        if not end_time:
            end_time = stage_timings[last_stage].get("start") + 1800 # +30 mins fallback
        return start_time, end_time
    else:
        # Fallback to folder name as start time
        dir_name = os.path.basename(os.path.normpath(results_dir))
        if re.match(r'^\d{10}$', dir_name):
            start_time = int(dir_name)
            end_time = start_time + 3600
            return start_time, end_time
        else:
            start_time = int(os.path.getmtime(results_dir)) - 3600
            end_time = start_time + 3600
            return start_time, end_time

def main():
    parser = argparse.ArgumentParser(
        description="Stitch timeseries metrics from two runs and plot them."
    )
    parser.add_argument("run_a_dir", help="Path to Run A directory")
    parser.add_argument("run_b_dir", help="Path to Run B directory")
    parser.add_argument("--project", required=True, help="GCP Project ID")
    parser.add_argument("--namespace", default="sample-ns", help="Kubernetes namespace")
    parser.add_argument(
        "--metric",
        default="epp_kv",
        choices=[
            "epp_kv", "epp_queue", "vllm_kv", "vllm_queue", "active_replicas", 
            "vllm_pod_waiting", "vllm_pod_running", "vllm_pod_kv", "vllm_pod_cpu", "epp_pod_queue"
        ],
        help="Preset metric to plot (default: epp_kv)"
    )
    parser.add_argument("--custom-query", help="Raw PromQL query override")
    parser.add_argument("--y-label", help="Custom Y-axis label")
    parser.add_argument("-o", "--output", required=True, help="Output file path")
    parser.add_argument("--gap", type=float, default=2.0, help="Gap in minutes between runs in the plot (default: 2.0)")

    args = parser.parse_args()

    if not HAS_MATPLOTLIB:
        print("Error: matplotlib is required.", file=sys.stderr)
        sys.exit(1)
    if not HAS_HELPERS:
        print(f"Error: Failed to import helpers from plot_metric_timeseries.py: {HELPERS_ERROR}", file=sys.stderr)
        sys.exit(1)

    run_a_dir = args.run_a_dir.rstrip("/")
    run_b_dir = args.run_b_dir.rstrip("/")

    # 1. Parse timings
    timings_a = parse_log_for_timings(run_a_dir)
    timings_b = parse_log_for_timings(run_b_dir)

    start_a, end_a = determine_run_window(run_a_dir, timings_a)
    start_b, end_b = determine_run_window(run_b_dir, timings_b)

    # 2. Get pod mappings
    mapping_a = get_pod_mapping(args.project, args.namespace, start_a, end_a, run_a_dir)
    mapping_b = get_pod_mapping(args.project, args.namespace, start_b, end_b, run_b_dir)

    # 3. Define query
    query = ""
    metric_name = ""
    y_label = args.y_label or ""
    
    if args.custom_query:
        query = args.custom_query
        metric_name = "Custom Query"
        y_label = y_label or "Value"
    else:
        if args.metric == "epp_kv":
            query = f"avg(inference_pool_average_kv_cache_utilization{{namespace=\"{args.namespace}\"}}) * 100"
            metric_name = "EPP Pool KV Cache Utilization"
            y_label = y_label or "KV Cache Mean (%)"
        elif args.metric == "epp_queue":
            query = f"avg(inference_pool_average_queue_size{{namespace=\"{args.namespace}\"}})"
            metric_name = "EPP Pool Average Queue Size"
            y_label = y_label or "Average Queue Size"
        elif args.metric == "vllm_kv":
            query = f"avg(vllm:kv_cache_usage_perc{{namespace=\"{args.namespace}\"}}) * 100"
            metric_name = "vLLM KV Cache Usage"
            y_label = y_label or "KV Cache Usage (%)"
        elif args.metric == "vllm_queue":
            query = f"sum(vllm:num_requests_waiting{{namespace=\"{args.namespace}\"}})"
            metric_name = "vLLM Total Waiting Requests"
            y_label = y_label or "Waiting Requests"
        elif args.metric == "active_replicas":
            query = f"count(vllm:kv_cache_usage_perc{{namespace=\"{args.namespace}\"}})"
            metric_name = "Active Backend Replicas"
            y_label = y_label or "Active Replicas"
        elif args.metric == "vllm_pod_waiting":
            query = f"vllm:num_requests_waiting{{namespace=\"{args.namespace}\"}}"
            metric_name = "vLLM Pod Waiting Requests"
            y_label = y_label or "Waiting Requests"
        elif args.metric == "vllm_pod_running":
            query = f"vllm:num_requests_running{{namespace=\"{args.namespace}\"}}"
            metric_name = "vLLM Pod Running Requests"
            y_label = y_label or "Running Requests"
        elif args.metric == "vllm_pod_kv":
            query = f"vllm:kv_cache_usage_perc{{namespace=\"{args.namespace}\"}} * 100"
            metric_name = "vLLM Pod KV Cache Usage"
            y_label = y_label or "KV Cache Usage (%)"
        elif args.metric == "vllm_pod_cpu":
            query = f"sum(rate(container_cpu_usage_seconds_total{{namespace=\"{args.namespace}\", container=\"modelserver\"}}[1m])) by (pod) * 1000"
            metric_name = "Pod CPU Usage"
            y_label = y_label or "CPU Usage (mcores)"
        elif args.metric == "epp_pod_queue":
            query = f"inference_pool_per_pod_queue_size{{namespace=\"{args.namespace}\"}}"
            metric_name = "EPP Pod Queue Size"
            y_label = y_label or "Queue Size"

    print(f"Querying GMP for Run A: {query}")
    series_a = gmp_query_range(args.project, query, start_a, end_a, step="15s")
    print(f"Querying GMP for Run B: {query}")
    series_b = gmp_query_range(args.project, query, start_b, end_b, step="15s")

    if not series_a and not series_b:
        print("Error: No data returned for either run.", file=sys.stderr)
        sys.exit(1)

    # 4. Merge and shift
    duration_a_min = (end_a - start_a) / 60.0
    merged_series = {}
    
    def process_run_series(series_list, mapping, is_run_b):
        if not series_list:
            return
        for s in series_list:
            metric_meta = s.get("metric", {})
            pod = metric_meta.get("pod")
            
            if pod and mapping and pod in mapping:
                label = mapping[pod]
            else:
                label = metric_meta.get("pod", metric_meta.get("instance", metric_name))
                if "llmdbench-" in label:
                    label = label.replace("llmdbench-", "")
                    
            values = s.get("values", [])
            if not values:
                continue
                
            if label not in merged_series:
                merged_series[label] = []
                
            for v in values:
                t_epoch = float(v[0])
                val = float(v[1])
                
                if not is_run_b:
                    t_min = (t_epoch - start_a) / 60.0
                else:
                    t_min = (t_epoch - start_b) / 60.0 + duration_a_min + args.gap
                    
                merged_series[label].append((t_min, val))

    process_run_series(series_a, mapping_a, is_run_b=False)
    process_run_series(series_b, mapping_b, is_run_b=True)

    # Sort
    for label in merged_series:
        merged_series[label].sort(key=lambda x: x[0])

    # 5. Plot
    plt.figure(figsize=(15, 6))
    ax = plt.gca()
    trans = ax.get_xaxis_transform() # X data, Y axes
    
    max_val = 0.0
    last_time = 0.0
    for label, points in merged_series.items():
        if not points:
            continue
        times = [p[0] for p in points]
        y_vals = [p[1] for p in points]
        
        # To avoid drawing a line across the gap, we can split the plotting into two parts
        # or just plot them separately.
        # Since we know the time boundary, we can split:
        times_a = [t for t in times if t <= duration_a_min]
        y_a = y_vals[:len(times_a)]
        times_b = [t for t in times if t > duration_a_min]
        y_b = y_vals[len(times_a):]
        
        # Plot part A
        if times_a:
            line, = plt.plot(times_a, y_a, label=label, linewidth=2)
            color = line.get_color()
            # Plot part B with same color, no label to avoid duplicate legend
            if times_b:
                plt.plot(times_b, y_b, color=color, linewidth=2)
        elif times_b:
            plt.plot(times_b, y_b, label=label, linewidth=2)
            
        if y_vals:
            max_val = max(max_val, max(y_vals))
        if times:
            last_time = max(last_time, times[-1])

    if max_val >= 0:
        plt.ylim(bottom=0)

    # Draw stage boundaries
    if timings_a:
        for stage, st in timings_a.items():
            if "start" in st:
                t_start = (st["start"] - start_a) / 60.0
                if 0 <= t_start <= duration_a_min:
                    plt.axvline(x=t_start, color='gray', linestyle='--', alpha=0.5)
                    plt.text(t_start + 0.05, 0.95, f"S{stage}", transform=trans, rotation=90, 
                             verticalalignment='top', fontsize=8, color='gray')
            if "end" in st:
                t_end = (st["end"] - start_a) / 60.0
                if 0 <= t_end <= duration_a_min:
                    plt.axvline(x=t_end, color='lightgray', linestyle=':', alpha=0.5)

    if timings_b:
        max_stage_a = max(timings_a.keys()) if timings_a else 5
        for stage, st in timings_b.items():
            new_stage_num = stage + max_stage_a + 1
            if "start" in st:
                t_start = (st["start"] - start_b) / 60.0 + duration_a_min + args.gap
                if duration_a_min + args.gap <= t_start <= last_time:
                    plt.axvline(x=t_start, color='blue', linestyle='--', alpha=0.3)
                    plt.text(t_start + 0.05, 0.95, f"S{new_stage_num}", transform=trans, rotation=90, 
                             verticalalignment='top', fontsize=8, color='blue')
            if "end" in st:
                t_end = (st["end"] - start_b) / 60.0 + duration_a_min + args.gap
                if duration_a_min + args.gap <= t_end <= last_time:
                    plt.axvline(x=t_end, color='lightblue', linestyle=':', alpha=0.3)

    # Draw shaded area for gap
    plt.axvspan(duration_a_min, duration_a_min + args.gap, color='lightgray', alpha=0.3)
    # Add text label for the gap
    plt.text(duration_a_min + args.gap/2, 0.5, "GAP", transform=trans, 
             horizontalalignment='center', verticalalignment='center', 
             color='gray', fontweight='bold')

    plt.xlabel("Time (minutes since stitched run start)")
    plt.ylabel(y_label)
    plt.title(f"Stitched {metric_name} Over Time")
    plt.grid(True, which="both", ls="-", alpha=0.2)
    plt.legend(bbox_to_anchor=(1.05, 1), loc='upper left')

    plt.tight_layout()
    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
    plt.savefig(args.output, dpi=150, bbox_inches="tight")
    plt.close()
    print(f"Saved stitched timeseries plot to: {args.output}")

if __name__ == "__main__":
    main()
