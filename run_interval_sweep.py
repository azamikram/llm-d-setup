#!/usr/bin/env python3
import argparse
import os
import subprocess
import sys
import time
import glob
import re
import shutil

def load_project_env(setup_dir):
    env_path = os.path.join(setup_dir, "configs", "project.env")
    config = {}
    if not os.path.exists(env_path):
        return config
    try:
        with open(env_path, 'r') as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith('#'):
                    continue
                if line.startswith('export '):
                    line = line[7:]
                parts = line.split('=', 1)
                if len(parts) == 2:
                    key = parts[0].strip()
                    value = parts[1].strip().strip('"').strip("'")
                    config[key] = value
    except Exception as e:
        print(f"Warning: Failed to load configs/project.env: {e}", file=sys.stderr)
    return config

def get_latest_run_dir(usecase_dir):
    pattern = os.path.join(usecase_dir, "*")
    run_dirs = glob.glob(pattern)
    run_dirs = [
        d for d in run_dirs 
        if os.path.isdir(d) and re.match(r'^\d{10}$', os.path.basename(d))
    ]
    if not run_dirs:
        return None
    run_dirs.sort(key=lambda x: int(os.path.basename(x)), reverse=True)
    return run_dirs[0]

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
    project_env = load_project_env(setup_dir)
    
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
        "--namespace",
        default=project_env.get("NAMESPACE", "sample-ns"),
        help=f"Kubernetes namespace (default: {project_env.get('NAMESPACE', 'sample-ns')})"
    )
    parser.add_argument(
        "--release",
        default=project_env.get("RELEASE_NAME", "custom"),
        help=f"Helm release name (default: {project_env.get('RELEASE_NAME', 'custom')})"
    )
    parser.add_argument(
        "--version",
        default=project_env.get("GAIE_VERSION", "v1.5.0"),
        help=f"GAIE Helm chart version (default: {project_env.get('GAIE_VERSION', 'v1.5.0')})"
    )
    parser.add_argument(
        "--project",
        default=project_env.get("PROJECT"),
        help=f"GCP Project ID (default: {project_env.get('PROJECT', 'None')})"
    )
    parser.add_argument(
        "--settle-time",
        type=int,
        default=15,
        help="Time in seconds to wait between experiments for GKE to settle (default: 15)"
    )
    parser.add_argument(
        "--output-dir",
        help="Parent directory to save sweep results (default: results/sweeps/metric_refresh_<timestamp>)"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the commands that would be run without executing them."
    )
    parser.add_argument(
        "--capture-epp-logs",
        action="store_true",
        help="Capture EPP logs during the run (default: false)."
    )
    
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
        
        print(f"\n⚙️ Preparing configuration for interval {interval}ms...")
        if not args.dry_run:
            generate_dynamic_epp_values(base_epp_abs, interval, temp_epp_filename)
            print(f"   Created temp values file: {temp_epp_filename}")
            
        print(f"▶️ Running experiment for interval {interval}ms...")
        cmd = [
            "/usr/bin/env", "bash", "scripts/run_usecase.sh",
            "-u", usecase_name,
            "-c", workload_abs,
            "-n", args.namespace,
            "-r", args.release,
            "-v", args.version
        ]
        if args.project:
            cmd += ["-p", args.project]
        if args.capture_epp_logs:
            cmd += ["-l"]
            
        if args.dry_run:
            print(f"   [DRY-RUN] Would execute with EXPERIMENT_ID={experiment_id}: {' '.join(cmd)}")
        else:
            try:
                subprocess.run(cmd, cwd=setup_dir, check=True, env=run_env)
            except subprocess.CalledProcessError as e:
                print(f"❌ Error: Experiment for interval {interval}ms failed: {e}", file=sys.stderr)
                if os.path.exists(temp_epp_filename):
                    os.remove(temp_epp_filename)
                sys.exit(1)
                
            usecase_results_root = os.path.join(setup_dir, "results", args.namespace, usecase_name)
            run_dir = os.path.join(usecase_results_root, experiment_id)
            if not os.path.exists(run_dir):
                print(f"❌ Error: Could not find run folder: {run_dir}", file=sys.stderr)
                if os.path.exists(temp_epp_filename):
                    os.remove(temp_epp_filename)
                sys.exit(1)
                
            interval_target_dir = os.path.join(sweep_output_dir, f"interval_{interval}")
            print(f"   Moving results from {run_dir} to {interval_target_dir}...")
            shutil.move(run_dir, interval_target_dir)
            
            results_dirs[interval] = interval_target_dir
            
            # Generate Time Series Plots for this interval if GCP project is supplied for Prometheus
            if args.project:
                print(f"   Generating time-series plots for interval {interval}ms...")
                ts_cmd = [
                    "python3", "scripts/plotting/generate_all_timeseries.py",
                    interval_target_dir,
                    "--project", args.project,
                    "--namespace", args.namespace
                ]
                try:
                    subprocess.run(ts_cmd, cwd=setup_dir, check=True)
                except subprocess.CalledProcessError as e:
                    print(f"   ⚠️ Warning: Failed to generate time-series plots for interval {interval}ms: {e}", file=sys.stderr)
            
            if os.path.exists(temp_epp_filename):
                os.remove(temp_epp_filename)
            if os.path.exists(usecase_results_root):
                shutil.rmtree(usecase_results_root)
                
            if interval != intervals[-1]:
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
        
    print("==================================================================")
    print("✅ ALL INTERVAL SWEEP RUNS COMPLETED SUCCESSFULLY!")
    print(f"   Results Saved In: {sweep_output_dir}")
    print("==================================================================")

if __name__ == "__main__":
    main()
