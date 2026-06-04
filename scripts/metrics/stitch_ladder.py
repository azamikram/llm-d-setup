#!/usr/bin/env python3
import argparse
import csv
import os
import sys

# Add scripts/metrics to path to import extract_poisson
sys.path.append(os.path.dirname(os.path.realpath(__file__)))
try:
    from extract_poisson import plot_metrics
    HAS_PLOT = True
except ImportError:
    HAS_PLOT = False
    print("Warning: Could not import plot_metrics from extract_poisson.py. Plotting will be skipped.")

def read_csv(path):
    if not os.path.exists(path):
        print(f"Error: File not found: {path}", file=sys.stderr)
        return []
    with open(path, 'r') as f:
        reader = csv.DictReader(f)
        data = []
        for row in reader:
            parsed_row = {}
            for k, v in row.items():
                if v in ('', None, 'null'):
                    parsed_row[k] = None
                elif k in ('Stage'):
                    parsed_row[k] = int(float(v))
                else:
                    parsed_row[k] = float(v)
            data.append(parsed_row)
        return data

def main():
    parser = argparse.ArgumentParser(description="Stitch ladder metrics from two runs and plot them.")
    parser.add_argument("run_a_dir", help="Path to Run A directory")
    parser.add_argument("run_b_dir", help="Path to Run B directory")
    parser.add_argument("-o", "--output-dir", required=True, help="Path to output directory for stitched results")
    parser.add_argument("--drop-warmup", action="store_true", default=True, help="Drop Stage 0 (warmup) from both runs (default: True)")
    
    args = parser.parse_args()
    
    csv_a = os.path.join(args.run_a_dir, "extracted_ladder_metrics.csv")
    csv_b = os.path.join(args.run_b_dir, "extracted_ladder_metrics.csv")
    
    data_a = read_csv(csv_a)
    data_b = read_csv(csv_b)
    
    if not data_a or not data_b:
        print("Error: Failed to read data from one or both runs.")
        sys.exit(1)
        
    # Drop warmup if requested
    if args.drop_warmup:
        data_a = [r for r in data_a if r["Stage"] > 0]
        data_b = [r for r in data_b if r["Stage"] > 0]
        
    # Merge
    merged_data = data_a + data_b
    
    # Sort by Target QPS
    merged_data.sort(key=lambda x: x["Target QPS"])
    
    # Re-index Stage to 1, 2, 3...
    for i, row in enumerate(merged_data):
        row["Stage"] = i + 1
        
    # Save merged CSV
    os.makedirs(args.output_dir, exist_ok=True)
    output_csv = os.path.join(args.output_dir, "extracted_ladder_metrics.csv")
    
    if merged_data:
        headers = merged_data[0].keys()
        with open(output_csv, 'w', newline='') as f:
            writer = csv.DictWriter(f, fieldnames=headers)
            writer.writeheader()
            for row in merged_data:
                writer.writerow(row)
        print(f"Saved stitched ladder metrics to: {output_csv}")
        
        # Plot
        if HAS_PLOT:
            has_gmp = merged_data[0].get("KV Cache Mean (%)") is not None
            plot_metrics(merged_data, args.output_dir, has_gmp)
            print(f"Generated stitched plots in: {args.output_dir}")
    else:
        print("No data to save.")

if __name__ == "__main__":
    main()
