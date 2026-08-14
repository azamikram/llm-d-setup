#!/usr/bin/env python3
import argparse
import os
import sys
import subprocess
import re
import glob
import yaml

def load_project_env(setup_dir):
    """Loads project environment variables from configs/project.env."""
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
    """Finds the latest run directory (10-digit timestamp) in a usecase folder."""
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

def to_camel_case(name):
    """Converts snake_case or kebab-case to CamelCase."""
    words = re.split(r'[^a-zA-Z0-9]', name)
    return "".join(word.capitalize() for word in words if word)

def run_benchmark(
    usecase_name,
    workload_config,
    namespace,
    release,
    version,
    output_dir,
    setup_dir,
    experiment_id,
    project=None,
    capture_epp_logs=False,
    capture_gc_telemetry=False,
    dry_run=False,
    base_config=None
):
    """Runs a single EPP benchmark usecase and automatically generates diagnostics."""
    run_env = os.environ.copy()
    run_env["EXPERIMENT_ID"] = experiment_id
    
    # Construct the run_usecase.sh command
    cmd = [
        "/usr/bin/env", "bash", "scripts/run_usecase.sh",
        "-u", usecase_name,
        "-w", workload_config,
        "-n", namespace,
        "-r", release,
        "-v", version,
        "-o", output_dir
    ]
    if base_config:
        cmd += ["-b", base_config]
    if project:
        cmd += ["-p", project]
    if capture_epp_logs:
        cmd += ["-l"]
    if capture_gc_telemetry:
        cmd += ["-g"]
        
    if dry_run:
        print(f"   [DRY-RUN] Would execute with EXPERIMENT_ID={experiment_id}: {' '.join(cmd)}")
        return True
        
    print(f"   Executing: {' '.join(cmd)}")
    try:
        subprocess.run(cmd, cwd=setup_dir, check=True, env=run_env)
    except subprocess.CalledProcessError as e:
        print(f"❌ Error: Benchmark run failed: {e}", file=sys.stderr)
        return False
        
    if not os.path.exists(output_dir):
        print(f"❌ Error: Expected output directory does not exist: {output_dir}", file=sys.stderr)
        return False
        
    # 1. Run scorer plotting script on the resultant directory if EPP logs were captured
    epp_analysis_path = os.path.join(output_dir, "routing_analysis.json")
    if os.path.exists(epp_analysis_path):
        print(f"   Generating EPP scorer timeseries plots and stats...")
        plot_cmd = ["python3", "scripts/plotting/plot_scorers_split.py", output_dir]
        try:
            subprocess.run(plot_cmd, cwd=setup_dir, check=True)
        except subprocess.CalledProcessError as e:
            print(f"   ⚠️ Warning: Failed to generate scorer plots: {e}", file=sys.stderr)
    else:
        print(f"   Skipping scorer split plots (routing_analysis.json not found).")
        
    # 2. Generate Time Series Plots if GCP project is supplied for Prometheus
    if project:
        print(f"   Generating Prometheus time-series plots...")
        ts_cmd = [
            "python3", "scripts/plotting/generate_all_timeseries.py",
            output_dir,
            "--project", project,
            "--namespace", namespace
        ]
        try:
            subprocess.run(ts_cmd, cwd=setup_dir, check=True)
        except subprocess.CalledProcessError as e:
            print(f"   ⚠️ Warning: Failed to generate time-series plots: {e}", file=sys.stderr)
            
    return True

def add_common_arguments(parser, project_env):
    """Adds common GKE and GCP arguments to the argparse.Parser object."""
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
        "--capture-epp-logs",
        action="store_true",
        help="Capture EPP logs during the run (default: false)."
    )
    parser.add_argument(
        "--capture-gc-telemetry",
        action="store_true",
        help="Capture 1Hz EPP Go runtime GC & heap telemetry (default: false)."
    )


def load_weights_from_epp_config(run_directory):
    """Loads EPP plugin weights from epp-conf.yaml. Exits on error."""
    epp_conf_path = os.path.join(run_directory, "epp-conf.yaml")
    if not os.path.exists(epp_conf_path):
        print(f"Error: Required EPP configuration file not found at {epp_conf_path}", file=sys.stderr)
        sys.exit(1)
        
    try:
        with open(epp_conf_path, 'r') as f:
            epp_conf = yaml.safe_load(f)
        
        inf_ext = epp_conf.get("inferenceExtension", {})
        custom_config = inf_ext.get("pluginsCustomConfig", {})
        if not custom_config:
            print(f"Error: pluginsCustomConfig not found in {epp_conf_path}", file=sys.stderr)
            sys.exit(1)
            
        # Get the first config file (typically optimized-baseline-plugins.yaml)
        config_filename = list(custom_config.keys())[0]
        config_str = custom_config[config_filename]
        
        # Parse the nested YAML string
        picker_config = yaml.safe_load(config_str)
        
        profiles = picker_config.get("schedulingProfiles", [])
        if not profiles:
            print(f"Error: No schedulingProfiles found in EPP plugin config in {epp_conf_path}", file=sys.stderr)
            sys.exit(1)
            
        profile = profiles[0]
        plugins = profile.get("plugins", [])
        
        weights = {}
        for p in plugins:
            ref = p.get("pluginRef")
            weight = p.get("weight")
            if ref:
                weights[ref] = float(weight) if weight is not None else 1.0
                
        if weights:
            print(f"Loaded weights from EPP config: {weights}")
            return weights
        else:
            print(f"Error: No weights could be parsed from EPP config in {epp_conf_path}", file=sys.stderr)
            sys.exit(1)
            
    except Exception as e:
        print(f"Error: Failed to parse EPP config: {e}", file=sys.stderr)
        sys.exit(1)
