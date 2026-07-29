# Agent Directives: Plotting Scripts Framework & Maintenance

This document defines mandatory rules and protocols for AI agents inspecting, modifying, or creating plotting scripts in `scripts/plotting/`.

---

## 1. Primary Directive: Audit & Repurpose First (Zero Bloat)

⚠️ **RESIST THE URGE TO CREATE A NEW PLOTTING SCRIPT.**

Before creating any new plotting script, you **MUST**:
1. **Audit Existing Scripts**: Inspect all scripts in `scripts/plotting/` (refer to `scripts/plotting/README.md` and `README_PLOTTING.md`).
2. **Repurpose / Extend**: Evaluate whether an existing script can be extended or parameterized to generate the required figure.
3. **Code Quality Constraint**: Extend an existing script **ONLY IF** it can be done cleanly without breaking backwards compatibility, adding fragile conditional branching, or degrading code maintainability.
4. **New Script Exemption**: Create a brand-new script **ONLY IF**:
   - The target visualization represents a fundamentally new metric or category not covered by existing plotters.
   - Modifying an existing script would introduce excessive complexity, unmaintainable code, or break existing execution contracts.

---

## 2. Mandatory Visual Styling & Formatting Standards

All plotting scripts **MUST** enforce consistent visual formatting:

### Figure Sizing & DPI
* Single-panel plots: `figsize=(12, 6)`
* Multi-panel grid subplots: `figsize=(12, 8)` or `figsize=(14, 8)`
* Figure saving: Always use `dpi=300` and `bbox_inches='tight'`:
  `plt.savefig(output_path, dpi=300, bbox_inches="tight")`

### Color Palette Standardization
* **Run A / Primary Series**: `royalblue` (`#1f77b4`)
* **Run B / Comparative Series**: `crimson` (`#d62728`)
* **Pod Categorical Series**: Use `tab10` palette (`matplotlib.colormaps["tab10"]`) for consistent multi-pod color assignment.
* **Shaded Regions / Confidence Intervals**: Use `alpha=0.15` to `0.3`.

### Gridlines, Typography & Axes
* **Grid**: Always enable light dashed gridlines: `plt.grid(True, linestyle="--", alpha=0.5)`.
* **Titles**: `fontsize=14, fontweight="bold"`
* **Axis Labels**: `fontsize=12` with explicit units (e.g. `Time (s)`, `Latency (ms)`, `Throughput (t/s)`).
* **Y-Axis Range**: Force lower bound `plt.ylim(bottom=0)` for metric rates/counts (unless log-scaled).
* **Stage Markers**: Draw vertical dashed lines for stage transitions:
  `ax.axvline(x=stage_start, color="gray", linestyle="--", alpha=0.7)`

---

## 3. Defensive Code & Execution Best Practices

1. **Graceful Error Recovery (No Pipeline Crashes)**:
   If required data files (e.g. `extract_poisson.csv` or `epp.log`) are missing or empty in a run directory, log a soft warning (`⚠️ Warning: <file> not found. Skipping <plot_name>.`) and return cleanly (`return 0`) instead of throwing an unhandled exception or calling `sys.exit(1)`.

2. **Timeline Alignment & Zero-Second Reference**:
   All timeseries plots MUST align relative benchmark time `t = 0` using the earliest timestamp found in `harness.log` (Stage 0 start) or the first request log entry.

3. **Explicit Memory Clean-up**:
   Always call `plt.close()` or `plt.close(fig)` immediately after saving a figure to prevent Matplotlib memory accumulation during batch orchestrations.

4. **Directory Auto-Creation**:
   Ensure output directories under `plots/<category>/` are auto-created prior to saving figures:
   `os.makedirs(os.path.dirname(output_path), exist_ok=True)`

5. **Reuse Common Utilities**:
   Import `experiment_common` for shared functions (e.g., `load_project_env`, `load_weights_from_epp_config`, `get_latest_run_dir`) instead of writing custom YAML parsers or duplicate file search logic.

---

## 4. Protocol for Adding a New Plotting Script

If creating a new script is strictly required after completing the audit step:

### Step 1: File Naming Convention
Name the file in `snake_case` using the prefix `plot_`:
`scripts/plotting/plot_<domain_or_feature>_<type>.py` (e.g., `plot_token_throughput_timeseries.py`).

### Step 2: Include Mandatory Header Docstring
Every plotting script MUST begin at line 1 with this exact structured docstring format:

```python
"""
===============================================================================
SCRIPT NAME: plot_example_metric.py
DESCRIPTION: <Short 1-2 sentence description of the output figure>

REQUIRED INPUT DATA:
  - <run_dir>/<file_name>: <Description of required input file and consumed fields>

CLI USAGE:
  python3 scripts/plotting/plot_example_metric.py <run_dir> [--output-dir OUT_DIR]

TECHNICAL DETAILS:
  - X-Axis: <Metric / Unit>
  - Y-Axis: <Metric / Unit>
  - Details: <Filtering rules, percentile math, regex details>
===============================================================================
"""
```

### Step 3: Implement Standard CLI & Function Entrypoint
* Set `matplotlib.use('Agg')` BEFORE importing `matplotlib.pyplot`.
* Accept `<run_dir>` as the first positional CLI argument (supporting directory paths directly).
* Define and export `main(run_dir, output_dir=None, **kwargs)` for both CLI and programmatic execution.
* Use `experiment_common` for workspace path resolution and styling palettes.

---

## 5. Mandatory Maintenance Checklist

Whenever an agent creates, renames, or deletes a plotting script, the agent **MUST** complete all of the following steps:

1. **Register in Orchestrator (`generate_plots.py`)**:
   Add or update the script filename in `PLOT_CATEGORIES` within `generate_plots.py`.

2. **Update Plotting Directory Documentation (`scripts/plotting/README.md`)**:
   Add/update the script entry in the script category table and description list.

3. **Update Repository Documentation (`README_PLOTTING.md`)**:
   Add/update the script name, category, and usage description in the root `README_PLOTTING.md`.

4. **Update Experiment Wrappers (if applicable)**:
   If the script is required by an experiment runner (e.g., `exp/*.sh`), ensure the script or its category is referenced in `--plots`.

5. **Runtime Verification**:
   Execute a test command via `generate_plots.py --run-dir <test_dir> --plots <script_or_category>` to verify that the script executes cleanly without error exit codes.
