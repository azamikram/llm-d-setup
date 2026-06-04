#!/usr/bin/env bash

python3 run_interval_sweep.py \
    --base-epp-config configs/epp/values-metric_refresh.yaml \
    --workload-config configs/workloads/shared_prefix.yaml \
    --namespace refresh-ns \
    --intervals 200,100,50,25,12
