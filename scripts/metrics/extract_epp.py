#!/usr/bin/env python3
import argparse
import json
import os
import sys
import csv
import glob
import re
import subprocess
import urllib.request
import urllib.parse
import urllib.error
import time
import datetime
import calendar

# Constants for Google Managed Prometheus (GMP)
SCRAPE_INTERVAL = 15
SCRAPE_BUFFER = 2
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
    
    max_retries = 5
    backoff = 2
    
    for attempt in range(max_retries):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                payload = json.loads(r.read())
            result = payload.get("data", {}).get("result", [])
            if not result:
                return 0.0
            return float(result[0]["value"][1])
        except urllib.error.HTTPError as e:
            if e.code == 429:
                if attempt < max_retries - 1:
                    sleep_time = backoff ** attempt
                    print(f"Warning: GMP query rate limited (429). Retrying in {sleep_time}s...", file=sys.stderr)
                    time.sleep(sleep_time)
                    continue
            print(f"Error: GMP query failed for metric: {query}. HTTP Error: {e.code} {e.reason}", file=sys.stderr)
            raise
        except Exception as e:
            print(f"Error: GMP query failed for metric: {query}. Error: {e}", file=sys.stderr)
            raise

def get_eval_window(run_start, cumulative_offset, duration):
    stage_start = run_start + int(cumulative_offset)
    stage_end = stage_start + int(duration)
    eval_time = stage_end + SCRAPE_INTERVAL + SCRAPE_BUFFER
    window = eval_time - stage_start
    return int(eval_time), int(window)

def parse_stdout_log(results_dir, is_gcs=False):
    stage_timings = {}
    start_pattern = re.compile(r'^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}).*Stage (\d+) - run started')
    end_pattern = re.compile(r'^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}).*Stage (\d+) - run completed')
    
    try:
        lines_iterator = None
        proc = None
        if is_gcs:
            log_url = f"{results_dir}/stdout.log"
            try:
                subprocess.check_call(["gsutil", "ls", log_url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                proc = subprocess.Popen(["gsutil", "cat", log_url], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
                lines_iterator = proc.stdout
            except subprocess.CalledProcessError:
                log_url = f"{results_dir}/harness.log"
                try:
                    subprocess.check_call(["gsutil", "ls", log_url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    proc = subprocess.Popen(["gsutil", "cat", log_url], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
                    lines_iterator = proc.stdout
                except subprocess.CalledProcessError:
                    return None
        else:
            log_path = os.path.join(results_dir, "stdout.log")
            if not os.path.exists(log_path):
                log_path = os.path.join(results_dir, "harness.log")
                if not os.path.exists(log_path):
                    return None
            lines_iterator = open(log_path, 'r')

        if lines_iterator:
            for line in lines_iterator:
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
            
            if not is_gcs:
                lines_iterator.close()
            else:
                proc.wait()
    except Exception as e:
        print(f"Warning: Failed to parse stdout.log: {e}", file=sys.stderr)
        return None
                
    return stage_timings

def extract_metrics(results_dir, project=None, start_time=None, namespace="sample-ns"):
    is_gcs = results_dir.startswith("gs://")
    
    # Determine run start timestamp
    if start_time:
        run_start = start_time
        print(f"Using manually supplied run start timestamp: {run_start}")
    else:
        # Parse run start timestamp from directory name
        dir_name = os.path.basename(os.path.normpath(results_dir))
        match = re.search(r'inference-perf_(\d{10})_', dir_name)
        if match:
            run_start = int(match.group(1))
            print(f"Detected run start timestamp from folder (inference-perf_*): {run_start}")
        elif re.match(r'^\d{10}$', dir_name):
            run_start = int(dir_name)
            print(f"Detected run start timestamp from folder (pure timestamp): {run_start}")
        else:
            # Try to find any 10-digit timestamp in the full results path (e.g. results/.../metric_refresh_1780531601/interval_200)
            match_any = re.search(r'(?:^|[^0-9])(1[78][0-9]{8})(?:$|[^0-9])', os.path.abspath(results_dir))
            if match_any:
                run_start = int(match_any.group(1))
                print(f"Detected run start timestamp from results path: {run_start}")
            elif is_gcs:
                match_gcs = re.search(r'_(\d{10})_', results_dir)
                if match_gcs:
                    run_start = int(match_gcs.group(1))
                    print(f"Detected run start timestamp from GCS path: {run_start}")
                else:
                    import time
                    run_start = int(time.time()) - 3600  # fallback to 1 hour ago
                    print(f"Warning: Using fallback start timestamp (1 hour ago): {run_start}")
            else:
                run_start = int(os.path.getmtime(results_dir))
                print(f"Warning: Using folder modification time as fallback run start: {run_start}")

    # Parse stdout.log for exact stage timings
    stage_timings = parse_stdout_log(results_dir, is_gcs)
    if stage_timings:
        print("Successfully parsed exact stage timings from stdout.log")

    # Discover stage lifecycle metrics files
    if is_gcs:
        try:
            listing = subprocess.check_output(
                ["gsutil", "ls", f"{results_dir}/stage_*_lifecycle_metrics.json"],
                stderr=subprocess.DEVNULL
            ).decode().splitlines()
            files = [f.strip() for f in listing if f.strip()]
        except subprocess.CalledProcessError:
            print(f"Error: No stage_*_lifecycle_metrics.json files found in GCS path '{results_dir}'", file=sys.stderr)
            sys.exit(1)
    else:
        files = glob.glob(os.path.join(results_dir, "stage_*_lifecycle_metrics.json"))
        if not files:
            print(f"Error: No stage_*_lifecycle_metrics.json files found in '{results_dir}'", file=sys.stderr)
            sys.exit(1)
        
    # Sort them by stage number
    files.sort(key=lambda x: int(os.path.basename(x).split("_")[1]))
    
    stages = []
    cumulative_offset = 0
    
    if project:
        print(f"Initializing GMP client for GCP project: {project}...")
        get_gmp_token()

    for f in files:
        stage_num = int(os.path.basename(f).split("_")[1])
        
        if is_gcs:
            try:
                content = subprocess.check_output(["gsutil", "cat", f], stderr=subprocess.DEVNULL)
                data = json.loads(content)
            except Exception as e:
                print(f"Error reading file from GCS '{f}': {e}", file=sys.stderr)
                continue
        else:
            with open(f, 'r') as file:
                data = json.load(file)
        
        load_summary = data.get("load_summary", {})
        duration = load_summary.get("send_duration", 0.0)
        
        # Core Client-side Metrics for context
        stage_data = {
            "Stage": stage_num,
            "Target QPS": load_summary.get("requested_rate", 0.0),
            "Achieved QPS": load_summary.get("achieved_rate", 0.0),
            "Duration (s)": duration,
        }
        
        eval_time, window = 0, 0
        use_gmp = False
        if project:
            if stage_timings and stage_num in stage_timings and "start" in stage_timings[stage_num] and "end" in stage_timings[stage_num]:
                eval_time = stage_timings[stage_num]["end"] + SCRAPE_INTERVAL + SCRAPE_BUFFER
                window = eval_time - stage_timings[stage_num]["start"]
                use_gmp = True
            elif duration > 0:
                eval_time, window = get_eval_window(run_start, cumulative_offset, duration)
                use_gmp = True

        if use_gmp:
            
            # PromQL Queries for EPP
            # 1. EPP Requests & Errors
            q_epp_req = f"sum(increase(inference_objective_request_total{{namespace=\"{namespace}\"}}[{window}s]))"
            q_epp_err = f"sum(increase(inference_objective_request_error_total{{namespace=\"{namespace}\"}}[{window}s]))"
            
            # 2. EPP Scheduling Attempts (Success / Failure)
            q_sched_success = f"sum(increase(inference_extension_scheduler_attempts_total{{status=\"success\",namespace=\"{namespace}\"}}[{window}s]))"
            q_sched_fail = f"sum(increase(inference_extension_scheduler_attempts_total{{status=\"failure\",namespace=\"{namespace}\"}}[{window}s]))"
            
            # 3. EPP Scheduling Latency (p50 / p90)
            q_sched_p50 = f"histogram_quantile(0.50, sum(rate(inference_extension_scheduler_e2e_duration_seconds_bucket{{namespace=\"{namespace}\"}}[{window}s])) by (le))"
            q_sched_p90 = f"histogram_quantile(0.90, sum(rate(inference_extension_scheduler_e2e_duration_seconds_bucket{{namespace=\"{namespace}\"}}[{window}s])) by (le))"
            
            # 4. EPP Prefix Cache Hit Ratio
            q_prefix_hit = (
                f"sum(increase(inference_extension_prefix_indexer_hit_ratio_sum{{namespace=\"{namespace}\"}}[{window}s])) "
                f"/ (sum(increase(inference_extension_prefix_indexer_hit_ratio_count{{namespace=\"{namespace}\"}}[{window}s])) > 0)"
            )
            
            # 5. EPP Pool Metrics (Average KV Cache & Queue Size seen by EPP)
            q_epp_kv = f"avg(avg_over_time(inference_pool_average_kv_cache_utilization{{namespace=\"{namespace}\"}}[{window}s])) * 100"
            q_epp_queue = f"avg(avg_over_time(inference_pool_average_queue_size{{namespace=\"{namespace}\"}}[{window}s]))"
            q_epp_cpu = f"sum(rate(container_cpu_usage_seconds_total{{namespace=\"{namespace}\", container=\"epp\"}}[{window}s])) * 1000"
            q_epp_envoy_cpu = f"sum(rate(container_cpu_usage_seconds_total{{namespace=\"{namespace}\", container=\"envoy-sidecar\", pod=~\".*-epp-.*\"}}[{window}s])) * 1000"

            # Querying GMP...
            stage_data["EPP Req Total"] = gmp_query(project, q_epp_req, eval_time)
            stage_data["EPP Err Total"] = gmp_query(project, q_epp_err, eval_time)
            stage_data["Sched Success"] = gmp_query(project, q_sched_success, eval_time)
            stage_data["Sched Failure"] = gmp_query(project, q_sched_fail, eval_time)
            stage_data["Sched Latency p50 (ms)"] = gmp_query(project, q_sched_p50, eval_time) * 1000
            stage_data["Sched Latency p90 (ms)"] = gmp_query(project, q_sched_p90, eval_time) * 1000
            stage_data["Prefix Cache Hit Rate (%)"] = gmp_query(project, q_prefix_hit, eval_time) * 100
            stage_data["EPP Pool KV Cache Mean (%)"] = gmp_query(project, q_epp_kv, eval_time)
            stage_data["EPP Pool Avg Queue Size"] = gmp_query(project, q_epp_queue, eval_time)
            stage_data["EPP CPU (mcores)"] = gmp_query(project, q_epp_cpu, eval_time)
            stage_data["EPP Envoy CPU (mcores)"] = gmp_query(project, q_epp_envoy_cpu, eval_time)
        else:
            # Fill placeholders if GMP is not used
            stage_data["EPP Req Total"] = 0.0
            stage_data["EPP Err Total"] = 0.0
            stage_data["Sched Success"] = 0.0
            stage_data["Sched Failure"] = 0.0
            stage_data["Sched Latency p50 (ms)"] = 0.0
            stage_data["Sched Latency p90 (ms)"] = 0.0
            stage_data["Prefix Cache Hit Rate (%)"] = 0.0
            stage_data["EPP Pool KV Cache Mean (%)"] = 0.0
            stage_data["EPP Pool Avg Queue Size"] = 0.0
            stage_data["EPP CPU (mcores)"] = 0.0
            stage_data["EPP Envoy CPU (mcores)"] = 0.0

        stages.append(stage_data)
        cumulative_offset += duration
        
    return stages

def save_csv(stages, csv_path):
    if not stages:
        return
    headers = list(stages[0].keys())
    with open(csv_path, 'w', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=headers)
        writer.writeheader()
        writer.writerows(stages)

def print_console_table(stages):
    stages_ladder = [s for s in stages if s["Stage"] > 0]
    if not stages_ladder:
        return
    
    headers = [
        "Stage", "Target QPS", "EPP Req", "EPP Err",
        "Sched Success", "Sched Fail", "Sched p50 (ms)", "Sched p90 (ms)",
        "Prefix Hit%", "EPP KV Mean%", "EPP Queue", "EPP CPU", "EPP Envoy CPU"
    ]
    
    widths = {h: len(h) for h in headers}
    for s in stages_ladder:
        widths["Stage"] = max(widths["Stage"], len(str(s["Stage"])))
        widths["Target QPS"] = max(widths["Target QPS"], len(f"{s['Target QPS']:.1f}"))
        widths["EPP Req"] = max(widths["EPP Req"], len(f"{s['EPP Req Total']:.0f}"))
        widths["EPP Err"] = max(widths["EPP Err"], len(f"{s['EPP Err Total']:.0f}"))
        widths["Sched Success"] = max(widths["Sched Success"], len(f"{s['Sched Success']:.0f}"))
        widths["Sched Fail"] = max(widths["Sched Fail"], len(f"{s['Sched Failure']:.0f}"))
        widths["Sched p50 (ms)"] = max(widths["Sched p50 (ms)"], len(f"{s['Sched Latency p50 (ms)']:.1f}ms"))
        widths["Sched p90 (ms)"] = max(widths["Sched p90 (ms)"], len(f"{s['Sched Latency p90 (ms)']:.1f}ms"))
        widths["Prefix Hit%"] = max(widths["Prefix Hit%"], len(f"{s['Prefix Cache Hit Rate (%)']:.1f}%"))
        widths["EPP KV Mean%"] = max(widths["EPP KV Mean%"], len(f"{s['EPP Pool KV Cache Mean (%)']:.1f}%"))
        widths["EPP Queue"] = max(widths["EPP Queue"], len(f"{s['EPP Pool Avg Queue Size']:.1f}"))
        widths["EPP CPU"] = max(widths["EPP CPU"], len(f"{s['EPP CPU (mcores)']:.0f}m"))
        widths["EPP Envoy CPU"] = max(widths["EPP Envoy CPU"], len(f"{s['EPP Envoy CPU (mcores)']:.0f}m"))

    header_row = " | ".join(f"{h:<{widths[h]}}" for h in headers)
    separator_row = "-+-".join("-" * widths[h] for h in headers)
    print("\n### Summary of EPP Telemetry Metrics (Stages 1-16)\n")
    print(header_row)
    print(separator_row)
    
    for s in stages_ladder:
        row = [
            f"{s['Stage']:<{widths['Stage']}}",
            f"{s['Target QPS']:<{widths['Target QPS']}.1f}",
            f"{s['EPP Req Total']:<{widths['EPP Req']}.0f}",
            f"{s['EPP Err Total']:<{widths['EPP Err']}.0f}",
            f"{s['Sched Success']:<{widths['Sched Success']}.0f}",
            f"{s['Sched Failure']:<{widths['Sched Fail']}.0f}",
            f"{s['Sched Latency p50 (ms)']:<{widths['Sched p50 (ms)']}.1f}ms",
            f"{s['Sched Latency p90 (ms)']:<{widths['Sched p90 (ms)']}.1f}ms",
            f"{s['Prefix Cache Hit Rate (%)']:<{widths['Prefix Hit%']}.1f}%",
            f"{s['EPP Pool KV Cache Mean (%)']:<{widths['EPP KV Mean%']}.1f}%",
            f"{s['EPP Pool Avg Queue Size']:<{widths['EPP Queue']}.1f}",
            f"{s['EPP CPU (mcores)']:<{widths['EPP CPU']}.0f}m",
            f"{s['EPP Envoy CPU (mcores)']:<{widths['EPP Envoy CPU']}.0f}m"
        ]
        print(" | ".join(row))

def main():
    parser = argparse.ArgumentParser(
        description="Extract EPP (Endpoint Picker) metrics from GKE Prometheus for a given run."
    )
    parser.add_argument(
        "results_dir",
        help="Path to the local results directory or GCS bucket path (gs://...)"
    )
    parser.add_argument(
        "--project",
        required=True,
        help="GCP Project ID where GKE cluster is running (required for Prometheus queries)."
    )
    parser.add_argument(
        "--namespace",
        default="sample-ns",
        help="Kubernetes namespace where EPP is deployed (default: sample-ns)."
    )
    parser.add_argument(
        "--start-time",
        type=int,
        help="Optional 10-digit epoch timestamp to override the detected run start time."
    )
    
    args = parser.parse_args()
    results_dir = args.results_dir.rstrip("/")
    is_gcs = results_dir.startswith("gs://")
    if not is_gcs and not os.path.exists(results_dir):
        print(f"Error: Local directory '{results_dir}' does not exist.", file=sys.stderr)
        sys.exit(1)
        
    print(f"Extracting EPP metrics for experiment: {results_dir} (namespace: {args.namespace})")
    stages = extract_metrics(results_dir, args.project, args.start_time, args.namespace)
    
    # Print Text Table
    print_console_table(stages)
    
    # Determine local output folder for CSV
    output_dir = "." if is_gcs else results_dir
    
    # Save CSV
    csv_path = os.path.join(output_dir, "extracted_epp_metrics.csv")
    save_csv(stages, csv_path)
    print(f"\nSaved EPP CSV report to: {csv_path}")

if __name__ == "__main__":
    main()
