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

def read_csv(path):
    data = []
    if not os.path.exists(path):
        return data
    try:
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
    except Exception as e:
        print(f"Error reading CSV {path}: {e}", file=sys.stderr)
    return data

def parse_ladder_csv(csv_path):
    stages = []
    data = read_csv(csv_path)
    for row in data:
        stages.append({
            "Stage": int(row.get("Stage", -1)),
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
        })
    return stages

def parse_epp_csv(csv_path):
    stages = []
    data = read_csv(csv_path)
    for row in data:
        stages.append({
            "Stage": int(row.get("Stage", -1)),
            "EPP CPU (mcores)": float(row.get("EPP CPU (mcores)", 0) or 0),
            "EPP Envoy CPU (mcores)": float(row.get("EPP Envoy CPU (mcores)", 0) or 0),
            "Sched Latency p90 (ms)": float(row.get("Sched Latency p90 (ms)", 0) or 0),
        })
    return stages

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
    
    all_data = []
    
    for d in interval_dirs:
        dirname = os.path.basename(d)
        match = re.match(r'^interval_(\d+)$', dirname)
        if not match:
            continue
        interval = int(match.group(1))
        
        csv_path = os.path.join(d, "extracted_ladder_metrics.csv")
        ladder_stages = parse_ladder_csv(csv_path)
        
        epp_csv_path = os.path.join(d, "extracted_epp_metrics.csv")
        epp_stages = parse_epp_csv(epp_csv_path)
        
        # Merge on Stage
        merged_stages = {}
        for s in ladder_stages:
            stage_num = s["Stage"]
            if stage_num > 0: # Skip warmup
                s["Interval (ms)"] = interval
                merged_stages[stage_num] = s
                
        for s in epp_stages:
            stage_num = s["Stage"]
            if stage_num in merged_stages:
                merged_stages[stage_num].update({
                    "EPP CPU (mcores)": s.get("EPP CPU (mcores)", 0.0),
                    "EPP Envoy CPU (mcores)": s.get("EPP Envoy CPU (mcores)", 0.0),
                    "Sched Latency p90 (ms)": s.get("Sched Latency p90 (ms)", 0.0),
                })
                
        # Fill defaults for EPP if missing
        for s_num, s_data in merged_stages.items():
            if "EPP CPU (mcores)" not in s_data:
                s_data.update({
                    "EPP CPU (mcores)": 0.0,
                    "EPP Envoy CPU (mcores)": 0.0,
                    "Sched Latency p90 (ms)": 0.0,
                })
            all_data.append(s_data)
            
    # Filter for the summary stage
    sweep_data = [row for row in all_data if row["Stage"] == args.stage]
            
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
    
    # --- Generate QPS Scaling Plots ---
    output_dir = os.path.dirname(args.output) or "."
    
    # Group by interval for QPS scaling plots
    datasets = {}
    for row in all_data:
        interval = row["Interval (ms)"]
        if interval not in datasets:
            datasets[interval] = []
        datasets[interval].append(row)
        
    # Sort stages within each interval by QPS
    for interval in datasets:
        datasets[interval].sort(key=lambda x: x["Target QPS"])
        
    # We will use a colormap to get distinct colors for each interval
    cmap = plt.get_cmap("viridis")
    sorted_intervals = sorted(list(datasets.keys()))
    num_intervals = len(sorted_intervals)
    colors = {interval: cmap(i / max(1, num_intervals - 1)) for i, interval in enumerate(sorted_intervals)}
    
    # Plot 1: Latency vs QPS (TTFT p90, TPOT p90, E2E p90)
    fig_lat, axes_lat = plt.subplots(1, 3, figsize=(18, 5))
    fig_lat.suptitle("Latency Metrics vs Target QPS (by Interval)", fontsize=16)
    
    for interval in sorted_intervals:
        data = datasets[interval]
        x = [r["Target QPS"] for r in data]
        label = f"{interval}ms"
        color = colors[interval]
        
        axes_lat[0].plot(x, [r.get("TTFT p90 (s)", 0.0) for r in data], "o-", color=color, label=label)
        axes_lat[1].plot(x, [r.get("TPOT p90 (ms)", 0.0) for r in data], "x-", color=color, label=label)
        axes_lat[2].plot(x, [r.get("E2E p90 (s)", 0.0) for r in data], "s-", color=color, label=label)
        
    axes_lat[0].set_title("TTFT p90 (s)")
    axes_lat[0].set_xlabel("Target QPS")
    axes_lat[0].set_ylabel("Seconds")
    axes_lat[0].grid(True, alpha=0.3)
    axes_lat[0].legend()
    
    axes_lat[1].set_title("TPOT p90 (ms)")
    axes_lat[1].set_xlabel("Target QPS")
    axes_lat[1].set_ylabel("Milliseconds")
    axes_lat[1].grid(True, alpha=0.3)
    axes_lat[1].legend()
    
    axes_lat[2].set_title("E2E p90 (s)")
    axes_lat[2].set_xlabel("Target QPS")
    axes_lat[2].set_ylabel("Seconds")
    axes_lat[2].grid(True, alpha=0.3)
    axes_lat[2].legend()
    
    plt.tight_layout()
    lat_out = os.path.join(output_dir, "qps_scaling_latency.png")
    plt.savefig(lat_out, dpi=150, bbox_inches="tight")
    plt.close()
    print(f"Saved QPS scaling latency plot to: {lat_out}")
    
    # Plot 2: CPU vs QPS (vLLM CPU, EPP CPU)
    fig_cpu, axes_cpu = plt.subplots(1, 2, figsize=(14, 5))
    fig_cpu.suptitle("CPU Usage vs Target QPS (by Interval)", fontsize=16)
    
    for interval in sorted_intervals:
        data = datasets[interval]
        color = colors[interval]
        label = f"{interval}ms"
        
        # Filter out rows where CPU is 0 (failed queries) to avoid plotting false 0s
        x_vllm = [r["Target QPS"] for r in data if r.get("vLLM CPU (mcores)", 0.0) > 0]
        y_vllm = [r.get("vLLM CPU (mcores)", 0.0) for r in data if r.get("vLLM CPU (mcores)", 0.0) > 0]
        if y_vllm:
            axes_cpu[0].plot(x_vllm, y_vllm, "o-", color=color, label=label)
            
        x_epp = [r["Target QPS"] for r in data if r.get("EPP CPU (mcores)", 0.0) > 0]
        y_epp = [r.get("EPP CPU (mcores)", 0.0) for r in data if r.get("EPP CPU (mcores)", 0.0) > 0]
        if y_epp:
            axes_cpu[1].plot(x_epp, y_epp, "x-", color=color, label=label)
            
    axes_cpu[0].set_title("vLLM CPU (mcores)")
    axes_cpu[0].set_xlabel("Target QPS")
    axes_cpu[0].set_ylabel("mcores")
    axes_cpu[0].grid(True, alpha=0.3)
    axes_cpu[0].legend()
    
    axes_cpu[1].set_title("EPP CPU (mcores)")
    axes_cpu[1].set_xlabel("Target QPS")
    axes_cpu[1].set_ylabel("mcores")
    axes_cpu[1].grid(True, alpha=0.3)
    axes_cpu[1].legend()
    
    plt.tight_layout()
    cpu_out = os.path.join(output_dir, "qps_scaling_cpu.png")
    plt.savefig(cpu_out, dpi=150, bbox_inches="tight")
    plt.close()
    print(f"Saved QPS scaling CPU plot to: {cpu_out}")
    
    # Plot 3: Throughput & Success Rate vs QPS
    fig_tp, axes_tp = plt.subplots(1, 2, figsize=(14, 5))
    fig_tp.suptitle("Throughput & Success vs Target QPS (by Interval)", fontsize=16)
    
    for interval in sorted_intervals:
        data = datasets[interval]
        x = [r["Target QPS"] for r in data]
        label = f"{interval}ms"
        color = colors[interval]
        
        axes_tp[0].plot(x, [r.get("Achieved QPS", 0.0) for r in data], "o-", color=color, label=label)
        axes_tp[1].plot(x, [r.get("Success Rate (%)", 0.0) for r in data], "s-", color=color, label=label)
        
    axes_tp[0].set_title("Achieved QPS")
    axes_tp[0].set_xlabel("Target QPS")
    axes_tp[0].set_ylabel("QPS")
    axes_tp[0].grid(True, alpha=0.3)
    axes_tp[0].legend()
    
    axes_tp[1].set_title("Success Rate (%)")
    axes_tp[1].set_xlabel("Target QPS")
    axes_tp[1].set_ylabel("Percentage")
    axes_tp[1].grid(True, alpha=0.3)
    axes_tp[1].legend()
    
    plt.tight_layout()
    tp_out = os.path.join(output_dir, "qps_scaling_throughput.png")
    plt.savefig(tp_out, dpi=150, bbox_inches="tight")
    plt.close()
    print(f"Saved QPS scaling throughput plot to: {tp_out}")

if __name__ == "__main__":
    main()
