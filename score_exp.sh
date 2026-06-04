#!/usr/bin/env bash

python3 run_experiment.py \
    --usecase-a ratio_only_scorer \
    --usecase-b cost_aware_scorer \
    --config configs/workloads/bimodal.yaml \
    --namespace score-ns
