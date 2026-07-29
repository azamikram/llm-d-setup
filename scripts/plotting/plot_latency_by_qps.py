#!/usr/bin/env python3
"""
===============================================================================
SCRIPT NAME: plot_latency_by_qps.py
DESCRIPTION: Plots TTFT and E2E latency percentiles across QPS/concurrency levels
             for load ladder experiments.

REQUIRED INPUT DATA:
  - <run_dir>/extract_poisson.csv: CSV containing per-stage QPS, TTFT, and E2E metrics.

CLI USAGE:
  python3 scripts/plotting/plot_latency_by_qps.py <run_dir_a> [<run_dir_b> ...] [--output-dir OUT_DIR]

TECHNICAL DETAILS:
  - X-Axis: Target QPS / Concurrency Level
  - Y-Axis: Latency (milliseconds / seconds)
  - Details: Plots P50, P90, and P99 latency trends across load step-increases.
===============================================================================
"""
import csv
import sys
import os
import argparse
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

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

def plot_token_throughput_comparison(stages_a, stages_b, x_a, x_b, label_a, label_b, output_path):
    fig, axes = plt.subplots(1, 3, figsize=(18, 5))
    fig.suptitle("Token Throughput Comparison vs Target QPS", fontsize=16)
    
    color_a = "blue"
    color_b = "red"
    
    def get_values(stages, col):
        if col == "Total t/s":
            return [r.get("Total t/s", r.get("Input t/s", 0.0) + r.get("Output t/s", 0.0)) for r in stages]
        return [r.get(col, 0.0) for r in stages]
        
    # Subplot 1: Input Token Rate
    axes[0].plot(x_a, get_values(stages_a, "Input t/s"), "o-", color=color_a, label=f"{label_a} Input")
    axes[0].plot(x_b, get_values(stages_b, "Input t/s"), "x--", color=color_b, label=f"{label_b} Input")
    axes[0].set_title("Input Token Rate")
    axes[0].set_xlabel("Target QPS")
    axes[0].set_ylabel("Tokens per Second")
    axes[0].grid(True, alpha=0.3)
    axes[0].legend()
    
    # Subplot 2: Output Token Rate
    axes[1].plot(x_a, get_values(stages_a, "Output t/s"), "o-", color=color_a, label=f"{label_a} Output")
    axes[1].plot(x_b, get_values(stages_b, "Output t/s"), "x--", color=color_b, label=f"{label_b} Output")
    axes[1].set_title("Output Token Rate")
    axes[1].set_xlabel("Target QPS")
    axes[1].set_ylabel("Tokens per Second")
    axes[1].grid(True, alpha=0.3)
    axes[1].legend()
    
    # Subplot 3: Total Token Rate
    axes[2].plot(x_a, get_values(stages_a, "Total t/s"), "o-", color=color_a, label=f"{label_a} Total")
    axes[2].plot(x_b, get_values(stages_b, "Total t/s"), "x--", color=color_b, label=f"{label_b} Total")
    axes[2].set_title("Total Token Rate")
    axes[2].set_xlabel("Target QPS")
    axes[2].set_ylabel("Tokens per Second")
    axes[2].grid(True, alpha=0.3)
    axes[2].legend()
    
    plt.tight_layout()
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    plt.savefig(output_path, dpi=150, bbox_inches="tight")
    plt.close()
    print(f"Saved comparative token throughput plot to: {output_path}")

def plot_latency_comparison(stages_a, stages_b, x_a, x_b, label_a, label_b, output_path):
    fig, axes = plt.subplots(2, 3, figsize=(18, 10), sharex=True)
    fig.suptitle("Latency Comparison vs Target QPS", fontsize=16)
    
    color_a = "blue"
    color_b = "red"
    
    def get_values(stages, col):
        return [r.get(col, 0.0) for r in stages]
        
    # Row 0: P50 Latency
    # Subplot 1: TTFT p50
    axes[0, 0].plot(x_a, get_values(stages_a, "TTFT p50 (s)"), "o-", color=color_a, label=f"{label_a}")
    axes[0, 0].plot(x_b, get_values(stages_b, "TTFT p50 (s)"), "x-", color=color_b, label=f"{label_b}")
    axes[0, 0].set_title("TTFT (p50)")
    axes[0, 0].set_ylabel("Latency (seconds)")
    axes[0, 0].grid(True, alpha=0.3)
    axes[0, 0].legend()
    
    # Subplot 2: TPOT p50
    axes[0, 1].plot(x_a, get_values(stages_a, "TPOT p50 (ms)"), "o-", color=color_a, label=f"{label_a}")
    axes[0, 1].plot(x_b, get_values(stages_b, "TPOT p50 (ms)"), "x-", color=color_b, label=f"{label_b}")
    axes[0, 1].set_title("TPOT (p50)")
    axes[0, 1].set_ylabel("Latency (ms)")
    axes[0, 1].grid(True, alpha=0.3)
    axes[0, 1].legend()
    
    # Subplot 3: E2E p50
    axes[0, 2].plot(x_a, get_values(stages_a, "E2E p50 (s)"), "o-", color=color_a, label=f"{label_a}")
    axes[0, 2].plot(x_b, get_values(stages_b, "E2E p50 (s)"), "x-", color=color_b, label=f"{label_b}")
    axes[0, 2].set_title("E2E Latency (p50)")
    axes[0, 2].set_ylabel("Latency (seconds)")
    axes[0, 2].grid(True, alpha=0.3)
    axes[0, 2].legend()
    
    # Row 1: P90 Latency
    # Subplot 4: TTFT p90
    axes[1, 0].plot(x_a, get_values(stages_a, "TTFT p90 (s)"), "o--", color=color_a, label=f"{label_a}")
    axes[1, 0].plot(x_b, get_values(stages_b, "TTFT p90 (s)"), "x--", color=color_b, label=f"{label_b}")
    axes[1, 0].set_title("TTFT (p90)")
    axes[1, 0].set_xlabel("Target QPS")
    axes[1, 0].set_ylabel("Latency (seconds)")
    axes[1, 0].grid(True, alpha=0.3)
    axes[1, 0].legend()
    
    # Subplot 5: TPOT p90
    axes[1, 1].plot(x_a, get_values(stages_a, "TPOT p90 (ms)"), "o--", color=color_a, label=f"{label_a}")
    axes[1, 1].plot(x_b, get_values(stages_b, "TPOT p90 (ms)"), "x--", color=color_b, label=f"{label_b}")
    axes[1, 1].set_title("TPOT (p90)")
    axes[1, 1].set_xlabel("Target QPS")
    axes[1, 1].set_ylabel("Latency (ms)")
    axes[1, 1].grid(True, alpha=0.3)
    axes[1, 1].legend()
    
    # Subplot 6: E2E p90
    axes[1, 2].plot(x_a, get_values(stages_a, "E2E p90 (s)"), "o--", color=color_a, label=f"{label_a}")
    axes[1, 2].plot(x_b, get_values(stages_b, "E2E p90 (s)"), "x--", color=color_b, label=f"{label_b}")
    axes[1, 2].set_title("E2E Latency (p90)")
    axes[1, 2].set_xlabel("Target QPS")
    axes[1, 2].set_ylabel("Latency (seconds)")
    axes[1, 2].grid(True, alpha=0.3)
    axes[1, 2].legend()
    
    plt.tight_layout()
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    plt.savefig(output_path, dpi=150, bbox_inches="tight")
    plt.close()
    print(f"Saved comparative latency plot to: {output_path}")

def plot_request_throughput_comparison(stages_a, stages_b, x_a, x_b, label_a, label_b, output_path):
    fig, axes = plt.subplots(1, 2, figsize=(14, 5))
    fig.suptitle("Request Throughput & Success Comparison vs Target QPS", fontsize=16)
    
    color_a = "blue"
    color_b = "red"
    
    # Subplot 1: Achieved QPS
    axes[0].plot(x_a, [r.get("Achieved QPS", 0.0) for r in stages_a], "o-", color=color_a, label=label_a)
    axes[0].plot(x_b, [r.get("Achieved QPS", 0.0) for r in stages_b], "x--", color=color_b, label=label_b)
    # Plot ideal line (y=x)
    max_qps = max(max(x_a) if x_a else 0, max(x_b) if x_b else 0)
    axes[0].plot([0, max_qps], [0, max_qps], "k--", alpha=0.5, label="Ideal")
    axes[0].set_title("Achieved QPS")
    axes[0].set_xlabel("Target QPS")
    axes[0].set_ylabel("QPS")
    axes[0].grid(True, alpha=0.3)
    axes[0].legend()
    
    # Subplot 2: Success Rate
    axes[1].plot(x_a, [r.get("Success Rate (%)", 0.0) for r in stages_a], "o-", color=color_a, label=label_a)
    axes[1].plot(x_b, [r.get("Success Rate (%)", 0.0) for r in stages_b], "x--", color=color_b, label=label_b)
    axes[1].set_title("Success Rate (%)")
    axes[1].set_xlabel("Target QPS")
    axes[1].set_ylabel("Percentage")
    axes[1].grid(True, alpha=0.3)
    axes[1].legend()
    
    plt.tight_layout()
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    plt.savefig(output_path, dpi=150, bbox_inches="tight")
    plt.close()
    print(f"Saved comparative request throughput plot to: {output_path}")

def plot_cpu_comparison(stages_a, stages_b, x_a, x_b, label_a, label_b, output_path):
    fig, axes = plt.subplots(1, 2, figsize=(14, 5))
    fig.suptitle("CPU Usage Comparison vs Target QPS", fontsize=16)
    
    color_a = "blue"
    color_b = "red"
    
    # Subplot 1: vLLM CPU
    x_vllm_a = [r["Target QPS"] for r in stages_a if r.get("vLLM CPU (mcores)", 0.0) > 0]
    y_vllm_a = [r.get("vLLM CPU (mcores)", 0.0) for r in stages_a if r.get("vLLM CPU (mcores)", 0.0) > 0]
    x_vllm_b = [r["Target QPS"] for r in stages_b if r.get("vLLM CPU (mcores)", 0.0) > 0]
    y_vllm_b = [r.get("vLLM CPU (mcores)", 0.0) for r in stages_b if r.get("vLLM CPU (mcores)", 0.0) > 0]
    
    if y_vllm_a:
        axes[0].plot(x_vllm_a, y_vllm_a, "o-", color=color_a, label=label_a)
    if y_vllm_b:
        axes[0].plot(x_vllm_b, y_vllm_b, "x--", color=color_b, label=label_b)
    axes[0].set_title("vLLM CPU (mcores)")
    axes[0].set_xlabel("Target QPS")
    axes[0].set_ylabel("mcores")
    axes[0].grid(True, alpha=0.3)
    axes[0].legend()
    
    # Subplot 2: EPP CPU
    x_epp_a = [r["Target QPS"] for r in stages_a if r.get("EPP CPU (mcores)", 0.0) > 0]
    y_epp_a = [r.get("EPP CPU (mcores)", 0.0) for r in stages_a if r.get("EPP CPU (mcores)", 0.0) > 0]
    x_epp_b = [r["Target QPS"] for r in stages_b if r.get("EPP CPU (mcores)", 0.0) > 0]
    y_epp_b = [r.get("EPP CPU (mcores)", 0.0) for r in stages_b if r.get("EPP CPU (mcores)", 0.0) > 0]
    
    if y_epp_a:
        axes[1].plot(x_epp_a, y_epp_a, "o-", color=color_a, label=label_a)
    if y_epp_b:
        axes[1].plot(x_epp_b, y_epp_b, "x--", color=color_b, label=label_b)
    axes[1].set_title("EPP CPU (mcores)")
    axes[1].set_xlabel("Target QPS")
    axes[1].set_ylabel("mcores")
    axes[1].grid(True, alpha=0.3)
    axes[1].legend()
    
    plt.tight_layout()
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    plt.savefig(output_path, dpi=150, bbox_inches="tight")
    plt.close()
    print(f"Saved comparative CPU plot to: {output_path}")

def main():
    parser = argparse.ArgumentParser(description="Compare metrics from two runs vs QPS.")
    parser.add_argument("ladder_csv_a", help="Path to extract_poisson.csv or run directory for Run A")
    parser.add_argument("ladder_csv_b", nargs="?", default=None, help="Optional path to extract_poisson.csv or run directory for Run B")
    parser.add_argument("output_base_path", nargs="?", default=None, help="Base path for output plots (e.g. results/detailed.png)")
    parser.add_argument("label_a", nargs="?", default="Run A", help="Label for Run A")
    parser.add_argument("label_b", nargs="?", default="Run B", help="Label for Run B")
    parser.add_argument("--epp-csv-a", help="Path to extracted_epp_metrics.csv for Run A (optional)")
    parser.add_argument("--epp-csv-b", help="Path to extracted_epp_metrics.csv for Run B (optional)")
    
    parser.add_argument(
        "--output-dir", "-o",
        default=None,
        help="Optional directory to save output PNG files."
    )
    
    args = parser.parse_args()

    csv_a = args.ladder_csv_a
    run_dir_a = csv_a if os.path.isdir(csv_a) else os.path.dirname(csv_a)
    if os.path.isdir(csv_a):
        csv_a = os.path.join(csv_a, "extract_poisson.csv")

    if args.output_dir:
        output_base_path = os.path.join(args.output_dir, "latency_by_qps.png")
    elif args.output_base_path:
        output_base_path = args.output_base_path
    else:
        output_base_path = os.path.join(run_dir_a, "plots", "latency", "latency_by_qps.png")

    if not os.path.exists(csv_a):
        print(f"⚠️ Warning: CSV file '{csv_a}' not found. Skipping latency by QPS plot.", file=sys.stderr)
        return

    csv_b = args.ladder_csv_b
    if csv_b and os.path.isdir(csv_b):
        csv_b = os.path.join(csv_b, "extract_poisson.csv")
    
    data_ladder_a = read_csv(csv_a)
    data_ladder_b = read_csv(csv_b) if (csv_b and os.path.exists(csv_b)) else []
    
    data_epp_a = read_csv(args.epp_csv_a) if args.epp_csv_a else []
    data_epp_b = read_csv(args.epp_csv_b) if args.epp_csv_b else []
    
    stages_a = merge_metrics(data_ladder_a, data_epp_a)
    stages_b = merge_metrics(data_ladder_b, data_epp_b)
    
    if not stages_a or not stages_b:
        print("Error: No data found to plot.", file=sys.stderr)
        sys.exit(1)
        
    x_a = [r["Target QPS"] for r in stages_a]
    x_b = [r["Target QPS"] for r in stages_b]
    
    base_dir = os.path.dirname(args.output_base_path)
    base_name = os.path.basename(args.output_base_path)
    name_no_ext, ext = os.path.splitext(base_name)
    
    latency_out = os.path.join(base_dir, f"{name_no_ext}_latency{ext}")
    token_throughput_out = os.path.join(base_dir, f"{name_no_ext}_token_throughput{ext}")
    req_throughput_out = os.path.join(base_dir, f"{name_no_ext}_throughput{ext}")
    cpu_out = os.path.join(base_dir, f"{name_no_ext}_cpu{ext}")
    
    print("📊 Plotting comparative latency curves...")
    plot_latency_comparison(stages_a, stages_b, x_a, x_b, args.label_a, args.label_b, latency_out)
    
    print("📊 Plotting comparative token throughput curves...")
    plot_token_throughput_comparison(stages_a, stages_b, x_a, x_b, args.label_a, args.label_b, token_throughput_out)
    
    print("📊 Plotting comparative request throughput curves...")
    plot_request_throughput_comparison(stages_a, stages_b, x_a, x_b, args.label_a, args.label_b, req_throughput_out)
    
    print("📊 Plotting comparative CPU curves...")
    plot_cpu_comparison(stages_a, stages_b, x_a, x_b, args.label_a, args.label_b, cpu_out)

if __name__ == "__main__":
    main()
