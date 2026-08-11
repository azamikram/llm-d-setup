#!/usr/bin/env python3
"""Automated Kubernetes parameter sweep runner for ZeroMQ PUB/SUB benchmarks.

Deploys the Go ZMQ subscriber, resolves the dynamically assigned subscriber Pod IP,
injects parameters into the Python publisher deployment, collects microsecond arrival
telemetry, generates plots, and writes summary statistics to CSV.
"""

import subprocess
import time
import sys
import json
import csv
import os
import re
import numpy as np
import matplotlib.pyplot as plt

# Benchmark intervals in milliseconds to evaluate
INTERVALS_MS = [0.1, 0.5, 1.0, 5.0, 10.0]
DURATION_SEC = 60
NAMESPACE = "zmq-ns"
SUB_TEMPLATE_PATH = "subscriber.yaml.template"
PUB_TEMPLATE_PATH = "publisher.yaml.template"
SUB_CONFIG_PATH = "subscriber.yaml"
PUB_CONFIG_PATH = "publisher.yaml"
CSV_PATH = "sweep_results.csv"

def run_cmd(cmd, shell=False):
    res = subprocess.run(cmd, shell=shell, capture_output=True, text=True)
    if res.returncode != 0:
        raise Exception(f"Command failed: {cmd}\nError: {res.stderr}")
    return res.stdout.strip()

def get_subscriber_ip():
    cmd = ["kubectl", "get", "pods", "-n", NAMESPACE, "-l", "app=subscriber", "-o", "jsonpath={.items[0].status.podIP}"]
    return run_cmd(cmd)

def get_subscriber_pod():
    cmd = ["kubectl", "get", "pods", "-n", NAMESPACE, "-l", "app=subscriber", "-o", "jsonpath={.items[0].metadata.name}"]
    return run_cmd(cmd)

def get_publisher_pod():
    cmd = ["kubectl", "get", "pods", "-n", NAMESPACE, "-l", "app=publisher", "-o", "jsonpath={.items[0].metadata.name}"]
    return run_cmd(cmd)

def poll_subscriber_logs(pod_name, timeout=60):
    start_time = time.time()
    while time.time() - start_time < timeout:
        try:
            logs = run_cmd(["kubectl", "logs", "-n", NAMESPACE, pod_name])
            if "=== BENCHMARK DATA END ===" in logs:
                return logs
        except Exception as e:
            # Might fail if pod is not ready yet or restarting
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

    plt.suptitle(f"ZMQ Pub/Sub Benchmark (Target: {interval_ms} ms, Samples: {count})\nAvg Interval: {mean_val:.3f} ms", fontsize=14)
    plt.tight_layout()
    plt.savefig(output_path, dpi=300)
    plt.close()

def main():
    print(f"Starting sweep for intervals (ms): {INTERVALS_MS}")
    
    # 1. Create namespace if not exists
    print(f"Ensuring namespace {NAMESPACE} exists...")
    subprocess.run(["kubectl", "create", "namespace", NAMESPACE], capture_output=True)

    results = []

    # Read templates
    with open(SUB_TEMPLATE_PATH, "r") as f:
        sub_template = f.read()
    with open(PUB_TEMPLATE_PATH, "r") as f:
        pub_template = f.read()

    for interval_ms in INTERVALS_MS:
        print(f"\n--- Running Experiment: Interval {interval_ms} ms ---")
        
        # 1. Generate and deploy Subscriber
        sub_config = sub_template.replace("{{DURATION}}", str(DURATION_SEC))
        with open(SUB_CONFIG_PATH, "w") as f:
            f.write(sub_config)
            
        print("Deploying Subscriber...")
        run_cmd(["kubectl", "apply", "-f", SUB_CONFIG_PATH])
        
        print("Waiting for Subscriber pod to be ready...")
        run_cmd(["kubectl", "wait", f"--namespace={NAMESPACE}", "--for=condition=Ready", "pod", "-l", "app=subscriber", "--timeout=60s"])
        
        # Get subscriber IP
        sub_ip = get_subscriber_ip()
        print(f"Subscriber IP: {sub_ip}")
        
        # 2. Generate and deploy Publisher
        interval_sec = interval_ms / 1000.0
        interval_sec_str = f"{interval_sec:.6f}"
        
        pub_config = pub_template.replace("{{INTERVAL}}", interval_sec_str)
        pub_config = pub_config.replace("{{SUBSCRIBER_IP}}", sub_ip)
        
        with open(PUB_CONFIG_PATH, "w") as f:
            f.write(pub_config)
            
        print("Deploying Publisher...")
        run_cmd(["kubectl", "apply", "-f", PUB_CONFIG_PATH])
        
        print("Waiting for Publisher pod to be ready...")
        run_cmd(["kubectl", "wait", f"--namespace={NAMESPACE}", "--for=condition=Ready", "pod", "-l", "app=publisher", "--timeout=60s"])

        # Get pod name for logs
        pod_name = get_subscriber_pod()
        print(f"Subscriber pod name: {pod_name}")

        # Poll logs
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

            # Plot
            plot_path = f"benchmark_plot_{interval_ms}ms.png"
            plot_data(deltas_us, interval_ms, plot_path)
            print(f"Saved plot to {plot_path}")

        except Exception as e:
            print(f"Error during experiment for {interval_ms}ms: {e}")
            
            try:
                sub_pod = get_subscriber_pod()
                print(f"=== Subscriber Logs for failure ({interval_ms}ms) ===")
                print(run_cmd(["kubectl", "logs", "-n", NAMESPACE, sub_pod]))
            except Exception as log_err:
                print(f"Could not get subscriber logs: {log_err}")
                
            try:
                pub_pod = get_publisher_pod()
                print(f"=== Publisher Logs for failure ({interval_ms}ms) ===")
                print(run_cmd(["kubectl", "logs", "-n", NAMESPACE, pub_pod]))
            except Exception as log_err:
                print(f"Could not get publisher logs: {log_err}")
                
            print("Stopping sweep and preserving resources for debugging.")
            sys.exit(1)

        # Cleanup
        print("Cleaning up resources for this run...")
        run_cmd(["kubectl", "delete", "-f", PUB_CONFIG_PATH])
        run_cmd(["kubectl", "delete", "-f", SUB_CONFIG_PATH])
        
        # Wait a bit for termination to settle
        time.sleep(5)

    # Write CSV
    print(f"\nWriting final results to {CSV_PATH}...")
    with open(CSV_PATH, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=['interval_ms', 'mean_latency_ms', 'p99_latency_ms'])
        writer.writeheader()
        for r in results:
            writer.writerow(r)

    # Delete namespace at the very end
    print(f"Deleting namespace {NAMESPACE}...")
    subprocess.run(["kubectl", "delete", "namespace", NAMESPACE], capture_output=True)
    
    # Cleanup generated yaml
    for p in [SUB_CONFIG_PATH, PUB_CONFIG_PATH]:
        if os.path.exists(p):
            os.remove(p)

    print("Sweep complete!")

if __name__ == "__main__":
    main()
