#!/usr/bin/env python3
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

    args = parser.parse_args()
    
    results_dir = args.results_dir.rstrip("/")
    if not os.path.exists(results_dir):
        print(f"Error: Directory '{results_dir}' does not exist.", file=sys.stderr)
        sys.exit(1)
        
    timeseries_dir = os.path.join(results_dir, "timeseries")
    os.makedirs(timeseries_dir, exist_ok=True)
    print(f"📂 Output directory for plots: {timeseries_dir}")
    
    # Define the metrics to plot
    # Each entry: (name/preset, is_preset, query, y_label, filename)
    metrics_to_plot = [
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
    
    script_path = os.path.join(os.path.dirname(os.path.realpath(__file__)), "plot_metric_timeseries.py")
    
    success_count = 0
    for name, is_preset, query, y_label, filename in metrics_to_plot:
        output_path = os.path.join(timeseries_dir, filename)
        print(f"\n📈 Generating plot for: {name} -> {filename}")
        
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
            
        # Run the plotting script
        try:
            subprocess.run(cmd, check=True)
            success_count += 1
        except subprocess.CalledProcessError as e:
            print(f"❌ Error: Failed to generate plot for {name}: {e}", file=sys.stderr)
            
    print(f"\n==================================================================")
    print(f"✅ Batch plotting complete! Generated {success_count}/{len(metrics_to_plot)} plots.")
    print(f"   Saved in: {timeseries_dir}")
    print(f"==================================================================")

if __name__ == "__main__":
    main()
