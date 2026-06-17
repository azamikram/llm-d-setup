import re
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker as ticker
import os
import sys
import json
import numpy as np
import yaml
import datetime
import calendar

if len(sys.argv) < 2:
    print("Usage: python3 plot_scorers_split.py <run_directory>")
    sys.exit(1)

run_dir = sys.argv[1]
epp_file = os.path.join(run_dir, "routing_analysis.txt")
client_file = os.path.join(run_dir, "per_request_lifecycle_metrics.json")

if not os.path.exists(epp_file) or not os.path.exists(client_file):
    print(f"Error: Required files not found in {run_dir}")
    sys.exit(1)

# Default weights (fallback)
DEFAULT_WEIGHTS = {
    "queue-scorer": 2.0,
    "kv-cache-utilization-scorer": 2.0,
    "prefix-cache-scorer": 3.0,
    "no-hit-lru-scorer": 2.0
}

# ==============================================================================
# Helper Functions
# ==============================================================================
def load_weights_from_epp_config(run_directory):
    epp_conf_path = os.path.join(run_directory, "epp-conf.yaml")
    if not os.path.exists(epp_conf_path):
        print(f"Warning: epp-conf.yaml not found at {epp_conf_path}. Using default weights.")
        return DEFAULT_WEIGHTS
        
    try:
        with open(epp_conf_path, 'r') as f:
            epp_conf = yaml.safe_load(f)
        
        inf_ext = epp_conf.get("inferenceExtension", {})
        custom_config = inf_ext.get("pluginsCustomConfig", {})
        if not custom_config:
            print("Warning: pluginsCustomConfig not found in epp-conf.yaml. Using default weights.")
            return DEFAULT_WEIGHTS
            
        # Get the first config file (typically optimized-baseline-plugins.yaml)
        config_filename = list(custom_config.keys())[0]
        config_str = custom_config[config_filename]
        
        # Parse the nested YAML string
        picker_config = yaml.safe_load(config_str)
        
        profiles = picker_config.get("schedulingProfiles", [])
        if not profiles:
            print("Warning: No schedulingProfiles found in EPP plugin config. Using default weights.")
            return DEFAULT_WEIGHTS
            
        profile = profiles[0]
        plugins = profile.get("plugins", [])
        
        weights = {}
        for p in plugins:
            ref = p.get("pluginRef")
            weight = p.get("weight")
            if ref and weight is not None:
                weights[ref] = float(weight)
                
        if weights:
            print(f"Loaded weights from EPP config: {weights}")
            return weights
        else:
            print("Warning: No weights could be parsed from EPP config. Using default weights.")
            return DEFAULT_WEIGHTS
            
    except Exception as e:
        print(f"Warning: Failed to parse EPP config: {e}. Using default weights.")
        return DEFAULT_WEIGHTS

def parse_log_for_timings(results_dir):
    stage_timings = {}
    start_pattern = re.compile(r'^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}).*Stage (\d+) - run started')
    end_pattern = re.compile(r'^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}).*Stage (\d+) - run completed')
    
    # Try harness.log first, then stdout.log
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

# Load weights dynamically
WEIGHTS = load_weights_from_epp_config(run_dir)

def calculate_final_score(plugins):
    score = 0.0
    for name, val in plugins.items():
        weight = WEIGHTS.get(name, 0.0)
        score += val * weight
    return score

# ==============================================================================
# 1. Parse EPP Logs (routing_analysis.txt)
# ==============================================================================
print("Parsing EPP routing decisions...")
epp_reqs = []
current_ts = None
current_req_id = None
current_request_plugins = {} # pod_hash -> { plugin: score }
current_pod_hash = None

with open(epp_file, 'r') as f:
    for line in f:
        line = line.strip()
        
        # Parse Request ID (starts a new request section)
        if line.startswith("Request ID:"):
            match = re.match(r'^Request ID:\s*(.+)$', line)
            if match:
                current_req_id = match.group(1)
                current_request_plugins = {}
                
        # Parse Timestamp
        elif line.startswith("Timestamp:"):
            match = re.match(r'^Timestamp:\s*([\d.]+)$', line)
            if match:
                current_ts = float(match.group(1))
                
        # Parse Pod
        elif line.startswith("Pod:") and current_req_id is not None:
            parts = line.split()
            if len(parts) >= 2:
                pod_fullname = parts[1]
                current_pod_hash = pod_fullname[-5:]
                current_request_plugins[current_pod_hash] = {}
                
        # Parse Plugin Scores
        elif line.startswith("- ") and ":" in line and current_req_id is not None and current_pod_hash is not None:
            parts = line[2:].split(":")
            if len(parts) == 2:
                plugin_name = parts[0].strip()
                try:
                    score_val = float(parts[1].strip())
                    current_request_plugins[current_pod_hash][plugin_name] = score_val
                except ValueError:
                    pass
                    
        # Parse Final Combined Score (indicates end of a pod section)
        elif line.startswith("Final Combined Score:") and current_req_id is not None and current_pod_hash is not None:
            plugins = current_request_plugins.get(current_pod_hash, {})
            if plugins:
                final_score = calculate_final_score(plugins)
                current_request_plugins[current_pod_hash]["_final_score"] = final_score
                
        # EPP Decision (ends the request section)
        elif line.startswith("EPP Decision:") and current_req_id is not None:
            epp_reqs.append({
                "ts": current_ts,
                "id": current_req_id,
                "pods": dict(current_request_plugins)
            })
            current_req_id = None
            current_ts = None
            current_pod_hash = None

# Sort EPP by timestamp
epp_reqs.sort(key=lambda x: x["ts"])
print(f"Loaded {len(epp_reqs)} EPP requests.")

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
# 4. Determine Start Time for Time Alignment (Relative to Benchmark Start)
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
# 5. Split into Short and Long
# ==============================================================================
short_reqs = [r for r in matched_reqs if r["prompt_tokens"] < 500]
long_reqs = [r for r in matched_reqs if r["prompt_tokens"] >= 500]

print(f"Split: {len(short_reqs)} Short requests (<500 tokens), {len(long_reqs)} Long requests (>=500 tokens)")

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
        # Subtract start_time to get relative time in seconds since run start
        ts = r["ts"] - start_time
        for pod_hash, plugins in r["pods"].items():
            if is_final_score:
                score = plugins.get("_final_score")
            else:
                score = plugins.get(scorer_name)
                
            if score is not None:
                if pod_hash not in pod_data:
                    pod_data[pod_hash] = []
                pod_data[pod_hash].append((ts, score))
                
    if not pod_data:
        return
        
    plt.figure(figsize=(14, 6))
    
    for pod_hash, points in sorted(pod_data.items()):
        points.sort(key=lambda x: x[0])
        times = [pt[0] for pt in points]
        scores = [pt[1] for pt in points]
        plt.step(times, scores, label=f"Pod {pod_hash}", where='post', alpha=0.8, linewidth=1.5)
        
    ax = plt.gca()
    # Format X-axis to show relative seconds clearly
    ax.xaxis.set_major_formatter(ticker.FormatStrFormatter('%.1f'))
    plt.xticks(rotation=15)
    
    run_name = os.path.basename(run_dir.rstrip('/'))
    title_suffix = f"({group_label} requests, <500 tokens)" if group_label == "Short" else f"({group_label} requests, >=500 tokens)"
    
    plt.title(f"EPP {scorer_name} Over Time {title_suffix} - {run_name}", fontsize=12, fontweight='bold')
    plt.xlabel("Time (seconds since run start)", fontsize=11)
    plt.ylabel(f"{scorer_name} Value", fontsize=11)
    plt.grid(True, which="both", ls="-", alpha=0.2)
    plt.legend(loc="upper right")
    plt.tight_layout()
    
    output_path = os.path.join(run_dir, output_filename)
    plt.savefig(output_path, dpi=150)
    plt.close()
    print(f"📊 Saved: {output_path}")

# ==============================================================================
# 8. Generate All Plots and Collect Stats
# ==============================================================================
scorers_to_plot = [
    "queue-scorer",
    "kv-cache-utilization-scorer",
    "prefix-cache-scorer"
]

groups = [
    (short_reqs, "Short"),
    (long_reqs, "Long")
]

all_stats = {
    "Short": {},
    "Long": {}
}

for reqs_group, group_label in groups:
    if not reqs_group:
        continue
        
    print(f"\n📈 Generating plots and calculating stats for {group_label} requests...")
    
    for scorer in scorers_to_plot:
        filename = f"{scorer.replace('-', '_')}_over_time_{group_label.lower()}.png"
        plot_scorer_for_group(reqs_group, group_label, scorer, filename)
        
        stats = calculate_stats_for_group(reqs_group, scorer)
        all_stats[group_label][scorer] = stats
        
    filename = f"final_score_over_time_{group_label.lower()}.png"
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

for group_label in ["Short", "Long"]:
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

stats_file = os.path.join(run_dir, "score_statistics.txt")
with open(stats_file, 'w') as f:
    f.write(summary_text)
print(f"\n📝 Saved statistics summary to: {stats_file}")
print("\n✅ All split plots and statistics generated successfully!")
