#!/usr/bin/env python3
import argparse
import json
import os
import sys
import re
import subprocess
import urllib.request
import urllib.parse
import datetime
import calendar

# Constants for Google Managed Prometheus (GMP)
SCRAPE_INTERVAL = 15
_gmp_token_cache = {"token": None}

def get_gmp_token():
    if _gmp_token_cache["token"] is None:
        token = None
        try:
            token = subprocess.check_output(
                ["gcloud", "auth", "application-default", "print-access-token"],
                stderr=subprocess.DEVNULL,
            ).decode().strip()
        except Exception as e:
            try:
                token = subprocess.check_output(
                    ["gcloud", "auth", "print-access-token"],
                    stderr=subprocess.DEVNULL,
                ).decode().strip()
            except Exception as e2:
                print(f"Warning: Could not get gcloud token (ADC or personal): {e2}", file=sys.stderr)
                print("GMP metric queries will be skipped. Ensure you have run: gcloud auth application-default login", file=sys.stderr)
        _gmp_token_cache["token"] = token or ""
    return _gmp_token_cache["token"]

def gmp_query(project, query, eval_time):
    token = get_gmp_token()
    if not token:
        raise RuntimeError("Failed to obtain gcloud authentication token for GMP query. Ensure you have run: gcloud auth application-default login")
    
    gmp_url = f"https://monitoring.googleapis.com/v1/projects/{project}/location/global/prometheus/api/v1/query"
    params = urllib.parse.urlencode({"query": query, "time": str(int(eval_time))})
    req = urllib.request.Request(
        f"{gmp_url}?{params}",
        headers={"Authorization": f"Bearer {token}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            payload = json.loads(r.read())
        result = payload.get("data", {}).get("result", [])
        if not result:
            return 0.0
        return float(result[0]["value"][1])
    except Exception as e:
        print(f"Error: GMP query failed for metric: {query}. Error: {e}", file=sys.stderr)
        raise

def parse_log_for_timings(results_dir):
    stage_timings = {}
    start_pattern = re.compile(r'^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}).*Stage (\d+) - run started')
    end_pattern = re.compile(r'^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}).*Stage (\d+) - run completed')
    
    log_files = ["harness.log", "stdout.log"]
    log_path = None
    for f in log_files:
        path = os.path.join(results_dir, f)
        if os.path.exists(path):
            log_path = path
            break
            
    if not log_path:
        return None
        
    try:
        with open(log_path, 'r') as file:
            for line in file:
                start_match = start_pattern.search(line)
                if start_match:
                    dt_str, stage_str = start_match.groups()
                    dt = datetime.datetime.strptime(dt_str, "%Y-%m-%d %H:%M:%S")
                    epoch = calendar.timegm(dt.utctimetuple())
                    stage_num = int(stage_str)
                    if stage_num not in stage_timings:
                        stage_timings[stage_num] = {}
                    stage_timings[stage_num]["start"] = epoch
                    
                end_match = end_pattern.search(line)
                if end_match:
                    dt_str, stage_str = end_match.groups()
                    dt = datetime.datetime.strptime(dt_str, "%Y-%m-%d %H:%M:%S")
                    epoch = calendar.timegm(dt.utctimetuple())
                    stage_num = int(stage_str)
                    if stage_num not in stage_timings:
                        stage_timings[stage_num] = {}
                    stage_timings[stage_num]["end"] = epoch
    except Exception:
        return None
                
    return stage_timings

def get_expected_replicas(deployment_name, namespace):
    try:
        output = subprocess.check_output([
            "kubectl", "get", "deployment", deployment_name,
            "-n", namespace,
            "-o", "jsonpath={.spec.replicas}"
        ], stderr=subprocess.DEVNULL).decode().strip()
        return int(output)
    except Exception:
        return None

def main():
    parser = argparse.ArgumentParser(
        description="Validate LLM-D experiment run health by checking for pod preemptions or unavailability."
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
        help="Kubernetes namespace where model servers are deployed."
    )
    parser.add_argument(
        "--deployment",
        default="optimized-baseline-nvidia-gpu-vllm-decode",
        help="Name of the vLLM deployment (default: optimized-baseline-nvidia-gpu-vllm-decode)"
    )

    args = parser.parse_args()
    
    results_dir = args.results_dir.rstrip("/")
    if not os.path.exists(results_dir):
        print(f"Error: Directory '{results_dir}' does not exist.", file=sys.stderr)
        sys.exit(1)
        
    # Parse stage timings
    stage_timings = parse_log_for_timings(results_dir)
    
    if stage_timings:
        stages = sorted(stage_timings.keys())
        first_stage = stages[0]
        last_stage = stages[-1]
        
        start_time = stage_timings[first_stage].get("start")
        end_time = stage_timings[last_stage].get("end")
        if not end_time:
            end_time = stage_timings[last_stage].get("start") + 1800 # fallback
    else:
        # Fallback to folder name
        dir_name = os.path.basename(os.path.normpath(results_dir))
        if re.match(r'^\d{10}$', dir_name):
            start_time = int(dir_name)
            end_time = start_time + 3600 # +1 hour fallback
        else:
            start_time = int(os.path.getmtime(results_dir)) - 3600
            end_time = start_time + 3600

    window = int(end_time - start_time)
    eval_time = end_time + SCRAPE_INTERVAL
    
    print(f"🔍 Validating run health for window: {datetime.datetime.fromtimestamp(start_time)} to {datetime.datetime.fromtimestamp(end_time)} (Duration: {window}s)")
    
    # Queries to GMP (using subqueries with 15s step)
    q_min = f"min_over_time((count(vllm:kv_cache_usage_perc{{namespace=\"{args.namespace}\"}}))[{window}s:15s])"
    q_max = f"max_over_time((count(vllm:kv_cache_usage_perc{{namespace=\"{args.namespace}\"}}))[{window}s:15s])"
    
    print("   Querying GMP for active replica counts...")
    min_replicas = gmp_query(args.project, q_min, eval_time)
    max_replicas = gmp_query(args.project, q_max, eval_time)
    
    if min_replicas is None or max_replicas is None:
        print("❌ Error: Could not retrieve metrics from GMP. Skipping validation.", file=sys.stderr)
        sys.exit(0) # Exit with 0 so we don't block the pipeline if GMP is flaky
        
    print(f"   Active Replicas during run: Min={min_replicas}, Max={max_replicas}")
    
    # Get expected replicas from K8s
    expected_replicas = get_expected_replicas(args.deployment, args.namespace)
    if expected_replicas:
        print(f"   Target Replicas (Deployment Spec): {expected_replicas}")
    else:
        print("   Warning: Could not query expected replicas from K8s deployment spec.")

    # Determine health status
    status = "HEALTHY"
    issues = []
    exit_code = 0
    
    # Check 1: Stability (Preemption check)
    if min_replicas < max_replicas:
        status = "UNSTABLE"
        issues.append(f"Preemption detected! Active replicas dropped from {max_replicas} to {min_replicas} during the run.")
        exit_code = 1 # Unstable (candidate for rerun)
        
    # Check 2: Capacity (Degraded check)
    if expected_replicas and max_replicas < expected_replicas:
        if status == "HEALTHY":
            status = "DEGRADED"
            exit_code = 2 # Degraded but Stable
        else:
            status = "UNSTABLE_AND_DEGRADED"
        issues.append(f"Insufficient capacity! Peak active replicas ({max_replicas}) was less than target ({expected_replicas}) from the start.")

    # Print Report
    print("\n==================================================================")
    print(f"📋 EXPERIMENT VALIDATION REPORT")
    print(f"   Status:          {status}")
    print(f"   Min Replicas:    {min_replicas}")
    print(f"   Max Replicas:    {max_replicas}")
    if expected_replicas:
        print(f"   Target Replicas: {expected_replicas}")
    
    if issues:
        print("\n   ⚠️ Issues Found:")
        for issue in issues:
            print(f"   - {issue}")
    else:
        print("\n   ✅ No capacity or preemption issues detected during the run!")
    print("==================================================================")
    
    # Save report to file
    report = {
        "status": status,
        "min_active_replicas": min_replicas,
        "max_active_replicas": max_replicas,
        "expected_replicas": expected_replicas,
        "issues": issues,
        "timestamp": datetime.datetime.now().isoformat()
    }
    
    report_path = os.path.join(results_dir, "validation_report.json")
    with open(report_path, 'w') as f:
        json.dump(report, f, indent=2)
    print(f"Saved validation report to: {report_path}\n")
    
    sys.exit(exit_code)

if __name__ == "__main__":
    main()
