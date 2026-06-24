#!/usr/bin/env python3
import argparse
import os
import subprocess
import sys
import time
import re
import experiment_common as common

def generate_dynamic_epp_values(base_epp_path, interval_ms, temp_filename):
    with open(base_epp_path, 'r') as f:
        content = f.read()
    
    pattern = r'(refresh-metrics-interval:\s*)\S+'
    if re.search(pattern, content):
        new_content = re.sub(pattern, fr'\g<1>{interval_ms}ms', content)
    else:
        flags_pattern = r'(flags:\s*\n)'
        new_content = re.sub(flags_pattern, fr'\g<1>    refresh-metrics-interval: {interval_ms}ms\n', content)
        
    with open(temp_filename, 'w') as f:
        f.write(new_content)

def main():
    setup_dir = os.path.dirname(os.path.realpath(__file__))
    project_env = common.load_project_env(setup_dir)
    
    parser = argparse.ArgumentParser(
        description="Sweep LLM Scheduling Experiments over refresh-metrics-interval values."
    )
    parser.add_argument(
        "--base-epp-config",
        default="configs/epp/values-metric_refresh.yaml",
        help="Path to EPP base config template file (default: configs/epp/values-metric_refresh.yaml)"
    )
    parser.add_argument(
        "--workload-config",
        default="configs/workloads/shared_prefix.yaml",
        help="Path to the workload config file (default: configs/workloads/shared_prefix.yaml)"
    )
    parser.add_argument(
        "--intervals",
        default="100,50,25",
        help="Comma-separated list of intervals in milliseconds (default: 100,50,25)"
    )
    parser.add_argument(
        "--output-dir",
        help="Parent directory to save sweep results (default: results/sweeps/metric_refresh_<timestamp>)"
    )
    
    # Add common GKE/GCP arguments
    common.add_common_arguments(parser, project_env)
    
    args = parser.parse_args()
    
    intervals = [int(x.strip()) for x in args.intervals.split(",")]
    
    timestamp = int(time.time())
    sweep_output_dir = args.output_dir
    if not sweep_output_dir:
        sweep_output_dir = os.path.join(setup_dir, "results", args.namespace, "sweeps", f"metric_refresh_{timestamp}")
        
    print("==================================================================")
    print("🚀 LLM-D EXPERIMENT INTERVAL SWEEPER")
    print(f"   Base EPP Config:  {args.base_epp_config}")
    print(f"   Workload Config:  {args.workload_config}")
    print(f"   Intervals (ms):   {intervals}")
    print(f"   Namespace:        {args.namespace}")
    print(f"   Release Name:     {args.release}")
    if args.project:
        print(f"   GCP Project:      {args.project}")
    print(f"   Sweep Output Dir: {sweep_output_dir}")
    if args.dry_run:
        print("   *** DRY RUN MODE ***")
    print("==================================================================")
    
    if not args.dry_run:
        os.makedirs(sweep_output_dir, exist_ok=True)
        
    results_dirs = {}
    
    base_epp_abs = os.path.abspath(os.path.join(setup_dir, args.base_epp_config))
    workload_abs = os.path.abspath(os.path.join(setup_dir, args.workload_config))
    
    for interval in intervals:
        usecase_name = f"metric_refresh_{args.namespace}_{interval}"
        temp_epp_filename = os.path.join(setup_dir, "configs", "epp", f"values-{usecase_name}.yaml")
        experiment_id = f"sweep_{interval}_{timestamp}"
        run_env = os.environ.copy()
        run_env["EXPERIMENT_ID"] = experiment_id
        
        interval_target_dir = os.path.join(sweep_output_dir, f"interval_{interval}")
        
        print(f"\n⚙️ Preparing configuration for interval {interval}ms...")
        if not args.dry_run:
            generate_dynamic_epp_values(base_epp_abs, interval, temp_epp_filename)
            print(f"   Created temp values file: {temp_epp_filename}")
            
        print(f"▶️ Running experiment for interval {interval}ms...")
        success = common.run_benchmark(
            usecase_name=usecase_name,
            workload_config=workload_abs,
            namespace=args.namespace,
            release=args.release,
            version=args.version,
            output_dir=interval_target_dir,
            setup_dir=setup_dir,
            experiment_id=experiment_id,
            project=args.project,
            capture_epp_logs=args.capture_epp_logs,
            dry_run=args.dry_run
        )
        
        if not success and not args.dry_run:
            print(f"❌ Error: Experiment for interval {interval}ms failed.", file=sys.stderr)
            if os.path.exists(temp_epp_filename):
                os.remove(temp_epp_filename)
            sys.exit(1)
            
        if not args.dry_run:
            results_dirs[interval] = interval_target_dir
            
        if os.path.exists(temp_epp_filename):
            os.remove(temp_epp_filename)
            
        if interval != intervals[-1] and not args.dry_run:
            print(f"   Waiting {args.settle_time}s for GKE state to settle...")
            time.sleep(args.settle_time)
                
    if args.dry_run:
        print("\n📊 [DRY-RUN] Sweep complete. Would run plotting/reporting step.")
        return
        
    print("\n📊 Generating sweep summary plots & tables...")
    plot_cmd = [
        "python3", "scripts/plotting/plot_sweep_results.py",
        "--sweep-dir", sweep_output_dir,
        "--output", os.path.join(sweep_output_dir, "sweep_metrics.png")
    ]
    try:
        subprocess.run(plot_cmd, cwd=setup_dir, check=True)
        print(f"✅ Comparative plot saved: {os.path.join(sweep_output_dir, 'sweep_metrics.png')}")
    except subprocess.CalledProcessError as e:
        print(f"⚠️ Warning: Failed to generate sweep comparative plot: {e}", file=sys.stderr)
        
    # Generate 2x3 throughput-latency plots (E2E and TTFT)
    try:
        print("📊 Generating 2x3 E2E throughput-latency sweep plot...")
        subprocess.run([
            "python3", "scripts/plotting/plot_throughput_latency_sweep.py",
            "--sweep-dir", sweep_output_dir,
            "--latency-metric", "E2E"
        ], cwd=setup_dir, check=True)
        
        print("📊 Generating 2x3 TTFT throughput-latency sweep plot...")
        subprocess.run([
            "python3", "scripts/plotting/plot_throughput_latency_sweep.py",
            "--sweep-dir", sweep_output_dir,
            "--latency-metric", "TTFT"
        ], cwd=setup_dir, check=True)
    except subprocess.CalledProcessError as e:
        print(f"⚠️ Warning: Failed to generate throughput-latency sweep plots: {e}", file=sys.stderr)
        
    # Generate EPP metrics refresh interval CDF comparison plot (if logs captured)
    if args.capture_epp_logs:
        try:
            print("\n📊 Generating EPP metrics refresh interval CDF comparison sweep plot...")
            subprocess.run([
                "python3", "scripts/plotting/plot_refresh_interval_cdf_sweep.py",
                "--sweep-dir", sweep_output_dir
            ], cwd=setup_dir, check=True)
        except subprocess.CalledProcessError as e:
            print(f"⚠️ Warning: Failed to generate EPP metrics refresh interval CDF sweep plot: {e}", file=sys.stderr)
        
    print("==================================================================")
    print("✅ ALL INTERVAL SWEEP RUNS COMPLETED SUCCESSFULLY!")
    print(f"   Results Saved In: {sweep_output_dir}")
    print("==================================================================")

if __name__ == "__main__":
    main()
