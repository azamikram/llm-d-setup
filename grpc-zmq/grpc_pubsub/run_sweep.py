#!/usr/bin/env python3
"""Automated Kubernetes parameter sweep runner for gRPC Pub/Sub benchmarks.

Sweeps through configurable message publish intervals, deploys subscriber/publisher
pods to Kubernetes, collects microsecond arrival telemetry from subscriber logs,
generates time-series/histogram plots, and records summary statistics in CSV.
"""

import subprocess
import time
import json
import csv
import os
import numpy as np
import matplotlib.pyplot as plt

# Benchmark intervals in milliseconds to evaluate
INTERVALS_MS = [0.1, 0.5, 1.0, 5.0, 10.0]
DURATION_SEC = 60
NAMESPACE = "grpc-ns"
TEMPLATE_PATH = "kubernetes.yaml.template"
CONFIG_PATH = "kubernetes.yaml"
CSV_PATH = "sweep_results.csv"

def run_cmd(cmd, shell=False):
    res = subprocess.run(cmd, shell=shell, capture_output=True, text=True)
    if res.returncode != 0:
        raise Exception(f"Command failed: {cmd}\nError: {res.stderr}")
    return res.stdout.strip()

def get_subscriber_pod():
    cmd = ["kubectl", "get", "pods", "-n", NAMESPACE, "-l", "app=subscriber", "-o", "jsonpath={.items[0].metadata.name}"]
    return run_cmd(cmd)

def poll_subscriber_logs(pod_name, timeout=60):
    start_time = time.time()
    while time.time() - start_time < timeout:
        try:
            logs = run_cmd(["kubectl", "logs", "-n", NAMESPACE, pod_name])
            if "=== BENCHMARK DATA END ===" in logs:
                return logs
        except Exception as e:
            pass
        time.sleep(2)
    raise TimeoutError(f"Timed out waiting for benchmark logs from pod {pod_name}")

def parse_benchmark_data(logs):
    all_blocks = []
    current_block = []
    in_data_block = False

    for line in logs.splitlines():
        if "=== BENCHMARK DATA START ===" in line:
            in_data_block = True
            current_block = []
            continue
        if "=== BENCHMARK DATA END ===" in line:
            in_data_block = False
            if current_block:
                all_blocks.append(current_block)
            continue
        if in_data_block:
            current_block.append(line.strip())

    if not all_blocks:
        raise ValueError("No benchmark data found in logs")

    latest_block = all_blocks[-1]
    raw_data = "".join(latest_block)
    deltas_us = json.loads(raw_data)
    return np.array(deltas_us)

def plot_data(deltas_us, interval_ms, output_path):
    deltas_ms = deltas_us / 1000.0
    mean_val = np.mean(deltas_ms)
    p99 = np.percentile(deltas_ms, 99)
    count = len(deltas_ms)

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(15, 6))

    cumulative_time_ms = np.cumsum(deltas_ms)
    cumulative_time_sec = cumulative_time_ms / 1000.0
    
    ax1.plot(cumulative_time_sec, deltas_ms, color="#1f77b4", alpha=0.6, linewidth=0.5)
    ax1.axhline(y=mean_val, color="r", linestyle="--", label=f"Mean ({mean_val:.2f} ms)")
    ax1.set_title("Message Delta Over Time")
    ax1.set_xlabel("Elapsed Time (seconds)")
    ax1.set_ylabel("Delta (milliseconds)")
    ax1.grid(True, linestyle=":", alpha=0.6)
    ax1.legend()

    ax2.hist(deltas_ms, bins=100, color="#2ca02c", alpha=0.7, log=True)
    ax2.axvline(x=mean_val, color="r", linestyle="--", label=f"Mean ({mean_val:.2f} ms)")
    ax2.axvline(x=p99, color="orange", linestyle=":", label=f"p99 ({p99:.2f} ms)")
    ax2.set_title("Delta Distribution (Jitter)")
    ax2.set_xlabel("Delta (milliseconds)")
    ax2.set_ylabel("Frequency (Log Scale)")
    ax2.grid(True, linestyle=":", alpha=0.6)
    ax2.legend()

    plt.suptitle(f"gRPC Pub/Sub Benchmark (Target: {interval_ms} ms, Samples: {count})\nAvg Interval: {mean_val:.3f} ms", fontsize=14)
    plt.tight_layout()
    plt.savefig(output_path, dpi=300)
    plt.close()

def main():
    print(f"Starting gRPC sweep for intervals (ms): {INTERVALS_MS}")
    
    print(f"Ensuring namespace {NAMESPACE} exists...")
    subprocess.run(["kubectl", "create", "namespace", NAMESPACE], capture_output=True)

    results = []

    with open(TEMPLATE_PATH, "r") as f:
        template = f.read()

    for interval_ms in INTERVALS_MS:
        print(f"\n--- Running gRPC Experiment: Interval {interval_ms} ms ---")
        
        interval_sec = interval_ms / 1000.0
        interval_sec_str = f"{interval_sec:.6f}"

        config = template.replace("{{INTERVAL}}", interval_sec_str)
        config = config.replace("{{DURATION}}", str(DURATION_SEC))

        with open(CONFIG_PATH, "w") as f:
            f.write(config)

        print("Deploying to Kubernetes...")
        run_cmd(["kubectl", "apply", "-f", CONFIG_PATH])

        print("Waiting for pods to be ready...")
        run_cmd(["kubectl", "wait", f"--namespace={NAMESPACE}", "--for=condition=Ready", "pods", "--all", "--timeout=60s"])

        pod_name = get_subscriber_pod()
        print(f"Subscriber pod: {pod_name}")

        print(f"Waiting for benchmark to complete ({DURATION_SEC}s)...")
        try:
            logs = poll_subscriber_logs(pod_name, timeout=DURATION_SEC + 30)
            print("Benchmark completed. Parsing logs...")
            deltas_us = parse_benchmark_data(logs)
            
            mean_ms = np.mean(deltas_us) / 1000.0
            p99_ms = np.percentile(deltas_us, 99) / 1000.0
            
            print(f"Results for {interval_ms}ms: Mean = {mean_ms:.4f} ms, P99 = {p99_ms:.4f} ms")
            results.append({
                'interval_ms': interval_ms,
                'mean_latency_ms': mean_ms,
                'p99_latency_ms': p99_ms
            })

            plot_path = f"benchmark_plot_{interval_ms}ms.png"
            plot_data(deltas_us, interval_ms, plot_path)
            print(f"Saved plot to {plot_path}")

        except Exception as e:
            print(f"Error during experiment for {interval_ms}ms: {e}")
            results.append({
                'interval_ms': interval_ms,
                'mean_latency_ms': 'ERROR',
                'p99_latency_ms': 'ERROR'
            })

        print("Cleaning up resources for this run...")
        run_cmd(["kubectl", "delete", "-f", CONFIG_PATH])
        
        time.sleep(5)

    print(f"\nWriting final results to {CSV_PATH}...")
    with open(CSV_PATH, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=['interval_ms', 'mean_latency_ms', 'p99_latency_ms'])
        writer.writeheader()
        for r in results:
            writer.writerow(r)

    print(f"Deleting namespace {NAMESPACE}...")
    subprocess.run(["kubectl", "delete", "namespace", NAMESPACE], capture_output=True)
    
    if os.path.exists(CONFIG_PATH):
        os.remove(CONFIG_PATH)

    print("gRPC Sweep complete!")

if __name__ == "__main__":
    main()
