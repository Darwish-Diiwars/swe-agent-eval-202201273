#!/usr/bin/env bash
# Experiment queue actually executed (resumable: finished runs are skipped). Order = priority.
# Prereqs: ollama with qwen25coder7b-8k/-16k, baseline proxy :8000 (mitigations off), intervention proxy :8001 (on),
# docker image swe-agent:1, venv active.
cd "$(dirname "$0")/.." && source ~/.venv/bin/activate
while pgrep -f "harness/run_agent.py" >/dev/null; do sleep 20; done   # wait for a run already in progress
L=manifests/live_repo_manifest.json; B=manifests/assigned_instances.json
M16=openai/qwen25coder7b-16k; M8=openai/qwen25coder7b-8k; I=http://localhost:8001/v1
python harness/run_agent.py --manifest $L --condition baseline_16k     --model $M16 --only live-1 live-2
python harness/run_agent.py --manifest $L --condition intervention_16k --model $M16 --base-url $I --only live-1 live-2
python harness/run_agent.py --manifest $L --condition baseline_16k     --model $M16 --only live-3 live-4
python harness/run_agent.py --manifest $L --condition intervention_16k --model $M16 --base-url $I --only live-3 live-4
python harness/run_agent.py --manifest $L --condition baseline_8k      --model $M8  --only live-1
python harness/run_agent.py --manifest $B --condition baseline_16k     --model $M16 --only pytest-dev__pytest-5413 pytest-dev__pytest-8365 pallets__flask-4045
python harness/run_agent.py --manifest $B --condition intervention_16k --model $M16 --base-url $I --only pytest-dev__pytest-5413 pytest-dev__pytest-8365 pallets__flask-4045
python harness/run_agent.py --manifest $B --condition baseline_16k     --model $M16 --only pylint-dev__pylint-7080
python harness/run_agent.py --manifest $B --condition intervention_16k --model $M16 --base-url $I --only pylint-dev__pylint-7080
