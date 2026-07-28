#!/usr/bin/env python3
import argparse
import os
import sys
import time
import experiment_common as common

def main():
    setup_dir = os.path.dirname(os.path.realpath(__file__))
    project_env = common.load_project_env(setup_dir)
    
    parser = argparse.ArgumentParser(
        description="Orchestrate LLM Scheduling Experiments: Run Usecase A, Run Usecase B, and Compare."
    )
    parser.add_argument(
        "--usecase-a",
        default="ratio_only_scorer",
        help="Name of the first EPP usecase configuration (default: ratio_only_scorer)"
    )
    parser.add_argument(
        "--usecase-b",
        default="cost_aware_scorer",
        help="Name of the second EPP usecase configuration (default: cost_aware_scorer)"
    )
    parser.add_argument(
        "-w", "--workload-config",
        dest="workload_config",
        help="Path to the workload config file (default: configs/workloads/bimodal.yaml)"
    )
    parser.add_argument(
        "-b", "--base-config",
        help="Optional name or path of the base EPP config to merge with"
    )
    parser.add_argument(
        "--no-split",
        action="store_true",
        help="Disable Short/Long request splits in CDF plots."
    )
    
    parser.add_argument(
        "--label-a",
        help="Custom display label for Usecase A in plots (default: CamelCase of usecase name)"
    )
    parser.add_argument(
        "--label-b",
        help="Custom display label for Usecase B in plots (default: CamelCase of usecase name)"
    )
    
    # Add common GKE/GCP arguments
    common.add_common_arguments(parser, project_env)

    args = parser.parse_args()

    # Resolve workload config default
    workload_config = args.workload_config
    if not workload_config:
        workload_config = os.path.join(setup_dir, "configs", "workloads", "bimodal.yaml")

    # Convert usecase names to CamelCase for plotting labels if labels not explicitly provided
    label_a = args.label_a if args.label_a else common.to_camel_case(args.usecase_a)
    label_b = args.label_b if args.label_b else common.to_camel_case(args.usecase_b)

    print("==================================================================")
    print("🚀 LLM-D EXPERIMENT ORCHESTRATOR")
    print(f"   Usecase A:  {args.usecase_a} (Label: {label_a})")
    print(f"   Usecase B:  {args.usecase_b} (Label: {label_b})")
    print(f"   Workload:   {workload_config}")
    print(f"   Namespace:  {args.namespace}")
    print(f"   Release:    {args.release}")
    if args.project:
        print(f"   GCP Project:{args.project}")
    if args.dry_run:
        print("   *** DRY RUN MODE ***")
    print("==================================================================")

    # Generate unique experiment ID for this run to avoid conflicts
    experiment_id = str(int(time.time()))
    run_env = os.environ.copy()
    run_env["EXPERIMENT_ID"] = experiment_id

    # Define the new directory structure: all results inside the comparison directory named after the experiment ID
    comp_root = os.path.join(setup_dir, "results", args.namespace, "comparisons", experiment_id)
    path_a = os.path.join(comp_root, args.usecase_a)
    path_b = os.path.join(comp_root, args.usecase_b)

    # 1. Run Experiment A
    print(f"\n▶️ Running Usecase A ({args.usecase_a})...")
    success_a = common.run_benchmark(
        usecase_name=args.usecase_a,
        workload_config=workload_config,
        namespace=args.namespace,
        release=args.release,
        version=args.version,
        output_dir=path_a,
        setup_dir=setup_dir,
        experiment_id=experiment_id,
        project=args.project,
        capture_epp_logs=args.capture_epp_logs,
        dry_run=args.dry_run,
        base_config=args.base_config
    )
    if not success_a and not args.dry_run:
        print(f"❌ Error: Experiment A ({args.usecase_a}) failed.", file=sys.stderr)
        sys.exit(1)

    if not args.dry_run:
        print(f"   Waiting {args.settle_time}s for GKE state to settle...")
        time.sleep(args.settle_time)

    # 2. Run Experiment B
    print(f"\n▶️ Running Usecase B ({args.usecase_b})...")
    success_b = common.run_benchmark(
        usecase_name=args.usecase_b,
        workload_config=workload_config,
        namespace=args.namespace,
        release=args.release,
        version=args.version,
        output_dir=path_b,
        setup_dir=setup_dir,
        experiment_id=experiment_id,
        project=args.project,
        capture_epp_logs=args.capture_epp_logs,
        dry_run=args.dry_run,
        base_config=args.base_config
    )
    if not success_b and not args.dry_run:
        print(f"❌ Error: Experiment B ({args.usecase_b}) failed.", file=sys.stderr)
        sys.exit(1)

    if args.dry_run:
        print("\n📊 [DRY-RUN] Dual experiment complete.")
        return

    print("\n==================================================================")
    print(f"✅ DUAL BENCHMARK RUNS COMPLETED SUCCESSFULLY!")
    print(f"   Run A Output Path: {path_a}")
    print(f"   Run B Output Path: {path_b}")
    print("==================================================================")

if __name__ == "__main__":
    main()
