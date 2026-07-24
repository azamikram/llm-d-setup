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

# Attempt to import matplotlib for plotting (make it optional)
try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    HAS_MATPLOTLIB = True
except ImportError:
    HAS_MATPLOTLIB = False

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
        
        load_summary = data.get("load_summary") or {}
        successes = data.get("successes") or {}
        failures = data.get("failures") or {}
        
        dispatched = load_summary.get("count", 0) or 0
        fail_count = failures.get("count", 0) or 0
        success_rate = ((dispatched - fail_count) / dispatched * 100) if dispatched > 0 else 0.0
        
        lat = successes.get("latency") or {}
        req_lat = lat.get("request_latency") or {}
        ttft = lat.get("time_to_first_token") or {}
        tpot = lat.get("time_per_output_token") or {}
        throughput = successes.get("throughput") or {}
        prompt_len = successes.get("prompt_len") or {}
        output_len = successes.get("output_len") or {}
        
        duration = load_summary.get("send_duration", 0.0)
        
        # Core Client-side Metrics
        stage_data = {
            "Stage": stage_num,
            "Target QPS": load_summary.get("requested_rate", 0.0),
            "Achieved QPS": load_summary.get("achieved_rate", 0.0),
            "Success Rate (%)": success_rate,
            "TTFT p50 (s)": ttft.get("median", 0.0),
            "TTFT p90 (s)": ttft.get("p90", 0.0),
            "TTFT p95 (s)": ttft.get("p95", 0.0),
            "TTFT p99 (s)": ttft.get("p99", 0.0),
            "TPOT p50 (ms)": tpot.get("median", 0.0) * 1000,
            "TPOT p90 (ms)": tpot.get("p90", 0.0) * 1000,
            "TPOT p95 (ms)": tpot.get("p95", 0.0) * 1000,
            "TPOT p99 (ms)": tpot.get("p99", 0.0) * 1000,
            "E2E p50 (s)": req_lat.get("median", 0.0),
            "E2E p90 (s)": req_lat.get("p90", 0.0),
            "E2E p95 (s)": req_lat.get("p95", 0.0),
            "E2E p99 (s)": req_lat.get("p99", 0.0),
            "Input t/s": throughput.get("input_tokens_per_sec", 0.0),
            "Output t/s": throughput.get("output_tokens_per_sec", 0.0),
            "Total t/s": throughput.get("total_tokens_per_sec", throughput.get("input_tokens_per_sec", 0.0) + throughput.get("output_tokens_per_sec", 0.0)),
            "Prompt Len p50": prompt_len.get("median", 0.0),
            "Prompt Len p90": prompt_len.get("p90", 0.0),
            "Output Len p50": output_len.get("median", 0.0),
            "Output Len p90": output_len.get("p90", 0.0)
        }
        
        # Query Server-side Metrics from GMP if project ID is supplied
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
            # Queries (filtering specifically by namespace)
            q_kv = f"avg(avg_over_time(vllm:kv_cache_usage_perc{{namespace=\"{namespace}\"}}[{window}s])) * 100"
            q_kv_p90 = f"max(max_over_time(vllm:kv_cache_usage_perc{{namespace=\"{namespace}\"}}[{window}s])) * 100"
            q_prefix = (
                f"100 * sum(increase(vllm:prefix_cache_hits_total{{namespace=\"{namespace}\"}}[{window}s])) "
                f"/ (sum(increase(vllm:prefix_cache_queries_total{{namespace=\"{namespace}\"}}[{window}s])) > 0)"
            )
            q_queue = f"sum(max_over_time(vllm:num_requests_waiting{{namespace=\"{namespace}\"}}[{window}s]))"
            q_inflight = f"sum(avg_over_time(vllm:num_requests_running{{namespace=\"{namespace}\"}}[{window}s]))"
            q_vllm_cpu = f"avg(sum(rate(container_cpu_usage_seconds_total{{namespace=\"{namespace}\", container=\"modelserver\"}}[{window}s])) by (pod)) * 1000"
            
            # Querying...
            stage_data["KV Cache Mean (%)"] = gmp_query(project, q_kv, eval_time)
            stage_data["KV Cache Peak (%)"] = gmp_query(project, q_kv_p90, eval_time)
            stage_data["Prefix Hit Rate (%)"] = gmp_query(project, q_prefix, eval_time)
            stage_data["Backend Queue Size"] = gmp_query(project, q_queue, eval_time)
            stage_data["Backend Concurrent"] = gmp_query(project, q_inflight, eval_time)
            stage_data["vLLM CPU (mcores)"] = gmp_query(project, q_vllm_cpu, eval_time)
        else:
            # Fill placeholders
            stage_data["KV Cache Mean (%)"] = 0.0
            stage_data["KV Cache Peak (%)"] = 0.0
            stage_data["Prefix Hit Rate (%)"] = 0.0
            stage_data["Backend Queue Size"] = 0.0
            stage_data["Backend Concurrent"] = 0.0
            stage_data["vLLM CPU (mcores)"] = 0.0

        stages.append(stage_data)
        # Accumulate elapsed run duration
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

def print_console_table(stages, has_gmp):
    stages_ladder = [s for s in stages if s["Stage"] > 0]
    if not stages_ladder:
        return
    
    headers = [
        "Stage", "Target QPS", "Achieved QPS", "Success%",
        "TTFT p50", "TTFT p90", "TPOT p50", "TPOT p90",
        "E2E p50", "E2E p90"
    ]
    
    if has_gmp:
        headers += ["KV Mean%", "KV Peak%", "Prefix Hit%", "vLLM CPU"]
    else:
        headers += ["Output t/s", "Input t/s"]
    
    widths = {h: len(h) for h in headers}
    for s in stages_ladder:
        widths["Stage"] = max(widths["Stage"], len(str(s["Stage"])))
        widths["Target QPS"] = max(widths["Target QPS"], len(f"{s['Target QPS']:.1f}"))
        widths["Achieved QPS"] = max(widths["Achieved QPS"], len(f"{s['Achieved QPS']:.1f}"))
        widths["Success%"] = max(widths["Success%"], len(f"{s['Success Rate (%)']:.1f}"))
        widths["TTFT p50"] = max(widths["TTFT p50"], len(f"{s['TTFT p50 (s)']:.2f}s"))
        widths["TTFT p90"] = max(widths["TTFT p90"], len(f"{s['TTFT p90 (s)']:.2f}s"))
        widths["TPOT p50"] = max(widths["TPOT p50"], len(f"{s['TPOT p50 (ms)']:.1f}ms"))
        widths["TPOT p90"] = max(widths["TPOT p90"], len(f"{s['TPOT p90 (ms)']:.1f}ms"))
        widths["E2E p50"] = max(widths["E2E p50"], len(f"{s['E2E p50 (s)']:.1f}s"))
        widths["E2E p90"] = max(widths["E2E p90"], len(f"{s['E2E p90 (s)']:.1f}s"))
        if has_gmp:
            widths["KV Mean%"] = max(widths["KV Mean%"], len(f"{s['KV Cache Mean (%)']:.1f}%"))
            widths["KV Peak%"] = max(widths["KV Peak%"], len(f"{s['KV Cache Peak (%)']:.1f}%"))
            widths["Prefix Hit%"] = max(widths["Prefix Hit%"], len(f"{s['Prefix Hit Rate (%)']:.1f}%"))
            widths["vLLM CPU"] = max(widths["vLLM CPU"], len(f"{s['vLLM CPU (mcores)']:.0f}m"))
        else:
            widths["Output t/s"] = max(widths["Output t/s"], len(f"{s['Output t/s']:.0f}"))
            widths["Input t/s"] = max(widths["Input t/s"], len(f"{s['Input t/s']:.0f}"))

    header_row = " | ".join(f"{h:<{widths[h]}}" for h in headers)
    separator_row = "-+-".join("-" * widths[h] for h in headers)
    print("\n### Summary of Poisson Load Ladder Metrics (Stages 1-16)\n")
    print(header_row)
    print(separator_row)
    
    for s in stages_ladder:
        row = [
            f"{s['Stage']:<{widths['Stage']}}",
            f"{s['Target QPS']:<{widths['Target QPS']}.1f}",
            f"{s['Achieved QPS']:<{widths['Achieved QPS']}.1f}",
            f"{s['Success Rate (%)']:<{widths['Success%']}.1f}%",
            f"{s['TTFT p50 (s)']:<{widths['TTFT p50']}.2f}s",
            f"{s['TTFT p90 (s)']:<{widths['TTFT p90']}.2f}s",
            f"{s['TPOT p50 (ms)']:<{widths['TPOT p50']}.1f}ms",
            f"{s['TPOT p90 (ms)']:<{widths['TPOT p90']}.1f}ms",
            f"{s['E2E p50 (s)']:<{widths['E2E p50']}.1f}s",
            f"{s['E2E p90 (s)']:<{widths['E2E p90']}.1f}s"
        ]
        if has_gmp:
            row += [
                f"{s['KV Cache Mean (%)']:<{widths['KV Mean%']}.1f}%",
                f"{s['KV Cache Peak (%)']:<{widths['KV Peak%']}.1f}%",
                f"{s['Prefix Hit Rate (%)']:<{widths['Prefix Hit%']}.1f}%",
                f"{s['vLLM CPU (mcores)']:<{widths['vLLM CPU']}.0f}m"
            ]
        else:
            row += [
                f"{s['Output t/s']:<{widths['Output t/s']}.0f}",
                f"{s['Input t/s']:<{widths['Input t/s']}.0f}"
            ]
        print(" | ".join(row))

def plot_metrics(stages, output_dir, has_gmp):
    if not HAS_MATPLOTLIB:
        print("\nWarning: 'matplotlib' is not installed. Skipping comparative plot generation.", file=sys.stderr)
        return

    stages_ladder = [s for s in stages if s["Stage"] > 0]
    x = [s["Target QPS"] for s in stages_ladder]
    
    # Figure 1: Throughput vs QPS (1x3 subplots)
    fig, axes = plt.subplots(1, 3, figsize=(18, 5))
    fig.suptitle("Throughput vs Target QPS", fontsize=16)
    
    # Subplot 1: Input Token Rate
    axes[0].plot(x, [s["Input t/s"] for s in stages_ladder], "o-", color="blue")
    axes[0].set_title("Input Token Rate")
    axes[0].set_xlabel("Target QPS")
    axes[0].set_ylabel("Tokens per Second")
    axes[0].grid(True, alpha=0.3)
    
    # Subplot 2: Output Token Rate
    axes[1].plot(x, [s["Output t/s"] for s in stages_ladder], "x-", color="green")
    axes[1].set_title("Output Token Rate")
    axes[1].set_xlabel("Target QPS")
    axes[1].set_ylabel("Tokens per Second")
    axes[1].grid(True, alpha=0.3)
    
    # Subplot 3: Total Token Rate
    axes[2].plot(x, [s["Total t/s"] for s in stages_ladder], "s-", color="red")
    axes[2].set_title("Total Token Rate")
    axes[2].set_xlabel("Target QPS")
    axes[2].set_ylabel("Tokens per Second")
    axes[2].grid(True, alpha=0.3)
    
    plt.tight_layout()
    throughput_plot_path = os.path.join(output_dir, "throughput_vs_qps.png")
    plt.savefig(throughput_plot_path, dpi=150, bbox_inches="tight")
    plt.close()
    print(f"Saved throughput plot to: {throughput_plot_path}")

    # Figure 2: Latency vs QPS (1x3 subplots)
    fig, axes = plt.subplots(1, 3, figsize=(18, 5))
    fig.suptitle("Latency vs Target QPS", fontsize=16)
    
    # Subplot 1: TTFT
    axes[0].plot(x, [s["TTFT p50 (s)"] for s in stages_ladder], "o-", label="p50")
    axes[0].plot(x, [s["TTFT p90 (s)"] for s in stages_ladder], "x--", label="p90")
    axes[0].set_title("Time to First Token (TTFT)")
    axes[0].set_xlabel("Target QPS")
    axes[0].set_ylabel("Latency (seconds)")
    axes[0].grid(True, alpha=0.3)
    axes[0].legend()
    
    # Subplot 2: TPOT (in ms)
    axes[1].plot(x, [s["TPOT p50 (ms)"] for s in stages_ladder], "o-", color="green", label="p50")
    axes[1].plot(x, [s["TPOT p90 (ms)"] for s in stages_ladder], "x--", color="red", label="p90")
    axes[1].set_title("Time per Output Token (TPOT)")
    axes[1].set_xlabel("Target QPS")
    axes[1].set_ylabel("Latency (ms)")
    axes[1].grid(True, alpha=0.3)
    axes[1].legend()
    
    # Subplot 3: E2E
    axes[2].plot(x, [s["E2E p50 (s)"] for s in stages_ladder], "o-", color="blue", label="p50")
    axes[2].plot(x, [s["E2E p90 (s)"] for s in stages_ladder], "x--", color="purple", label="p90")
    axes[2].set_title("End-to-End Latency (E2E)")
    axes[2].set_xlabel("Target QPS")
    axes[2].set_ylabel("Latency (seconds)")
    axes[2].grid(True, alpha=0.3)
    axes[2].legend()
    
    plt.tight_layout()
    latency_plot_path = os.path.join(output_dir, "latency_vs_qps.png")
    plt.savefig(latency_plot_path, dpi=150, bbox_inches="tight")
    plt.close()
    print(f"Saved latency plot to: {latency_plot_path}")

def main():
    parser = argparse.ArgumentParser(
        description="Extract client-side metrics and optional GKE Prometheus metrics for a Poisson workload run."
    )
    parser.add_argument(
        "results_dir",
        help="Path to the local results directory or GCS bucket path (gs://...)"
    )
    parser.add_argument(
        "--project",
        help="GCP Project ID where GKE cluster is running (optional, required for Prometheus metrics)."
    )
    parser.add_argument(
        "--namespace",
        default="sample-ns",
        help="Kubernetes namespace where model servers/EPP are deployed (default: sample-ns)."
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
        
    print(f"Extracting metrics from: {results_dir} (namespace: {args.namespace})")
    stages = extract_metrics(results_dir, args.project, args.start_time, args.namespace)
    
    # Print Text Table
    print_console_table(stages, has_gmp=(args.project is not None))
    
    # Determine local output folder for CSV and PNG (current directory if querying GCS)
    output_dir = "." if is_gcs else results_dir
    
    # Save CSV
    csv_path = os.path.join(output_dir, "extracted_ladder_metrics.csv")
    save_csv(stages, csv_path)
    print(f"\nSaved CSV report to: {csv_path}")
    
    # Generate plots
    plot_metrics(stages, output_dir, has_gmp=(args.project is not None))
    
    # Generate Latency CDF plots if local and file exists
    if not is_gcs:
        json_path = os.path.join(results_dir, "per_request_lifecycle_metrics.json")
        if os.path.exists(json_path):
            cdf_script = os.path.join(os.path.dirname(__file__), "..", "plotting", "plot_latency_cdf.py")
            if os.path.exists(cdf_script):
                print("\n📊 Generating Latency CDF plots...")
                cmd = [
                    "python3", cdf_script,
                    json_path,
                    os.path.join(results_dir, "latency_cdfs.png")
                ]
                try:
                    subprocess.run(cmd, check=True)
                except subprocess.CalledProcessError as e:
                    print(f"Warning: Failed to generate CDF plots: {e}", file=sys.stderr)

if __name__ == "__main__":
    main()
