#!/usr/bin/env python3
"""
===============================================================================
SCRIPT NAME: extract_gc_metrics.py
DESCRIPTION: Extracts, slices, and calculates steady-state Go GC and heap
             allocation metrics from 1Hz raw telemetry. Generates summary
             markdown and CSV tables for single runs and sweeps.
===============================================================================
"""

import argparse
import csv
import glob
import json
import os
import re
import sys
import numpy as np

def parse_stage_timings(run_dir):
    """Parses harness.log or stdout.log to get precise stage start and end times."""
    stage_timings = {}
    start_pattern = re.compile(r'^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}).*Stage (\d+) - run started')
    end_pattern = re.compile(r'^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}).*Stage (\d+) - run completed')
    
    log_files = ["harness.log", "stdout.log"]
    log_path = None
    for f in log_files:
        p = os.path.join(run_dir, f)
        if os.path.exists(p):
            log_path = p
            break
            
    if not log_path:
        return None
        
    import calendar
    import datetime
    try:
        with open(log_path, 'r') as file:
            for line in file:
                m_start = start_pattern.search(line)
                if m_start:
                    dt_str, stage_str = m_start.groups()
                    dt = datetime.datetime.strptime(dt_str, "%Y-%m-%d %H:%M:%S")
                    epoch = calendar.timegm(dt.utctimetuple())
                    stage_num = int(stage_str)
                    if stage_num not in stage_timings:
                        stage_timings[stage_num] = {}
                    stage_timings[stage_num]["start"] = epoch

                m_end = end_pattern.search(line)
                if m_end:
                    dt_str, stage_str = m_end.groups()
                    dt = datetime.datetime.strptime(dt_str, "%Y-%m-%d %H:%M:%S")
                    epoch = calendar.timegm(dt.utctimetuple())
                    stage_num = int(stage_str)
                    if stage_num not in stage_timings:
                        stage_timings[stage_num] = {}
                    stage_timings[stage_num]["end"] = epoch
    except Exception as e:
        print(f"Warning: Failed to parse timings from {log_path}: {e}", file=sys.stderr)
        return None
        
    return stage_timings

def load_telemetry(run_dir):
    json_path = os.path.join(run_dir, "raw_gc_telemetry.json")
    if os.path.exists(json_path):
        try:
            with open(json_path, 'r') as f:
                return json.load(f)
        except Exception as e:
            print(f"Warning: Failed to read {json_path}: {e}", file=sys.stderr)

    csv_path = os.path.join(run_dir, "raw_gc_telemetry.csv")
    if os.path.exists(csv_path):
        records = []
        try:
            with open(csv_path, 'r') as f:
                reader = csv.DictReader(f)
                for r in reader:
                    parsed_r = {}
                    for k, v in r.items():
                        try:
                            parsed_r[k] = float(v)
                        except (ValueError, TypeError):
                            parsed_r[k] = v
                    records.append(parsed_r)
            return records
        except Exception as e:
            print(f"Warning: Failed to read {csv_path}: {e}", file=sys.stderr)

    return None

def process_single_run(run_dir, warmup_sec=30.0):
    samples = load_telemetry(run_dir)
    if not samples:
        return None

    stage_timings = parse_stage_timings(run_dir)

    # Determine steady-state window
    if stage_timings and 1 in stage_timings and "start" in stage_timings[1] and "end" in stage_timings[1]:
        steady_start_ts = stage_timings[1]["start"]
        steady_end_ts = stage_timings[1]["end"]
        steady_samples = [s for s in samples if steady_start_ts <= s.get("timestamp", 0) <= steady_end_ts]
    else:
        # Fallback to relative_time_sec offset (Warmup: 0-30s, Steady: >= 30s)
        min_rel_time = min(s.get("relative_time_sec", 0.0) for s in samples)
        steady_samples = [s for s in samples if s.get("relative_time_sec", 0.0) >= (min_rel_time + warmup_sec)]

    if len(steady_samples) < 2:
        print(f"⚠️ Warning: Insufficient steady-state samples ({len(steady_samples)}) in {run_dir}", file=sys.stderr)
        steady_samples = samples

    first_s = steady_samples[0]
    last_s = steady_samples[-1]

    dt = last_s.get("timestamp", 0) - first_s.get("timestamp", 0)
    if dt <= 0:
        dt = last_s.get("relative_time_sec", 0.0) - first_s.get("relative_time_sec", 0.0)
    if dt <= 0:
        dt = float(len(steady_samples))

    duration_min = dt / 60.0

    # 1. Allocation Rate (MB/s)
    delta_alloc_bytes = last_s.get("go_memstats_alloc_bytes_total", 0.0) - first_s.get("go_memstats_alloc_bytes_total", 0.0)
    alloc_rate_mb_s = (delta_alloc_bytes / (1024 * 1024)) / dt if dt > 0 else 0.0

    # 2. GC Cycles (/min)
    delta_gc_cycles = last_s.get("go_memstats_num_gc", 0.0) - first_s.get("go_memstats_num_gc", 0.0)
    if delta_gc_cycles <= 0:
        delta_gc_cycles = last_s.get("go_gc_duration_seconds_count", 0.0) - first_s.get("go_gc_duration_seconds_count", 0.0)
    gc_cycles_per_min = delta_gc_cycles / duration_min if duration_min > 0 else 0.0

    # 3. GC CPU Fraction (%)
    gc_cpu_fractions = [s.get("go_memstats_gc_cpu_fraction", 0.0) for s in steady_samples if s.get("go_memstats_gc_cpu_fraction", 0.0) > 0]
    if gc_cpu_fractions:
        gc_cpu_fraction_pct = float(np.mean(gc_cpu_fractions)) * 100.0
    else:
        delta_pause_sum = last_s.get("go_gc_duration_seconds_sum", 0.0) - first_s.get("go_gc_duration_seconds_sum", 0.0)
        gc_cpu_fraction_pct = (delta_pause_sum / dt) * 100.0 if dt > 0 else 0.0

    # 4. Total CPU (Cores)
    delta_cpu_sec = last_s.get("process_cpu_seconds_total", 0.0) - first_s.get("process_cpu_seconds_total", 0.0)
    total_cpu_cores = delta_cpu_sec / dt if dt > 0 else 0.0

    # 5. RSS Memory (MB)
    rss_bytes = [s.get("process_resident_memory_bytes", 0.0) for s in steady_samples]
    rss_mb = (float(np.mean(rss_bytes)) / (1024 * 1024)) if rss_bytes else 0.0

    # 6. Heap In-Use Memory (MB) & Live Objects
    heap_inuse_bytes = [s.get("go_memstats_heap_inuse_bytes", 0.0) for s in steady_samples]
    heap_inuse_mb = (float(np.mean(heap_inuse_bytes)) / (1024 * 1024)) if heap_inuse_bytes else 0.0

    heap_objects = [s.get("go_memstats_heap_objects", 0.0) for s in steady_samples]
    heap_objects_mean = float(np.mean(heap_objects)) if heap_objects else 0.0

    # 7. GC Pause p50 and p99 (ms)
    p50_list = [s.get("go_gc_duration_seconds_q0.5", 0.0) * 1000 for s in steady_samples if "go_gc_duration_seconds_q0.5" in s]
    p99_list = [s.get("go_gc_duration_seconds_q1", 0.0) * 1000 for s in steady_samples if "go_gc_duration_seconds_q1" in s]
    gc_pause_p50_ms = float(np.mean(p50_list)) if p50_list else 0.0
    gc_pause_p99_ms = float(np.mean(p99_list)) if p99_list else 0.0

    metrics = {
        "duration_sec": round(dt, 2),
        "alloc_rate_mb_s": round(alloc_rate_mb_s, 2),
        "gc_cycles_per_min": round(gc_cycles_per_min, 2),
        "gc_cpu_fraction_pct": round(gc_cpu_fraction_pct, 4),
        "gc_pause_p50_ms": round(gc_pause_p50_ms, 3),
        "gc_pause_p99_ms": round(gc_pause_p99_ms, 3),
        "total_cpu_cores": round(total_cpu_cores, 3),
        "rss_mb": round(rss_mb, 2),
        "heap_inuse_mb": round(heap_inuse_mb, 2),
        "heap_objects_mean": round(heap_objects_mean, 0)
    }

    # Save metrics to run directory
    out_json = os.path.join(run_dir, "gc_metrics.json")
    with open(out_json, 'w') as f:
        json.dump(metrics, f, indent=2)

    return metrics

def discover_sweep_runs(base_dir):
    """Discovers all run subdirectories containing raw_gc_telemetry or gc_metrics."""
    runs = []
    
    # Check if base_dir itself is a run dir
    if os.path.exists(os.path.join(base_dir, "raw_gc_telemetry.json")) or os.path.exists(os.path.join(base_dir, "raw_gc_telemetry.csv")):
        runs.append(("direct", "default", base_dir))
        return runs

    # Search for pattern results/<strategy>/interval_<interval> or results/interval_<interval>
    for root, dirs, files in os.walk(base_dir):
        if "raw_gc_telemetry.json" in files or "raw_gc_telemetry.csv" in files or "gc_metrics.json" in files:
            # Determine strategy and interval from path
            if "zmq" in root.lower():
                strategy = "ZMQ Streaming"
                interval = "N/A"
            else:
                strategy = "HTTP Polling"
                interval = "50ms"
                m_int = re.search(r'interval_(\d+)', root)
                if m_int:
                    interval = f"{m_int.group(1)}ms"

            runs.append((strategy, interval, root))

    return runs

def generate_summary_tables(runs_data, output_dir):
    headers = [
        "Strategy", "Polling Interval", "Alloc Rate (MB/s)", "GC Cycles (/min)",
        "GC CPU Fraction (%)", "GC Pause p50 (ms)", "GC Pause p99 (ms)",
        "Total CPU (Cores)", "RSS (MB)"
    ]

    rows = []
    for strategy, interval, metrics in runs_data:
        rows.append({
            "Strategy": strategy,
            "Polling Interval": interval,
            "Alloc Rate (MB/s)": f"{metrics['alloc_rate_mb_s']:.2f}",
            "GC Cycles (/min)": f"{metrics['gc_cycles_per_min']:.2f}",
            "GC CPU Fraction (%)": f"{metrics['gc_cpu_fraction_pct']:.3f}%",
            "GC Pause p50 (ms)": f"{metrics['gc_pause_p50_ms']:.3f}",
            "GC Pause p99 (ms)": f"{metrics['gc_pause_p99_ms']:.3f}",
            "Total CPU (Cores)": f"{metrics['total_cpu_cores']:.3f}",
            "RSS (MB)": f"{metrics['rss_mb']:.1f}"
        })

    os.makedirs(output_dir, exist_ok=True)
    csv_path = os.path.join(output_dir, "gc_summary_table.csv")
    with open(csv_path, 'w', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=headers)
        writer.writeheader()
        writer.writerows(rows)

    md_path = os.path.join(output_dir, "gc_summary_table.md")
    widths = {h: len(h) for h in headers}
    for r in rows:
        for h in headers:
            widths[h] = max(widths[h], len(str(r[h])))

    header_line = "| " + " | ".join(f"{h:<{widths[h]}}" for h in headers) + " |"
    sep_line = "|-" + "-|-".join("-" * widths[h] for h in headers) + "-|"
    data_lines = ["| " + " | ".join(f"{r[h]:<{widths[h]}}" for h in headers) + " |" for r in rows]

    table_md = "\n".join(["# GC & Memory Allocation Benchmark Summary", "", header_line, sep_line] + data_lines) + "\n"

    with open(md_path, 'w') as f:
        f.write(table_md)

    print(f"\n{table_md}")
    print(f"✅ Saved GC summary table to: {csv_path} and {md_path}")

def main():
    parser = argparse.ArgumentParser(description="Extract GC metrics and compile summary tables.")
    parser.add_argument("target_dir", help="Run directory or sweep root directory")
    parser.add_argument("--output-dir", "-o", help="Output directory for summary tables (default: target_dir)")
    parser.add_argument("--warmup", type=float, default=30.0, help="Warmup duration in seconds (default: 30)")

    args = parser.parse_args()
    target_dir = os.path.abspath(args.target_dir)
    out_dir = os.path.abspath(args.output_dir) if args.output_dir else target_dir

    runs = discover_sweep_runs(target_dir)
    if not runs:
        print(f"❌ Error: No GC telemetry runs found in '{target_dir}'.", file=sys.stderr)
        sys.exit(1)

    print(f"📊 Discovered {len(runs)} GC run(s) to process in {target_dir}...")
    runs_data = []

    for strategy, interval, run_path in runs:
        print(f"  • Processing [{strategy} | {interval}]: {run_path}")
        metrics = process_single_run(run_path, warmup_sec=args.warmup)
        if metrics:
            runs_data.append((strategy, interval, metrics))

    if runs_data:
        # Sort rows nicely: HTTP polling by numerical interval, ZMQ at the bottom
        def sort_key(item):
            strat, interv, _ = item
            num = 9999
            m = re.search(r'(\d+)', interv)
            if m:
                num = int(m.group(1))
            return (0 if "http" in strat.lower() else 1, num)

        runs_data.sort(key=sort_key)
        generate_summary_tables(runs_data, out_dir)

if __name__ == "__main__":
    main()
