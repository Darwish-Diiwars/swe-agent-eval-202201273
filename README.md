# swe-agent-eval-202201273

Empirical evaluation of OpenHands + Ollama on SWE-bench Lite and a real-world repo, with a
Track B intervention (LiteLLM-compatible proxy: loop breaker + observation compression).

Author: Mohamed Osama Mahmoud Darwish - ID 202201273 - SW403 Fall 2026

## Environment fingerprint (FILL IN from your machine before tagging)
| Item | Value |
|---|---|
| CPU | 11th Gen Intel Core i7-1185G7 @ 3.00GHz (4C/8T) |
| GPU | Intel Iris Xe (no CUDA; inference is CPU-only) |
| RAM | 16 GB |
| OS | Windows 10, build 19045.6456 |
| Docker | `docker --version` -> ??? |
| OpenHands | `pip show openhands-ai` -> ??? |
| Ollama | `ollama --version` -> ??? |
| Model digest | `ollama show qwen2.5-coder:7b` / `ollama list` -> sha256 ??? |

## Experiment design
- Option B: same model (`qwen2.5-coder:7b`), 8K vs 16K context (`harness/Modelfile.8k`, `Modelfile.16k`).
- Fixed hyperparameters: temperature 0, seed 42, max 30 iterations, 45 min timeout per task.
- Conditions: `baseline_8k`, `baseline_16k`, `intervention_8k` (or whichever context did better).
- Baseline traffic also goes through the proxy with mitigations OFF so tokens/latency are logged identically.

## Runbook (run from repo root)
```bash
# 0. setup
python -m venv .venv && .venv\Scripts\activate      # Windows
pip install -r requirements.txt
ollama pull qwen2.5-coder:7b
ollama create qwen25coder7b-8k  -f harness/Modelfile.8k
ollama create qwen25coder7b-16k -f harness/Modelfile.16k

# 1. manifests
python manifests/sample_benchmark.py --seed 202201273 --n 4
#    then fill manifests/live_repo_manifest.json (and manifests/live_patches/*.test.patch)

# 2. proxy (baseline = mitigations off). Native Ollama on Windows:
cd harness && set UPSTREAM=http://host.docker.internal:11434 && docker compose up -d --build proxy && cd ..

# 3. baseline runs  (edit "model" in harness/agent_config.json for 8k vs 16k)
python harness/run_agent.py --manifest manifests/assigned_instances.json --condition baseline_8k
python harness/run_agent.py --manifest manifests/live_repo_manifest.json  --condition baseline_8k
python harness/run_eval.py  --manifest manifests/assigned_instances.json --condition baseline_8k
python harness/run_eval.py  --manifest manifests/live_repo_manifest.json  --condition baseline_8k
#    repeat with baseline_16k

# 4. analysis
python analysis/parse_trajectories.py --conditions baseline_8k baseline_16k
#    open analysis/failure_taxonomy.csv, fill manual_label

# 5. intervention: restart proxy with MW_ENABLE_LOOP=1 MW_ENABLE_TRUNC=1, run condition intervention_8k
set MW_ENABLE_LOOP=1&& set MW_ENABLE_TRUNC=1&& docker compose up -d --force-recreate proxy
python harness/run_agent.py --manifest manifests/assigned_instances.json --condition intervention_8k
...
```
Proxy unit tests: `cd intervention && python -m pytest -q tests`

## Known limitations (carry into Threats to Validity)
- CPU-only 7B model: low absolute resolve rate expected; quantization (Q4) affects tool-call quality.
- `run_eval.py` uses a pip venv per instance; only pytest-based repos are supported.
- n=8 tasks, temperature 0 but not bit-exact across runs -> deltas are anecdotal, not statistical.
- SWE-bench Lite is public: possible training-data contamination.

## AI tools declaration
Claude (Anthropic) was used to scaffold scripts and plan the experiment. The report text is written by the author.
