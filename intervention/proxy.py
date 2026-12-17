"""OpenAI-compatible proxy between OpenHands (LiteLLM) and Ollama.

Baseline run : MW_ENABLE_LOOP=0 MW_ENABLE_TRUNC=0  -> pure passthrough + logging
Intervention : MW_ENABLE_LOOP=1 MW_ENABLE_TRUNC=1  -> loop breaker + observation compression

Every request is logged to LOG_PATH (jsonl) with latency and token usage, tagged with the
instance id found in CURRENT_INSTANCE_FILE (written by harness/run_agent.py).
Streaming is disabled upstream (stream=false) to keep the log accounting exact.
"""
import json
import os
import time

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import middleware as mw

UPSTREAM = os.environ.get("UPSTREAM", "http://localhost:11434").rstrip("/")
LOG_PATH = os.environ.get("LOG_PATH", "proxy_log.jsonl")
INSTANCE_FILE = os.environ.get("CURRENT_INSTANCE_FILE", "current_instance.txt")


def cfg_from_env() -> mw.Config:
    return mw.Config(
        enable_loop=os.environ.get("MW_ENABLE_LOOP", "0") == "1",
        enable_trunc=os.environ.get("MW_ENABLE_TRUNC", "0") == "1",
        max_obs_chars=int(os.environ.get("MW_MAX_OBS_CHARS", "3000")),
        loop_repeats=int(os.environ.get("MW_LOOP_REPEATS", "3")),
    )


CFG = cfg_from_env()
app = FastAPI()


def current_instance() -> str:
    try:
        return open(INSTANCE_FILE).read().strip()
    except OSError:
        return "unknown"


def log(rec: dict) -> None:
    os.makedirs(os.path.dirname(LOG_PATH) or ".", exist_ok=True)
    with open(LOG_PATH, "a") as f:
        f.write(json.dumps(rec) + "\n")


@app.get("/health")
async def health():
    return {"ok": True, "config": CFG.__dict__}


@app.get("/v1/models")
async def models():
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.get(f"{UPSTREAM}/v1/models")
    return JSONResponse(r.json(), status_code=r.status_code)


@app.post("/v1/chat/completions")
async def chat(req: Request):
    body = await req.json()
    body["stream"] = False
    body.pop("stream_options", None)
    original = body.get("messages", [])
    body["messages"], events = mw.process(original, CFG)

    t0 = time.time()
    async with httpx.AsyncClient(timeout=None) as c:
        r = await c.post(f"{UPSTREAM}/v1/chat/completions", json=body)
    latency = time.time() - t0

    try:
        data = r.json()
    except Exception:
        data = {"error": r.text}
    usage = data.get("usage", {}) if isinstance(data, dict) else {}
    log({
        "ts": time.time(),
        "instance": current_instance(),
        "model": body.get("model"),
        "status": r.status_code,
        "latency_s": round(latency, 3),
        "prompt_tokens": usage.get("prompt_tokens", 0),
        "completion_tokens": usage.get("completion_tokens", 0),
        "n_messages": len(original),
        "events": events,
        "mitigations_on": {"loop": CFG.enable_loop, "trunc": CFG.enable_trunc},
    })
    return JSONResponse(data, status_code=r.status_code)
