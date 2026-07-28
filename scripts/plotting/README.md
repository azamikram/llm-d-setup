# Plotting Framework & Plugin Architecture

This directory contains standardized plotting scripts for analyzing benchmark runs, EPP telemetry, latency distributions, and throughput metrics.

---

## 1. Script Categories

Plotting scripts are organized into standard categories:

| Category | Description | Primary Scripts |
| :--- | :--- | :--- |
| **`epp`** | Internal EPP proxy state & refresh telemetry | `plot_epp_refresh_interval.py`, `plot_epp_backend_state_updates.py` |
| **`scoring`** | Load balancer routing decision scoring | `plot_epp_routing_scores.py` |
| **`latency`** | Latency distributions and CDFs | `plot_latency_cdf.py`, `plot_latency_by_qps.py`, `plot_request_scatter.py` |
| **`throughput`** | System capacity & token breakdown | `plot_prefill_throughput_and_inflight.py`, `plot_token_length_breakdown.py` |
| **`timeseries`** | Continuous Prometheus metrics | `plot_metric_timeseries.py`, `generate_all_timeseries.py` |
| **`sweeps`** | Multi-run parameter comparative sweeps | `plot_sweep_results.py`, `plot_throughput_latency_sweep.py`, `plot_refresh_interval_cdf_sweep.py` |

---

## 2. Standardized Script Header Protocol

Every plotting script in this directory **MUST** begin with a structured docstring in the following format:

```python
"""
===============================================================================
SCRIPT NAME: <script_basename.py>
DESCRIPTION: <Concise explanation of the output figure>

REQUIRED INPUT DATA:
  - <run_dir>/<input_file>: <Description of required log/json file>

CLI USAGE:
  python3 scripts/plotting/<script_basename.py> <run_dir> [--output-dir OUT_DIR]

TECHNICAL DETAILS:
  - X-Axis: <Metric / Unit>
  - Y-Axis: <Metric / Unit>
  - Key Details: <Data filtering, thresholds, log regex, or math formulas>
===============================================================================
"""
```

---

## 4. Visual Styling & Formatting Standards

To ensure consistent plot formatting across all generated figures:

* **Dimensions & Resolution**: Single-panel plots use `figsize=(12, 6)`, multi-panel subplots use `figsize=(12, 8)` or `figsize=(14, 8)`. Always export with `dpi=300` and `bbox_inches='tight'`.
* **Color Palette**:
  - Primary / Run A: `royalblue` (`#1f77b4`)
  - Secondary / Run B: `crimson` (`#d62728`)
  - Pod Categorical Series: `tab10` colormap (`matplotlib.colormaps["tab10"]`)
* **Gridlines & Typography**:
  - Grid: Light dashed gridlines (`plt.grid(True, linestyle="--", alpha=0.5)`).
  - Titles: 14pt bold (`fontsize=14, fontweight="bold"`).
  - Labels: 12pt with explicit units (`fontsize=12`).
  - Y-Axis: Force zero-baseline (`plt.ylim(bottom=0)`) for non-log rate/count metrics.

