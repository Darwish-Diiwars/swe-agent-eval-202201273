#!/usr/bin/env python3
"""Parse OpenHands trajectories -> metrics table + failure_taxonomy.csv  (Part 2).

    python analysis/parse_trajectories.py --conditions baseline_8k baseline_16k intervention_8k

Metrics per condition : Pass@1, mean steps, total prompt/completion tokens, mean wall-clock latency.
Tokens/latency come from the proxy log (harness/logs/proxy_log.jsonl), tagged per instance.
Classification is HEURISTIC: it proposes a label plus evidence (step index + snippet). You MUST
manually review failure_taxonomy.csv and fill the `manual_label` column before using it in the report.

OpenHands trajectory = JSON list of events. Agent events have "source":"agent" and an "action";
environment events have "observation". Field names vary by version, so access is defensive.
"""
import argparse
import csv
import json
import re
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

LABELS = ["malformed_tool_call", "infinite_loop", "context_truncation", "hallucinated_symbol",
          "sandbox_env_error", "max_iterations_or_timeout", "wrong_fix_tests_fail", "empty_patch", "other"]


def load_events(traj_dir: Path):
    files = sorted(traj_dir.glob("*.json"))
    for f in files:
        try:
            d = json.loads(f.read_text())
        except Exception:
            continue
        if isinstance(d, dict):
            d = d.get("history") or d.get("trajectory") or d.get("events") or []
        if isinstance(d, list) and d:
            return d
    return []


def ev_text(e):
    parts = [str(e.get("message", "")), json.dumps(e.get("args", {}))[:600], str(e.get("content", ""))]
    return " ".join(parts)


def agent_actions(events):
    """[(step_idx, action_signature)] for agent events that are real actions."""
    out = []
    for idx, e in enumerate(events):
        if e.get("source") == "agent" and e.get("action") and e["action"] not in ("system", "message_noop"):
            sig = e["action"] + "|" + json.dumps(e.get("args", {}), sort_keys=True)[:400]
            out.append((idx, sig))
    return out


def classify(events, meta, ev, agent_log):
    """Return (label, step_idx, evidence). Order matters: strongest signals first."""
    acts = agent_actions(events)
    # 1. loop: same action >=3x consecutively or A/B alternation
    sigs = [s for _, s in acts]
    for i in range(len(sigs) - 2):
        if sigs[i] == sigs[i + 1] == sigs[i + 2]:
            return "infinite_loop", acts[i][0], f"identical action x3 starting at step {acts[i][0]}: {sigs[i][:120]}"
    for i in range(len(sigs) - 5):
        if sigs[i] == sigs[i + 2] == sigs[i + 4] and sigs[i + 1] == sigs[i + 3] == sigs[i + 5] and sigs[i] != sigs[i + 1]:
            return "infinite_loop", acts[i][0], f"A/B alternation from step {acts[i][0]}"
    # 2. per-event error signatures
    pats = [
        ("malformed_tool_call", r"(invalid|malformed).{0,40}(json|tool|function)|could not parse|JSONDecodeError|tool call.{0,30}(error|fail)|Missing required argument"),
        ("context_truncation", r"ContextWindowExceeded|context.{0,20}(length|window).{0,20}(exceed|limit)|maximum context|condens"),
        ("sandbox_env_error", r"docker|runtime.{0,20}(error|fail|crash)|connection (refused|reset)|timed out|ModuleNotFoundError: No module named '(?!.*repo)|command not found|Permission denied"),
        ("hallucinated_symbol", r"AttributeError|ImportError|NameError|has no attribute|cannot import name|No such file or directory"),
    ]
    for label, rx in pats:
        for idx, e in enumerate(events):
            if re.search(rx, ev_text(e), re.I):
                if label == "hallucinated_symbol" and e.get("source") == "agent":
                    continue
                return label, idx, re.sub(r"\s+", " ", ev_text(e))[:160]
    for label, rx in pats[:3]:
        m = re.search(rx, agent_log, re.I)
        if m:
            return label, -1, f"agent.log: ...{agent_log[max(0, m.start()-40):m.end()+60]!r}"
    # 3. budget / outcome
    if meta.get("timed_out") or len(acts) >= meta.get("max_iterations", 10**9):
        return "max_iterations_or_timeout", len(events) - 1, f"{len(acts)} agent steps; timed_out={meta.get('timed_out')}"
    if meta.get("patch_bytes", 0) == 0:
        return "empty_patch", len(events) - 1, "agent finished without producing a diff"
    if ev.get("patch_applied"):
        return "wrong_fix_tests_fail", len(events) - 1, ev.get("note") or "patch applied but target tests fail"
    return "other", -1, ev.get("note", "")


def proxy_stats(log_path: Path):
    stats = defaultdict(lambda: {"prompt": 0, "completion": 0, "latency": 0.0, "calls": 0})
    if log_path.exists():
        for line in log_path.read_text().splitlines():
            try:
                r = json.loads(line)
            except Exception:
                continue
            s = stats[r.get("instance", "unknown")]
            s["prompt"] += r.get("prompt_tokens", 0)
            s["completion"] += r.get("completion_tokens", 0)
            s["latency"] += r.get("latency_s", 0)
            s["calls"] += 1
    return stats


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--conditions", nargs="+", required=True)
    ap.add_argument("--proxy-log", default=str(ROOT / "harness" / "logs" / "proxy_log.jsonl"))
    args = ap.parse_args()

    stats = proxy_stats(Path(args.proxy_log))
    rows, table = [], []
    for cond in args.conditions:
        cdir = ROOT / "results" / cond
        per = []
        for d in sorted(p for p in cdir.iterdir() if p.is_dir()):
            meta_f = d / "meta.json"
            if not meta_f.exists():
                continue
            meta = json.loads(meta_f.read_text())
            ev = json.loads((d / "eval.json").read_text()) if (d / "eval.json").exists() else {}
            events = load_events(d / "trajectory")
            steps = len(agent_actions(events))
            st = stats.get(f"{cond}/{d.name}", {"prompt": 0, "completion": 0, "latency": 0.0, "calls": 0})
            resolved = bool(ev.get("resolved"))
            per.append({"resolved": resolved, "steps": steps, "wall": meta["wall_seconds"], **st})
            if not resolved:
                log = (d / "agent.log").read_text(errors="ignore") if (d / "agent.log").exists() else ""
                label, step, evidence = classify(events, meta, ev, log)
                rows.append({"condition": cond, "instance_id": d.name, "auto_label": label,
                             "step_index": step, "evidence": evidence,
                             "evidence_link": f"results/{cond}/{d.name}/", "manual_label": ""})
        n = len(per)
        if n:
            table.append({
                "condition": cond, "n": n,
                "pass@1": f"{sum(p['resolved'] for p in per)}/{n} ({100*sum(p['resolved'] for p in per)/n:.0f}%)",
                "mean_steps": round(sum(p["steps"] for p in per) / n, 1),
                "prompt_tokens": sum(p["prompt"] for p in per),
                "completion_tokens": sum(p["completion"] for p in per),
                "mean_wall_s": round(sum(p["wall"] for p in per) / n, 1),
                "llm_calls": sum(p["calls"] for p in per),
            })

    out_csv = ROOT / "analysis" / "failure_taxonomy.csv"
    with open(out_csv, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["condition", "instance_id", "auto_label", "step_index",
                                          "evidence", "evidence_link", "manual_label"])
        w.writeheader(); w.writerows(rows)
    (ROOT / "analysis" / "metrics.json").write_text(json.dumps(table, indent=2))

    print(f"{'condition':<20}{'n':>3} {'pass@1':>12} {'steps':>7} {'prompt_tok':>11} {'compl_tok':>10} {'wall_s':>8}")
    for t in table:
        print(f"{t['condition']:<20}{t['n']:>3} {t['pass@1']:>12} {t['mean_steps']:>7} {t['prompt_tokens']:>11} {t['completion_tokens']:>10} {t['mean_wall_s']:>8}")
    cnt = defaultdict(int)
    for r in rows:
        cnt[(r["condition"], r["auto_label"])] += 1
    print("\nFailure modes (auto):")
    for (c, l), n in sorted(cnt.items()):
        print(f"  {c:<20}{l:<28}{n}")
    print(f"\nWrote {out_csv} - review it and fill manual_label.")


if __name__ == "__main__":
    main()
