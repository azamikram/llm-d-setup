#!/usr/bin/env python3
import csv
import sys
import os
import re
import argparse

def read_csv(path):
    data = []
    if not path or not os.path.exists(path):
        return data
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

def merge_metrics(ladder_data, epp_data):
    # Check if there are any stages > 0
    has_post_warmup = any(int(row.get("Stage", -1)) > 0 for row in ladder_data)
    
    merged = {}
    for row in ladder_data:
        stage = int(row.get("Stage", -1))
        # If there are post-warmup stages, skip stage 0. Otherwise, keep it!
        if stage > 0 or (stage == 0 and not has_post_warmup):
            merged[stage] = row

    for row in epp_data:
        stage = int(row.get("Stage", -1))
        if stage in merged:
            merged[stage].update({
                "EPP CPU (mcores)": row.get("EPP CPU (mcores)", 0.0),
                "EPP Envoy CPU (mcores)": row.get("EPP Envoy CPU (mcores)", 0.0),
                "Sched Latency p90 (ms)": row.get("Sched Latency p90 (ms)", 0.0),
            })
            
    # Fill defaults if EPP is missing
    for stage_num, s_data in merged.items():
        if "EPP CPU (mcores)" not in s_data:
            s_data.update({
                "EPP CPU (mcores)": 0.0,
                "EPP Envoy CPU (mcores)": 0.0,
                "Sched Latency p90 (ms)": 0.0,
            })
            
    sorted_stages = sorted(merged.keys())
    return [merged[s] for s in sorted_stages]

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
    parser = argparse.ArgumentParser(description="Generate comparative table from two runs.")
    parser.add_argument("ladder_csv_a", help="Path to extracted_ladder_metrics.csv for Run A")
    parser.add_argument("ladder_csv_b", help="Path to extracted_ladder_metrics.csv for Run B")
    parser.add_argument("label_a", nargs="?", default="A", help="Label for Run A")
    parser.add_argument("label_b", nargs="?", default="B", help="Label for Run B")
    parser.add_argument("--epp-csv-a", help="Path to extracted_epp_metrics.csv for Run A (optional)")
    parser.add_argument("--epp-csv-b", help="Path to extracted_epp_metrics.csv for Run B (optional)")
    
    args = parser.parse_args()
    
    data_ladder_a = read_csv(args.ladder_csv_a)
    data_ladder_b = read_csv(args.ladder_csv_b)
    
    data_epp_a = read_csv(args.epp_csv_a) if args.epp_csv_a else []
    data_epp_b = read_csv(args.epp_csv_b) if args.epp_csv_b else []
    
    stages_a = merge_metrics(data_ladder_a, data_epp_a)
    stages_b = merge_metrics(data_ladder_b, data_epp_b)
    
    map_a = {int(row["Stage"]): row for row in stages_a}
    map_b = {int(row["Stage"]): row for row in stages_b}
    
    common_stages = sorted(list(set(map_a.keys()) & set(map_b.keys())))
    if not common_stages:
        print("Error: No matching stages found between the two runs.", file=sys.stderr)
        sys.exit(1)
        
    sample_row = stages_a[0] if stages_a else {}
    
    metrics_to_compare = [
        "Target QPS", "Achieved QPS", "Success Rate (%)",
        "TTFT p50 (s)", "TTFT p90 (s)", "TTFT p95 (s)",
        "TPOT p50 (ms)", "TPOT p90 (ms)", "TPOT p95 (ms)",
        "E2E p50 (s)", "E2E p90 (s)", "E2E p95 (s)",
        "Input t/s", "Output t/s",
        "Prefix Hit Rate (%)", "Prefix Cache Hit Rate (%)",
        "KV Cache Mean (%)", "EPP Pool KV Cache Mean (%)",
        "Backend Queue Size", "EPP Pool Avg Queue Size",
        "vLLM CPU (mcores)", "EPP CPU (mcores)", "EPP Envoy CPU (mcores)",
        "Sched Success", "Sched Failure",
        "EPP Req Total", "EPP Err Total",
        "Sched Latency p50 (ms)", "Sched Latency p90 (ms)"
    ]
    
    active_metrics = [m for m in metrics_to_compare if m in sample_row or m in (stages_b[0] if stages_b else {})]
    
    print(f"\n### Comparing Experiment {args.label_a} vs {args.label_b}\n")
    print(f"Baseline ({args.label_a}): {args.ladder_csv_a}")
    print(f"Variant  ({args.label_b}): {args.ladder_csv_b}\n")
    
    for stage in common_stages:
        row_a = map_a[stage]
        row_b = map_b[stage]
        
        print(f"==================================================================")
        print(f" STAGE {stage} (Target QPS: {row_a.get('Target QPS', row_b.get('Target QPS', '?'))})")
        print(f"==================================================================")
        
        headers = ["Metric", f"Baseline ({args.label_a})", f"Variant ({args.label_b})", "Delta"]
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
            elif "cpu" in metric.lower():
                fmt_a = f"{val_a:.0f}m"
                fmt_b = f"{val_b:.0f}m"
            else:
                fmt_a = f"{val_a:.0f}"
                fmt_b = f"{val_b:.0f}"
                
            clean_delta_str = re.sub(r'\033\[[0-9;]*m', '', delta_str)
            padding = " " * (widths[3] - len(clean_delta_str))
            
            print(f"{metric:<{widths[0]}} | {fmt_a:<{widths[1]}} | {fmt_b:<{widths[2]}} | {delta_str}{padding}")
        print()

if __name__ == "__main__":
    main()
