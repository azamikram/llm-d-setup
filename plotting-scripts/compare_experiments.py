#!/usr/bin/env python3
import csv
import sys
import os
import re
import datetime
import calendar

def read_csv(path):
    data = []
    with open(path, 'r') as f:
        reader = csv.DictReader(f)
        for row in reader:
            parsed_row = {}
            for k, v in row.items():
                clean_k = k.strip() if k else ""
                clean_v = v.strip() if v else ""
                try:
                    parsed_row[clean_k] = float(clean_v)
                except ValueError:
                    parsed_row[clean_k] = clean_v
            data.append(parsed_row)
    return data

def compare_metrics(val_a, val_b, metric_name):
    lower_is_better = any(x in metric_name.lower() for x in ["latency", "ttft", "tpot", "e2e", "duration", "queue", "failure", "err"])
    
    delta = val_b - val_a
    pct = (delta / val_a * 100) if val_a > 0 else 0.0
    
    # Color coding
    GREEN = "\033[92m"
    RED = "\033[91m"
    RESET = "\033[0m"
    
    is_improvement = (delta < 0 if lower_is_better else delta > 0)
    is_regression = (delta > 0 if lower_is_better else delta < 0)
    
    color = ""
    if abs(delta) > 1e-4:
        if is_improvement:
            color = GREEN
        elif is_regression:
            color = RED
            
    sign = "+" if delta >= 0 else ""
    return delta, pct, f"{color}{sign}{delta:.2f} ({sign}{pct:.1f}%){RESET}"

def main():
    if len(sys.argv) < 3:
        print("Usage: python3 compare_experiments.py <csv_a> <csv_b> [label_a] [label_b]", file=sys.stderr)
        sys.exit(1)
        
    csv_a = sys.argv[1]
    csv_b = sys.argv[2]
    label_a = sys.argv[3] if len(sys.argv) > 3 else "A"
    label_b = sys.argv[4] if len(sys.argv) > 4 else "B"
    
    if not os.path.exists(csv_a):
        print(f"Error: File '{csv_a}' not found.", file=sys.stderr)
        sys.exit(1)
    if not os.path.exists(csv_b):
        print(f"Error: File '{csv_b}' not found.", file=sys.stderr)
        sys.exit(1)
        
    data_a = read_csv(csv_a)
    data_b = read_csv(csv_b)
    
    map_a = {int(row["Stage"]): row for row in data_a if "Stage" in row and row["Stage"] != ""}
    map_b = {int(row["Stage"]): row for row in data_b if "Stage" in row and row["Stage"] != ""}
    
    common_stages = sorted(list(set(map_a.keys()) & set(map_b.keys())))
    if not common_stages:
        print("Error: No matching stages found between the two CSV files.", file=sys.stderr)
        sys.exit(1)
        
    headers_a = list(data_a[0].keys())
    
    metrics_to_compare = [
        "Target QPS", "Achieved QPS", "Success Rate (%)",
        "TTFT p50 (s)", "TTFT p90 (s)", "TTFT p95 (s)",
        "TPOT p50 (ms)", "TPOT p90 (ms)", "TPOT p95 (ms)",
        "E2E p50 (s)", "E2E p90 (s)", "E2E p95 (s)",
        "Input t/s", "Output t/s",
        "Prefix Hit Rate (%)", "Prefix Cache Hit Rate (%)",
        "KV Cache Mean (%)", "EPP Pool KV Cache Mean (%)",
        "Backend Queue Size", "EPP Pool Avg Queue Size",
        "Sched Success", "Sched Failure",
        "EPP Req Total", "EPP Err Total",
        "Sched Latency p50 (ms)", "Sched Latency p90 (ms)"
    ]
    
    active_metrics = [m for m in metrics_to_compare if m in headers_a]
    
    print(f"\n### Comparing Experiment {label_a} vs {label_b}\n")
    print(f"Baseline ({label_a}): {csv_a}")
    print(f"Variant  ({label_b}): {csv_b}\n")
    
    for stage in common_stages:
        row_a = map_a[stage]
        row_b = map_b[stage]
        
        print(f"==================================================================")
        print(f" STAGE {stage} (Target QPS: {row_a.get('Target QPS', row_b.get('Target QPS', '?'))})")
        print(f"==================================================================")
        
        headers = ["Metric", f"Baseline ({label_a})", f"Variant ({label_b})", "Delta"]
        widths = [30, 20, 20, 25]
        
        header_row = " | ".join(f"{h:<{widths[i]}}" for i, h in enumerate(headers))
        print(header_row)
        print("-+-".join("-" * w for w in widths))
        
        for metric in active_metrics:
            if metric == "Target QPS":
                continue
                
            val_a = row_a.get(metric)
            val_b = row_b.get(metric)
            
            if val_a is None or val_b is None:
                continue
                
            delta, pct, delta_str = compare_metrics(val_a, val_b, metric)
            
            if "rate" in metric.lower() or "%" in metric or "hit" in metric.lower() or "kv" in metric.lower():
                fmt_a = f"{val_a:.1f}%" if "%" in metric else f"{val_a:.1f}"
                fmt_b = f"{val_b:.1f}%" if "%" in metric else f"{val_b:.1f}"
            elif "latency" in metric.lower() or "ttft" in metric.lower() or "tpot" in metric.lower() or "e2e" in metric.lower() or "duration" in metric.lower() or "sched" in metric.lower():
                unit = "ms" if "ms" in metric else "s"
                fmt_a = f"{val_a:.2f}{unit}"
                fmt_b = f"{val_b:.2f}{unit}"
            else:
                fmt_a = f"{val_a:.0f}"
                fmt_b = f"{val_b:.0f}"
                
            clean_delta_str = re.sub(r'\033\[[0-9;]*m', '', delta_str)
            padding = " " * (widths[3] - len(clean_delta_str))
            
            print(f"{metric:<{widths[0]}} | {fmt_a:<{widths[1]}} | {fmt_b:<{widths[2]}} | {delta_str}{padding}")
        print()

if __name__ == "__main__":
    main()
