#!/usr/bin/env bash
# Launch script: the exact experiment queue used for the reported results (resumable: finished runs are skipped).
# Prereqs: ollama running with qwen25coder7b-8k / -16k (harness/Modelfile.*), baseline proxy on :8000 and
# intervention proxy on :8001 (see README), venv active.
set -u
cd "$(dirname "$0")/.."
L=manifests/live_repo_manifest.json; B=manifests/assigned_instances.json
M16=openai/qwen25coder7b-16k; M8=openai/qwen25coder7b-8k
python harness/run_agent.py --manifest $L --condition baseline_16k --model $M16
python harness/run_agent.py --manifest $B --condition baseline_16k --model $M16
python harness/run_agent.py --manifest $L --condition intervention_16k --model $M16 --base-url http://localhost:8001/v1
python harness/run_agent.py --manifest $B --condition intervention_16k --model $M16 --base-url http://localhost:8001/v1
python harness/run_agent.py --manifest $B --condition baseline_8k --model $M8 --only pytest-dev__pytest-5413
python harness/run_agent.py --manifest $L --condition baseline_8k --model $M8 --only live-1
