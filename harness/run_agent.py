#!/usr/bin/env python3
"""Run OpenHands headless on every instance of a manifest and collect artifacts.

    python harness/run_agent.py --manifest manifests/assigned_instances.json \
        --condition baseline_8k --config harness/agent_config.json
    python harness/run_agent.py --manifest manifests/live_repo_manifest.json \
        --condition baseline_8k --config harness/agent_config.json

Per instance it writes results/<condition>/<instance_id>/:
    model.patch   git diff produced by the agent
    trajectory/   raw OpenHands trajectory JSON
    agent.log     stdout+stderr
    meta.json     wall-clock seconds, return code, timeout flag
Resumable: instances that already have meta.json are skipped.
"""
import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORK = ROOT / "harness" / "work"
INSTANCE_FILE = ROOT / "harness" / "logs" / "current_instance.txt"


def sh(cmd, cwd=None, check=True, **kw):
    return subprocess.run(cmd, cwd=cwd, check=check, text=True, capture_output=True, **kw)


def normalize(manifest_path: Path):
    m = json.loads(manifest_path.read_text())
    out = []
    for i in m["instances"]:
        if "problem_statement" in i:  # benchmark track
            out.append({"id": i["instance_id"], "repo_url": i["repo_url"],
                        "base": i["base_commit"], "prompt": i["problem_statement"], "track": "benchmark"})
        else:  # live track
            out.append({"id": i["instance_id"], "repo_url": m["repo_url"],
                        "base": i["base_commit"], "prompt": i["issue_prompt"], "track": "live"})
    return out


def prepare_workspace(inst) -> Path:
    cache = WORK / "cache" / inst["repo_url"].split("github.com/")[-1].replace("/", "__").removesuffix(".git")
    if not cache.exists():
        cache.parent.mkdir(parents=True, exist_ok=True)
        sh(["git", "clone", "--quiet", inst["repo_url"], str(cache)])
    ws = WORK / "ws" / inst["id"]
    if ws.exists():
        import shutil
        shutil.rmtree(ws, ignore_errors=True)
    ws.parent.mkdir(parents=True, exist_ok=True)
    sh(["git", "clone", "--quiet", str(cache), str(ws)])
    sh(["git", "checkout", "--quiet", "-f", inst["base"]], cwd=ws)
    sh(["git", "config", "user.email", "agent@example.com"], cwd=ws)
    sh(["git", "config", "user.name", "agent"], cwd=ws)
    return ws


def build_prompt(inst) -> str:
    return (
        "You are working in a git repository checked out at the buggy commit. "
        "Resolve the following GitHub issue by editing the source code (NOT the tests). "
        "First reproduce the bug, then fix it, then re-run the relevant tests. "
        "Do not ask questions; work autonomously and finish when the fix is in place.\n\n"
        f"### ISSUE\n{inst['prompt']}\n"
    )


def fill(s, ctx):
    for k, v in ctx.items():
        s = s.replace("{" + k + "}", str(v))
    return s


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--condition", required=True, help="e.g. baseline_8k, baseline_16k, intervention_8k")
    ap.add_argument("--config", default=str(ROOT / "harness" / "agent_config.json"))
    ap.add_argument("--only", nargs="*", help="run only these instance ids")
    ap.add_argument("--model", help="override model in config, e.g. openai/qwen25coder7b-16k")
    ap.add_argument("--base-url", help="override LLM base_url (e.g. second proxy on :8001)")
    args = ap.parse_args()

    condition_aliases = {
        "baseline_16k": "baseline/ctx16k",
        "baseline_8k": "baseline/ctx8k",
        "intervention_16k": "intervention/ctx16k",
        "intervention_8k": "intervention/ctx8k",
    }
    result_condition = condition_aliases.get(args.condition, args.condition)

    cfg = json.loads(Path(args.config).read_text())
    if args.model:
        cfg["model"] = args.model
    if args.base_url:
        cfg["base_url"] = args.base_url
    insts = normalize(ROOT / args.manifest if not Path(args.manifest).is_absolute() else Path(args.manifest))
    if args.only:
        insts = [i for i in insts if i["id"] in args.only]

    for inst in insts:
        out = ROOT / "results" / result_condition / inst["id"]
        if (out / "meta.json").exists():
            print(f"[skip] {inst['id']} already done")
            continue
        out.mkdir(parents=True, exist_ok=True)
        print(f"[run ] {inst['id']} ({args.condition})")
        ws = prepare_workspace(inst)
        prompt_file = out / "prompt.txt"
        prompt_file.write_text(build_prompt(inst))
        traj_dir = out / "trajectory"
        traj_dir.mkdir(exist_ok=True)
        INSTANCE_FILE.parent.mkdir(parents=True, exist_ok=True)
        INSTANCE_FILE.write_text(f"{args.condition}/{inst['id']}")

        ctx = {"model": cfg["model"], "base_url": cfg["base_url"], "api_key": cfg["api_key"],
               "temperature": cfg["temperature"], "workspace": ws, "prompt_file": prompt_file,
               "max_iter": cfg["max_iterations"], "trajectory_dir": traj_dir,
               "python": sys.executable, "root": ROOT}
        cmd = [fill(c, ctx) for c in cfg["command"]]
        env = {**os.environ, **{k: fill(v, ctx) for k, v in cfg["env"].items()}}

        t0 = time.time()
        timed_out = False
        with open(out / "agent.log", "w") as log:
            try:
                p = subprocess.run(cmd, env=env, cwd=ws, stdout=log, stderr=subprocess.STDOUT,
                                   timeout=cfg["timeout_seconds"])
                rc = p.returncode
            except subprocess.TimeoutExpired:
                rc, timed_out = -1, True
        wall = time.time() - t0

        sh(["git", "add", "-N", "."], cwd=ws, check=False)
        diff = sh(["git", "diff"], cwd=ws, check=False).stdout
        (out / "model.patch").write_text(diff)
        (out / "meta.json").write_text(json.dumps({
            "instance_id": inst["id"], "track": inst["track"], "condition": args.condition,
            "wall_seconds": round(wall, 1), "returncode": rc, "timed_out": timed_out,
            "patch_bytes": len(diff), "max_iterations": cfg["max_iterations"], "model": cfg["model"],
        }, indent=2))
        print(f"       done in {wall:.0f}s, patch={len(diff)} bytes, rc={rc}, timeout={timed_out}")


if __name__ == "__main__":
    main()
