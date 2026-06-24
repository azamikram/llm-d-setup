#!/usr/bin/env python3
import re
import argparse
from collections import defaultdict
import os
import sys
import datetime
import calendar
import json

# Add workspace root to sys.path to allow importing experiment_common
script_dir = os.path.dirname(os.path.abspath(__file__))
workspace_root = os.path.abspath(os.path.join(script_dir, "..", ".."))
if workspace_root not in sys.path:
    sys.path.insert(0, workspace_root)
import experiment_common as common

# Use Agg backend for headless environments to avoid Tkinter/X11 errors
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.transforms as mtransforms

def parse_routing_analysis(file_path, target_scorer):
    """
    Parses routing_analysis.json and extracts target_scorer scores for each pod over time.
    Supports recalculating final combined scores using epp-conf.yaml weights.
    """
    data = defaultdict(list) # pod_name -> [(timestamp, score)]
    available_scorers = set()
    
    if not os.path.exists(file_path):
        print(f"Error: File not found: {file_path}", file=sys.stderr)
        sys.exit(1)
        
    try:
        with open(file_path, 'r') as f:
            epp_data = json.load(f)
    except Exception as e:
        print(f"Error: Failed to load EPP JSON data: {e}", file=sys.stderr)
        sys.exit(1)
        
    # If plotting final score, we may need to load weights to recalculate it (in case EPP didn't log it)
    weights = {}
    is_final = target_scorer in ["Final Combined Score", "final-score", "_final_score"]
    if is_final:
        run_dir = os.path.dirname(file_path)
        try:
            weights = common.load_weights_from_epp_config(run_dir)
        except Exception as e:
            print(f"Warning: Could not load EPP config to calculate final score: {e}. Plotting may be incomplete.", file=sys.stderr)
            
    for req_id, req_data in epp_data.items():
        ts = req_data.get("timestamp")
        if ts is None:
            continue
            
        for pod_name, plugins in req_data.get("plugins", {}).items():
            # Collect available scorers from the plugins dictionary
            for scorer in plugins.keys():
                available_scorers.add(scorer)
                
            score = None
            if is_final:
                # Try to get EPP's own logged final score first
                score = req_data.get("final_scores", {}).get(pod_name)
                # Fallback to recalculation if EPP didn't log it but we have weights
                if score is None and weights:
                    score = 0.0
                    for name, weight in weights.items():
                        score += plugins.get(name, 0.0) * weight
            else:
                score = plugins.get(target_scorer)
                
            if score is not None:
                data[pod_name].append((ts, score))
                
    # Always include Final Combined Score as available if we found any data
    if available_scorers:
        available_scorers.add("Final Combined Score")
        
    return data, available_scorers

def parse_log_for_timings(results_dir):
    """Parses harness.log or stdout.log for stage start/end timings."""
    stage_timings = {}
    start_pattern = re.compile(r'^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}).*Stage (\d+) - run started')
    end_pattern = re.compile(r'^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}).*Stage (\d+) - run completed')
    
    log_files = ["harness.log", "stdout.log"]
    log_path = None
    for f in log_files:
        path = os.path.join(results_dir, f)
        if os.path.exists(path):
            log_path = path
            break
            
    if not log_path:
        return None
        
    try:
        with open(log_path, 'r') as file:
            for line in file:
                start_match = start_pattern.search(line)
                if start_match:
                    dt_str, stage_str = start_match.groups()
                    dt = datetime.datetime.strptime(dt_str, "%Y-%m-%d %H:%M:%S")
                    epoch = calendar.timegm(dt.utctimetuple())
                    stage_num = int(stage_str)
                    if stage_num not in stage_timings:
                        stage_timings[stage_num] = {}
                    stage_timings[stage_num]["start"] = epoch
                    
                end_match = end_pattern.search(line)
                if end_match:
                    dt_str, stage_str = end_match.groups()
                    dt = datetime.datetime.strptime(dt_str, "%Y-%m-%d %H:%M:%S")
                    epoch = calendar.timegm(dt.utctimetuple())
                    stage_num = int(stage_str)
                    if stage_num not in stage_timings:
                        stage_timings[stage_num] = {}
                    stage_timings[stage_num]["end"] = epoch
    except Exception as e:
        print(f"Warning: Failed to parse log for timings: {e}", file=sys.stderr)
        return None
                
    return stage_timings

def plot_timeseries(data, scorer_name, output_path, stacked=True, stage_timings=None):
    """
    Plots the timeseries data and saves it to output_path.
    """
    if not data:
        print(f"No data found for scorer: {scorer_name}", file=sys.stderr)
        return False
        
    # Find global min/max timestamp to calculate relative time and duration
    all_timestamps = [ts for pod_data in data.values() for ts, _ in pod_data]
    if not all_timestamps:
        print("No timestamps found in data.", file=sys.stderr)
        return False
    min_ts = min(all_timestamps)
    max_ts = max(all_timestamps)
    last_time = max_ts - min_ts
    
    # Calculate start_time (real clock baseline) from stage_timings if available
    start_time = None
    if stage_timings:
        starts = [st["start"] for st in stage_timings.values() if "start" in st]
        if starts:
            start_time = min(starts)
    
    num_pods = len(data)
    
    if stacked:
        fig, axes = plt.subplots(num_pods, 1, figsize=(12, 2.5 * num_pods), sharex=True, sharey=True, squeeze=False)
        sorted_pods = sorted(data.keys())
        
        for i, pod_name in enumerate(sorted_pods):
            ax = axes[i, 0]
            val_list = data[pod_name]
            sorted_val_list = sorted(val_list, key=lambda x: x[0])
            
            timestamps = [ts - min_ts for ts, _ in sorted_val_list]
            scores = [score for _, score in sorted_val_list]
            
            display_name = pod_name
            if len(pod_name) > 30:
                parts = pod_name.split('-')
                if len(parts) > 1:
                    display_name = f"...-{parts[-1]}"
            
            ax.plot(timestamps, scores, marker='o', linestyle='-', markersize=4, alpha=0.7, color=f"C{i}")
            ax.set_title(display_name, fontsize=10, loc='left')
            ax.grid(True, linestyle='--', alpha=0.6)
            
        # Add stage markers to all subplots
        if stage_timings and start_time is not None:
            stages = sorted(stage_timings.keys())
            for i in range(num_pods):
                ax = axes[i, 0]
                trans = mtransforms.blended_transform_factory(ax.transData, ax.transAxes)
                for stage in stages:
                    st = stage_timings[stage]
                    if "start" in st:
                        t_start = st["start"] - start_time
                        if 0 <= t_start <= last_time:
                            ax.axvline(x=t_start, color='gray', linestyle='--', alpha=0.5)
                            # Only label stages on the top subplot to avoid clutter
                            if i == 0:
                                ax.text(t_start + 2.0, 0.95, f"S{stage}", transform=trans, rotation=90, 
                                         verticalalignment='top', fontsize=8, color='gray')
                    if "end" in st:
                        t_end = st["end"] - start_time
                        if 0 <= t_end <= last_time:
                            ax.axvline(x=t_end, color='lightgray', linestyle=':', alpha=0.5)

            
        # Set common labels
        fig.text(0.5, 0.02, 'Relative Time (seconds)', ha='center', va='center', fontsize=12)
        fig.text(0.02, 0.5, f'Score ({scorer_name})', ha='center', va='center', rotation='vertical', fontsize=12)
        fig.suptitle(f'EPP {scorer_name} Timeseries by Pod', fontsize=14)
        plt.tight_layout(rect=[0.05, 0.05, 1, 0.95])
    else:
        plt.figure(figsize=(12, 6))
        for i, (pod_name, val_list) in enumerate(data.items()):
            sorted_val_list = sorted(val_list, key=lambda x: x[0])
            timestamps = [ts - min_ts for ts, _ in sorted_val_list]
            scores = [score for _, score in sorted_val_list]
            
            display_name = pod_name
            if len(pod_name) > 20:
                parts = pod_name.split('-')
                if len(parts) > 1:
                    display_name = f"...-{parts[-1]}"
                    
            plt.plot(timestamps, scores, label=display_name, marker='o', linestyle='-', markersize=4, alpha=0.7, color=f"C{i}")
            
        # Add stage markers to the single plot
        if stage_timings and start_time is not None:
            ax = plt.gca()
            trans = mtransforms.blended_transform_factory(ax.transData, ax.transAxes)
            stages = sorted(stage_timings.keys())
            for stage in stages:
                st = stage_timings[stage]
                if "start" in st:
                    t_start = st["start"] - start_time
                    if 0 <= t_start <= last_time:
                        ax.axvline(x=t_start, color='gray', linestyle='--', alpha=0.5)
                        ax.text(t_start + 2.0, 0.95, f"S{stage}", transform=trans, rotation=90, 
                                 verticalalignment='top', fontsize=8, color='gray')
                if "end" in st:
                    t_end = st["end"] - start_time
                    if 0 <= t_end <= last_time:
                        ax.axvline(x=t_end, color='lightgray', linestyle=':', alpha=0.5)

            
        plt.xlabel('Relative Time (seconds)')
        plt.ylabel(f'Score ({scorer_name})')
        plt.title(f'EPP {scorer_name} Timeseries by Pod')
        plt.grid(True, linestyle='--', alpha=0.6)
        plt.legend(bbox_to_anchor=(1.05, 1), loc='upper left')
        plt.tight_layout()
    
    try:
        plt.savefig(output_path, dpi=300)
        print(f"Successfully saved plot to: {output_path}")
        return True
    except Exception as e:
        print(f"Failed to save plot: {e}", file=sys.stderr)
        return False

def main():
    parser = argparse.ArgumentParser(description="Plot EPP scorer component scores as a timeseries.")
    parser.add_argument("log_file", help="Path to the routing_analysis.json file.")
    parser.add_argument("--scorer", default="queue-scorer", help="The scorer component to plot (default: queue-scorer).")
    parser.add_argument("--output", help="Path to save the output plot (e.g. plot.png). If omitted, saves to the same directory as the log file.")
    parser.add_argument("--no-stacked", dest="stacked", action="store_false", help="Plot all pods in a single panel instead of stacked panels.")
    parser.set_defaults(stacked=True)
    
    args = parser.parse_args()
    
    print(f"Parsing {args.log_file} for scorer '{args.scorer}'...")
    data, available_scorers = parse_routing_analysis(args.log_file, args.scorer)
    
    # Parse stage timings from the same directory
    run_dir = os.path.dirname(os.path.abspath(args.log_file))
    stage_timings = parse_log_for_timings(run_dir)
    if stage_timings:
        print(f"Loaded stage timings from log in {run_dir}")
    else:
        print(f"Warning: Could not load stage timings from log in {run_dir}")
        
    if not data:
        print(f"Error: No data parsed for scorer '{args.scorer}'.", file=sys.stderr)
        if available_scorers:
            print(f"Available scorers found in data: {', '.join(sorted(available_scorers))}", file=sys.stderr)
        else:
            print("No scorers found in data. Is this a valid routing_analysis.json file?", file=sys.stderr)
        sys.exit(1)
        
    if not args.output:
        # Default output path: scoring_functions/ subdirectory inside same dir as log file
        log_dir = os.path.dirname(args.log_file)
        output_dir = os.path.join(log_dir, "scoring_functions")
        os.makedirs(output_dir, exist_ok=True)
        log_base = os.path.basename(args.log_file)
        log_name, _ = os.path.splitext(log_base)
        suffix = "_stacked" if args.stacked else ""
        args.output = os.path.join(output_dir, f"{log_name}_{args.scorer.replace('-', '_')}{suffix}.png")
        
    plot_timeseries(data, args.scorer, args.output, args.stacked, stage_timings)


if __name__ == "__main__":
    main()
