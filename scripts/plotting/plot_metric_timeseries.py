#!/usr/bin/env python3
"""
===============================================================================
SCRIPT NAME: plot_metric_timeseries.py
DESCRIPTION: Queries Prometheus for continuous metric timeseries (CPU, GPU, Memory,
             KV cache usage, request concurrency) and plots timeseries per pod.

REQUIRED INPUT DATA:
  - Prometheus server connection OR local cached JSON query results in <run_dir>.

CLI USAGE:
  python3 scripts/plotting/plot_metric_timeseries.py <run_dir> [--metric METRIC_NAME] [--output-dir OUT_DIR]

TECHNICAL DETAILS:
  - X-Axis: Benchmark Relative Time (sec)
  - Y-Axis: Metric Value (Percentage, Megabytes, Request Count)
  - Details: Queries Prometheus vector API with range queries scoped to harness timing.
===============================================================================
"""
import argparse
import json
import os
import sys
import re
import subprocess
import urllib.request
import urllib.parse
import datetime
import calendar

# Attempt to import matplotlib for plotting
try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import matplotlib.transforms as mtransforms
    HAS_MATPLOTLIB = True
except ImportError:
    HAS_MATPLOTLIB = False

# Constants for Google Managed Prometheus (GMP)
SCRAPE_INTERVAL = 15
_gmp_token_cache = {"token": None}

def get_gmp_token():
    if _gmp_token_cache["token"] is None:
        # Try ADC first (avoids CBA/CAA issues on corp machines), fallback to personal token
        token = None
        try:
            token = subprocess.check_output(
                ["gcloud", "auth", "application-default", "print-access-token"],
                stderr=subprocess.DEVNULL,
            ).decode().strip()
        except Exception as e:
            try:
                token = subprocess.check_output(
                    ["gcloud", "auth", "print-access-token"],
                    stderr=subprocess.DEVNULL,
                ).decode().strip()
            except Exception as e2:
                print(f"Warning: Could not get gcloud token (ADC or personal): {e2}", file=sys.stderr)
                print("GMP metric queries will be skipped. Ensure you have run: gcloud auth login", file=sys.stderr)
        _gmp_token_cache["token"] = token or ""
    return _gmp_token_cache["token"]

def gmp_query_range(project, query, start, end, step="5s"):
    token = get_gmp_token()
    if not token:
        return None
    
    gmp_url = f"https://monitoring.googleapis.com/v1/projects/{project}/location/global/prometheus/api/v1/query_range"
    params = urllib.parse.urlencode({
        "query": query,
        "start": str(int(start)),
        "end": str(int(end)),
        "step": step
    })
    req = urllib.request.Request(
        f"{gmp_url}?{params}",
        headers={"Authorization": f"Bearer {token}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            payload = json.loads(r.read())
        
        if payload.get("status") != "success":
            print(f"Error: GMP query_range status was {payload.get('status')}", file=sys.stderr)
            return None
            
        result = payload.get("data", {}).get("result", [])
        if not result:
            return None
            
        return result
    except Exception as e:
        print(f"Warning: GMP query_range failed for metric: {query}. Error: {e}", file=sys.stderr)
        return None

def parse_log_for_timings(results_dir):
    stage_timings = {}
    start_pattern = re.compile(r'^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}).*Stage (\d+) - run started')
    end_pattern = re.compile(r'^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}).*Stage (\d+) - run completed')
    
    # Try harness.log first, then stdout.log
    log_files = ["harness.log", "stdout.log"]
    log_path = None
    for f in log_files:
        path = os.path.join(results_dir, f)
        if os.path.exists(path):
            log_path = path
            print(f"Found log file for timings: {log_path}")
            break
            
    if not log_path:
        print("Warning: Could not find harness.log or stdout.log for stage timings.", file=sys.stderr)
        return None
        
    try:
        with open(log_path, 'r') as file:
            for line in file:
                start_match = start_pattern.search(line)
                if start_match:
                    dt_str, stage_str = start_match.groups()
                    dt = datetime.datetime.strptime(dt_str, "%Y-%m-%d %H:%M:%S")
                    epoch = calendar.timegm(dt.utctimetuple())
                    stage_num = int(stage_str)
                    if stage_num not in stage_timings:
                        stage_timings[stage_num] = {}
                    stage_timings[stage_num]["start"] = epoch
                    
                end_match = end_pattern.search(line)
                if end_match:
                    dt_str, stage_str = end_match.groups()
                    dt = datetime.datetime.strptime(dt_str, "%Y-%m-%d %H:%M:%S")
                    epoch = calendar.timegm(dt.utctimetuple())
                    stage_num = int(stage_str)
                    if stage_num not in stage_timings:
                        stage_timings[stage_num] = {}
                    stage_timings[stage_num]["end"] = epoch
    except Exception as e:
        print(f"Warning: Failed to parse log: {e}", file=sys.stderr)
        return None
                
    return stage_timings

def get_pod_mapping(project, namespace, start_time, end_time, results_dir):
    mapping_path = os.path.join(results_dir, "pod_mapping.json")
    if os.path.exists(mapping_path):
        try:
            with open(mapping_path, 'r') as f:
                return json.load(f)
        except Exception as e:
            print(f"Warning: Failed to load pod mapping: {e}", file=sys.stderr)
            
    print("Generating consistent pod mapping...")
    # Query a metric that is guaranteed to exist for all vLLM pods
    query = f"vllm:num_requests_running{{namespace=\"{namespace}\"}}"
    series_list = gmp_query_range(project, query, start_time, end_time, step="1m")
    
    pods = set()
    if series_list:
        for series in series_list:
            pod = series.get("metric", {}).get("pod")
            if pod:
                pods.add(pod)
                
    sorted_pods = sorted(list(pods))
    mapping = {}
    for i, pod in enumerate(sorted_pods):
        # Use the last 5 characters of the pod name as the short label
        short_name = pod[-5:] if len(pod) >= 5 else pod
        mapping[pod] = short_name
        
    try:
        # Ensure directory exists (might not if we run this standalone before creating folders, but results_dir should exist)
        os.makedirs(results_dir, exist_ok=True)
        with open(mapping_path, 'w') as f:
            json.dump(mapping, f, indent=2)
        print(f"Saved pod mapping to: {mapping_path}")
    except Exception as e:
        print(f"Warning: Failed to save pod mapping: {e}", file=sys.stderr)
        
    return mapping

def plot_timeseries(series_list, stage_timings, output_path, metric_name, y_label, pod_mapping=None, split_pods=False, subtract_baseline=False):
    if not series_list:
        print("No data to plot.")
        return
        
    # Use start time of first series as reference
    if not series_list[0].get("values"):
        print("No values in first series.")
        return
    start_time = float(series_list[0]["values"][0][0])
    
    # Pre-process series to get times and y_vals, and find max/last_time
    processed_series = []
    max_val = 0.0
    last_time = 0.0
    
    for series in series_list:
        metric_meta = series.get("metric", {})
        pod = metric_meta.get("pod")
        
        # Use consistent pod mapping if available
        if pod and pod_mapping and pod in pod_mapping:
            label = pod_mapping[pod]
        else:
            label = metric_meta.get("pod", metric_meta.get("instance", metric_name))
            if "llmdbench-" in label:
                label = label.replace("llmdbench-", "")
            
        values = series.get("values", [])
        if not values:
            continue
        times = [float(v[0]) - start_time for v in values] # in seconds
        raw_y_vals = [float(v[1]) for v in values]
        
        if subtract_baseline and raw_y_vals:
            baseline = raw_y_vals[0]
            y_vals = [y - baseline for y in raw_y_vals]
        else:
            y_vals = raw_y_vals
            
        if y_vals:
            max_val = max(max_val, max(y_vals))
        if times:
            last_time = max(last_time, times[-1])
            
        processed_series.append({
            "label": label,
            "times": times,
            "y_vals": y_vals
        })

    if not processed_series:
        print("No processed data to plot.")
        return

    # Determine if we should actually split into subplots
    should_split = split_pods and len(processed_series) > 1
    
    if should_split:
        # Stacked subplots (Grafana style)
        # Height scales dynamically with the number of pods (2.5 inches per pod)
        fig, axes = plt.subplots(len(processed_series), 1, figsize=(12, 2.5 * len(processed_series)), sharex=True, sharey=True)
        # Ensure axes is always list-like
        if len(processed_series) == 1:
            axes = [axes]
    else:
        # Single combined plot
        plt.figure(figsize=(12, 6))
        ax = plt.gca()
        axes = [ax] * len(processed_series)

    # Color cycle for distinct lines
    colors = plt.rcParams['axes.prop_cycle'].by_key()['color']
    
    for idx, s in enumerate(processed_series):
        ax = axes[idx] if should_split else axes[0]
        color = colors[idx % len(colors)]
        
        ax.plot(s["times"], s["y_vals"], label=s["label"], linewidth=2, color=color)
        
        if should_split:
            # Subplot specific formatting
            ax.grid(True, which="both", ls="-", alpha=0.2)
            ax.set_ylabel(y_label, fontsize=9)
            # Add bold pod name inside each panel
            ax.text(0.01, 0.82, s["label"], transform=ax.transAxes, fontweight='bold', 
                    fontsize=10, bbox=dict(facecolor='white', alpha=0.8, edgecolor='none'))
            # Set Y limit to be uniform across all subplots for easy visual scale comparison
            if max_val >= 0:
                ax.set_ylim(bottom=0, top=max_val * 1.15 if max_val > 0 else 1.0)
        else:
            # Single plot accumulation
            pass

    # Global formatting
    if should_split:
        # Set X-label only on the bottom panel
        axes[-1].set_xlabel("Time (seconds since run start)")
        # Set main title
        fig.suptitle(f"{metric_name} Over Time (Per-Pod Breakdown)", fontsize=13, fontweight='bold', y=0.98)
        
        # Draw stage boundaries on ALL subplots
        if stage_timings:
            stages = sorted(stage_timings.keys())
            for ax in axes:
                trans = mtransforms.blended_transform_factory(ax.transData, ax.transAxes)
                for stage in stages:
                    st = stage_timings[stage]
                    if "start" in st:
                        t_start = st["start"] - start_time
                        if 0 <= t_start <= last_time:
                            ax.axvline(x=t_start, color='gray', linestyle='--', alpha=0.5)
                            # Only label stages on the top subplot to avoid clutter
                            if ax == axes[0]:
                                ax.text(t_start + 2.0, 0.95, f"S{stage}", transform=trans, rotation=90, 
                                         verticalalignment='top', fontsize=8, color='gray')
                    if "end" in st:
                        t_end = st["end"] - start_time
                        if 0 <= t_end <= last_time:
                            ax.axvline(x=t_end, color='lightgray', linestyle=':', alpha=0.5)
        
        plt.tight_layout()
        # Adjust layout to make room for suptitle
        fig.subplots_adjust(top=0.93 - (0.01 * len(processed_series)))
    else:
        # Standard single plot formatting
        ax = axes[0]
        if max_val >= 0:
            ax.set_ylim(bottom=0)
            
        trans = mtransforms.blended_transform_factory(ax.transData, ax.transAxes)
        if stage_timings:
            stages = sorted(stage_timings.keys())
            for stage in stages:
                st = stage_timings[stage]
                if "start" in st:
                    t_start = st["start"] - start_time
                    if 0 <= t_start <= last_time:
                        ax.axvline(x=t_start, color='gray', linestyle='--', alpha=0.5)
                        ax.text(t_start + 2.0, 0.95, f"S{stage}", transform=trans, rotation=90, 
                                 verticalalignment='top', fontsize=8, color='gray')
                if "end" in st:
                    t_end = st["end"] - start_time
                    if 0 <= t_end <= last_time:
                        ax.axvline(x=t_end, color='lightgray', linestyle=':', alpha=0.5)
                        
        ax.set_xlabel("Time (seconds since run start)")
        ax.set_ylabel(y_label)
        ax.set_title(f"{metric_name} Over Time")
        ax.grid(True, which="both", ls="-", alpha=0.2)
        ax.legend(bbox_to_anchor=(1.05, 1), loc='upper left')
        plt.tight_layout()

    plt.savefig(output_path, dpi=150, bbox_inches="tight")
    plt.close()
    print(f"Saved timeseries plot to: {output_path}")

def main():
    parser = argparse.ArgumentParser(
        description="Query GMP and plot a time series for a specific metric over an experiment run."
    )
    parser.add_argument(
        "results_dir",
        help="Path to the local results directory (e.g., results/ratio_only_scorer/1780350802)"
    )
    parser.add_argument(
        "--project",
        required=True,
        help="GCP Project ID where GKE cluster is running."
    )
    parser.add_argument(
        "--namespace",
        default="sample-ns",
        help="Kubernetes namespace where EPP/model servers are deployed."
    )
    parser.add_argument(
        "--metric",
        default="epp_kv",
        choices=[
            "epp_kv", "epp_queue", "vllm_kv", "vllm_queue", "active_replicas", 
            "vllm_pod_waiting", "vllm_pod_running", "vllm_pod_kv", "vllm_pod_cpu", 
            "vllm_pod_memory", "vllm_pod_preemptions", "epp_pod_queue", "epp_pod_memory"
        ],
        help="Preset metric to plot (default: epp_kv)"
    )
    parser.add_argument(
        "--custom-query",
        help="Optional raw PromQL query to override the preset. Must not include time/window selectors."
    )
    parser.add_argument(
        "--y-label",
        help="Custom Y-axis label."
    )
    parser.add_argument(
        "--output",
        "-o",
        help="Custom output file path. If specified, overrides the default path."
    )
    parser.add_argument(
        "--split-pods",
        action="store_true",
        help="If true, plot per-pod metrics in vertically stacked subplots instead of a single overlapping plot."
    )
    parser.add_argument(
        "--step",
        default="5s",
        help="Query step size / granularity (e.g., 5s, 15s, 1m). Default: 5s"
    )

    args = parser.parse_args()
    
    if not HAS_MATPLOTLIB:
        print("Error: matplotlib is required for this script. Please install it.", file=sys.stderr)
        sys.exit(1)
        
    results_dir = args.results_dir.rstrip("/")
    if not os.path.exists(results_dir):
        print(f"Error: Directory '{results_dir}' does not exist.", file=sys.stderr)
        sys.exit(1)
        
    # Parse stage timings
    stage_timings = parse_log_for_timings(results_dir)
    
    # Determine start/end for query
    if stage_timings:
        stages = sorted(stage_timings.keys())
        first_stage = stages[0]
        last_stage = stages[-1]
        
        start_time = stage_timings[first_stage].get("start")
        end_time = stage_timings[last_stage].get("end")
        if not end_time:
            end_time = stage_timings[last_stage].get("start") + 1800 # +30 mins fallback
            
        print(f"Detected run window: {datetime.datetime.fromtimestamp(start_time)} to {datetime.datetime.fromtimestamp(end_time)}")
    else:
        # Fallback to folder name as start time
        dir_name = os.path.basename(os.path.normpath(results_dir))
        if re.match(r'^\d{10}$', dir_name):
            start_time = int(dir_name)
            end_time = start_time + 3600 # +1 hour fallback
            print(f"Using fallback run window based on folder name: {datetime.datetime.fromtimestamp(start_time)} to {datetime.datetime.fromtimestamp(end_time)}")
        else:
            # Fallback to mtime
            start_time = int(os.path.getmtime(results_dir)) - 3600
            end_time = start_time + 3600
            print(f"Using fallback run window based on folder mtime: {datetime.datetime.fromtimestamp(start_time)} to {datetime.datetime.fromtimestamp(end_time)}")

    # Get consistent pod mapping
    pod_mapping = get_pod_mapping(args.project, args.namespace, start_time, end_time, results_dir)

    # Define query based on preset or custom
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
        elif args.metric == "vllm_pod_memory":
            query = f"sum(container_memory_working_set_bytes{{namespace=\"{args.namespace}\", container=\"modelserver\"}}) by (pod) / 1024 / 1024 / 1024"
            metric_name = "vLLM Pod Memory Usage"
            y_label = y_label or "Memory Usage (GiB)"
        elif args.metric == "vllm_pod_preemptions":
            query = f"vllm:num_preemptions_total{{namespace=\"{args.namespace}\"}}"
            metric_name = "vLLM Pod Preemptions"
            y_label = y_label or "Preemptions"
        elif args.metric == "epp_pod_queue":
            query = f"inference_pool_per_pod_queue_size{{namespace=\"{args.namespace}\"}}"
            metric_name = "EPP Pod Queue Size"
            y_label = y_label or "Queue Size"
        elif args.metric == "epp_pod_memory":
            query = f"sum(container_memory_working_set_bytes{{namespace=\"{args.namespace}\", container=\"epp\"}}) by (pod) / 1024 / 1024 / 1024"
            metric_name = "EPP Pod Memory Usage"
            y_label = y_label or "Memory Usage (GiB)"

    print(f"Querying GMP with: {query}")
    series_list = gmp_query_range(args.project, query, start_time, end_time, step=args.step)
    
    if not series_list:
        print("❌ Error: No metric data returned from GMP. Check your project ID, namespace, and if the metric exists for the time range.")
        sys.exit(1)
        
    total_points = sum(len(s.get("values", [])) for s in series_list)
    print(f"Successfully retrieved {len(series_list)} series with {total_points} total data points.")
    
    # Plot
    output_filename = f"{args.metric}_timeseries.png"
    if args.custom_query:
        output_filename = "custom_metric_timeseries.png"

    if args.output:
        output_path = args.output
    elif args.output_dir:
        output_path = os.path.join(args.output_dir, output_filename)
    else:
        output_path = os.path.join(results_dir, "plots", "timeseries", output_filename)
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    
    # Determine if we should subtract baseline (for cumulative counters)
    subtract_baseline = (args.metric == "vllm_pod_preemptions")
    
    plot_timeseries(series_list, stage_timings, output_path, metric_name, y_label, pod_mapping, args.split_pods, subtract_baseline)

if __name__ == "__main__":
    main()
