# Plotting & Metrics Comparison Tools

This document describes the suite of tools available in this repository for analyzing, plotting, comparing, and stitching LLM-D experiment results.

---

## Directory Structure of Results

When you run experiments and generate plots, they are organized as follows:

```
results/
└── <namespace>/
    └── <use_case>/
        └── <timestamp>/                       # Raw experiment run directory
            ├── extracted_ladder_metrics.csv   # Aggregated metrics per stage
            ├── per_request_lifecycle_metrics.json
            ├── throughput_vs_qps.png          # Single-run throughput plot (1x3 subplots)
            ├── latency_vs_qps.png             # Single-run latency plot (1x3 subplots)
            ├── pod_mapping.json               # Consistent pod mapping (pod1, pod2...)
            └── timeseries/                    # Live timeseries from GMP
                ├── overall/                   # Aggregated pool metrics (KV, Queue size...)
                └── per_pod/                   # Per-pod metrics (waiting, running requests...)
```

---

## 1. Single-Run Analysis

These tools extract metrics from the raw harness JSON files and generate basic performance curves (Throughput/Latency vs Target QPS).

### Extract Metrics & Plot Ladder
Parses the per-stage JSON files in a run directory, generates `extracted_ladder_metrics.csv`, and creates basic throughput and latency plots.

* **Script**: `scripts/metrics/extract_poisson.py`
* **Output**: `throughput_vs_qps.png` (1x3 grid), `latency_vs_qps.png` (1x3 grid)
* **Usage**:
  ```bash
  python3 scripts/metrics/extract_poisson.py results/score-ns/cost_aware_scorer/1780528788
  ```

---

## 2. Multi-Run Comparison

These tools compare two different experiment runs (usually Baseline vs Variant) to analyze delta changes.

### Comparison Pipeline Wrapper
Orchestrates all comparison tools (CDF, Scatter, Performance curves, console tables) and places all results in a centralized comparison directory.

* **Script**: `scripts/compare_runs.sh`
* **Output Folder**: `results/<namespace>/comparisons/<LabelA>_<TimestampA>_vs_<LabelB>_<TimestampB>/`
* **Usage**:
  ```bash
  ./scripts/compare_runs.sh \
      results/score-ns/ratio_only_scorer/1780597756 \
      results/score-ns/cost_aware_scorer/1780597756 \
      -o results/score-ns/comparisons/RatioOnlyScorer_1780597756_vs_CostAwareScorer_1780597756 \
      --label-a RatioOnlyScorer --label-b CostAwareScorer
  ```

### Comparative Throughput & Latency Curves
Compares the performance ladder between two runs. Latency plot is split vertically into P50 (top) and P90 (bottom).

* **Script**: `scripts/plotting/plot_latency_by_qps.py`
* **Output**: `detailed_throughput.png` (1x3 grid), `detailed_latency.png` (2x3 grid)
* **Usage** (Called automatically by `compare_runs.sh`):
  ```bash
  python3 scripts/plotting/plot_latency_by_qps.py \
      results/score-ns/cost_aware_scorer/1780597756 \
      results/score-ns/ratio_only_scorer/1780597756 \
      --label-a CostAwareScorer --label-b RatioOnlyScorer \
      -o results/score-ns/comparisons/CostAware_vs_RatioOnly/figures/
  ```

### Latency CDF Step Curves
Generates Latency Cumulative Distribution Function (CDF) step curves, split into Overall, Short requests (<500 tokens), and Long requests (>=500 tokens).

* **Script**: `scripts/plotting/plot_latency_cdf.py`
* **Usage**: (Called automatically by `compare_runs.sh`)

### Comparative Scatter Plot
Generates a scatter plot mapping every single request's latency against its prompt length to visualize the distribution.

* **Script**: `scripts/plotting/plot_request_scatter.py`
* **Usage**: (Called automatically by `compare_runs.sh`)

### Prompt Token Cache Comparison Table
Extracts and compares cache hit/miss statistics from request logs, splitting them by Short/Long requests. Appended to the end of `compare.log`.

* **Script**: `scripts/metrics/compare_cache.py`
* **Usage**: (Called automatically by `compare_runs.sh` or standalone)
  ```bash
  python3 scripts/metrics/compare_cache.py \
      results/score-ns/cost_aware_scorer/1780597756/per_request_lifecycle_metrics.json \
      results/score-ns/ratio_only_scorer/1780597756/per_request_lifecycle_metrics.json \
      --label-a CostAware --label-b RatioOnly
  ```

---

## 3. Live Timeseries (GMP Prometheus)

These tools query Google Managed Prometheus (GMP) for the duration of the experiment run and plot metrics over time, marking where each stage started.

### Single Timeseries Plotter
Plots a single metric over time. Supports per-pod series with consistent labeling (dynamically mapping pod names to `pod1`, `pod2`... using `pod_mapping.json`).

* **Script**: `scripts/plotting/plot_metric_timeseries.py`
* **Presets**: `epp_kv`, `epp_queue`, `vllm_kv`, `vllm_queue`, `active_replicas`, `vllm_pod_waiting`, `vllm_pod_running`, `vllm_pod_kv`, `vllm_pod_cpu`, `epp_pod_queue`
* **Usage**:
  ```bash
  python3 scripts/plotting/plot_metric_timeseries.py \
      results/score-ns/cost_aware_scorer/1780528788 \
      --project bobzetian-gke-dev \
      --namespace score-ns \
      --metric vllm_pod_waiting
  ```
  *(Use `--custom-query` to pass any raw PromQL query instead of a preset)*

### Batch Timeseries Generator
Batch executes the timeseries plotter for all key presets and custom metrics, organizing them into `overall` and `per_pod` subfolders.

* **Script**: `scripts/plotting/generate_all_timeseries.py`
* **Usage**:
  ```bash
  python3 scripts/plotting/generate_all_timeseries.py \
      results/score-ns/cost_aware_scorer/1780528788 \
      --project bobzetian-gke-dev \
      --namespace score-ns
  ```

---

## 4. Experiment Stitching

These tools stitch together two different experiments (for example, a low-QPS sweep run and a high-QPS sweep run) to make them look like one continuous experiment.

### Stitch QPS Ladder (Curves)
Merges `extracted_ladder_metrics.csv` files, drops Stage 0 warmup, sorts them by QPS (interleaving the runs), re-indexes the stages, and plots the combined Throughput and Latency curves.

* **Script**: `scripts/metrics/stitch_ladder.py`
* **Usage**:
  ```bash
  python3 scripts/metrics/stitch_ladder.py \
      results/score-ns/cost_aware_scorer/1780534049 \
      results/score-ns/cost_aware_scorer/1780597756 \
      -o results/score-ns/cost_aware_scorer/stitched_1780534049_1780597756
  ```

### Stitch Timeseries Plots (Batch)
Stitches timeseries metrics by shifting the timestamps of the second run to start continuously after the first run ends (with a configurable visual GAP shaded area). It also handles consistent pod mapping across the stitched boundary.

* **Script**: `scripts/plotting/generate_all_stitched.py` (which orchestrates `stitch_timeseries.py`)
* **Usage**:
  ```bash
  python3 scripts/plotting/generate_all_stitched.py \
      results/score-ns/cost_aware_scorer/1780534049 \
      results/score-ns/cost_aware_scorer/1780597756 \
      -o results/score-ns/cost_aware_scorer/stitched_1780534049_1780597756 \
      --project bobzetian-gke-dev \
      --namespace score-ns
  ```
