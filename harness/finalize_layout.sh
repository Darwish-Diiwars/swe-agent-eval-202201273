#!/usr/bin/env bash
# Rename result folders to the layout required by the assignment (run ONCE, after run_eval + parse_trajectories).
set -e
cd "$(dirname "$0")/.."
mkdir -p results/baseline results/intervention
[ -d results/baseline_16k ] && mv results/baseline_16k results/baseline/ctx16k
[ -d results/baseline_8k ] && mv results/baseline_8k results/baseline/ctx8k
[ -d results/intervention_16k ] && mv results/intervention_16k results/intervention/ctx16k
[ -d results/smoke ] && mkdir -p results/pilot && mv results/smoke results/pilot/smoke_8k_flask
sed -i 's#results/baseline_16k/#results/baseline/ctx16k/#g; s#results/baseline_8k/#results/baseline/ctx8k/#g; s#results/intervention_16k/#results/intervention/ctx16k/#g' analysis/failure_taxonomy.csv 2>/dev/null || true
echo "layout done"; ls results results/*
