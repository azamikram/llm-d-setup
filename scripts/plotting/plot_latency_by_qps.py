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

def plot_percentile_detailed(stages_a, stages_b, x_a, x_b, label_a, label_b, pct, output_path):
    pct_lower = pct.lower()
    col_ttft = f"TTFT {pct_lower} (s)"
    col_tpot = f"TPOT {pct_lower} (ms)"
    col_e2e = f"E2E {pct_lower} (s)"
    
    fig, axes = plt.subplots(1, 3, figsize=(18, 5))
    
    color_a = "blue"
    color_b = "red"
    
    def get_values(stages, col):
        return [r.get(col, 0.0) for r in stages]
        
    # 1. TTFT
    axes[0].plot(x_a, get_values(stages_a, col_ttft), "o-", color=color_a, label=f"{label_a} TTFT {pct}")
    axes[0].plot(x_b, get_values(stages_b, col_ttft), "x--", color=color_b, label=f"{label_b} TTFT {pct}")
    axes[0].set_title(f"TTFT Latency ({pct})")
    axes[0].set_xlabel("Target QPS")
    axes[0].set_ylabel("Latency (seconds)")
    axes[0].grid(True, alpha=0.3)
    axes[0].legend()
    
    # 2. TPOT
    axes[1].plot(x_a, get_values(stages_a, col_tpot), "o-", color=color_a, label=f"{label_a} TPOT {pct}")
    axes[1].plot(x_b, get_values(stages_b, col_tpot), "x--", color=color_b, label=f"{label_b} TPOT {pct}")
    axes[1].set_title(f"TPOT ({pct})")
    axes[1].set_xlabel("Target QPS")
    axes[1].set_ylabel("TPOT (ms)")
    axes[1].grid(True, alpha=0.3)
    axes[1].legend()
    
    # 3. E2E
    axes[2].plot(x_a, get_values(stages_a, col_e2e), "o-", color=color_a, label=f"{label_a} E2E {pct}")
    axes[2].plot(x_b, get_values(stages_b, col_e2e), "x--", color=color_b, label=f"{label_b} E2E {pct}")
    axes[2].set_title(f"E2E Latency ({pct})")
    axes[2].set_xlabel("Target QPS")
    axes[2].set_ylabel("Latency (seconds)")
    axes[2].grid(True, alpha=0.3)
    axes[2].legend()
    
    plt.tight_layout()
    
    dir_name = os.path.dirname(output_path)
    if dir_name:
        os.makedirs(dir_name, exist_ok=True)
    plt.savefig(output_path, dpi=150, bbox_inches="tight")
    plt.close()
    print(f"Saved comparative plot to: {output_path}")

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
    
    percentiles = ["p50", "p90", "p99"]
    for pct in percentiles:
        out_name = f"{name_no_ext}_{pct}{ext}"
        out_path = os.path.join(base_dir, out_name)
        print(f"📊 Plotting comparative {pct.upper()} detailed curves...")
        plot_percentile_detailed(stages_a, stages_b, x_a, x_b, label_a, label_b, pct.upper(), out_path)

if __name__ == "__main__":
    main()
