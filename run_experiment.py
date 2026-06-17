#!/usr/bin/env python3
import argparse
import os
import subprocess
import sys
import time
import glob
import re

def get_latest_run_dir(usecase_dir):
    # Find all subdirectories in results/<usecase>/
    pattern = os.path.join(usecase_dir, "*")
    run_dirs = glob.glob(pattern)
    
    # Filter only directories that have a 10-digit timestamp name
    run_dirs = [
        d for d in run_dirs 
        if os.path.isdir(d) and re.match(r'^\d{10}$', os.path.basename(d))
    ]
    
    if not run_dirs:
        return None
        
    # Sort by the 10-digit epoch timestamp parsed from the directory name
    run_dirs.sort(key=lambda x: int(os.path.basename(x)), reverse=True)
    return run_dirs[0]

def to_camel_case(name):
    words = re.split(r'[^a-zA-Z0-9]', name)
    return "".join(word.capitalize() for word in words if word)

def extract_timestamp(path):
    matches = re.findall(r'\b\d{10}\b', path)
    if matches:
        return matches[0]
    return "unknown"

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

def main():
    setup_dir = os.path.dirname(os.path.realpath(__file__))
    project_env = load_project_env(setup_dir)
    
    parser = argparse.ArgumentParser(
        description="Orchestrate LLM Scheduling Experiments: Run Usecase A, Run Usecase B, and Compare."
    )
    parser.add_argument(
        "--usecase-a",
        default="ratio_only_scorer",
        help="Name of the first EPP usecase configuration (default: ratio_only_scorer)"
    )
    parser.add_argument(
        "--usecase-b",
        default="cost_aware_scorer",
        help="Name of the second EPP usecase configuration (default: cost_aware_scorer)"
    )
    parser.add_argument(
        "-w", "--workload-config",
        dest="workload_config",
        help="Path to the workload config file (default: configs/workloads/bimodal.yaml)"
    )
    # Deprecated alias for backward compatibility
    parser.add_argument(
        "-c", "--config",
        dest="workload_config",
        help=argparse.SUPPRESS
    )
    parser.add_argument(
        "-b", "--base-config",
        help="Optional name or path of the base EPP config to merge with"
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
        "--dry-run",
        action="store_true",
        help="Print the commands that would be run without executing them."
    )
    parser.add_argument(
        "--no-split",
        action="store_true",
        help="Disable Short/Long request splits in CDF plots."
    )
    parser.add_argument(
        "--capture-epp-logs",
        action="store_true",
        help="Capture EPP logs during the run (default: false)."
    )

    args = parser.parse_args()

    # Resolve workload config default
    workload_config = args.workload_config
    if not workload_config:
        workload_config = os.path.join(setup_dir, "configs", "workloads", "bimodal.yaml")

    # Convert usecase names to CamelCase for plotting labels
    label_a = to_camel_case(args.usecase_a)
    label_b = to_camel_case(args.usecase_b)

    print("==================================================================")
    print("🚀 LLM-D EXPERIMENT ORCHESTRATOR")
    print(f"   Usecase A:  {args.usecase_a} (Label: {label_a})")
    print(f"   Usecase B:  {args.usecase_b} (Label: {label_b})")
    print(f"   Workload:   {workload_config}")
    print(f"   Namespace:  {args.namespace}")
    print(f"   Release:    {args.release}")
    if args.project:
        print(f"   GCP Project:{args.project}")
    if args.dry_run:
        print("   *** DRY RUN MODE ***")
    print("==================================================================")

    # Generate unique experiment ID for this run to avoid conflicts
    experiment_id = str(int(time.time()))
    run_env = os.environ.copy()
    run_env["EXPERIMENT_ID"] = experiment_id

    # Define the new directory structure: all results inside the comparison directory named after the experiment ID
    comp_root = os.path.join(setup_dir, "results", args.namespace, "comparisons", experiment_id)
    path_a = os.path.join(comp_root, args.usecase_a)
    path_b = os.path.join(comp_root, args.usecase_b)

    # 1. Run Experiment A
    print(f"\n▶️ Running Usecase A ({args.usecase_a})...")
    cmd_a = [
        "/usr/bin/env", "bash", "scripts/run_usecase.sh",
        "-u", args.usecase_a,
        "-w", workload_config,
        "-n", args.namespace,
        "-r", args.release,
        "-v", args.version,
        "-o", path_a
    ]
    if args.base_config:
        cmd_a += ["-b", args.base_config]
    if args.project:
        cmd_a += ["-p", args.project]
    if args.capture_epp_logs:
        cmd_a += ["-l"]

    if args.dry_run:
        print(f"   [DRY-RUN] Would execute with EXPERIMENT_ID={experiment_id}: {' '.join(cmd_a)}")
    else:
        try:
            subprocess.run(cmd_a, cwd=setup_dir, check=True, env=run_env)
            
            # Run scorer plotting script on the resultant directory
            print(f"\n📊 Generating EPP scorer timeseries plots and stats for Usecase A...")
            plot_cmd_a = ["python3", "scripts/plotting/plot_scorers_split.py", path_a]
            try:
                subprocess.run(plot_cmd_a, cwd=setup_dir, check=True)
            except subprocess.CalledProcessError as e:
                print(f"⚠️ Warning: Failed to generate scorer plots for Usecase A: {e}", file=sys.stderr)
                
        except subprocess.CalledProcessError as e:
            print(f"❌ Error: Experiment A ({args.usecase_a}) failed: {e}", file=sys.stderr)
            sys.exit(1)

    if not args.dry_run:
        print(f"   Waiting {args.settle_time}s for GKE state to settle...")
        time.sleep(args.settle_time)

    # 2. Run Experiment B
    print(f"\n▶️ Running Usecase B ({args.usecase_b})...")
    cmd_b = [
        "/usr/bin/env", "bash", "scripts/run_usecase.sh",
        "-u", args.usecase_b,
        "-w", workload_config,
        "-n", args.namespace,
        "-r", args.release,
        "-v", args.version,
        "-o", path_b
    ]
    if args.base_config:
        cmd_b += ["-b", args.base_config]
    if args.project:
        cmd_b += ["-p", args.project]
    if args.capture_epp_logs:
        cmd_b += ["-l"]

    if args.dry_run:
        print(f"   [DRY-RUN] Would execute with EXPERIMENT_ID={experiment_id}: {' '.join(cmd_b)}")
    else:
        try:
            subprocess.run(cmd_b, cwd=setup_dir, check=True, env=run_env)
            
            # Run scorer plotting script on the resultant directory
            print(f"\n📊 Generating EPP scorer timeseries plots and stats for Usecase B...")
            plot_cmd_b = ["python3", "scripts/plotting/plot_scorers_split.py", path_b]
            try:
                subprocess.run(plot_cmd_b, cwd=setup_dir, check=True)
            except subprocess.CalledProcessError as e:
                print(f"⚠️ Warning: Failed to generate scorer plots for Usecase B: {e}", file=sys.stderr)
                
        except subprocess.CalledProcessError as e:
            print(f"❌ Error: Experiment B ({args.usecase_b}) failed: {e}", file=sys.stderr)
            sys.exit(1)

    # 3. Find comparison paths (if not dry-run)
    if args.dry_run:
        print("\n📊 [DRY-RUN] Would find latest run directories and execute comparison pipeline.")
        return

    # Check that paths exist
    if not path_a or not os.path.exists(path_a):
         print(f"❌ Error: Could not find the run directory: {path_a}", file=sys.stderr)
         sys.exit(1)
    if not path_b or not os.path.exists(path_b):
         print(f"❌ Error: Could not find the run directory: {path_b}", file=sys.stderr)
         sys.exit(1)

    # Generate Time Series Plots for both usecases if GCP project is supplied for Prometheus
    if args.project:
        print("\n📈 Generating time-series plots for Usecase A...")
        ts_cmd_a = [
            "python3", "scripts/plotting/generate_all_timeseries.py",
            path_a,
            "--project", args.project,
            "--namespace", args.namespace
        ]
        try:
            subprocess.run(ts_cmd_a, cwd=setup_dir, check=True)
        except subprocess.CalledProcessError as e:
            print(f"⚠️ Warning: Failed to generate time-series plots for Usecase A: {e}", file=sys.stderr)

        print("\n📈 Generating time-series plots for Usecase B...")
        ts_cmd_b = [
            "python3", "scripts/plotting/generate_all_timeseries.py",
            path_b,
            "--project", args.project,
            "--namespace", args.namespace
        ]
        try:
            subprocess.run(ts_cmd_b, cwd=setup_dir, check=True)
        except subprocess.CalledProcessError as e:
            print(f"⚠️ Warning: Failed to generate time-series plots for Usecase B: {e}", file=sys.stderr)

    # 4. Run Comparison
    print("\n📊 Running comparison pipeline...")
    compare_cmd = [
        "/usr/bin/env", "bash", "scripts/compare_runs.sh",
        path_a, path_b,
        "-o", comp_root,
        "--label-a", label_a,
        "--label-b", label_b
    ]
    if args.no_split:
        compare_cmd.append("--no-split")
    
    try:
        subprocess.run(compare_cmd, cwd=setup_dir, check=True)
    except subprocess.CalledProcessError as e:
        print(f"❌ Error: Comparison pipeline failed: {e}", file=sys.stderr)
        sys.exit(1)

    print("\n==================================================================")
    print(f"✅ ALL EXPERIMENTS AND COMPARISONS COMPLETED SUCCESSFULLY!")
    print(f"   Comparison Root:  {comp_root}")
    print(f"   Figures Saved In: {comp_root}/figures/")
    print(f"   Text Table Saved: {comp_root}/compare.log")
    print("==================================================================")

if __name__ == "__main__":
    main()
