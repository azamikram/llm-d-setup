#!/usr/bin/env python3
"""
===============================================================================
SCRIPT NAME: generate_plots.py
DESCRIPTION: Plotting orchestrator script that manages and dispatches modular
             plotting scripts and categories for experiment run directories.

CLI USAGE:
  python3 generate_plots.py --run-dir <RUN_DIR> --plots <CATEGORIES_OR_SCRIPTS...>
===============================================================================
"""

import argparse
import os
import sys
import subprocess
import glob
import experiment_common as common

# Category preset map
PLOT_CATEGORIES = {
    "epp": [
        "plot_epp_refresh_interval.py",
        "plot_epp_backend_state_updates.py"
    ],
    "scoring": [
        "plot_epp_routing_scores.py"
    ],
    "latency": [
        "plot_latency_cdf.py",
        "plot_latency_by_qps.py",
        # "plot_request_scatter.py"
    ],
    "throughput": [
        "plot_prefill_throughput_and_inflight.py",
        "plot_token_length_breakdown.py"
    ],
    "timeseries": [
        "plot_metric_timeseries.py",
        "generate_all_timeseries.py"
    ],
    "sweeps": [
        "plot_sweep_results.py",
        "plot_throughput_latency_sweep.py",
        "plot_refresh_interval_cdf_sweep.py"
    ],
    "gc_memory": [
        "plot_gc_timelines.py",
        "plot_gc_pause_cdf.py",
        "plot_gc_sweep_scaling.py"
    ]
}

def resolve_plot_scripts(plot_inputs):
    """Resolves category names or script basenames into a unique list of script filenames."""
    resolved_scripts = []
    
    for item in plot_inputs:
        item_lower = item.lower().strip()
        if item_lower == "all":
            for cat_scripts in PLOT_CATEGORIES.values():
                for s in cat_scripts:
                    if s not in resolved_scripts:
                        resolved_scripts.append(s)
        elif item_lower in PLOT_CATEGORIES:
            for s in PLOT_CATEGORIES[item_lower]:
                if s not in resolved_scripts:
                    resolved_scripts.append(s)
        else:
            # Assume it's a specific script filename or path
            script_name = os.path.basename(item)
            if not script_name.endswith(".py"):
                script_name += ".py"
            if script_name not in resolved_scripts:
                resolved_scripts.append(script_name)
                
    return resolved_scripts

def main():
    parser = argparse.ArgumentParser(
        description="Run experiment pipeline and generate post-run plotting figures."
    )
    parser.add_argument(
        "--run-dir", "-r",
        required=True,
        help="Path to the experiment run output directory"
    )
    parser.add_argument(
        "--plots", "-p",
        nargs="+",
        default=["all"],
        help="List of plotting categories (epp, scoring, latency, throughput, timeseries, sweeps, all) or script filenames."
    )
    parser.add_argument(
        "--output-dir", "-o",
        default=None,
        help="Optional custom output directory for generated plots."
    )
    
    parser.add_argument(
        "--project", "-p-proj",
        default=None,
        help="Optional GCP project name for Prometheus metrics."
    )
    parser.add_argument(
        "--namespace", "-n",
        default=None,
        help="Optional Kubernetes namespace for metrics filtering."
    )
    
    args, unknown_args = parser.parse_known_args()
    run_dir = os.path.abspath(args.run_dir)
    plotting_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "scripts", "plotting")
    
    if not os.path.exists(run_dir):
        print(f"⚠️ Warning: Target run directory does not exist: {run_dir}", file=sys.stderr)
    else:
        # Check if run_dir is a parent usecase directory containing timestamp folders
        has_direct_logs = any(os.path.exists(os.path.join(run_dir, f)) for f in ["per_request_lifecycle_metrics.json", "epp.log", "harness.log", "extract_poisson.csv"])
        if not has_direct_logs:
            latest_run = common.get_latest_run_dir(run_dir)
            if latest_run:
                print(f"ℹ️ Auto-resolved usecase parent directory to latest run: {latest_run}")
                run_dir = latest_run
        
    scripts_to_run = resolve_plot_scripts(args.plots)
    print(f"📊 Pipeline Plotting Execution Plan ({len(scripts_to_run)} plotters):")
    for s in scripts_to_run:
        print(f"  • {s}")
    print("=" * 70)
    
    SCRIPT_TO_CATEGORY = {}
    for cat, scripts in PLOT_CATEGORIES.items():
        for s in scripts:
            SCRIPT_TO_CATEGORY[s] = cat

    failed_plots = []
    for script_name in scripts_to_run:
        script_path = os.path.join(plotting_dir, script_name)
        if not os.path.exists(script_path):
            print(f"❌ Error: Plotting script not found: {script_path}", file=sys.stderr)
            failed_plots.append(script_name)
            continue
            
        category = SCRIPT_TO_CATEGORY.get(script_name, "general")
        cat_output_dir = args.output_dir if args.output_dir else os.path.join(run_dir, "plots", category)
        os.makedirs(cat_output_dir, exist_ok=True)

        print(f"\n▶ Executing: {script_name} (Category: {category} -> {cat_output_dir})...")
        
        # Handle sweep scripts expecting --sweep-dir
        if "sweep" in script_name:
            cmd = [sys.executable, script_path, "--sweep-dir", run_dir]
            if not args.output_dir:
                cmd.extend(["--output-dir", cat_output_dir])
        else:
            cmd = [sys.executable, script_path, run_dir]
            cmd.extend(["--output-dir", cat_output_dir])
            
        if args.project:
            cmd.extend(["--project", args.project])
        if args.namespace:
            cmd.extend(["--namespace", args.namespace])
            
        try:
            res = subprocess.run(cmd, check=False)
            if res.returncode == 0:
                print(f"  ✅ Finished {script_name}")
            else:
                print(f"  ⚠️ Warning: {script_name} exited with status code {res.returncode}", file=sys.stderr)
                failed_plots.append(script_name)
        except Exception as e:
            print(f"  ❌ Error executing {script_name}: {e}", file=sys.stderr)
            failed_plots.append(script_name)
            
    print("\n" + "=" * 70)
    if failed_plots:
        print(f"⚠️ Pipeline finished with {len(failed_plots)} warnings/failures: {', '.join(failed_plots)}")
    else:
        print("✅ Pipeline execution complete. All specified plots generated successfully.")

if __name__ == "__main__":
    main()
