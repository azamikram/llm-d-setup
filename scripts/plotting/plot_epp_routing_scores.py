#!/usr/bin/env python3
"""
===============================================================================
SCRIPT NAME: plot_epp_routing_scores.py
DESCRIPTION: Plots EPP load balancer score function timeseries (prefix ratio, cost
             score, total score), with optional request size threshold splitting.

REQUIRED INPUT DATA:
  - <run_dir>/routing_analysis.json: Detailed log of EPP scoring decisions per request.
  - <run_dir>/per_request_lifecycle_metrics.json: Request lifecycle & prompt token lengths.

CLI USAGE:
  python3 scripts/plotting/plot_epp_routing_scores.py <run_dir> [--split-threshold N] [--output-dir OUT_DIR]

TECHNICAL DETAILS:
  - X-Axis: Relative Benchmark Time (sec)
  - Y-Axis: Score Component Value (0.0 to 1.0)
  - Details: Breaks down scoring functions across pods; allows threshold splitting into
             Short (<N tokens) and Long (>=N tokens) workloads.
===============================================================================
"""
import re
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker as ticker
import matplotlib.transforms as mtransforms
import os
import sys
import json
import numpy as np
import yaml
import datetime
import calendar
import argparse

# Add workspace root to sys.path to allow importing experiment_common
script_dir = os.path.dirname(os.path.abspath(__file__))
workspace_root = os.path.abspath(os.path.join(script_dir, "..", ".."))
if workspace_root not in sys.path:
    sys.path.insert(0, workspace_root)
import experiment_common as common

parser = argparse.ArgumentParser(description="Plot EPP scoring function timeseries.")
parser.add_argument("run_dir", help="Path to run directory")
parser.add_argument(
    "-t", "--split-threshold", "--threshold",
    type=int,
    default=None,
    help="Optional prompt token threshold to split requests into Short (<N) and Long (>=N). If omitted, data is combined."
)

parser.add_argument(
    "--output-dir", "-o",
    default=None,
    help="Optional output directory for generated plots."
)

args = parser.parse_args()
run_dir = args.run_dir
split_threshold = args.split_threshold

output_dir = args.output_dir if args.output_dir else os.path.join(run_dir, "plots", "scoring")
os.makedirs(output_dir, exist_ok=True)
epp_file = os.path.join(run_dir, "routing_analysis.json")
client_file = os.path.join(run_dir, "per_request_lifecycle_metrics.json")

if not os.path.exists(epp_file) or not os.path.exists(client_file):
    print(f"Error: Required files not found in {run_dir}", file=sys.stderr)
    sys.exit(1)

# ==============================================================================
# Helper Functions
# ==============================================================================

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
    except Exception as e:
        print(f"Warning: Failed to parse log for timings: {e}", file=sys.stderr)
        return None
                
    return stage_timings

# Load weights dynamically from shared helper
WEIGHTS = common.load_weights_from_epp_config(run_dir)
scorers_to_plot = list(WEIGHTS.keys())

def calculate_final_score(plugins):
    score = 0.0
    for name, val in plugins.items():
        weight = WEIGHTS.get(name, 0.0)
        score += val * weight
    return score

# ==============================================================================
# 1. Load EPP Decisions from structured JSON (routing_analysis.json)
# ==============================================================================
print("Parsing EPP routing decisions from JSON...")
if not os.path.exists(epp_file):
    print(f"Error: Structured EPP data not found at {epp_file}. Please run analyze_epp_logs.py first.", file=sys.stderr)
    sys.exit(1)

try:
    with open(epp_file, 'r') as f:
        epp_data = json.load(f)
except Exception as e:
    print(f"Error: Failed to load EPP JSON data: {e}", file=sys.stderr)
    sys.exit(1)

epp_reqs = []
for req_id, data in epp_data.items():
    ts = data.get("timestamp")
    if ts is None:
        continue
        
    pods_data = {}
    for pod_fullname, plugins in data.get("plugins", {}).items():
        pod_hash = pod_fullname[-5:]
        pods_data[pod_hash] = dict(plugins)
        pods_data[pod_hash]["_final_score"] = calculate_final_score(plugins)
        
    epp_reqs.append({
        "ts": ts,
        "id": req_id,
        "pods": pods_data
    })

epp_reqs.sort(key=lambda x: x["ts"])
print(f"Loaded {len(epp_reqs)} EPP requests from JSON.")

# ==============================================================================
# 2. Parse Client Logs (per_request_lifecycle_metrics.json)
# ==============================================================================
print("Parsing client metrics...")
with open(client_file, 'r') as f:
    client_data = json.load(f)

client_map = {}
for r in client_data:
    vllm_id = r.get("vllm_request_id")
    if vllm_id:
        clean_id = vllm_id.replace("cmpl-", "") if vllm_id.startswith("cmpl-") else vllm_id
        client_map[clean_id] = {
            "prompt_tokens": int(r.get("prompt_tokens") or r.get("prompt_len") or 0)
        }
print(f"Loaded {len(client_map)} Client requests.")

# ==============================================================================
# 3. Join Requests using Exact One-to-One ID Mapping
# ==============================================================================
print("Joining EPP decisions and client metrics using exact ID mapping...")
matched_reqs = []
unmatched_count = 0

for e in epp_reqs:
    req_id = e["id"]
    client_info = client_map.get(req_id)
    if client_info:
        e["prompt_tokens"] = client_info["prompt_tokens"]
        matched_reqs.append(e)
    else:
        unmatched_count += 1

print(f"Successfully matched and labeled: {len(matched_reqs)} / {len(epp_reqs)}")
if unmatched_count > 0:
    print(f"⚠️ Warning: {unmatched_count} EPP routing decisions could not be matched to client metrics.")

# ==============================================================================
# 4. Determine Start Time for Time Alignment
# ==============================================================================
stage_timings = parse_log_for_timings(run_dir)
start_time = None
if stage_timings:
    starts = [st["start"] for st in stage_timings.values() if "start" in st]
    if starts:
        start_time = min(starts)
        print(f"Detected benchmark start time from log: {start_time} ({datetime.datetime.fromtimestamp(start_time)})")
        
if start_time is None:
    if matched_reqs:
        start_time = min(r["ts"] for r in matched_reqs)
        print(f"Warning: Could not find stage timings in log. Falling back to first EPP request timestamp: {start_time}")
    else:
        start_time = 0
        print("Warning: No requests found. Using 0 as start time.")

# ==============================================================================
# 5. Group setup (Combined by default, or split if threshold specified)
# ==============================================================================
if split_threshold is None:
    groups = [(matched_reqs, "Combined")]
    print(f"Data grouping: Combined ({len(matched_reqs)} total requests, no short/long split).")
else:
    short_reqs = [r for r in matched_reqs if r["prompt_tokens"] < split_threshold]
    long_reqs = [r for r in matched_reqs if r["prompt_tokens"] >= split_threshold]
    groups = [
        (short_reqs, "Short"),
        (long_reqs, "Long")
    ]
    print(f"Data grouping: Split at {split_threshold} tokens -> {len(short_reqs)} Short requests (<{split_threshold}), {len(long_reqs)} Long requests (>={split_threshold}).")

# ==============================================================================
# 6. Statistics Calculation Function
# ==============================================================================
def calculate_stats_for_group(requests_group, scorer_name, is_final_score=False):
    if not requests_group:
        return {}
        
    pod_data = {}
    for r in requests_group:
        for pod_hash, plugins in r["pods"].items():
            score = plugins.get("_final_score") if is_final_score else plugins.get(scorer_name)
            if score is not None:
                if pod_hash not in pod_data:
                    pod_data[pod_hash] = []
                pod_data[pod_hash].append(score)
                
    stats = {}
    for pod_hash, scores in pod_data.items():
        if scores:
            stats[pod_hash] = {
                "mean": np.mean(scores),
                "std": np.std(scores),
                "count": len(scores)
            }
    return stats

# ==============================================================================
# 7. Plotting Function
# ==============================================================================
def plot_scorer_for_group(requests_group, group_label, scorer_name, output_filename, is_final_score=False):
    if not requests_group:
        return
        
    pod_data = {}
    for r in requests_group:
        ts = r["ts"]
        for pod_hash, plugins in r["pods"].items():
            score = plugins.get("_final_score") if is_final_score else plugins.get(scorer_name)
            if score is not None:
                if pod_hash not in pod_data:
                    pod_data[pod_hash] = []
                pod_data[pod_hash].append((ts, score))
                
    if not pod_data:
        return
        
    plt.figure(figsize=(14, 6))
    
    all_epp_times = [r["ts"] for r in requests_group]
    min_ts = min(all_epp_times) if all_epp_times else start_time
    
    for pod_hash, points in sorted(pod_data.items()):
        points.sort(key=lambda x: x[0])
        times = [pt[0] - min_ts for pt in points]
        scores = [pt[1] for pt in points]
        plt.step(times, scores, label=f"Pod {pod_hash}", where='post', alpha=0.8, linewidth=1.5)
        
    ax = plt.gca()
    
    if stage_timings:
        trans = mtransforms.blended_transform_factory(ax.transData, ax.transAxes)
        stages = sorted(stage_timings.keys())
        all_times = [pt[0] - min_ts for points in pod_data.values() for pt in points]
        last_time = max(all_times) if all_times else 0
        
        for stage in stages:
            st = stage_timings[stage]
            if "start" in st:
                t_start = st["start"] - start_time
                if 0 <= t_start <= last_time:
                    ax.axvline(x=t_start, color='gray', linestyle='--', alpha=0.5)
                    ax.text(t_start + 2.0, 0.95, f"S{stage}", transform=trans, rotation=90, 
                             verticalalignment='top', fontsize=8, color='gray')
            if "end" in st:
                t_end = st["end"] - start_time
                if 0 <= t_end <= last_time:
                    ax.axvline(x=t_end, color='lightgray', linestyle=':', alpha=0.5)
                    
    ax.xaxis.set_major_formatter(ticker.FormatStrFormatter('%.1f'))
    plt.xticks(rotation=15)
    
    run_name = os.path.basename(run_dir.rstrip('/'))
    if group_label == "Combined":
        title_suffix = ""
    elif group_label == "Short":
        title_suffix = f" (Short requests, <{split_threshold} tokens)"
    else:
        title_suffix = f" (Long requests, >={split_threshold} tokens)"
    
    plt.title(f"EPP {scorer_name} Over Time{title_suffix} - {run_name}", fontsize=12, fontweight='bold')
    plt.xlabel("Time (seconds since run start)", fontsize=11)
    plt.ylabel(f"{scorer_name} Value", fontsize=11)
    plt.grid(True, which="both", ls="-", alpha=0.2)
    plt.legend(loc="upper right")
    plt.tight_layout()
    
    output_path = os.path.join(output_dir, output_filename)
    plt.savefig(output_path, dpi=150)
    plt.close()
    print(f"📊 Saved: {output_path}")

# ==============================================================================
# 8. Generate All Plots and Collect Stats
# ==============================================================================
all_stats = {}

for reqs_group, group_label in groups:
    if not reqs_group:
        continue
        
    print(f"\n📈 Generating plots and calculating stats for {group_label} requests...")
    all_stats[group_label] = {}
    
    suffix = f"_{group_label.lower()}" if split_threshold is not None else ""
    
    for scorer in scorers_to_plot:
        filename = f"{scorer.replace('-', '_')}_over_time{suffix}.png"
        plot_scorer_for_group(reqs_group, group_label, scorer, filename)
        
        stats = calculate_stats_for_group(reqs_group, scorer)
        all_stats[group_label][scorer] = stats
        
    filename = f"final_score_over_time{suffix}.png"
    plot_scorer_for_group(reqs_group, group_label, "Final Combined Score", filename, is_final_score=True)
    
    stats = calculate_stats_for_group(reqs_group, "Final Combined Score", is_final_score=True)
    all_stats[group_label]["Final Combined Score"] = stats

# ==============================================================================
# 9. Print and Save Statistics Summary
# ==============================================================================
summary_lines = []
summary_lines.append("\n" + "="*80)
summary_lines.append("📊 EPP ROUTING SCORE STATISTICS SUMMARY")
summary_lines.append("="*80)

for group_label in all_stats.keys():
    group_stats = all_stats[group_label]
    has_stats = any(len(scorer_stats) > 0 for scorer_stats in group_stats.values())
    if not has_stats:
        continue
        
    summary_lines.append(f"\n### {group_label} Requests Group")
    summary_lines.append("-" * 45)
    
    header = f"| {'Pod':<10} | {'Scorer':<30} | {'Mean':<10} | {'Std Dev':<10} | {'Count':<8} |"
    summary_lines.append(header)
    summary_lines.append(f"| {'-'*10} | {'-'*30} | {'-'*10} | {'-'*10} | {'-'*8} |")
    
    all_pods = set()
    for scorer_stats in group_stats.values():
        all_pods.update(scorer_stats.keys())
        
    for pod in sorted(all_pods):
        first_row = True
        sorted_scorers = sorted([s for s in group_stats.keys() if s != "Final Combined Score"]) + ["Final Combined Score"]
        
        for scorer in sorted_scorers:
            scorer_stats = group_stats[scorer]
            pod_stat = scorer_stats.get(pod)
            
            pod_label = pod if first_row else ""
            
            if pod_stat:
                mean_val = f"{pod_stat['mean']:.4f}"
                std_val = f"{pod_stat['std']:.4f}"
                count_val = f"{pod_stat['count']}"
            else:
                mean_val = "N/A"
                std_val = "N/A"
                count_val = "0"
                
            summary_lines.append(f"| {pod_label:<10} | {scorer:<30} | {mean_val:<10} | {std_val:<10} | {count_val:<8} |")
            first_row = False
        summary_lines.append(f"| {'-'*10} | {'-'*30} | {'-'*10} | {'-'*10} | {'-'*8} |")

summary_text = "\n".join(summary_lines)
print(summary_text)

stats_file = os.path.join(output_dir, "score_statistics.txt")
with open(stats_file, 'w') as f:
    f.write(summary_text)
print(f"\n📝 Saved statistics summary to: {stats_file}")
print("\n✅ All plots and statistics generated successfully!")
