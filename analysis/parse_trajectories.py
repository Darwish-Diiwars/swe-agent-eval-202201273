#!/usr/bin/env python3
"""Parse OpenHands trajectories -> metrics table + failure_taxonomy.csv  (Part 2).

    python analysis/parse_trajectories.py --conditions baseline_8k baseline_16k intervention_8k

Metrics per condition : Pass@1, mean steps, total prompt/completion tokens, mean wall-clock latency.
Tokens/latency come from the proxy log (harness/logs/proxy_log.jsonl), tagged per instance.
Classification is HEURISTIC: it proposes a label plus evidence (step index + snippet). You MUST
manually review failure_taxonomy.csv and fill the `manual_label` column before using it in the report.

Trajectory = results/<cond>/<id>/trajectory/events.json, the raw OpenHands SDK event list
(ActionEvent / ObservationEvent / MessageEvent / SystemPromptEvent ...), written by openhands_runner.py.
"""
import argparse
import csv
import json
import re
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

LABELS = ["context_truncation_silent", "premature_stop_no_tool_call", "malformed_tool_call", "infinite_loop", "context_truncation", "hallucinated_symbol",
          "sandbox_env_error", "max_iterations_or_timeout", "wrong_fix_tests_fail", "empty_patch", "other"]


def load_events(traj_dir: Path):
    """Raw OpenHands SDK events written by harness/openhands_runner.py (events.json)."""
    f = traj_dir / "events.json"
    if f.exists():
        try:
            d = json.loads(f.read_text())
            if isinstance(d, list):
                return d
        except Exception:
            pass
    return []


def ev_text(e):
    """Searchable text of an event; skip the huge system prompt and user turns (false positives)."""
    if e.get("kind") == "SystemPromptEvent" or e.get("source") == "user":
        return ""
    return json.dumps(e, default=str)[:3000]


def agent_actions(events):
    """[(step_idx, action_signature)] for every agent tool call (ActionEvent)."""
    out = []
    for idx, e in enumerate(events):
        if e.get("kind") == "ActionEvent":
            sig = str(e.get("tool_name")) + "|" + json.dumps(e.get("action"), sort_keys=True, default=str)[:400]
            out.append((idx, sig))
    return out


def silent_truncation(prompt_toks, ctx, nmsgs=()):
    """Ollama silently drops old tokens when the prompt exceeds num_ctx. Signature: the number of messages in the
    request GREW but the reported prompt size fell sharply (a bare token drop is not enough: it can come from a
    mis-attributed call). Also flags a prompt sitting at the context limit."""
    for i in range(1, len(prompt_toks)):
        grew = (not nmsgs) or (i < len(nmsgs) and nmsgs[i] is not None and nmsgs[i - 1] is not None and nmsgs[i] > nmsgs[i - 1])
        if grew and prompt_toks[i] < 0.8 * prompt_toks[i - 1]:
            return i, f"prompt_tokens dropped {prompt_toks[i-1]} -> {prompt_toks[i]} at LLM call {i} while messages grew (ctx={ctx}): history truncated"
    for i, t in enumerate(prompt_toks):
        if t >= 0.97 * ctx:
            return i, f"prompt_tokens={t} at LLM call {i} is at the {ctx}-token context limit"
    return None


def classify(events, meta, ev, agent_log, prompt_toks=(), ctx=8192, nmsgs=()):
    """Return (label, step_idx, evidence). Order matters: strongest signals first."""
    acts = agent_actions(events)
    st = silent_truncation(list(prompt_toks), ctx, list(nmsgs))
    if st:
        return "context_truncation_silent", st[0], st[1]
    last = events[-1] if events else {}
    if last.get("kind") == "MessageEvent" and last.get("source") == "agent" and meta.get("patch_bytes", 0) == 0:
        return "premature_stop_no_tool_call", len(events) - 1, "agent ended its turn with prose instead of a tool call and no patch"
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
    """Per-run token/latency totals from the proxy log. The harness tags each call with the CURRENT instance, so a
    call still in flight when a run times out is logged under the NEXT instance. Such a call continues the previous
    run's conversation (n_messages == previous + 2; a new run always starts at 2), so it is re-attributed."""
    stats = defaultdict(lambda: {"prompt": 0, "completion": 0, "latency": 0.0, "calls": 0, "ptoks": [], "nmsgs": []})
    prev_key, prev_n = None, None
    if log_path.exists():
        for line in log_path.read_text().splitlines():
            try:
                r = json.loads(line)
            except Exception:
                continue
            key, n = r.get("instance", "unknown"), r.get("n_messages")
            if key != prev_key and prev_key is not None and n is not None and prev_n is not None and n > 2 and n == prev_n + 2:
                key = prev_key
            prev_key, prev_n = key, n
            s_ = stats[key]
            s_["prompt"] += r.get("prompt_tokens", 0)
            s_["completion"] += r.get("completion_tokens", 0)
            s_["latency"] += r.get("latency_s", 0)
            s_["calls"] += 1
            s_["ptoks"].append(r.get("prompt_tokens", 0))
            s_["nmsgs"].append(n)
    return stats


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--conditions", nargs="+", required=True)
    ap.add_argument("--proxy-log", default=str(ROOT / "harness" / "logs" / "proxy_log.jsonl"))
    args = ap.parse_args()

    stats = proxy_stats(Path(args.proxy_log))
    rows, table = [], []
    for cond in args.conditions:
        aliases = {
            "baseline_16k": "baseline/ctx16k",
            "baseline_8k": "baseline/ctx8k",
            "intervention_16k": "intervention/ctx16k",
            "intervention_8k": "intervention/ctx8k",
        }
        resolved_cond = aliases.get(cond, cond)
        cdir = ROOT / "results" / resolved_cond
        per = []
        for d in sorted(p for p in cdir.iterdir() if p.is_dir()):
            meta_f = d / "meta.json"
            if not meta_f.exists():
                continue
            meta = json.loads(meta_f.read_text())
            ev = json.loads((d / "eval.json").read_text()) if (d / "eval.json").exists() else {}
            events = load_events(d / "trajectory")
            steps = len(agent_actions(events))
            st = stats.get(f"{cond}/{d.name}", {"prompt": 0, "completion": 0, "latency": 0.0, "calls": 0, "ptoks": [], "nmsgs": []})
            resolved = bool(ev.get("resolved"))
            per.append({"resolved": resolved, "steps": steps, "wall": meta["wall_seconds"], **{k: v for k, v in st.items() if k not in ("ptoks", "nmsgs")}})
            if not resolved:
                log = (d / "agent.log").read_text(errors="ignore") if (d / "agent.log").exists() else ""
                ctx = 16384 if "16k" in cond else 8192
                label, step, evidence = classify(events, meta, ev, log, st["ptoks"], ctx, st["nmsgs"])
                rows.append({"condition": cond, "instance_id": d.name, "auto_label": label,
                             "step_index": step, "evidence": evidence,
                             "evidence_link": f"results/{resolved_cond}/{d.name}/", "manual_label": ""})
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
