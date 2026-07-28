#!/usr/bin/env bash

python3 run_experiment.py \
    --base-config default \
    --usecase-a ratio_only_scorer \
    --usecase-b cost_aware_scorer \
    --workload-config configs/workloads/prefill_heavy_cache_competition.yaml \
    --capture-epp-logs \
    --namespace score-ns
