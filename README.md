# LLM-D Performance Evaluation Testbed

This project is a performance evaluation testbed for comparing different scheduling policies (scorers) within the **Gateway API Inference Extension (GAIE)** in GKE, specifically optimized for Large Language Model (LLM) serving.

It automates configuring EPP (Endpoint Picker Pod), launching workloads, collecting metrics from client-side and Google Managed Prometheus (GMP), and generating comparative reports.

_Note:_ I updated the plotting scripts the whole pipeline to generate plots after an experiment. However, I have not tested the new structure for `exp/score_exp.sh` and `exp/refresh_exp.sh`. They might need a bit of tweaking to generate all the needed plots.

---

## Directory Structure

The project is organized as follows:

```
llm-d-setup/
├── README.md                       # This file
├── README_PLOTTING.md              # Plotting framework and usage guide
├── README_METRICS.md               # Telemetry math and performance guide
├── run_experiment.py               # Main Python orchestrator (runs full A/B test)
├── generate_plots.py               # Central plotting orchestrator script
├── exp/                            # Experiment execution scripts
├── configs/                        # All configurations
│   ├── workloads/                  # Workload definitions (Poisson/bimodal load)
│   │   ├── bimodal.yaml            # Standard mix of short/long requests
│   │   ├── shared_prefix.yaml      # Focuses on shared system prompts
│   │   └── shared_prefix_guide.yaml# Alternate shared prefix scenario
│   ├── epp/                        # EPP (Endpoint Picker) configurations
│   │   ├── custom-epp-deployment.yaml
│   │   ├── podmonitoring.yaml      # Prometheus scraping config
│   │   ├── values-cost_aware_scorer.yaml  # Config for cost-aware scheduler
│   │   └── values-ratio_only_scorer.yaml  # Config for ratio-only scheduler
│   └── infrastructure/             # Model server k8s manifests
│       └── modelserver-deployment.yaml
└── scripts/                        # Automation scripts
    ├── run_usecase.sh              # Runs a single usecase (deploys, runs, extracts)
    ├── compare_runs.sh             # Compares two finished runs and plots charts
    ├── run_harness.sh              # Starts the benchmark harness pod
    ├── metrics/                    # Telemetry extraction scripts
    │   ├── extract_epp.py          # Pulls EPP metrics from GKE Prometheus
    │   └── extract_poisson.py      # Pulls client-side latencies and basic GMP
    └── plotting/                   # Python plotting and math libraries
        ├── AGENTS.md               # Agent guidelines for plotting scripts
        ├── README.md               # Detailed plotting script specifications
        ├── plot_epp_backend_state_updates.py
        ├── plot_epp_refresh_interval.py
        ├── plot_epp_routing_scores.py
        ├── plot_latency_cdf.py
        ├── plot_latency_by_qps.py
        ├── plot_prefill_throughput_and_inflight.py
        ├── plot_request_scatter.py
        └── plot_token_length_breakdown.py
```

---

## Prerequisites

1.  **GKE Cluster**: A running GKE cluster with GPUs enabled for LLM serving.
2.  **kubectl & Helm (v3+)**: Configured to access your GKE cluster.
3.  **gcloud SDK**: Authenticated (`gcloud auth login`) to query GKE Prometheus metrics.

---

## Environment Setup Guide

Follow these steps to deploy the model servers and EPP scheduler into your GKE cluster from scratch.

### Step 1: Configure Project Defaults

Edit `configs/project.env` to match your GCP and GKE settings:
```env
PROJECT=your-gcp-project-id
NAMESPACE=sample-ns
RELEASE_NAME=custom
GAIE_VERSION=v1.5.0
```
This file sets the default namespace and Helm variables for all setup commands and automation scripts. Also create the required namespace:

```bash
kubectl create namespace sample-ns
```

### Step 1.5: Setup Hugging Face Token Secret
The benchmark harness pod requires a Hugging Face API token to download tokenizers (especially for gated models). You must create a Kubernetes secret named `llm-d-hf-token` containing your token in the target namespace:

```bash
# Set your HF token
export HF_TOKEN="your_hugging_face_token_here"

# Create the secret in your namespace
kubectl create secret generic llm-d-hf-token \
    --from-literal=HF_TOKEN="${HF_TOKEN}" \
    -n sample-ns
```


### Step 2: Deploy Model Servers
Deploy the vLLM model servers (configured for Qwen3-32B on Nvidia H100 GPUs) using the provided manifest:

```bash
kubectl apply -f configs/infrastructure/modelserver-deployment.yaml -n sample-ns
```

> [!IMPORTANT]
> The EPP scheduler routes traffic to model servers matching specific labels. If you use your own custom model server deployment, ensure your pods are labeled with `llm-d.ai/guide: optimized-baseline`, or update the `inferencePool.modelServers.matchLabels` section in your `configs/epp/values-*.yaml` configuration files to match your pod labels.

### Step 3: Install Gateway API Inference Extension (EPP)
Install the EPP standalone Helm chart using one of the scorer configs (e.g., `values-ratio_only_scorer.yaml` as the baseline):

```bash
# Load variables from configs/project.env
source configs/project.env

# Install EPP standalone Helm release
helm install ${RELEASE_NAME} \
    oci://registry.k8s.io/gateway-api-inference-extension/charts/standalone \
    -f configs/epp/values-ratio_only_scorer.yaml \
    -n ${NAMESPACE} \
    --version ${GAIE_VERSION}
```

To verify EPP has deployed and successfully discovered your model server pods:
```bash
# Check EPP pod status
kubectl get pods -n ${NAMESPACE} -l app.kubernetes.io/name=gateway-api-inference-extension

# Verify EPP service is created
kubectl get service ${RELEASE_NAME}-epp -n ${NAMESPACE}
```

### Step 4: Enable Pod Monitoring (For Metrics Collection)
To allow the validation and metrics collection scripts to pull telemetry (like replica counts, scheduling latency, KV cache utilization, and prefix cache hits) from GKE Managed Prometheus, you **must** enable monitoring for both EPP and the vLLM model servers in your target namespace:

```bash
# Enable monitoring for EPP
kubectl apply -f configs/epp/podmonitoring.yaml -n sample-ns

# Enable monitoring for vLLM Model Servers
kubectl apply -f configs/infrastructure/vllm-podmonitoring.yaml -n sample-ns
```

> [!IMPORTANT]
> If you run experiments in parallel using different namespaces, you **must** apply both of these monitoring configurations to each namespace you use (e.g., `-n score-ns`).

---

## Configuration (`configs/project.env`)

To avoid providing GCP project IDs, namespaces, and Helm release details on every run, you can configure them in the central `configs/project.env` file:

```env
# configs/project.env
PROJECT=your-gcp-project-id
NAMESPACE=sample-ns
RELEASE_NAME=custom
GAIE_VERSION=v1.5.0
```

All scripts (`run_experiment.py` and `scripts/run_usecase.sh`) will automatically load these values as defaults. You can still override them at runtime using CLI flags.

---

## Running a Full A/B Experiment (Recommended)

The easiest way to compare two scheduling policies is using the `run_experiment.py` orchestrator. By default, it runs a comparison between `ratio_only_scorer` and `cost_aware_scorer` using the bimodal workload.

If you have configured `configs/project.env`, you can simply run:

```bash
# Runs A and B and compares them using defaults from project.env
python3 run_experiment.py
```

You can also override any default at runtime:

```bash
# Override the GCP project and namespace for this specific run
python3 run_experiment.py --project another-gcp-project --namespace custom-ns
```

### Useful CLI Arguments:
*   `--usecase-a`: Helm values file suffix for Usecase A (default: `ratio_only_scorer`).
*   `--usecase-b`: Helm values file suffix for Usecase B (default: `cost_aware_scorer`).
*   `--config`: Path to workload config (default: `configs/workloads/bimodal.yaml`).
*   `--project`: GCP Project ID (required to pull GKE Prometheus data).
*   `--settle-time`: Wait time between experiments in seconds (default: `15`).
*   `--dry-run`: Prints the commands that would be executed without running them.
*   `--no-split`: Disables the Short/Long request splits in CDF plots, generating only the Overall CDF.

---

## Running Steps Independently

For debugging or custom workflows, you can execute scripts individually.

### 1. Run a Single Use Case
Deploy EPP with a specific scorer, run a workload, and extract metrics:

```bash
# Usage: ./scripts/run_usecase.sh -u <usecase-name> [options]
# Expects: configs/epp/values-<usecase-name>.yaml

./scripts/run_usecase.sh \
    -u ratio_only_scorer \
    -c configs/workloads/bimodal.yaml \
    -n sample-ns \
    -p <gcp-project-id>
```

### 2. Extract Metrics from a Completed Run
If you need to re-extract metrics from an existing run folder:

```bash
# Client-side and basic engine metrics
python3 scripts/metrics/extract_poisson.py results/ratio_only_scorer/1780003350/inference-perf_... --project <gcp-project-id>

# EPP detailed metrics (requires Prometheus)
python3 scripts/metrics/extract_epp.py results/ratio_only_scorer/1780003350/inference-perf_... --project <gcp-project-id>
```

### 3. Compare Two Existing Runs
Compare any two runs manually and generate plots:

```bash
# Usage: ./scripts/compare_runs.sh <path-to-run-a> <path-to-run-b> [options]

./scripts/compare_runs.sh \
    results/ratio_only_scorer/1780003350 \
    results/cost_aware_scorer/1780003691 \
    --label-a "Ratio Only" \
    --label-b "Cost Aware" \
    -o results/comparisons/my_manual_comparison
```

---

## Outputs

After a successful comparison, files are saved in a dynamic comparison directory that includes the labels and timestamps of both runs (e.g., `results/comparisons/RatioOnlyScorer_1780003350_vs_CostAwareScorer_1780003691/`):

*   **`compare.log`**: A detailed terminal table comparing latency percentiles (p50, p90, p99), success rates, and throughput across all load stages.
*   **`figures/length-latency.png`**: Scatter plot of input/output length vs. scheduling latency.
*   **`figures/latency-cdfs.png`**: Cumulative Distribution Function (CDF) of request latencies.
*   **`figures/detailed.png`**: Comparative bar charts of key metrics across load stages.
