#!/usr/bin/env python3
import argparse
import os
import sys
import subprocess

def main():
    parser = argparse.ArgumentParser(
        description="Generate all stitched timeseries plots for two experiment runs."
    )
    parser.add_argument("run_a_dir", help="Path to Run A directory")
    parser.add_argument("run_b_dir", help="Path to Run B directory")
    parser.add_argument("-o", "--output-dir", required=True, help="Path to output directory for stitched results")
    parser.add_argument("--project", required=True, help="GCP Project ID")
    parser.add_argument("--namespace", default="sample-ns", help="Kubernetes namespace")
    parser.add_argument("--gap", type=float, default=2.0, help="Gap in minutes between runs in the plot (default: 2.0)")

    args = parser.parse_args()
    
    output_dir = args.output_dir.rstrip("/")
    overall_dir = os.path.join(output_dir, "timeseries", "overall")
    per_pod_dir = os.path.join(output_dir, "timeseries", "per_pod")
    
    os.makedirs(overall_dir, exist_ok=True)
    os.makedirs(per_pod_dir, exist_ok=True)
    
    # Define overall metrics (name/preset, is_preset, query, y_label, filename)
    overall_metrics = [
        ("epp_kv", True, None, "KV Cache Mean (%)", "epp_pool_kv_cache_utilization.png"),
        ("epp_queue", True, None, "Average Queue Size", "epp_pool_average_queue_size.png"),
        ("vllm_kv", True, None, "KV Cache Usage (%)", "vllm_kv_cache_usage.png"),
        ("vllm_queue", True, None, "Waiting Requests", "vllm_total_waiting_requests.png"),
        ("active_replicas", True, None, "Replicas", "active_backend_replicas.png"),
        
        ("epp_sched_latency_p90", False, 
         f"histogram_quantile(0.90, sum(rate(inference_extension_scheduler_e2e_duration_seconds_bucket{{namespace=\"{args.namespace}\"}}[1m])) by (le)) * 1000",
         "Latency (ms)", "epp_scheduling_latency_p90.png"),
        
        ("vllm_requests_running", False,
         f"sum(vllm:num_requests_running{{namespace=\"{args.namespace}\"}})",
         "Requests", "vllm_active_running_requests.png"),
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
        ("epp_pod_queue", "Queue Size", "epp_pod_queue_size.png")
    ]
    
    script_path = os.path.join(os.path.dirname(os.path.realpath(__file__)), "stitch_timeseries.py")
    
    success_count = 0
    total_plots = len(overall_metrics) + len(per_pod_metrics)
    
    # 1. Plot Overall Metrics
    print("\n--- Generating Stitched Overall Timeseries Plots ---")
    for name, is_preset, query, y_label, filename in overall_metrics:
        output_path = os.path.join(overall_dir, filename)
        print(f"📈 Stitching: {name} -> {output_path}")
        
        cmd = [
            "python3", script_path,
            args.run_a_dir,
            args.run_b_dir,
            "--project", args.project,
            "--namespace", args.namespace,
            "--output", output_path,
            "--gap", str(args.gap)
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
            print(f"❌ Failed to generate stitched overall plot for {name}: {e}", file=sys.stderr)
            
    # 2. Plot Per-Pod Metrics
    print("\n--- Generating Stitched Per-Pod Timeseries Plots ---")
    for name, y_label, filename in per_pod_metrics:
        output_path = os.path.join(per_pod_dir, filename)
        print(f"📈 Stitching: {name} -> {output_path}")
        
        cmd = [
            "python3", script_path,
            args.run_a_dir,
            args.run_b_dir,
            "--project", args.project,
            "--namespace", args.namespace,
            "--output", output_path,
            "--metric", name,
            "--gap", str(args.gap)
        ]
        
        if y_label:
            cmd += ["--y-label", y_label]
            
        try:
            subprocess.run(cmd, check=True)
            success_count += 1
        except subprocess.CalledProcessError as e:
            print(f"❌ Failed to generate stitched per-pod plot for {name}: {e}", file=sys.stderr)
            
    print(f"\n==================================================================")
    print(f"✅ Stitched batch plotting complete! Generated {success_count}/{total_plots} plots.")
    print(f"   Stitched Overall plots in: {overall_dir}")
    print(f"   Stitched Per-pod plots in: {per_pod_dir}")
    print(f"==================================================================")

if __name__ == "__main__":
    main()
