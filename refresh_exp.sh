#!/usr/bin/env bash

python3 run_interval_sweep.py \
    --base-epp-config configs/epp/values-metric_refresh.yaml \
    --workload-config configs/workloads/spike_shared_prefix.yaml \
    --namespace refresh-ns \
    --capture-epp-logs \
    --intervals 6,12,25,50,100,200,400,800
