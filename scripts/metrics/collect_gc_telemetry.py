#!/usr/bin/env python3
"""
===============================================================================
SCRIPT NAME: collect_gc_telemetry.py
DESCRIPTION: Continuous 1Hz high-frequency telemetry collector for Go runtime
             and process metrics from EPP /metrics endpoint.
===============================================================================
"""

import argparse
import csv
import json
import os
import re
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

running = True

def signal_handler(signum, frame):
    global running
    running = False

def find_free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(('', 0))
        return s.getsockname()[1]

def discover_epp_pod(namespace):
    try:
        cmd = [
            "kubectl", "get", "pods", "-n", namespace,
            "-o", "jsonpath={range .items[*]}{.metadata.name}{\" \"}{.metadata.deletionTimestamp}{\"\\n\"}{end}"
        ]
        output = subprocess.check_output(cmd, text=True)
        for line in output.strip().split("\n"):
            if not line:
                continue
            parts = line.split()
            pod_name = parts[0]
            del_ts = parts[1] if len(parts) > 1 else ""
            if not del_ts and re.search(r'-epp-[a-z0-9]+-[a-z0-9]+$', pod_name):
                return pod_name
    except Exception as e:
        print(f"Warning: Failed to discover EPP pod in namespace {namespace}: {e}", file=sys.stderr)
    return None

def parse_prometheus_metrics(raw_text):
    data = {}
    for line in raw_text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        
        # Match metric_name{labels} value or metric_name value
        match = re.match(r'^([a-zA-Z_:][a-zA-Z0-9_:]*)(?:\{([^}]*)\})?\s+([^\s]+)(?:\s+\d+)?$', line)
        if not match:
            continue
            
        metric_name, labels_str, val_str = match.groups()
        try:
            val = float(val_str)
        except ValueError:
            continue
            
        labels = {}
        if labels_str:
            for pair in re.finditer(r'([a-zA-Z_][a-zA-Z0-9_]*)=["\']([^"\']*)["\']', labels_str):
                labels[pair.group(1)] = pair.group(2)
                
        # Targeted Go and Process Metrics
        if metric_name == "go_memstats_alloc_bytes_total":
            data["go_memstats_alloc_bytes_total"] = val
        elif metric_name == "go_memstats_num_gc":
            data["go_memstats_num_gc"] = val
        elif metric_name == "go_memstats_gc_cpu_fraction":
            data["go_memstats_gc_cpu_fraction"] = val
        elif metric_name == "go_memstats_heap_objects":
            data["go_memstats_heap_objects"] = val
        elif metric_name == "go_memstats_heap_inuse_bytes":
            data["go_memstats_heap_inuse_bytes"] = val
        elif metric_name == "process_resident_memory_bytes":
            data["process_resident_memory_bytes"] = val
        elif metric_name == "process_cpu_seconds_total":
            data["process_cpu_seconds_total"] = val
        elif metric_name == "go_gc_duration_seconds":
            quantile = labels.get("quantile")
            if quantile is not None:
                data[f"go_gc_duration_seconds_q{quantile}"] = val
        elif metric_name == "go_gc_duration_seconds_sum":
            data["go_gc_duration_seconds_sum"] = val
        elif metric_name == "go_gc_duration_seconds_count":
            data["go_gc_duration_seconds_count"] = val

    return data

def main():
    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)

    parser = argparse.ArgumentParser(description="Collect 1Hz Go runtime and process GC telemetry from EPP.")
    parser.add_argument("--endpoint", help="Direct URL to /metrics endpoint (e.g. http://127.0.0.1:9090/metrics)")
    parser.add_argument("--pod", help="EPP pod name (if using kubectl port-forward)")
    parser.add_argument("--namespace", default="sample-ns", help="Kubernetes namespace (default: sample-ns)")
    parser.add_argument("--port", type=int, default=9090, help="Remote metrics port on pod (default: 9090)")
    parser.add_argument("--interval", type=float, default=1.0, help="Scrape interval in seconds (default: 1.0)")
    parser.add_argument("--duration", type=int, default=0, help="Max collection duration in seconds (0 = run indefinitely)")
    parser.add_argument("--output-dir", "-o", required=True, help="Directory to save telemetry results")

    args = parser.parse_args()

    os.makedirs(args.output_dir, exist_ok=True)
    json_path = os.path.join(args.output_dir, "raw_gc_telemetry.json")
    csv_path = os.path.join(args.output_dir, "raw_gc_telemetry.csv")

    port_forward_proc = None
    endpoint = args.endpoint

    if not endpoint:
        pod_name = args.pod or discover_epp_pod(args.namespace)
        if not pod_name:
            print(f"❌ Error: Could not discover EPP pod in namespace '{args.namespace}' and no endpoint specified.", file=sys.stderr)
            sys.exit(1)
            
        local_port = find_free_port()
        print(f"🔌 Setting up port-forward to pod/{pod_name} ({local_port}:{args.port}) in namespace '{args.namespace}'...")
        pf_cmd = [
            "kubectl", "port-forward", f"pod/{pod_name}",
            f"{local_port}:{args.port}",
            "-n", args.namespace
        ]
        port_forward_proc = subprocess.Popen(pf_cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(2)
        endpoint = f"http://127.0.0.1:{local_port}/metrics"

    print(f"📡 Starting 1Hz GC Telemetry Collector targeting: {endpoint}")
    print(f"📁 Telemetry Output Directory: {args.output_dir}")

    samples = []
    start_wall_time = time.time()
    next_sample_time = start_wall_time
    sample_count = 0

    csv_file = open(csv_path, 'w', newline='')
    csv_writer = None

    field_order = [
        "timestamp", "relative_time_sec",
        "go_memstats_alloc_bytes_total", "go_memstats_num_gc", "go_memstats_gc_cpu_fraction",
        "go_memstats_heap_objects", "go_memstats_heap_inuse_bytes",
        "process_resident_memory_bytes", "process_cpu_seconds_total",
        "go_gc_duration_seconds_q0", "go_gc_duration_seconds_q0.25",
        "go_gc_duration_seconds_q0.5", "go_gc_duration_seconds_q0.75",
        "go_gc_duration_seconds_q1", "go_gc_duration_seconds_sum", "go_gc_duration_seconds_count"
    ]

    try:
        while running:
            now = time.time()
            rel_time = now - start_wall_time
            
            if args.duration > 0 and rel_time >= args.duration:
                print(f"⏱️ Reached requested duration of {args.duration}s. Stopping collection.")
                break

            try:
                req = urllib.request.Request(endpoint, headers={"User-Agent": "GCTelemetryCollector/1.0"})
                with urllib.request.urlopen(req, timeout=5) as resp:
                    raw_text = resp.read().decode("utf-8")
                
                parsed = parse_prometheus_metrics(raw_text)
                sample = {
                    "timestamp": now,
                    "relative_time_sec": round(rel_time, 2)
                }
                for f in field_order[2:]:
                    sample[f] = parsed.get(f, 0.0)
                
                samples.append(sample)

                if csv_writer is None:
                    csv_writer = csv.DictWriter(csv_file, fieldnames=field_order)
                    csv_writer.writeheader()
                csv_writer.writerow(sample)
                csv_file.flush()
                sample_count += 1

            except Exception as e:
                print(f"⚠️ Warning: Failed to scrape metrics at t={rel_time:.1f}s: {e}", file=sys.stderr)

            next_sample_time += args.interval
            sleep_duration = max(0.0, next_sample_time - time.time())
            time.sleep(sleep_duration)

    finally:
        csv_file.close()
        if port_forward_proc:
            try:
                port_forward_proc.terminate()
                port_forward_proc.wait(timeout=3)
            except Exception:
                port_forward_proc.kill()

        with open(json_path, 'w') as f:
            json.dump(samples, f, indent=2)

        print(f"✅ Telemetry collection finished: Captured {sample_count} samples across {time.time() - start_wall_time:.1f}s.")
        print(f"   Saved to: {csv_path} and {json_path}")

if __name__ == "__main__":
    main()
