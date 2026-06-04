#!/usr/bin/env python3
import csv
import sys
import os
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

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

def plot_throughput_comparison(stages_a, stages_b, x_a, x_b, label_a, label_b, output_path):
    fig, axes = plt.subplots(1, 3, figsize=(18, 5))
    fig.suptitle("Throughput Comparison vs Target QPS", fontsize=16)
    
    color_a = "blue"
    color_b = "red"
    
    def get_values(stages, col):
        if col == "Total t/s":
            # Fallback if "Total t/s" is not in CSV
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
    print(f"Saved comparative throughput plot to: {output_path}")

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

def main():
    if len(sys.argv) < 4:
        print("Usage: python3 plot_comparison.py <csv_a> <csv_b> <output_base_path> [label_a] [label_b]", file=sys.stderr)
        sys.exit(1)
        
    csv_a = sys.argv[1]
    csv_b = sys.argv[2]
    output_base_path = sys.argv[3]
    label_a = sys.argv[4] if len(sys.argv) > 4 else "A"
    label_b = sys.argv[5] if len(sys.argv) > 5 else "B"
    
    if not os.path.exists(csv_a) or not os.path.exists(csv_b):
        print("Error: One or both CSV files not found.", file=sys.stderr)
        sys.exit(1)
        
    data_a = read_csv(csv_a)
    data_b = read_csv(csv_b)
    
    # Filter stages > 0
    stages_a = [r for r in data_a if int(r.get("Stage", 0)) > 0]
    stages_b = [r for r in data_b if int(r.get("Stage", 0)) > 0]
    
    # Sort by Target QPS
    stages_a.sort(key=lambda x: x["Target QPS"])
    stages_b.sort(key=lambda x: x["Target QPS"])
    
    x_a = [r["Target QPS"] for r in stages_a]
    x_b = [r["Target QPS"] for r in stages_b]
    
    base_dir = os.path.dirname(output_base_path)
    base_name = os.path.basename(output_base_path)
    name_no_ext, ext = os.path.splitext(base_name)
    
    latency_out_path = os.path.join(base_dir, f"{name_no_ext}_latency{ext}")
    throughput_out_path = os.path.join(base_dir, f"{name_no_ext}_throughput{ext}")
    
    print("📊 Plotting comparative latency curves...")
    plot_latency_comparison(stages_a, stages_b, x_a, x_b, label_a, label_b, latency_out_path)
    
    print("📊 Plotting comparative throughput curves...")
    plot_throughput_comparison(stages_a, stages_b, x_a, x_b, label_a, label_b, throughput_out_path)

if __name__ == "__main__":
    main()
