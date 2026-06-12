#!/usr/bin/env python3
import re
import argparse
from collections import defaultdict
import os
import sys

# Use Agg backend for headless environments to avoid Tkinter/X11 errors
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

def parse_routing_analysis(file_path, target_scorer):
    """
    Parses routing_analysis.txt and extracts target_scorer scores for each pod over time.
    """
    data = defaultdict(list) # pod_name -> [(timestamp, score)]
    
    if not os.path.exists(file_path):
        print(f"Error: File not found: {file_path}", file=sys.stderr)
        sys.exit(1)
        
    with open(file_path, 'r') as f:
        content = f.read()
    
    # Split by request blocks
    blocks = content.split("====================================================================================================")
    
    available_scorers = set()
    
    for block in blocks:
        if not block.strip():
            continue
        
        # Extract timestamp
        ts_match = re.search(r"Timestamp:\s+([\d.]+)", block)
        if not ts_match:
            continue
        timestamp = float(ts_match.group(1))
        
        # Split by "Pod: " to get individual pod sections
        pod_sections = block.split("Pod: ")
        
        for pod_sec in pod_sections[1:]:
            lines = pod_sec.split('\n')
            if not lines:
                continue
            
            # First line is pod name (and potentially winner star)
            pod_line = lines[0].strip()
            pod_name = pod_line.split('🌟')[0].strip()
            
            score = None
            for line in lines[1:]:
                # Try to find any scorer to collect available scorers
                scorer_match = re.search(r"-\s+([a-zA-Z0-9_-]+)\s*:\s*([\d.]+)", line)
                if scorer_match:
                    available_scorers.add(scorer_match.group(1))
                    
                if target_scorer in line:
                    parts = line.split(':')
                    if len(parts) == 2:
                        try:
                            score = float(parts[1].strip())
                        except ValueError:
                            score = -1
                    break
            
            if score is not None:
                data[pod_name].append((timestamp, score))
                
    return data, available_scorers

def plot_timeseries(data, scorer_name, output_path, stacked=True):
    """
    Plots the timeseries data and saves it to output_path.
    """
    if not data:
        print(f"No data found for scorer: {scorer_name}", file=sys.stderr)
        return False
        
    # Find global min timestamp to calculate relative time
    all_timestamps = [ts for pod_data in data.values() for ts, _ in pod_data]
    if not all_timestamps:
        print("No timestamps found in data.", file=sys.stderr)
        return False
    min_ts = min(all_timestamps)
    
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
    parser.add_argument("log_file", help="Path to the routing_analysis.txt log file.")
    parser.add_argument("--scorer", default="queue-scorer", help="The scorer component to plot (default: queue-scorer).")
    parser.add_argument("--output", help="Path to save the output plot (e.g. plot.png). If omitted, saves to the same directory as the log file.")
    parser.add_argument("--no-stacked", dest="stacked", action="store_false", help="Plot all pods in a single panel instead of stacked panels.")
    parser.set_defaults(stacked=True)
    
    args = parser.parse_args()
    
    print(f"Parsing {args.log_file} for scorer '{args.scorer}'...")
    data, available_scorers = parse_routing_analysis(args.log_file, args.scorer)
    
    if not data:
        print(f"Error: No data parsed for scorer '{args.scorer}'.", file=sys.stderr)
        if available_scorers:
            print(f"Available scorers found in log: {', '.join(sorted(available_scorers))}", file=sys.stderr)
        else:
            print("No scorers found in log. Is this a valid routing_analysis.txt file?", file=sys.stderr)
        sys.exit(1)
        
    if not args.output:
        # Default output path: same dir as log file, with scorer name
        log_dir = os.path.dirname(args.log_file)
        log_base = os.path.basename(args.log_file)
        log_name, _ = os.path.splitext(log_base)
        suffix = "_stacked" if args.stacked else ""
        args.output = os.path.join(log_dir, f"{log_name}_{args.scorer.replace('-', '_')}{suffix}.png")
        
    plot_timeseries(data, args.scorer, args.output, args.stacked)

if __name__ == "__main__":
    main()
