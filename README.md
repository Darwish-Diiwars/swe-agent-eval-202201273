# swe-agent-eval-202201273

Empirical evaluation of OpenHands + Ollama (local 7B model, CPU-only) on SWE-bench Lite and a real-world repository
(Delgan/loguru), plus a Track B intervention: a reliability proxy (loop breaker + observation truncation).
Author: Mohamed Osama Mahmoud Darwish, ID 202201273.

## Layout
- `manifests/`: `sample_benchmark.py` (ID-seeded sampler), `assigned_instances.json`, `make_live_manifest.py`, `live_repo_manifest.json`, `live_patches/`
- `harness/`: `Dockerfile.agent` (agent sandbox), `openhands_runner.py` (SDK v1 headless runner), `run_agent.py`, `run_eval.py`, `agent_config.json`, `Modelfile` (= 16K), `Modelfile.8k`, `Modelfile.16k`, `litellm_config.yaml`, `docker-compose.yml`, `run_all.sh`, `fingerprint.sh`, `finalize_layout.sh`
- `intervention/`: Track B proxy (`proxy.py`, `middleware.py`, `tests/`)
- `analysis/`: `parse_trajectories.py`, `apply_manual_labels.py`, `failure_taxonomy.csv`, `make_architecture_figure.py`
- `results/baseline/ctx8k`, `results/baseline/ctx16k`, `results/intervention/ctx16k`: per run `trajectory/events.json`, `model.patch`, `test.log`, `eval.json`, `meta.json`
- `results/gold`: evaluator sanity check with the official fixes; `results/pilot_native`, `results/pilot`: discarded pilots (see Deviations)
- `results/metrics_summary.txt`: table printed by `parse_trajectories.py`
- `report/`: `report.pdf`, `figures/`

## Reproduce (exact commands)
```bash
# 1. models (Ollama runs natively in WSL2)
ollama pull qwen2.5-coder:7b
ollama create qwen25coder7b-8k  -f harness/Modelfile.8k
ollama create qwen25coder7b-16k -f harness/Modelfile.16k

# 2. python env + agent sandbox image
uv venv --python 3.12 .venv && source .venv/bin/activate
uv pip install -r requirements.txt -r intervention/requirements.txt "agent-client-protocol==0.9.0"
docker build -f harness/Dockerfile.agent -t swe-agent:1 harness/

# 3. manifests
python manifests/sample_benchmark.py --seed 202201273 --n 4 --repos pylint-dev/pylint pytest-dev/pytest psf/requests pallets/flask
python manifests/make_live_manifest.py --repo Delgan/loguru --prs 1552 1573 1576 1560 --install-cmd "pip install -e '.[dev]'"

# 4. two proxies (baseline = mitigations off :8000, intervention = on :8001), from intervention/
UPSTREAM=http://localhost:11434 LOG_PATH=../harness/logs/proxy_log.jsonl CURRENT_INSTANCE_FILE=../harness/logs/current_instance.txt uvicorn proxy:app --port 8000
MW_ENABLE_LOOP=1 MW_ENABLE_TRUNC=1 UPSTREAM=http://localhost:11434 LOG_PATH=../harness/logs/proxy_log.jsonl CURRENT_INSTANCE_FILE=../harness/logs/current_instance.txt uvicorn proxy:app --port 8001

# 5. agent runs: the executed queue is harness/run_all.sh (each run: fresh checkout at base commit, agent inside the Docker sandbox)
bash harness/run_all.sh

# 6. evaluation, then analysis (run the parser BEFORE finalize_layout.sh, which renames results/<cond>_<ctx> folders)
python harness/run_eval.py --manifest manifests/live_repo_manifest.json --condition baseline_16k --python 3.11
python harness/run_eval.py --manifest manifests/assigned_instances.json --condition baseline_16k --python 3.9
python analysis/parse_trajectories.py --conditions baseline_16k intervention_16k baseline_8k
python analysis/apply_manual_labels.py
bash harness/finalize_layout.sh
```
Fixed hyperparameters: temperature 0, seed 42, top_p 1.0, max 10 agent iterations, max output 512 tokens, num_ctx 8192 / 16384,
prompt-based tool calling (native tool calling off), stuck detection off.

## Deviations and scope actually executed
- Model and hardware: qwen2.5-coder:7b on CPU (i7-1185G7, no GPU) instead of a 14B GPU model. A run takes about 3 to 45 minutes.
- Scope: 4 paired tasks (2 loguru PRs, 2 SWE-bench Lite) at 16K context, baseline vs intervention, one run per cell; one 8K run (live-1).
  The full 4 + 4 tasks per condition were not run because of CPU time.
- Benchmark sample restricted to pytest-based repos (pylint, pytest, requests, flask) because the evaluator only runs pytest; seed unchanged.
- First native (non-Docker) runs changed the host Python environment, so they were discarded (`results/pilot_native`); all reported runs use the Docker sandbox.
- `harness/logs/proxy_log.jsonl` line 1 (`baseline_16k/live-3`) is a stale in-flight call from a killed pilot; it was left untouched and has no matching run folder.
  `parse_trajectories.py` re-attributes calls that were logged under the next instance (n_messages == previous + 2).
- Evaluator: `--no-header` was removed (unsupported by old pytest); validated with the official fixes on both loguru tasks (`results/gold`).
  It was not validated with a known-good patch on the benchmark track.
- Harness limitation: the container installs only the repo (`pip install -e .`), not its test extras (e.g. freezegun), which costs the agent steps in both conditions.

## Results
0 of 4 resolved in baseline 16K, 0 of 4 with the intervention, 0 of 1 at 8K (see `results/metrics_summary.txt`).

| condition | n | Pass@1 | mean steps | prompt tok | completion tok | mean wall s |
|---|---|---|---|---|---|---|
| baseline_16k | 4 | 0/4 | 6.8 | 360005 | 4429 | 1534.2 |
| intervention_16k | 4 | 0/4 | 8.2 | 330440 | 3993 | 825.5 |
| baseline_8k | 1 | 0/1 | 10.0 | 68794 | 1092 | 1069.9 |

Per-task wall time (s), baseline then intervention: live-1 2700 (timeout) then 906; live-2 558 then 170; pylint-7080 1937 then 1080; pytest-5413 942 then 1146.
The baseline mean includes the single 2700 s timeout. Failure analysis with event indices: `analysis/failure_taxonomy.csv`.

## Environment fingerprint (2026-12-21T12:10:03Z)
- Host: 11th Gen Intel(R) Core(TM) i7-1185G7 @ 3.00GHz, 8 threads, 11Gi RAM visible to WSL2
- GPU: none used (Intel Iris Xe, no CUDA/ROCm) - CPU-only inference
- OS: Ubuntu 26.04.1 LTS, kernel 6.18.58.1-microsoft-standard-WSL2 (WSL2 on Windows 10 build 19045.6456)
- Docker: Docker version 29.1.3, build 29.1.3-0ubuntu4.1
- Python: Python 3.12.16
- OpenHands: openhands-ai 1.11.0, openhands-sdk 1.34.0
- Ollama: ollama version is 0.40.23
- Models (ollama list):
    NAME                        ID              SIZE      MODIFIED   
    qwen25coder7b-16k:latest    329de129d759    4.7 GB    3 days ago    
    qwen25coder7b-8k:latest     50ae371115f0    4.7 GB    3 days ago    
    qwen2.5-coder:7b            dae161e27b0e    4.7 GB    3 days ago    
- Base model digest (ollama show --modelfile qwen2.5-coder:7b):
    FROM /usr/share/ollama/.ollama/models/blobs/sha256-60e05f2100071479f596b964f89f510f057ce397ea22f2833a0cfe029bfc2463
