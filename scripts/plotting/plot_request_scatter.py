#!/usr/bin/env python3
"""
===============================================================================
SCRIPT NAME: plot_request_scatter.py
DESCRIPTION: Generates scatter plots of TTFT vs prompt token length and E2E latency
             vs output token length per request.

REQUIRED INPUT DATA:
  - <run_dir>/per_request_lifecycle_metrics.json: Per-request latencies & token lengths.

CLI USAGE:
  python3 scripts/plotting/plot_request_scatter.py <run_dir_a> [<run_dir_b> ...] [--output-dir OUT_DIR]

TECHNICAL DETAILS:
  - X-Axis: Prompt Token Count / Output Token Count
  - Y-Axis: TTFT (ms) / E2E Latency (sec)
  - Details: Plots request points with optional run-A vs run-B color coding.
===============================================================================
"""
import json
import sys
import os
import re
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

def get_stage_0_duration(results_dir):
    stage_0_path = os.path.join(results_dir, "stage_0_lifecycle_metrics.json")
    if not os.path.exists(stage_0_path):
        return 0.0
    try:
        with open(stage_0_path, "r") as f:
            data = json.load(f)
        return float(data.get("benchmark_time_seconds", 0.0))
    except Exception:
        return 0.0

def parse_requests_json(json_path, exclude_warmup=True):
    if not os.path.exists(json_path):
        print(f"Error: File '{json_path}' not found.", file=sys.stderr)
        return [], []
    
    try:
        with open(json_path, 'r') as f:
            requests = json.load(f)
    except Exception as e:
        print(f"Error: Failed to load JSON '{json_path}': {e}", file=sys.stderr)
        return [], []
        
    results_dir = os.path.dirname(json_path)
    
    # Establish monotonic start time of the entire benchmark
    valid_starts = [r["start_time"] for r in requests if r.get("start_time") is not None]
    if not valid_starts:
        return [], []
    first_request_start = min(valid_starts)
    
    # Only exclude warmup if Stage 1 exists (meaning Stage 0 was indeed just a warmup)
    stage_1_path = os.path.join(results_dir, "stage_1_lifecycle_metrics.json")
    if exclude_warmup and os.path.exists(stage_1_path):
        stage_0_duration = get_stage_0_duration(results_dir)
        warmup_cutoff = first_request_start + stage_0_duration
    else:
        warmup_cutoff = 0.0
    
    total_tokens = []
    total_times = []
    
    for r in requests:
        if r.get("error") is not None:
            continue
            
        try:
            start_time = r.get("start_time", 0)
            if exclude_warmup and start_time < warmup_cutoff:
                continue
                
            # 1. Robust Prompt Length Parsing
            input_tokens = r.get("input_tokens") or r.get("prompt_len") or r.get("prompt_tokens")
            if input_tokens is None:
                info = r.get("info", {}) or {}
                req_metrics = info.get("request_metrics", {}) or {}
                text_metrics = req_metrics.get("text", {}) or {}
                input_tokens = text_metrics.get("input_tokens") or info.get("input_tokens")
                
            # 2. Robust Output Length Parsing
            output_tokens = r.get("output_tokens") or r.get("output_len") or r.get("completion_tokens") or r.get("decode_tokens")
            if output_tokens is None:
                info = r.get("info", {}) or {}
                resp_metrics = info.get("response_metrics", {}) or {}
                output_tokens = resp_metrics.get("output_tokens")
                
            # 3. Latency Parsing
            latency = r.get("latency_sec")
            if latency is None:
                end_time = r.get("end_time", 0)
                latency = end_time - start_time
                
            if input_tokens is not None and output_tokens is not None and latency > 0:
                total_len = int(input_tokens) + int(output_tokens)
                if total_len > 0:
                    total_tokens.append(total_len)
                    total_times.append(latency)
        except Exception:
            pass
            
    return total_tokens, total_times

def main():
    # Detect Single vs Dual run based on the 2nd argument ending in .json
    is_dual = False
    if len(sys.argv) >= 4:
        if sys.argv[2].endswith(".json"):
            is_dual = True
            if not os.path.exists(sys.argv[2]):
                print(f"❌ ERROR: The JSON file for Run B does not exist at:\n   '{sys.argv[2]}'\n   Please ensure you passed the full 'inference-perf_*' subdirectory path for Run B!", file=sys.stderr)
                sys.exit(1)
            
    if len(sys.argv) < 2:
        print("Usage: python3 plot_request_scatter.py <run_dir_or_json_a> [output_png]", file=sys.stderr)
        sys.exit(1)
        
    input_path = sys.argv[1]
    if os.path.isdir(input_path):
        json_a = os.path.join(input_path, "per_request_lifecycle_metrics.json")
        output_png = sys.argv[2] if len(sys.argv) > 2 else os.path.join(input_path, "request_scatter.png")
    else:
        json_a = input_path
        output_png = sys.argv[2] if len(sys.argv) > 2 else "request_scatter.png"
        
    json_b = None
    label_a = "Run A"
    label_b = "Run B"
    
    if not os.path.exists(json_a):
        print(f"⚠️ Warning: Request metrics file '{json_a}' not found. Skipping scatter plot.", file=sys.stderr)
        return
        
    # Generate Scatter Plot
    plt.figure(figsize=(12, 7))
    
    # Parse and Plot Run A (Royal Blue)
    print(f"Parsing dataset A: {json_a}...")
    tokens_a, latencies_a = parse_requests_json(json_a)
    if not tokens_a:
        print("Error: No valid data points found for Run A. Ensure token counts (input_tokens/prompt_len and output_tokens/output_len) are enabled in inference-perf.", file=sys.stderr)
        sys.exit(1)
        
    plt.scatter(tokens_a, latencies_a, alpha=0.3, color="royalblue", edgecolors="none", s=6, label=label_a)
    
    # Parse and Plot Run B (Crimson) if present
    if is_dual:
        print(f"Parsing dataset B: {json_b}...")
        tokens_b, latencies_b = parse_requests_json(json_b)
        if tokens_b:
            plt.scatter(tokens_b, latencies_b, alpha=0.3, color="crimson", edgecolors="none", s=6, label=label_b)
        else:
            print("Warning: No valid data points found for Run B. Skipping it.", file=sys.stderr)
            
    plt.title("Request Latency (End-to-End) vs Total Token Length")
    plt.xlabel("Total Request Length (Input + Output Tokens)")
    plt.ylabel("Total Time Taken (seconds)")
    plt.grid(True, alpha=0.3)
    plt.legend(loc="upper left")
    
    # Save PNG
    dir_name = os.path.dirname(output_png)
    if dir_name:
        os.makedirs(dir_name, exist_ok=True)
    plt.savefig(output_png, dpi=150, bbox_inches="tight")
    print(f"Saved scatter plot to: {output_png}")

if __name__ == "__main__":
    main()
