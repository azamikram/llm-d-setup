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

def to_camel_case(name):
    # Split by non-alphanumeric characters (e.g., underscores, hyphens)
    words = re.split(r'[^a-zA-Z0-9]', name)
    # Capitalize each word and join
    return "".join(word.capitalize() for word in words if word)

def main():
    setup_dir = os.path.dirname(os.path.realpath(__file__))
    results_dir = os.path.join(setup_dir, "results")
    
    # 1. Determine Usecase Names (Default to length and absolute)
    usecase_a = "ratio_only_scorer"
    usecase_b = "cost_aware_scorer"
    
    if len(sys.argv) >= 3:
        usecase_a = sys.argv[1]
        usecase_b = sys.argv[2]
        
    # Convert to CamelCase for plotting legends and comparison folders
    label_a = to_camel_case(usecase_a)
    label_b = to_camel_case(usecase_b)
    
    print("==================================================================")
    print(f"🚀 USE CASES REGISTERED FOR DYNAMIC RUN:")
    print(f"   Usecase A: {usecase_a} (Legend label: {label_a})")
    print(f"   Usecase B: {usecase_b} (Legend label: {label_b})")
    print("==================================================================")
    
    # Workload configuration to use
    workload_config = os.path.join(setup_dir, "bimodal-workload.yaml")
    
    # 2. Run Experiment A
    print("==================================================================")
    print(f"🚀 RUNNING EXPERIMENT A ({label_a})...")
    print("==================================================================")
    cmd_a = ["/usr/bin/env", "bash", "./run_usecase.sh", "-u", usecase_a, "-c", workload_config]
    try:
        subprocess.run(cmd_a, cwd=setup_dir, check=True)
    except subprocess.CalledProcessError as e:
        print(f"❌ Error: Experiment A ({usecase_a}) failed: {e}", file=sys.stderr)
        sys.exit(1)
    
    # Wait 15s for pods and services to fully tear down and settle
    print("   Waiting 15s for GKE state to settle...")
    time.sleep(15)
    
    # 3. Run Experiment B
    print("==================================================================")
    print(f"🚀 RUNNING EXPERIMENT B ({label_b})...")
    print("==================================================================")
    cmd_b = ["/usr/bin/env", "bash", "./run_usecase.sh", "-u", usecase_b, "-c", workload_config]
    try:
        subprocess.run(cmd_b, cwd=setup_dir, check=True)
    except subprocess.CalledProcessError as e:
        print(f"❌ Error: Experiment B ({usecase_b}) failed: {e}", file=sys.stderr)
        sys.exit(1)
    
    # 4. Find dynamic run paths
    dir_a = os.path.join(results_dir, usecase_a)
    dir_b = os.path.join(results_dir, usecase_b)
    
    path_a = get_latest_run_dir(dir_a)
    path_b = get_latest_run_dir(dir_b)
    
    if not path_a or not os.path.exists(path_a):
        print(f"Error: Could not find the latest run directory inside: {dir_a}", file=sys.stderr)
        sys.exit(1)
    if not path_b or not os.path.exists(path_b):
        print(f"Error: Could not find the latest run directory inside: {dir_b}", file=sys.stderr)
        sys.exit(1)
        
    # 5. Establish Comparison Root Directory
    comparison_name = f"{label_a}_vs_{label_b}"
    comp_root = os.path.join(results_dir, "comparisons", comparison_name)
    os.makedirs(comp_root, exist_ok=True)
    
    print("==================================================================")
    print("📊 RUNNING DYNAMIC COMPARISON PIPELINE")
    print(f"   Run A ({label_a}):   {path_a}")
    print(f"   Run B ({label_b}):   {path_b}")
    print(f"   Comparison Root:  {comp_root}")
    print("==================================================================")
    
    # Call compare_ab.sh passing: A_path, B_path, Comp_root, Label_A, Label_B
    compare_cmd = ["/usr/bin/env", "bash", "./compare_ab.sh", path_a, path_b, comp_root, label_a, label_b]
    try:
        subprocess.run(compare_cmd, cwd=setup_dir, check=True)
    except subprocess.CalledProcessError as e:
        print(f"❌ Error: Comparison pipeline failed: {e}", file=sys.stderr)
        sys.exit(1)
        
    print("==================================================================")
    print(f"✅ ALL EXPERIMENTS AND COMPARISONS COMPLETED SUCCESSFULLY!")
    print(f"   Comparison Root:  {comp_root}")
    print(f"   Figures Saved In: {comp_root}/figures/")
    print(f"   Text Table Saved: {comp_root}/compare.log")
    print("==================================================================")

if __name__ == "__main__":
    main()
