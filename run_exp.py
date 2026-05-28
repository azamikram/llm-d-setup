#!/usr/bin/env python3
import subprocess
import os
import sys
import glob
import time
import re

def get_latest_run_dir(usecase_dir):
    # Find all subdirectories matching results/<usecase>/*/*/inference-perf_*
    pattern = os.path.join(usecase_dir, "*", "inference-perf_*")
    run_dirs = glob.glob(pattern)
    if not run_dirs:
        return None
        
    # Sort by the 10-digit epoch timestamp parsed from the path name
    def get_timestamp(path):
        matches = re.findall(r'\b\d{10}\b', path)
        if matches:
            return int(matches[0])
        return os.path.getmtime(path)
        
    run_dirs.sort(key=get_timestamp, reverse=True)
    return run_dirs[0]

def main():
    setup_dir = os.path.dirname(os.path.realpath(__file__))
    results_dir = os.path.join(setup_dir, "results")
    
    # Workload configuration to use
    workload_config = os.path.join(setup_dir, "bimodal-workload.yaml")
    
    print("==================================================================")
    print("🚀 RUNNING EXPERIMENT A (Length)...")
    print("==================================================================")
    cmd_a = ["/usr/bin/env", "bash", "./run_usecase.sh", "-u", "length", "-c", workload_config]
    try:
        subprocess.run(cmd_a, cwd=setup_dir, check=True)
    except subprocess.CalledProcessError as e:
        print(f"❌ Error: Experiment A failed: {e}", file=sys.stderr)
        sys.exit(1)
    
    # Wait 15s for pods and services to fully tear down and settle
    print("   Waiting 15s for GKE state to settle...")
    time.sleep(15)
    
    print("==================================================================")
    print("🚀 RUNNING EXPERIMENT B (Absolute)...")
    print("==================================================================")
    cmd_b = ["/usr/bin/env", "bash", "./run_usecase.sh", "-u", "absolute", "-c", workload_config]
    try:
        subprocess.run(cmd_b, cwd=setup_dir, check=True)
    except subprocess.CalledProcessError as e:
        print(f"❌ Error: Experiment B failed: {e}", file=sys.stderr)
        sys.exit(1)
    
    # Find dynamic run paths
    dir_a = os.path.join(results_dir, "length")
    dir_b = os.path.join(results_dir, "absolute")
    
    path_a = get_latest_run_dir(dir_a)
    path_b = get_latest_run_dir(dir_b)
    
    if not path_a or not os.path.exists(path_a):
        print(f"Error: Could not find the latest run directory inside: {dir_a}", file=sys.stderr)
        sys.exit(1)
    if not path_b or not os.path.exists(path_b):
        print(f"Error: Could not find the latest run directory inside: {dir_b}", file=sys.stderr)
        sys.exit(1)
        
    print("==================================================================")
    print("📊 RUNNING DYNAMIC COMPARISON PIPELINE")
    print(f"   Run A (Length):   {path_a}")
    print(f"   Run B (Absolute): {path_b}")
    print("==================================================================")
    
    compare_cmd = ["/usr/bin/env", "bash", "./compare_ab.sh", path_a, path_b]
    try:
        subprocess.run(compare_cmd, cwd=setup_dir, check=True)
    except subprocess.CalledProcessError as e:
        print(f"❌ Error: Comparison pipeline failed: {e}", file=sys.stderr)
        sys.exit(1)
        
    print("==================================================================")
    print("✅ ALL EXPERIMENTS AND COMPARISONS COMPLETED SUCCESSFULLY!")
    print("==================================================================")

if __name__ == "__main__":
    main()
