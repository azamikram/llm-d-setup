#!/usr/bin/env python3
import json
import sys
import os
import argparse
from collections import defaultdict

def parse_logs(log_file, start_time=None, end_time=None):
    # request_id -> {
    #   "timestamp": ts,
    #   "plugins": {
    #       pod_name: { plugin_name: score }
    #   },
    #   "final_scores": { pod_name: score },
    #   "chosen_pod": None,
    #   "chosen_score": None
    # }
    requests = defaultdict(lambda: {
        "timestamp": None,
        "plugins": defaultdict(dict),
        "final_scores": {},
        "chosen_pod": None,
        "chosen_score": None
    })

    for line in log_file:
        # Fast pre-filtering: skip lines that are definitely not routing decisions
        if "Calculated score" not in line and "Completed running picker plugin successfully" not in line:
            continue
            
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue

        # Time-based filtering (if timestamps are present in the log line)
        ts = entry.get("ts")
        if ts is not None:
            if start_time is not None and ts < start_time:
                continue
            if end_time is not None and ts > end_time:
                continue

        req_id = entry.get("x-request-id")
        if not req_id:
            continue

        if ts and not requests[req_id]["timestamp"]:
            requests[req_id]["timestamp"] = ts

        msg = entry.get("msg")
        plugin = entry.get("plugin")

        # 1. Capture individual scorer plugin scores
        if msg == "Calculated score" and plugin:
            endpoint = entry.get("endpoint", {})
            pod_name = endpoint.get("name")
            # Remove -rank-0 suffix if present to match with picker logs
            if pod_name and pod_name.endswith("-rank-0"):
                pod_name = pod_name[:-7]
            score = entry.get("score")
            if pod_name and score is not None:
                # Store the plugin score
                plugin_name = plugin.split("/")[-1] # Simplify name (e.g. queue-scorer)
                requests[req_id]["plugins"][pod_name][plugin_name] = score

        # 2. Capture final picker decision and all candidate scores
        elif msg == "Completed running picker plugin successfully" and plugin == "max-score-picker/max-score-picker":
            # Extract all scored endpoints
            scored_endpoints = entry.get("scored-endpoints", [])
            for se in scored_endpoints:
                endpoint = se.get("Endpoint", {})
                pod_name = endpoint.get("PodName")
                score = se.get("Score")
                if pod_name and score is not None:
                    requests[req_id]["final_scores"][pod_name] = score

            # Extract chosen endpoint
            result = entry.get("result", {})
            target_endpoints = result.get("TargetEndpoints", [])
            if target_endpoints:
                chosen = target_endpoints[0]
                endpoint = chosen.get("Endpoint", {})
                pod_name = endpoint.get("PodName")
                score = chosen.get("Score")
                if pod_name:
                    requests[req_id]["chosen_pod"] = pod_name
                    requests[req_id]["chosen_score"] = score

    return requests

def print_summary(requests, out=sys.stdout):
    # Sort requests by timestamp
    sorted_reqs = sorted(
        [(k, v) for k, v in requests.items() if v["timestamp"] is not None],
        key=lambda x: x[1]["timestamp"]
    )

    if not sorted_reqs:
        print("No EPP routing decisions found in the specified time window.", file=out)
        return

    print(f"Loaded {len(sorted_reqs)} requests with routing decisions.\n", file=out)

    for req_id, data in sorted_reqs:
        # Skip if we don't have enough data to show a decision
        if not data["final_scores"] and not data["chosen_pod"]:
            continue

        print("=" * 100, file=out)
        print(f"Request ID: {req_id}", file=out)
        print(f"Timestamp:  {data['timestamp']}", file=out)
        print("-" * 100, file=out)

        # Get all pods mentioned in this request
        all_pods = set(data["plugins"].keys()) | set(data["final_scores"].keys())
        
        for pod in sorted(all_pods):
            is_chosen = " 🌟 [WINNER]" if pod == data["chosen_pod"] else ""
            print(f"Pod: {pod}{is_chosen}", file=out)
            
            # Print individual plugin scores
            if pod in data["plugins"]:
                print("  Plugin Scores:", file=out)
                for plugin, score in sorted(data["plugins"][pod].items()):
                    print(f"    - {plugin:<30}: {score}", file=out)
            else:
                print("  Plugin Scores: [No individual plugin logs found]", file=out)
            
            # Print final combined score
            final_score = data["final_scores"].get(pod, data["chosen_score"] if pod == data["chosen_pod"] else "N/A")
            print(f"  Final Combined Score: {final_score}", file=out)
            print(file=out)

        print(f"EPP Decision: Picked {data['chosen_pod']} with score {data['chosen_score']}", file=out)
        print("=" * 100, file=out)
        print(file=out)

def main():
    parser = argparse.ArgumentParser(description="Analyze EPP logs to trace routing decisions.")
    parser.add_argument("log_file", nargs="?", help="Path to EPP log file (JSON lines). If omitted, reads from stdin.")
    parser.add_argument("--start-time", type=float, help="Optional epoch timestamp to filter logs (start)")
    parser.add_argument("--end-time", type=float, help="Optional epoch timestamp to filter logs (end)")
    parser.add_argument("--output-dir", help="Directory to save the analysis report. If omitted, prints to console.")
    args = parser.parse_args()

    if args.log_file:
        with open(args.log_file, 'r') as f:
            requests = parse_logs(f, args.start_time, args.end_time)
    else:
        # If no file, read from stdin (e.g. piped from kubectl logs)
        requests = parse_logs(sys.stdin, args.start_time, args.end_time)

    if args.output_dir:
        os.makedirs(args.output_dir, exist_ok=True)
        
        # 1. Save human-readable text report
        output_txt_path = os.path.join(args.output_dir, "routing_analysis.txt")
        with open(output_txt_path, 'w') as f:
            print_summary(requests, out=f)
        print(f"Saved EPP routing analysis report to: {output_txt_path}")
        
        # 2. Save machine-readable structured JSON data
        output_json_path = os.path.join(args.output_dir, "routing_analysis.json")
        with open(output_json_path, 'w') as f:
            json.dump(requests, f, indent=2)
        print(f"Saved EPP routing analysis data to: {output_json_path}")
    else:
        print_summary(requests, out=sys.stdout)

if __name__ == "__main__":
    main()
