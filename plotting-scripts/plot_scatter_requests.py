#!/usr/bin/env python3
import json
import sys
import os
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

def parse_requests_json(json_path):
    if not os.path.exists(json_path):
        print(f"Error: File '{json_path}' not found.", file=sys.stderr)
        return [], []
    
    try:
        with open(json_path, 'r') as f:
            requests = json.load(f)
    except Exception as e:
        print(f"Error: Failed to load JSON '{json_path}': {e}", file=sys.stderr)
        return [], []
        
    total_tokens = []
    total_times = []
    
    for r in requests:
        if r.get("error") is not None:
            continue
            
        try:
            info = r.get("info", {})
            req_metrics = info.get("request_metrics", {})
            resp_metrics = info.get("response_metrics", {})
            
            text_metrics = req_metrics.get("text", {}) or {}
            input_tokens = text_metrics.get("input_tokens")
            if input_tokens is None:
                input_tokens = info.get("input_tokens", 0)
                
            output_tokens = resp_metrics.get("output_tokens", 0)
            
            start_time = r.get("start_time", 0)
            end_time = r.get("end_time", 0)
            duration = end_time - start_time
            
            if input_tokens > 0 and duration > 0:
                total_tokens.append(input_tokens + output_tokens)
                total_times.append(duration)
        except Exception:
            pass
            
    return total_tokens, total_times

def main():
    # Detect Single vs Dual run based on the 2nd argument ending in .json
    is_dual = False
    if len(sys.argv) >= 4:
        if sys.argv[2].endswith(".json") and os.path.exists(sys.argv[2]):
            is_dual = True
            
    if is_dual:
        if len(sys.argv) < 4:
            print("Usage (Dual): python3 plot_scatter_requests.py <json_a> <json_b> <output_png> [label_a] [label_b]", file=sys.stderr)
            sys.exit(1)
        json_a = sys.argv[1]
        json_b = sys.argv[2]
        output_png = sys.argv[3]
        label_a = sys.argv[4] if len(sys.argv) > 4 else "Run A"
        label_b = sys.argv[5] if len(sys.argv) > 5 else "Run B"
    else:
        if len(sys.argv) < 3:
            print("Usage (Single): python3 plot_scatter_requests.py <json_a> <output_png> [label_a]", file=sys.stderr)
            sys.exit(1)
        json_a = sys.argv[1]
        json_b = None
        output_png = sys.argv[2]
        label_a = sys.argv[3] if len(sys.argv) > 3 else "Run A"
        
    # Generate Scatter Plot
    plt.figure(figsize=(12, 7))
    
    # Parse and Plot Run A (Royal Blue)
    print(f"Parsing dataset A: {json_a}...")
    tokens_a, times_a = parse_requests_json(json_a)
    if not tokens_a:
        print("Error: No valid data points found for Run A.", file=sys.stderr)
        sys.exit(1)
        
    plt.scatter(tokens_a, times_a, alpha=0.3, color="royalblue", edgecolors="none", s=6, label=label_a)
    
    # Parse and Plot Run B (Crimson) if present
    if is_dual:
        print(f"Parsing dataset B: {json_b}...")
        tokens_b, times_b = parse_requests_json(json_b)
        if tokens_b:
            plt.scatter(tokens_b, times_b, alpha=0.3, color="crimson", edgecolors="none", s=6, label=label_b)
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
