#!/usr/bin/env python3
import argparse
import os
import sys
import csv
import glob
import re

try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    HAS_MATPLOTLIB = True
except ImportError:
    HAS_MATPLOTLIB = False

def parse_ladder_csv(csv_path, target_stage=1):
    if not os.path.exists(csv_path):
        print(f"Warning: CSV file not found: {csv_path}", file=sys.stderr)
        return None
    try:
        with open(csv_path, 'r') as f:
            reader = csv.DictReader(f)
            for row in reader:
                if int(row.get("Stage", -1)) == target_stage:
                    return {
                        "Target QPS": float(row.get("Target QPS", 0) or 0),
                        "Achieved QPS": float(row.get("Achieved QPS", 0) or 0),
                        "Success Rate (%)": float(row.get("Success Rate (%)", 0) or 0),
                        "TTFT p50 (s)": float(row.get("TTFT p50 (s)", 0) or 0),
                        "TTFT p90 (s)": float(row.get("TTFT p90 (s)", 0) or 0),
                        "TTFT p99 (s)": float(row.get("TTFT p99 (s)", 0) or 0),
                        "TPOT p50 (ms)": float(row.get("TPOT p50 (ms)", 0) or 0),
                        "TPOT p90 (ms)": float(row.get("TPOT p90 (ms)", 0) or 0),
                        "TPOT p99 (ms)": float(row.get("TPOT p99 (ms)", 0) or 0),
                        "E2E p50 (s)": float(row.get("E2E p50 (s)", 0) or 0),
                        "E2E p90 (s)": float(row.get("E2E p90 (s)", 0) or 0),
                        "E2E p99 (s)": float(row.get("E2E p99 (s)", 0) or 0),
                        "vLLM CPU (mcores)": float(row.get("vLLM CPU (mcores)", 0) or 0),
                    }
    except Exception as e:
        print(f"Error parsing CSV {csv_path}: {e}", file=sys.stderr)
    return None

def parse_epp_csv(csv_path, target_stage=1):
    if not os.path.exists(csv_path):
        return None
    try:
        with open(csv_path, 'r') as f:
            reader = csv.DictReader(f)
            for row in reader:
                if int(row.get("Stage", -1)) == target_stage:
                    return {
                        "EPP CPU (mcores)": float(row.get("EPP CPU (mcores)", 0) or 0),
                        "EPP Envoy CPU (mcores)": float(row.get("EPP Envoy CPU (mcores)", 0) or 0),
                        "Sched Latency p90 (ms)": float(row.get("Sched Latency p90 (ms)", 0) or 0),
                    }
    except Exception as e:
        print(f"Error parsing EPP CSV {csv_path}: {e}", file=sys.stderr)
    return None

def main():
    parser = argparse.ArgumentParser(
        description="Aggregate and plot sweep results over different refresh intervals."
    )
    parser.add_argument(
        "--sweep-dir",
        required=True,
        help="Path to the sweep output directory containing interval_* subfolders."
    )
    parser.add_argument(
        "--stage",
        type=int,
        default=1,
        help="Stage number to extract metrics from (default: 1)"
    )
    parser.add_argument(
        "--output",
        default="sweep_metrics.png",
        help="Output filename for the generated summary plot."
    )
    
    args = parser.parse_args()
    
    # Find all interval directories
    pattern = os.path.join(args.sweep_dir, "interval_*")
    interval_dirs = glob.glob(pattern)
    
    sweep_data = []
    
    for d in interval_dirs:
        dirname = os.path.basename(d)
        match = re.match(r'^interval_(\d+)$', dirname)
        if not match:
            continue
        interval = int(match.group(1))
        
        csv_path = os.path.join(d, "extracted_ladder_metrics.csv")
        metrics = parse_ladder_csv(csv_path, args.stage)
        
        epp_csv_path = os.path.join(d, "extracted_epp_metrics.csv")
        epp_metrics = parse_epp_csv(epp_csv_path, args.stage)
        
        if metrics:
            metrics["Interval (ms)"] = interval
            if epp_metrics:
                metrics.update(epp_metrics)
            else:
                metrics["EPP CPU (mcores)"] = 0.0
                metrics["EPP Envoy CPU (mcores)"] = 0.0
                metrics["Sched Latency p90 (ms)"] = 0.0
            sweep_data.append(metrics)
            
    if not sweep_data:
        print("Error: No metrics could be extracted from sweep directory.", file=sys.stderr)
        sys.exit(1)
        
    # Sort by Interval ascending
    sweep_data.sort(key=lambda x: x["Interval (ms)"])
    
    # Write aggregated CSV
    summary_csv = os.path.join(args.sweep_dir, "sweep_summary.csv")
    headers = ["Interval (ms)", "Target QPS", "Achieved QPS", "Success Rate (%)", 
               "TTFT p50 (s)", "TTFT p90 (s)", "TTFT p99 (s)",
               "TPOT p50 (ms)", "TPOT p90 (ms)", "TPOT p99 (ms)",
               "E2E p50 (s)", "E2E p90 (s)", "E2E p99 (s)",
               "vLLM CPU (mcores)", "EPP CPU (mcores)", "EPP Envoy CPU (mcores)", "Sched Latency p90 (ms)"]
    with open(summary_csv, 'w', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=headers)
        writer.writeheader()
        for row in sweep_data:
            writer.writerow({k: row[k] for k in headers})
            
    print(f"Saved aggregated sweep summary to: {summary_csv}")
    
    # Print aggregated table to console
    print("\n### Aggregated Interval Sweep Summary Table:\n")
    print(f"{'Interval (ms)':<15} | {'TTFT p90':<10} | {'TPOT p90':<10} | {'E2E p90':<10} | {'vLLM CPU':<10} | {'EPP CPU':<10} | {'Sched p90':<10}")
    print("-" * 90)
    for row in sweep_data:
        print(f"{row['Interval (ms)']:<15} | {row['TTFT p90 (s)']:<10.3f} | {row['TPOT p90 (ms)']:<10.1f} | {row['E2E p90 (s)']:<10.2f} | {row.get('vLLM CPU (mcores)', 0):<10.0f} | {row.get('EPP CPU (mcores)', 0):<10.0f} | {row.get('Sched Latency p90 (ms)', 0):<10.1f}")
        
    if not HAS_MATPLOTLIB:
        print("\nWarning: matplotlib not available. Skipping plot generation.", file=sys.stderr)
        return
        
    # Plotting
    intervals = [d["Interval (ms)"] for d in sweep_data]
    
    fig, axes = plt.subplots(2, 2, figsize=(14, 10))
    ax = axes.flatten()
    
    # Plot 1: TTFT
    ax[0].plot(intervals, [d["TTFT p50 (s)"] for d in sweep_data], "o-", label="TTFT p50 (s)")
    ax[0].plot(intervals, [d["TTFT p90 (s)"] for d in sweep_data], "x--", label="TTFT p90 (s)")
    ax[0].set_title("Time to First Token (TTFT) vs Refresh Interval")
    ax[0].set_xlabel("Refresh Metrics Interval (ms)")
    ax[0].set_ylabel("Latency (seconds)")
    ax[0].grid(True, alpha=0.3)
    ax[0].legend()
    
    # Plot 2: TPOT
    ax[1].plot(intervals, [d["TPOT p50 (ms)"] for d in sweep_data], "o-", color="green", label="TPOT p50 (ms)")
    ax[1].plot(intervals, [d["TPOT p90 (ms)"] for d in sweep_data], "x--", color="red", label="TPOT p90 (ms)")
    ax[1].set_title("Time Per Output Token (TPOT) vs Refresh Interval")
    ax[1].set_xlabel("Refresh Metrics Interval (ms)")
    ax[1].set_ylabel("TPOT (milliseconds)")
    ax[1].grid(True, alpha=0.3)
    ax[1].legend()
    
    # Plot 3: E2E Latency
    ax[2].plot(intervals, [d["E2E p50 (s)"] for d in sweep_data], "o-", color="darkorange", label="E2E p50 (s)")
    ax[2].plot(intervals, [d["E2E p90 (s)"] for d in sweep_data], "x--", color="crimson", label="E2E p90 (s)")
    ax[2].set_title("End-to-End Latency vs Refresh Interval")
    ax[2].set_xlabel("Refresh Metrics Interval (ms)")
    ax[2].set_ylabel("Latency (seconds)")
    ax[2].grid(True, alpha=0.3)
    ax[2].legend()
    
    # Plot 4: Success Rate & Achieved QPS
    ax3_twin = ax[3].twinx()
    line1 = ax[3].plot(intervals, [d["Achieved QPS"] for d in sweep_data], "o-", color="blue", label="Achieved QPS")
    line2 = ax3_twin.plot(intervals, [d["Success Rate (%)"] for d in sweep_data], "s--", color="purple", label="Success Rate (%)")
    ax[3].set_title("System Throughput & Success Rate vs Refresh Interval")
    ax[3].set_xlabel("Refresh Metrics Interval (ms)")
    ax[3].set_ylabel("Achieved QPS")
    ax3_twin.set_ylabel("Success Rate (%)")
    ax[3].grid(True, alpha=0.3)
    
    lns = line1 + line2
    labs = [l.get_label() for l in lns]
    ax[3].legend(lns, labs, loc=0)
    
    plt.tight_layout()
    plt.savefig(args.output, dpi=150, bbox_inches="tight")
    print(f"\nSaved summary plot to: {args.output}")

if __name__ == "__main__":
    main()
