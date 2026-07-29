#!/usr/bin/env python3
"""
===============================================================================
SCRIPT NAME: plot_latency_cdf.py
DESCRIPTION: Plots Cumulative Distribution Functions (CDFs) for TTFT and E2E latency,
             supporting single-run and comparative multi-run overlays.

REQUIRED INPUT DATA:
  - <run_dir>/per_request_lifecycle_metrics.json: Per-request latencies & token counts.

CLI USAGE:
  python3 scripts/plotting/plot_latency_cdf.py <run_dir_a> [<run_dir_b> ...] [--output-dir OUT_DIR]

TECHNICAL DETAILS:
  - X-Axis: Latency (milliseconds / seconds)
  - Y-Axis: Cumulative Probability (0.0 to 1.0)
  - Details: Computes empirical CDFs with percentile markers (P50, P90, P99).
===============================================================================
"""
import argparse
import json
import sys
import os
import glob
import re
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

def get_stage_0_duration(results_dir):
    stage_0_path = os.path.join(results_dir, "stage_0_lifecycle_metrics.json")
    if not os.path.exists(stage_0_path):
        return 0.0
    try:
        with open(stage_0_path, "r") as f:
            data = json.load(f)
        return float(data.get("benchmark_time_seconds", 0.0))
    except Exception:
        return 0.0

def get_stage_timings(results_dir, first_request_start):
    # Find all stage_*_lifecycle_metrics.json files
    stage_files = glob.glob(os.path.join(results_dir, "stage_*_lifecycle_metrics.json"))
    if not stage_files:
        return {}
        
    stage_files.sort(key=lambda x: int(os.path.basename(x).split("_")[1]))
    
    # Parse interval from config.yaml (default to 30.0)
    interval = 30.0
    config_path = os.path.join(results_dir, "config.yaml")
    if os.path.exists(config_path):
        try:
            with open(config_path, 'r') as f:
                content = f.read()
                match = re.search(r'interval:\s*([\d.]+)', content)
                if match:
                    interval = float(match.group(1))
        except Exception:
            pass
            
    stage_timings = {}
    current_time = first_request_start
    
    for f in stage_files:
        stage_id = int(os.path.basename(f).split("_")[1])
        try:
            with open(f, 'r') as j:
                data = json.load(j)
            duration = float(data.get("benchmark_time_seconds", 0.0))
        except Exception:
            continue
            
        start_t = current_time
        end_t = start_t + duration
        
        stage_timings[stage_id] = {
            "start": start_t,
            "end": end_t,
            "duration": duration
        }
        # Next stage starts after cool-down interval
        current_time = end_t + interval
        
    return stage_timings

def extract_metrics_from_requests(requests, start_time_limit=0.0, end_time_limit=float('inf'), min_prompt_len=None, max_prompt_len=None):
    e2e_list = []
    ttft_list = []
    tpot_list = []
    
    for r in requests:
        if r.get("error") is not None:
            continue
            
        try:
            start_time = r.get("start_time", 0)
            if start_time < start_time_limit or start_time > end_time_limit:
                continue
                
            # 1. Robust Prompt Length Filtering
            prompt_len = r.get("input_tokens") or r.get("prompt_len") or r.get("prompt_tokens")
            if prompt_len is None:
                info = r.get("info", {}) or {}
                req_metrics = info.get("request_metrics", {}) or {}
                text_metrics = req_metrics.get("text", {}) or {}
                prompt_len = text_metrics.get("input_tokens") or info.get("input_tokens")
                
            if prompt_len is not None:
                prompt_len = int(prompt_len)
                if min_prompt_len is not None and prompt_len < min_prompt_len:
                    continue
                if max_prompt_len is not None and prompt_len >= max_prompt_len:
                    continue
            
            # 2. E2E Latency (seconds)
            e2e = r.get("latency_sec")
            if e2e is None:
                end_time = r.get("end_time", 0)
                e2e = end_time - start_time
                
            # 3. TTFT (seconds)
            ttft = r.get("ttft_sec")
            if ttft is None:
                info = r.get("info", {}) or {}
                resp_metrics = info.get("response_metrics", {}) or {}
                output_token_times = resp_metrics.get("output_token_times", []) or []
                if len(output_token_times) > 0:
                    ttft = output_token_times[0] - start_time
            
            # 4. TPOT (milliseconds)
            tpot_sec = r.get("tpot_sec")
            tpot = None
            if tpot_sec is not None:
                tpot = tpot_sec * 1000.0
            else:
                info = r.get("info", {}) or {}
                resp_metrics = info.get("response_metrics", {}) or {}
                output_tokens = resp_metrics.get("output_tokens", 0)
                output_token_times = resp_metrics.get("output_token_times", []) or []
                if len(output_token_times) > 0 and output_tokens > 1:
                    gen_duration_sec = r.get("end_time", 0) - output_token_times[0]
                    if gen_duration_sec >= 0:
                        tpot = (gen_duration_sec / (output_tokens - 1)) * 1000.0
            
            if e2e is not None and e2e > 0:
                e2e_list.append(e2e)
            if ttft is not None and ttft >= 0:
                ttft_list.append(ttft)
            if tpot is not None and tpot >= 0:
                tpot_list.append(tpot)
        except Exception:
            pass
            
    return e2e_list, ttft_list, tpot_list

def plot_cdf(ax, data, label, color, linestyle="-"):
    if not data:
        return
    sorted_data = np.sort(data)
    y = np.arange(1, len(sorted_data) + 1) / len(sorted_data)
    ax.plot(sorted_data, y, label=label, color=color, linestyle=linestyle, linewidth=2)

def generate_cdf_figure(e2e_a, ttft_a, tpot_a, e2e_b, ttft_b, tpot_b, label_a, label_b, is_dual, title_prefix, output_path):
    fig, axes = plt.subplots(1, 3, figsize=(18, 5))
    colors = {"a": "royalblue", "b": "crimson"}
    
    # E2E
    plot_cdf(axes[0], e2e_a, label_a, colors["a"])
    if is_dual:
        plot_cdf(axes[0], e2e_b, label_b, colors["b"], linestyle="--")
    axes[0].set_title(f"{title_prefix} E2E Latency CDF")
    axes[0].set_xlabel("Latency (seconds)")
    axes[0].set_ylabel("Probability")
    axes[0].grid(True, alpha=0.3)
    axes[0].legend()
    
    # TTFT
    plot_cdf(axes[1], ttft_a, label_a, colors["a"])
    if is_dual:
        plot_cdf(axes[1], ttft_b, label_b, colors["b"], linestyle="--")
    axes[1].set_title(f"{title_prefix} TTFT CDF")
    axes[1].set_xlabel("TTFT (seconds)")
    axes[1].set_ylabel("Probability")
    axes[1].grid(True, alpha=0.3)
    axes[1].legend()
    
    # TPOT
    plot_cdf(axes[2], tpot_a, label_a, colors["a"])
    if is_dual:
        plot_cdf(axes[2], tpot_b, label_b, colors["b"], linestyle="--")
    axes[2].set_title(f"{title_prefix} TPOT CDF")
    axes[2].set_xlabel("TPOT (ms)")
    axes[2].set_ylabel("Probability")
    axes[2].grid(True, alpha=0.3)
    axes[2].legend()
    
    plt.tight_layout()
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    plt.savefig(output_path, dpi=150, bbox_inches="tight")
    plt.close()
    print(f"Saved CDF plot to: {output_path}")

def main():
    parser = argparse.ArgumentParser(
        description="Plot latency CDFs (Overall, Short, Long) for one or two runs."
    )
    parser.add_argument(
        "json_a",
        help="Path to per_request_lifecycle_metrics.json or run directory for Run A."
    )
    parser.add_argument(
        "output_png",
        nargs="?",
        default=None,
        help="Optional path to save the overall output PNG."
    )
    parser.add_argument(
        "--json-b",
        help="Optional path to per_request_lifecycle_metrics.json or run directory for Run B."
    )
    parser.add_argument(
        "--label-a",
        default="Run A",
        help="Label for Run A in legends (default: Run A)."
    )
    parser.add_argument(
        "--label-b",
        default="Run B",
        help="Label for Run B in legends (default: Run B)."
    )
    parser.add_argument(
        "-t", "--threshold", "--split-threshold",
        type=int,
        default=None,
        help="Optional prompt token threshold to split Short/Long requests."
    )
    parser.add_argument(
        "--no-split",
        action="store_true",
        help="Disable generating Short and Long split plots; only plot the Overall latency CDF."
    )
    parser.add_argument(
        "--output-dir", "-o",
        default=None,
        help="Optional directory to save output PNG files."
    )

    args = parser.parse_args()

    json_a = args.json_a
    run_dir_a = json_a if os.path.isdir(json_a) else os.path.dirname(json_a)
    if os.path.isdir(json_a):
        json_a = os.path.join(json_a, "per_request_lifecycle_metrics.json")

    if args.output_dir:
        output_png = os.path.join(args.output_dir, "latency_cdf.png")
    elif args.output_png:
        output_png = args.output_png
    else:
        output_png = os.path.join(run_dir_a, "plots", "latency", "latency_cdf.png")

    json_b = args.json_b
    if json_b and os.path.isdir(json_b):
        json_b = os.path.join(json_b, "per_request_lifecycle_metrics.json")

    label_a = args.label_a
    label_b = args.label_b
    threshold = args.threshold
    no_split = args.no_split or (threshold is None)

    is_dual = json_b is not None

    if not os.path.exists(json_a):
        print(f"⚠️ Warning: Run A metrics file does not exist: '{json_a}'. Skipping CDF plot.", file=sys.stderr)
        return
    if is_dual and not os.path.exists(json_b):
        print(f"❌ ERROR: Run B file does not exist: '{json_b}'", file=sys.stderr)
        sys.exit(1)

    # 1. Load raw datasets
    print(f"Loading dataset A: {json_a}...")
    with open(json_a, 'r') as f:
        requests_a = json.load(f)
        
    requests_b = []
    if is_dual:
        print(f"Loading dataset B: {json_b}...")
        with open(json_b, 'r') as f:
            requests_b = json.load(f)
            
    dir_a = os.path.dirname(json_a)
    dir_b = os.path.dirname(json_b) if is_dual else None
    
    # 2. Establish Monotonic Start & Warmup Cutoffs
    starts_a = [r["start_time"] for r in requests_a if r.get("start_time") is not None]
    first_start_a = min(starts_a) if starts_a else 0.0
    stage_1_path_a = os.path.join(dir_a, "stage_1_lifecycle_metrics.json")
    if not os.path.exists(stage_1_path_a):
        print(f"ℹ️ Only Stage 0 detected for Run A. Disabling warmup exclusion.")
        warmup_cutoff_a = 0.0
    else:
        stage_0_dur_a = get_stage_0_duration(dir_a)
        warmup_cutoff_a = first_start_a + stage_0_dur_a
    
    first_start_b = 0.0
    warmup_cutoff_b = 0.0
    if is_dual:
        starts_b = [r["start_time"] for r in requests_b if r.get("start_time") is not None]
        first_start_b = min(starts_b) if starts_b else 0.0
        stage_1_path_b = os.path.join(dir_b, "stage_1_lifecycle_metrics.json")
        if not os.path.exists(stage_1_path_b):
            print(f"ℹ️ Only Stage 0 detected for Run B. Disabling warmup exclusion.")
            warmup_cutoff_b = 0.0
        else:
            stage_0_dur_b = get_stage_0_duration(dir_b)
            warmup_cutoff_b = first_start_b + stage_0_dur_b
        
    # Determine base names for split size folders
    base_dir = os.path.dirname(output_png)
    base_name = os.path.basename(output_png)
    name_no_ext, ext = os.path.splitext(base_name)
        
    # 3. OVERALL CDF curves
    print("📊 Generating overall CDF curves (Excluding Warmup)...")
    e2e_a, ttft_a, tpot_a = extract_metrics_from_requests(requests_a, start_time_limit=warmup_cutoff_a)
    e2e_b, ttft_b, tpot_b = [], [], []
    if is_dual:
        e2e_b, ttft_b, tpot_b = extract_metrics_from_requests(requests_b, start_time_limit=warmup_cutoff_b)
    generate_cdf_figure(e2e_a, ttft_a, tpot_a, e2e_b, ttft_b, tpot_b, label_a, label_b, is_dual, "Overall", output_png)
    
    if not no_split:
        # 4. SHORT Requests CDF curves (prompt < threshold tokens)
        print(f"📊 Generating SHORT requests CDF curves (prompt < {threshold} tokens)...")
        short_e2e_a, short_ttft_a, short_tpot_a = extract_metrics_from_requests(
            requests_a, start_time_limit=warmup_cutoff_a, max_prompt_len=threshold
        )
        short_e2e_b, short_ttft_b, short_tpot_b = [], [], []
        if is_dual:
            short_e2e_b, short_ttft_b, short_tpot_b = extract_metrics_from_requests(
                requests_b, start_time_limit=warmup_cutoff_b, max_prompt_len=threshold
            )
        out_path_short = os.path.join(base_dir, f"{name_no_ext}_short{ext}")
        generate_cdf_figure(
            short_e2e_a, short_ttft_a, short_tpot_a,
            short_e2e_b, short_ttft_b, short_tpot_b,
            label_a, label_b, is_dual, f"Short (Prompt < {threshold})", out_path_short
        )
        
        # 5. LONG Requests CDF curves (prompt >= threshold tokens)
        print(f"📊 Generating LONG requests CDF curves (prompt >= {threshold} tokens)...")
        long_e2e_a, long_ttft_a, long_tpot_a = extract_metrics_from_requests(
            requests_a, start_time_limit=warmup_cutoff_a, min_prompt_len=threshold
        )
        long_e2e_b, long_ttft_b, long_tpot_b = [], [], []
        if is_dual:
            long_e2e_b, long_ttft_b, long_tpot_b = extract_metrics_from_requests(
                requests_b, start_time_limit=warmup_cutoff_b, min_prompt_len=threshold
            )
        out_path_long = os.path.join(base_dir, f"{name_no_ext}_long{ext}")
        generate_cdf_figure(
            long_e2e_a, long_ttft_a, long_tpot_a,
            long_e2e_b, long_ttft_b, long_tpot_b,
            label_a, label_b, is_dual, f"Long (Prompt >= {threshold})", out_path_long
        )
        
    # 6. PER-STAGE CDFs
    print("📊 Extracting stage-level timings...")
    timings_a = get_stage_timings(dir_a, first_start_a)
    timings_b = get_stage_timings(dir_b, first_start_b) if is_dual else {}
    
    active_stages = [s for s in timings_a.keys() if s > 0]
    if active_stages:
        stages_dir = os.path.join(base_dir, "stages")
        os.makedirs(stages_dir, exist_ok=True)
        
        for stage_id in active_stages:
            print(f"   -> Generating CDF overlays for Stage {stage_id}...")
            limits_a = timings_a[stage_id]
            limits_b = timings_b[stage_id] if (is_dual and stage_id in timings_b) else None
            
            # 6.1. OVERALL Stage CDF
            stage_e2e_a, stage_ttft_a, stage_tpot_a = extract_metrics_from_requests(
                requests_a, start_time_limit=limits_a["start"], end_time_limit=limits_a["end"]
            )
            stage_e2e_b, stage_ttft_b, stage_tpot_b = [], [], []
            if limits_b:
                stage_e2e_b, stage_ttft_b, stage_tpot_b = extract_metrics_from_requests(
                    requests_b, start_time_limit=limits_b["start"], end_time_limit=limits_b["end"]
                )
            stage_output_path = os.path.join(stages_dir, f"stage_{stage_id}_cdfs.png")
            generate_cdf_figure(
                stage_e2e_a, stage_ttft_a, stage_tpot_a,
                stage_e2e_b, stage_ttft_b, stage_tpot_b,
                label_a, label_b, is_dual, f"Stage {stage_id} Overall", stage_output_path
            )
            
            if not no_split:
                # 6.2. SHORT Stage CDF (< threshold)
                short_stage_e2e_a, short_stage_ttft_a, short_stage_tpot_a = extract_metrics_from_requests(
                    requests_a, start_time_limit=limits_a["start"], end_time_limit=limits_a["end"], max_prompt_len=threshold
                )
                short_stage_e2e_b, short_stage_ttft_b, short_stage_tpot_b = [], [], []
                if limits_b:
                    short_stage_e2e_b, short_stage_ttft_b, short_stage_tpot_b = extract_metrics_from_requests(
                        requests_b, start_time_limit=limits_b["start"], end_time_limit=limits_b["end"], max_prompt_len=threshold
                    )
                stage_output_path_short = os.path.join(stages_dir, f"stage_{stage_id}_cdfs_short.png")
                generate_cdf_figure(
                    short_stage_e2e_a, short_stage_ttft_a, short_stage_tpot_a,
                    short_stage_e2e_b, short_stage_ttft_b, short_stage_tpot_b,
                    label_a, label_b, is_dual, f"Stage {stage_id} Short (<{threshold})", stage_output_path_short
                )
                
                # 6.3. LONG Stage CDF (>= threshold)
                long_stage_e2e_a, long_stage_ttft_a, long_stage_tpot_a = extract_metrics_from_requests(
                    requests_a, start_time_limit=limits_a["start"], end_time_limit=limits_a["end"], min_prompt_len=threshold
                )
                long_stage_e2e_b, long_stage_ttft_b, long_stage_tpot_b = [], [], []
                if limits_b:
                    long_stage_e2e_b, long_stage_ttft_b, long_stage_tpot_b = extract_metrics_from_requests(
                        requests_b, start_time_limit=limits_b["start"], end_time_limit=limits_b["end"], min_prompt_len=threshold
                    )
                stage_output_path_long = os.path.join(stages_dir, f"stage_{stage_id}_cdfs_long.png")
                generate_cdf_figure(
                    long_stage_e2e_a, long_stage_ttft_a, long_stage_tpot_a,
                    long_stage_e2e_b, long_stage_ttft_b, long_stage_tpot_b,
                    label_a, label_b, is_dual, f"Stage {stage_id} Long (>={threshold})", stage_output_path_long
                )
                
    print("✅ All CDF generation completed successfully!")

if __name__ == "__main__":
    main()
