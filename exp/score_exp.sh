#!/usr/bin/env bash

EXP_OUTPUT=$(python3 run_experiment.py \
    --base-config default \
    --usecase-a ratio_only_scorer \
    --usecase-b cost_aware_scorer \
    --workload-config configs/workloads/prefill_heavy_cache_competition.yaml \
    --capture-epp-logs \
    --namespace score-ns | tee /dev/tty)

RUN_A=$(echo "$EXP_OUTPUT" | grep -oP 'Run A Output Path: \K\S+' | head -n1 || echo "")
RUN_B=$(echo "$EXP_OUTPUT" | grep -oP 'Run B Output Path: \K\S+' | head -n1 || echo "")

if [ -n "$RUN_A" ] && [ -n "$RUN_B" ] && [ -d "$RUN_A" ] && [ -d "$RUN_B" ]; then
    bash scripts/compare_runs.sh "$RUN_A" "$RUN_B" --label-a ratio_only_scorer --label-b cost_aware_scorer
fi



