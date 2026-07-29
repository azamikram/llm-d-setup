#!/usr/bin/env python3
"""
===============================================================================
SCRIPT NAME: plot_prefill_throughput_and_inflight.py
DESCRIPTION: Plots peak prefill throughput, estimated TTFT, routing outcomes, and
             per-pod inflight tokens over benchmark stages.

REQUIRED INPUT DATA:
  - <run_dir>/per_request_lifecycle_metrics.json: Per-request latencies & token counts.
  - <run_dir>/harness.log: Benchmark stage timings.

CLI USAGE:
  python3 scripts/plotting/plot_prefill_throughput_and_inflight.py <run_dir> [--output-dir OUT_DIR]

TECHNICAL DETAILS:
  - X-Axis: Benchmark Relative Time (sec)
  - Y-Axis: Tokens / sec & In-flight request count
  - Details: Computes moving window token prefill rate and inflight queue occupancy.
===============================================================================
"""
import argparse
import glob
import json
import os
import re
import sys
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.transforms as mtransforms

QUEUE_THRESHOLD_DEFAULT = 4194304.0  # Default in token_load.go

def parse_stage_timings(results_dir):
    stage_timings = {}
    
    # Method 1: Check stage_*_lifecycle_metrics.json files for request counts
    stage_files = sorted(glob.glob(os.path.join(results_dir, "stage_*_lifecycle_metrics.json")))
    if stage_files:
        offset = 0
        for s_file in stage_files:
            m = re.search(r"stage_(\d+)_lifecycle_metrics\.json", s_file)
            if m:
                s_num = int(m.group(1))
                try:
                    with open(s_file) as f:
                        data = json.load(f)
                    count = data.get("load_summary", {}).get("count", 0)
                    stage_timings[s_num] = {"req_idx": offset, "count": count}
                    offset += count
                except Exception as e:
                    print(f"Warning parsing {s_file}: {e}", file=sys.stderr)
        if stage_timings:
            return stage_timings

    # Method 2: Fallback to harness.log / stdout.log for timestamps
    for log_name in ["harness.log", "stdout.log"]:
        log_path = os.path.join(results_dir, log_name)
        if os.path.exists(log_path):
            start_pattern = re.compile(r'^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}).*Stage (\d+) - run started')
            try:
                with open(log_path) as f:
                    for line in f:
                        match = start_pattern.search(line)
                        if match:
                            s_num = int(match.group(2))
                            if s_num not in stage_timings:
                                stage_timings[s_num] = {}
            except Exception:
                pass

    return stage_timings

def main():
    parser = argparse.ArgumentParser(
        description="Plot Peak Prefill Throughput, TTFT, filter outcomes, and in-flight tokens for an experiment run."
    )
    parser.add_argument(
        "results_dir",
        help="Path to experiment results directory (e.g. results/prefill-throughput-ns/static-prefill/1785267918)"
    )
    parser.add_argument(
        "--output",
        default=None,
        help="Output image filepath."
    )
    parser.add_argument(
        "--output-dir", "-o",
        default=None,
        help="Output directory for generated plot."
    )
    args = parser.parse_args()

    results_dir = args.results_dir.rstrip("/")
    if not os.path.exists(results_dir):
        print(f"Error: Directory {results_dir} does not exist", file=sys.stderr)
        sys.exit(1)

    if args.output:
        out_path = args.output
    elif args.output_dir:
        out_path = os.path.join(args.output_dir, "prefill_throughput_and_inflight.png")
    else:
        out_path = os.path.join(results_dir, "plots", "throughput", "prefill_throughput_and_inflight.png")
    os.makedirs(os.path.dirname(out_path), exist_ok=True)

    epp_log_path = os.path.join(results_dir, "epp.log")
    routing_json_path = os.path.join(results_dir, "routing_analysis.json")

    # 1. Parse EPP Filter logs
    req_indices = []
    throughputs = []
    sticky_ttfts = []
    non_sticky_ttfts = []
    event_types = []

    if os.path.exists(epp_log_path):
        idx = 0
        current_req_tputs = []
        with open(epp_log_path) as f:
            for line in f:
                if "PrefixCacheAffinityFilter: calculated endpoint TTFT" in line:
                    try:
                        data = json.loads(line)
                        tp = data.get("throughput")
                        if tp and tp > 0:
                            current_req_tputs.append(tp)
                    except Exception:
                        pass
                elif "PrefixCacheAffinityFilter:" in line:
                    try:
                        data = json.loads(line)
                        msg = data.get("msg", "")
                        
                        # Use average dynamic throughput if captured for this request decision
                        if current_req_tputs:
                            tput = sum(current_req_tputs) / len(current_req_tputs)
                        else:
                            tput = data.get("prefillThroughput", 15928)
                        current_req_tputs = []

                        sticky_ttft = data.get("bestStickyTTFT", 0)
                        non_sticky_ttft = data.get("bestNonStickyTTFT", 0)

                        req_indices.append(idx)
                        throughputs.append(tput)
                        sticky_ttfts.append(sticky_ttft)
                        non_sticky_ttfts.append(non_sticky_ttft)

                        if "narrowed to sticky" in msg:
                            event_types.append("narrowed")
                        elif "TTFT load gate broken" in msg:
                            event_types.append("spillover")
                        else:
                            event_types.append("no_sticky")
                        idx += 1
                    except Exception:
                        pass

    # 2. Parse routing_analysis.json for per-pod in-flight tokens
    pod_inflight = {}
    time_indices = []
    if os.path.exists(routing_json_path):
        try:
            with open(routing_json_path) as f:
                rdata = json.load(f)

            # Discover pods
            pods = set()
            for info in rdata.values():
                for p in info.get("plugins", {}).keys():
                    pods.add(p)
            
            for p in pods:
                pod_inflight[p] = []

            start_ts = None
            for req_id, info in rdata.items():
                ts = info.get("timestamp", 0)
                if start_ts is None and ts > 0:
                    start_ts = ts
                time_indices.append(ts - start_ts if start_ts else 0)

                plugins = info.get("plugins", {})
                for p in pods:
                    score = plugins.get(p, {}).get("token-load-scorer", 1.0)
                    inflight = (1.0 - score) * QUEUE_THRESHOLD_DEFAULT
                    pod_inflight[p].append(inflight)
        except Exception as e:
            print(f"Warning reading routing_analysis.json: {e}", file=sys.stderr)

    stage_timings = parse_stage_timings(results_dir)

    # 3. Create Multi-Panel Plot
    fig, axes = plt.subplots(4, 1, figsize=(12, 12), sharex=True if req_indices else False)
    (ax1, ax2, ax3, ax4) = axes

    def apply_stage_indicators(ax, x_is_req_idx=True):
        trans = mtransforms.blended_transform_factory(ax.transData, ax.transAxes)
        for stage_num in sorted(stage_timings.keys()):
            st = stage_timings[stage_num]
            if "req_idx" in st:
                x_val = st["req_idx"]
                ax.axvline(x=x_val, color="gray", linestyle="--", alpha=0.5)
                ax.text(x_val + (3.0 if x_is_req_idx else 1.0), 0.95, f"S{stage_num}",
                        transform=trans, rotation=90, verticalalignment="top",
                        fontsize=9, color="gray", fontweight="bold")

    # Panel 1: Peak Prefill Throughput
    if req_indices:
        ax1.plot(req_indices, throughputs, color="darkviolet", linewidth=2.5, label="PeakPrefillThroughput (tok/s)")
        ax1.set_ylabel("Throughput (tok/s)")
        ax1.set_title("Peak Prefill Throughput")
        ax1.grid(True, which="both", ls="-", alpha=0.2)
        ax1.legend(loc="upper right")
        apply_stage_indicators(ax1, x_is_req_idx=True)

    # Panel 2: Estimated TTFT & Load Gate Penalty
    if req_indices:
        ax2.plot(req_indices, sticky_ttfts, color="crimson", label="bestStickyTTFT (ms)", alpha=0.8)
        ax2.plot(req_indices, non_sticky_ttfts, color="dodgerblue", label="bestNonStickyTTFT (ms)", alpha=0.8)
        ax2.axhline(y=500, color="orange", linestyle="--", label="maxTTFTPenaltyMs (500 ms)", linewidth=1.5)
        ax2.set_ylabel("TTFT (ms)")
        ax2.set_title("Filter Estimated TTFT & Load Gate Threshold")
        ax2.grid(True, which="both", ls="-", alpha=0.2)
        ax2.legend(loc="upper right")
        apply_stage_indicators(ax2, x_is_req_idx=True)

    # Panel 3: Routing Decisions
    if req_indices:
        spillover_x = [i for i, ev in enumerate(event_types) if ev == "spillover"]
        narrowed_x = [i for i, ev in enumerate(event_types) if ev == "narrowed"]
        ax3.scatter(narrowed_x, [1]*len(narrowed_x), color="limegreen", label=f"Narrowed to Sticky ({len(narrowed_x)})", alpha=0.7, s=20)
        ax3.scatter(spillover_x, [2]*len(spillover_x), color="red", label=f"TTFT Gate Broken ({len(spillover_x)})", alpha=0.9, s=40, marker="x")
        ax3.set_yticks([1, 2])
        ax3.set_yticklabels(["Sticky", "Spillover"])
        ax3.set_ylabel("Routing Outcome")
        ax3.set_title("PrefixCacheAffinityFilter Decisions")
        ax3.grid(True, which="both", ls="-", alpha=0.2)
        ax3.legend(loc="upper right")
        apply_stage_indicators(ax3, x_is_req_idx=True)

    # Panel 4: In-Flight Tokens per Pod
    if pod_inflight:
        colors = plt.rcParams['axes.prop_cycle'].by_key()['color']
        x_axis = req_indices if len(req_indices) == len(time_indices) else range(len(time_indices))
        for p_idx, (pod_name, inflights) in enumerate(pod_inflight.items()):
            short_name = pod_name[-5:] if len(pod_name) >= 5 else pod_name
            color = colors[p_idx % len(colors)]
            ax4.plot(x_axis[:len(inflights)], inflights, label=short_name, linewidth=1.5, color=color, alpha=0.85)

        ax4.set_xlabel("Filter Decision Request Index")
        ax4.set_ylabel("In-Flight Tokens")
        ax4.set_title("Exact In-Flight Tokens per Decode Pod")
        ax4.grid(True, which="both", ls="-", alpha=0.2)
        ax4.legend(loc="upper left")
        apply_stage_indicators(ax4, x_is_req_idx=True)

    plt.tight_layout()
    plt.savefig(out_path, dpi=150, bbox_inches="tight")
    plt.close()
    print(f"Saved prefill throughput & inflight tokens plot to: {out_path}")

if __name__ == "__main__":
    main()
