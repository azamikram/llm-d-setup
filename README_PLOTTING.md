# Plotting & Metrics Comparison Tools

This document describes the suite of tools available in this repository for analyzing, plotting, comparing, and stitching LLM-D experiment results.

---

## 1. Plotting Pipeline Orchestrator (`generate_plots.py`)

All post-run plot generation is managed by the central orchestrator script: `generate_plots.py`.

### Usage
```bash
python3 generate_plots.py --run-dir <RUN_DIR> --plots <CATEGORIES_OR_SCRIPTS...>
```

### Supported Plot Categories
* **`epp`**: EPP proxy refresh intervals and model server backend state updates (`WaitingQueueSize`, `RunningRequestsSize`, `KVCacheUsagePercent`).
* **`scoring`**: EPP load balancer scoring function timeseries and request size threshold splits.
* **`latency`**: TTFT and E2E latency CDFs, latency vs QPS, and prompt length scatter plots.
* **`throughput`**: Peak prefill token rate, inflight queue occupancy, and token length distribution stacked bars.
* **`timeseries`**: Continuous Prometheus/GMP metrics (CPU, Memory, GPU KV cache utilization).
* **`sweeps`**: Multi-run comparative grids and sweep summary plots.
* **`all`**: Runs all applicable single-run plotting scripts.

---

## 2. Single-Run Analysis Scripts

| Script | Category | Description & Primary Output |
| :--- | :--- | :--- |
| `scripts/plotting/plot_epp_refresh_interval.py` | `epp` | Analyzes `epp.log` to generate refresh interval distribution histograms and timeline jitter plots (`scoring_functions/epp_refresh_interval_jitter.png`). |
| `scripts/plotting/plot_epp_backend_state_updates.py` | `epp` | Parses model server state updates from `epp.log` to plot `WaitingQueueSize`, `RunningRequestsSize`, and `KVCacheUsagePercent` over time. |
| `scripts/plotting/plot_epp_routing_scores.py` | `scoring` | Plots EPP load balancer scoring components (`routing_analysis.json`) with optional prompt token threshold splits (`Short` vs `Long`). |
| `scripts/plotting/plot_latency_cdf.py` | `latency` | Generates empirical CDF step curves for TTFT and E2E latency (`latency_cdf.png`). |
| `scripts/plotting/plot_prefill_throughput_and_inflight.py` | `throughput` | Plots peak prefill token throughput and per-pod inflight request occupancy over benchmark stages (`prefill_throughput_and_inflight.png`). |
| `scripts/plotting/plot_token_length_breakdown.py` | `throughput` | Generates stacked bar plots for system prompt, user prompt, and output token length breakdown (`token_length_breakdown.png`). |
| `scripts/plotting/plot_metric_timeseries.py` | `timeseries` | Queries Prometheus/GMP for continuous metric timeseries (CPU, GPU, Memory, KV cache) per pod. |
| `scripts/plotting/generate_all_timeseries.py` | `timeseries` | Batch runner that executes `plot_metric_timeseries.py` across standard metric configurations. |

---

## 3. Multi-Run & Sweep Comparison

| Tool / Script | Purpose & Usage |
| :--- | :--- |
| `scripts/compare_runs.sh` | Orchestrates dual-run comparative scatter plots (`length-latency.png`), latency CDF overlays (`latency-cdfs.png`), performance ladder curves (`detailed.png`), and cache comparison metrics (`compare.log`).<br>`bash scripts/compare_runs.sh <run_a> <run_b> --label-a RunA --label-b RunB` |
| `scripts/plotting/plot_request_scatter.py` | Generates comparative request scatter plots (Prompt Tokens vs TTFT/E2E Latency). |
| `scripts/plotting/plot_latency_by_qps.py` | Generates comparative throughput & latency ladder curves across QPS/concurrency levels. |
| `scripts/plotting/plot_sweep_results.py` | Scans a sweep directory containing multiple parameter subfolders and outputs comparative summary plots (`sweep_metrics.png`). |
| `scripts/plotting/plot_throughput_latency_sweep.py` | Plots a 2x3 throughput vs latency grid (TTFT/E2E vs request rate) across sweep runs. |
| `scripts/plotting/plot_refresh_interval_cdf_sweep.py` | Plots comparative CDF curves of metric refresh interval latencies across sweep runs. |

---

## 4. Experiment Stitching Utilities

* **`scripts/metrics/stitch_ladder.py`**: Merges QPS ladder metrics across multi-stage experiment runs into a unified curve.
* **`scripts/plotting/stitch_timeseries.py`**: Stitches continuous Prometheus timeseries metrics across separate stage windows.
