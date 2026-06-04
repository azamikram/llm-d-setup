#!/usr/bin/env python3
import argparse
import json
import os
import sys

def parse_json(path):
    if not os.path.exists(path):
        print(f"Error: File not found at {path}", file=sys.stderr)
        return None
    try:
        with open(path, 'r') as f:
            return json.load(f)
    except Exception as e:
        print(f"Error reading JSON from {path}: {e}", file=sys.stderr)
        return None

def calculate_cache_metrics(data, threshold):
    if not data:
        return None
        
    short_cached = 0
    short_total = 0
    long_cached = 0
    long_total = 0
    
    for r in data:
        if r.get("error") is not None:
            continue
            
        prompt_tokens = r.get("prompt_tokens", 0)
        cached_tokens = r.get("cached_prompt_tokens") or 0
        
        if prompt_tokens < threshold:
            short_cached += cached_tokens
            short_total += prompt_tokens
        else:
            long_cached += cached_tokens
            long_total += prompt_tokens
            
    short_uncached = short_total - short_cached
    long_uncached = long_total - long_cached
    total_cached = short_cached + long_cached
    total_total = short_total + long_total
    total_uncached = total_total - total_cached
    
    return {
        "short_cached": short_cached,
        "short_uncached": short_uncached,
        "short_total": short_total,
        "short_pct": (short_cached / short_total * 100) if short_total > 0 else 0.0,
        "short_uncached_pct": (short_uncached / short_total * 100) if short_total > 0 else 0.0,
        
        "long_cached": long_cached,
        "long_uncached": long_uncached,
        "long_total": long_total,
        "long_pct": (long_cached / long_total * 100) if long_total > 0 else 0.0,
        "long_uncached_pct": (long_uncached / long_total * 100) if long_total > 0 else 0.0,
        
        "total_cached": total_cached,
        "total_uncached": total_uncached,
        "total_total": total_total,
        "total_pct": (total_cached / total_total * 100) if total_total > 0 else 0.0,
        "total_uncached_pct": (total_uncached / total_total * 100) if total_total > 0 else 0.0
    }

def print_table(metrics_a, metrics_b, label_a, label_b):
    print(f"| Metric | {label_a} | {label_b} |")
    print(f"| :--- | :---: | :---: |")
    
    def format_row(name, key_cached, key_uncached, key_total, key_cached_pct, key_uncached_pct):
        val_a_cached = metrics_a[key_cached]
        val_a_uncached = metrics_a[key_uncached]
        val_a_pct = metrics_a[key_cached_pct]
        val_a_uncached_pct = metrics_a[key_uncached_pct]
        
        val_b_cached = metrics_b[key_cached]
        val_b_uncached = metrics_b[key_uncached]
        val_b_pct = metrics_b[key_cached_pct]
        val_b_uncached_pct = metrics_b[key_uncached_pct]
        
        print(f"| **{name} Cached** | {val_a_cached:,} ({val_a_pct:.1f}%) | {val_b_cached:,} ({val_b_pct:.1f}%) |")
        print(f"| **{name} Uncached** | {val_a_uncached:,} ({val_a_uncached_pct:.1f}%) | {val_b_uncached:,} ({val_b_uncached_pct:.1f}%) |")

    format_row("Short (<500)", "short_cached", "short_uncached", "short_total", "short_pct", "short_uncached_pct")
    format_row("Long (>=500)", "long_cached", "long_uncached", "long_total", "long_pct", "long_uncached_pct")
    
    total_a_cached = metrics_a["total_cached"]
    total_a_uncached = metrics_a["total_uncached"]
    total_a_pct = metrics_a["total_pct"]
    total_a_uncached_pct = metrics_a["total_uncached_pct"]
    
    total_b_cached = metrics_b["total_cached"]
    total_b_uncached = metrics_b["total_uncached"]
    total_b_pct = metrics_b["total_pct"]
    total_b_uncached_pct = metrics_b["total_uncached_pct"]
    
    print(f"| **Total Cached** | {total_a_cached:,} ({total_a_pct:.1f}%) | {total_b_cached:,} ({total_b_pct:.1f}%) |")
    print(f"| **Total Uncached** | {total_a_uncached:,} ({total_a_uncached_pct:.1f}%) | {total_b_uncached:,} ({total_b_uncached_pct:.1f}%) |")

def main():
    parser = argparse.ArgumentParser(description="Compare prompt token cache metrics between two runs.")
    parser.add_argument("json_a", help="Path to Run A per_request_lifecycle_metrics.json")
    parser.add_argument("json_b", help="Path to Run B per_request_lifecycle_metrics.json")
    parser.add_argument("--label-a", default="Run A", help="Label for Run A")
    parser.add_argument("--label-b", default="Run B", help="Label for Run B")
    parser.add_argument("--threshold", type=int, default=500, help="Threshold for short/long split (default: 500)")
    
    args = parser.parse_args()
    
    data_a = parse_json(args.json_a)
    data_b = parse_json(args.json_b)
    
    if not data_a or not data_b:
        sys.exit(1)
        
    metrics_a = calculate_cache_metrics(data_a, args.threshold)
    metrics_b = calculate_cache_metrics(data_b, args.threshold)
    
    if not metrics_a or not metrics_b:
        print("Error: Could not calculate metrics.")
        sys.exit(1)
        
    print_table(metrics_a, metrics_b, args.label_a, args.label_b)

if __name__ == "__main__":
    main()
