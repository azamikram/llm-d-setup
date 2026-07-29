#!/usr/bin/env python3
"""
===============================================================================
SCRIPT NAME: generate_all_timeseries.py
DESCRIPTION: Batch orchestrator script that generates all standard Prometheus metric
             timeseries plots for a given experiment run folder.

REQUIRED INPUT DATA:
  - Prometheus server connection OR cached metric JSONs in <run_dir>.

CLI USAGE:
  python3 scripts/plotting/generate_all_timeseries.py <run_dir> [--project PROJECT] [--namespace NAMESPACE]

TECHNICAL DETAILS:
  - Category: Helper / Batch Wrapper
  - Details: Dispatches plot_metric_timeseries.py across standard metric configurations.
===============================================================================
"""
import argparse
import os
import sys
import subprocess

def main():
    parser = argparse.ArgumentParser(
        description="Generate all key time series plots for an LLM-D experiment run."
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
        "--output-dir", "-o",
        default=None,
        help="Optional base directory to save timeseries plots."
    )

    args = parser.parse_args()
    
    results_dir = args.results_dir.rstrip("/")
    if not os.path.exists(results_dir):
        print(f"Error: Directory '{results_dir}' does not exist.", file=sys.stderr)
        sys.exit(1)
        
    timeseries_base_dir = args.output_dir if args.output_dir else os.path.join(results_dir, "plots", "timeseries")
    overall_dir = os.path.join(timeseries_base_dir, "overall")
    per_pod_dir = os.path.join(timeseries_base_dir, "per_pod")
    
    os.makedirs(overall_dir, exist_ok=True)
    os.makedirs(per_pod_dir, exist_ok=True)
    
    print(f"📂 Output directory for overall plots: {overall_dir}")
    print(f"📂 Output directory for per-pod plots: {per_pod_dir}")
    
    # Define overall metrics (name/preset, is_preset, query, y_label, filename)
    overall_metrics = [
        # EPP Presets
        ("epp_kv", True, None, "KV Cache Mean (%)", "epp_pool_kv_cache_utilization.png"),
        ("epp_queue", True, None, "Average Queue Size", "epp_pool_average_queue_size.png"),
        
        # vLLM Presets
        ("vllm_kv", True, None, "KV Cache Usage (%)", "vllm_kv_cache_usage.png"),
        ("vllm_queue", True, None, "Waiting Requests", "vllm_total_waiting_requests.png"),
        ("active_replicas", True, None, "Replicas", "active_backend_replicas.png"),
        
        # Custom EPP Metrics
        ("epp_sched_latency_p90", False, 
         f"histogram_quantile(0.90, sum(rate(inference_extension_scheduler_e2e_duration_seconds_bucket{{namespace=\"{args.namespace}\"}}[1m])) by (le)) * 1000",
         "Latency (ms)", "epp_scheduling_latency_p90.png"),
        
        # Custom vLLM Metrics
        ("vllm_requests_running", False,
         f"sum(vllm:num_requests_running{{namespace=\"{args.namespace}\"}})",
         "Requests", "vllm_active_running_requests.png"),
        ("vllm_requests_swapped", False,
         f"sum(vllm:num_requests_swapped{{namespace=\"{args.namespace}\"}})",
         "Requests", "vllm_swapped_requests.png"),
        ("vllm_tokens_gen", False,
         f"sum(rate(vllm:generation_tokens_total{{namespace=\"{args.namespace}\"}}[1m]))",
         "Tokens/sec", "vllm_output_token_rate.png")
    ]
    
    # Define per-pod metrics (preset, y_label, filename)
    per_pod_metrics = [
        ("vllm_pod_waiting", "Waiting Requests", "vllm_pod_waiting.png"),
        ("vllm_pod_running", "Running Requests", "vllm_pod_running.png"),
        ("vllm_pod_kv", "KV Cache Usage (%)", "vllm_pod_kv_cache_usage.png"),
        ("vllm_pod_cpu", "CPU Usage (mcores)", "vllm_pod_cpu_usage.png"),
        ("vllm_pod_memory", "Memory Usage (GiB)", "vllm_pod_memory.png"),
        ("vllm_pod_preemptions", "Preemptions", "vllm_pod_preemptions.png"),
        ("epp_pod_queue", "Queue Size", "epp_pod_queue_size.png"),
        ("epp_pod_memory", "Memory Usage (GiB)", "epp_pod_memory.png")
    ]
    
    script_path = os.path.join(os.path.dirname(os.path.realpath(__file__)), "plot_metric_timeseries.py")
    
    success_count = 0
    total_plots = len(overall_metrics) + len(per_pod_metrics)
    
    # 1. Plot Overall Metrics
    print("\n--- Generating Overall Timeseries Plots ---")
    for name, is_preset, query, y_label, filename in overall_metrics:
        output_path = os.path.join(overall_dir, filename)
        print(f"📈 Plotting: {name} -> {output_path}")
        
        cmd = [
            "python3", script_path,
            results_dir,
            "--project", args.project,
            "--namespace", args.namespace,
            "--output", output_path
        ]
        
        if is_preset:
            cmd += ["--metric", name]
        else:
            cmd += ["--custom-query", query]
            
        if y_label:
            cmd += ["--y-label", y_label]
            
        try:
            subprocess.run(cmd, check=True)
            success_count += 1
        except subprocess.CalledProcessError as e:
            print(f"❌ Failed to generate overall plot for {name}: {e}", file=sys.stderr)
            
    # 2. Plot Per-Pod Metrics (Automatically split pods into stacked subplots)
    print("\n--- Generating Per-Pod Timeseries Plots (Stacked Subplots) ---")
    for name, y_label, filename in per_pod_metrics:
        output_path = os.path.join(per_pod_dir, filename)
        print(f"📈 Plotting: {name} -> {output_path}")
        
        cmd = [
            "python3", script_path,
            results_dir,
            "--project", args.project,
            "--namespace", args.namespace,
            "--output", output_path,
            "--metric", name,
            "--split-pods"  # Enable stacked subplots
        ]
        
        if y_label:
            cmd += ["--y-label", y_label]
            
        try:
            subprocess.run(cmd, check=True)
            success_count += 1
        except subprocess.CalledProcessError as e:
            print(f"❌ Failed to generate per-pod plot for {name}: {e}", file=sys.stderr)
            
    print(f"\n==================================================================")
    print(f"✅ Batch plotting complete! Generated {success_count}/{total_plots} plots.")
    print(f"   Overall plots in: {overall_dir}")
    print(f"   Per-pod plots in: {per_pod_dir}")
    print(f"==================================================================")

if __name__ == "__main__":
    main()
