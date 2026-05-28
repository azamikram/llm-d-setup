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

def main():
    if len(sys.argv) < 3:
        print("Usage: python3 plot_comparison.py <csv_a> <csv_b> <output_png> [label_a] [label_b]", file=sys.stderr)
        sys.exit(1)
        
    csv_a = sys.argv[1]
    csv_b = sys.argv[2]
    output_png = sys.argv[3]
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
    
    fig, axes = plt.subplots(2, 2, figsize=(15, 11))
    ax = axes.flatten()
    
    # Colors
    color_a_p50, color_a_p90 = "blue", "darkblue"
    color_b_p50, color_b_p90 = "red", "darkred"
    
    # 1. TTFT Latency
    ax[0].plot(x_a, [r["TTFT p50 (s)"] for r in stages_a], "o-", color=color_a_p50, label=f"{label_a} TTFT p50")
    ax[0].plot(x_a, [r["TTFT p90 (s)"] for r in stages_a], "x-", color=color_a_p90, label=f"{label_a} TTFT p90")
    ax[0].plot(x_b, [r["TTFT p50 (s)"] for r in stages_b], "o--", color=color_b_p50, label=f"{label_b} TTFT p50")
    ax[0].plot(x_b, [r["TTFT p90 (s)"] for r in stages_b], "x--", color=color_b_p90, label=f"{label_b} TTFT p90")
    ax[0].set_title("TTFT Latency vs Target QPS")
    ax[0].set_xlabel("Target QPS")
    ax[0].set_ylabel("Latency (seconds)")
    ax[0].grid(True, alpha=0.3)
    ax[0].legend()
    
    # 2. TPOT Latency
    ax[1].plot(x_a, [r["TPOT p50 (ms)"] for r in stages_a], "o-", color=color_a_p50, label=f"{label_a} TPOT p50")
    ax[1].plot(x_a, [r["TPOT p90 (ms)"] for r in stages_a], "x-", color=color_a_p90, label=f"{label_a} TPOT p90")
    ax[1].plot(x_b, [r["TPOT p50 (ms)"] for r in stages_b], "o--", color=color_b_p50, label=f"{label_b} TPOT p50")
    ax[1].plot(x_b, [r["TPOT p90 (ms)"] for r in stages_b], "x--", color=color_b_p90, label=f"{label_b} TPOT p90")
    ax[1].set_title("TPOT vs Target QPS")
    ax[1].set_xlabel("Target QPS")
    ax[1].set_ylabel("TPOT (milliseconds)")
    ax[1].grid(True, alpha=0.3)
    ax[1].legend()
    
    # 3. Token Throughput (Output Tokens/s)
    ax[2].plot(x_a, [r["Output t/s"] for r in stages_a], "o-", color="blue", label=f"{label_a} Output t/s")
    ax[2].plot(x_b, [r["Output t/s"] for r in stages_b], "s--", color="red", label=f"{label_b} Output t/s")
    ax[2].set_title("Token Output Throughput")
    ax[2].set_xlabel("Target QPS")
    ax[2].set_ylabel("Tokens per Second")
    ax[2].grid(True, alpha=0.3)
    ax[2].legend()
    
    # 4. Cache hit rates & KV Cache footprints
    ax3_twin = ax[3].twinx()
    line1 = ax[3].plot(x_a, [r["Prefix Hit Rate (%)"] for r in stages_a], "o-", color="blue", label=f"{label_a} Prefix Hit Rate")
    line2 = ax[3].plot(x_b, [r["Prefix Hit Rate (%)"] for r in stages_b], "x--", color="red", label=f"{label_b} Prefix Hit Rate")
    line3 = ax3_twin.plot(x_a, [r["KV Cache Mean (%)"] for r in stages_a], "s-.", color="cyan", label=f"{label_a} KV Cache Mean")
    line4 = ax3_twin.plot(x_b, [r["KV Cache Mean (%)"] for r in stages_b], "s--", color="orange", label=f"{label_b} KV Cache Mean")
    
    ax[3].set_title("Prefix Cache Hits vs KV Cache Footprint")
    ax[3].set_xlabel("Target QPS")
    ax[3].set_ylabel("Prefix Hit Rate (%)")
    ax3_twin.set_ylabel("KV Cache Mean (%)")
    ax[3].grid(True, alpha=0.3)
    
    # Combine legends
    lns = line1 + line2 + line3 + line4
    labs = [l.get_label() for l in lns]
    ax[3].legend(lns, labs, loc=0)
    
    plt.tight_layout()
    plt.savefig(output_png, dpi=150, bbox_inches="tight")
    print(f"Saved comparative plot to: {output_png}")

if __name__ == "__main__":
    main()
