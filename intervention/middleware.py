"""Pure-Python reliability logic for the proxy (Track B). No network, fully unit-tested.

Two mitigations, both aimed at the dominant failure modes of small local models:
  1. Loop detection  - agent repeats the same action (period 1) or alternates between
                       two actions (period 2); inject a course-correction notice.
  2. Observation compression - truncate huge tool outputs (stack traces, test logs)
                       keeping head + tail so the context budget is preserved.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

NOTICE = (
    "[PROXY NOTICE] You have issued the same action {n} times without making progress. "
    "Do NOT repeat it. Re-read the last error, then try something different: open a "
    "different file, search for the symbol with grep, or change your hypothesis about the root cause."
)


@dataclass
class Config:
    enable_loop: bool = False
    enable_trunc: bool = False
    max_obs_chars: int = 3000
    loop_repeats: int = 3


# ---------- helpers ----------
def _text(content) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(p.get("text", "") for p in content if isinstance(p, dict))
    return str(content)


def _set_text(msg: dict, new: str) -> None:
    c = msg.get("content")
    if isinstance(c, list):
        msg["content"] = [{"type": "text", "text": new}]
    else:
        msg["content"] = new


def truncate_text(s: str, limit: int) -> str:
    if len(s) <= limit:
        return s
    head = int(limit * 0.6)
    tail = limit - head
    cut = len(s) - head - tail
    return f"{s[:head]}\n...[proxy truncated {cut} chars]...\n{s[-tail:]}"


# ---------- mitigation 2: observation compression ----------
def truncate_observations(messages: list[dict], limit: int) -> int:
    """Truncate tool outputs (and non-initial user turns, which carry observations in
    prompt-based tool mode). Mutates messages; returns number of messages shortened."""
    seen_first_user = False
    n = 0
    for m in messages:
        role = m.get("role")
        if role == "user" and not seen_first_user:
            seen_first_user = True
            continue
        if role in ("tool", "user"):
            t = _text(m.get("content"))
            if len(t) > limit:
                _set_text(m, truncate_text(t, limit))
                n += 1
    return n


# ---------- mitigation 1: loop detection ----------
def action_signature(msg: dict) -> str:
    tcs = msg.get("tool_calls")
    if tcs:
        norm = []
        for tc in tcs:
            fn = tc.get("function", {})
            args = fn.get("arguments", "")
            try:
                args = json.dumps(json.loads(args), sort_keys=True) if isinstance(args, str) else json.dumps(args, sort_keys=True)
            except Exception:
                pass
            norm.append((fn.get("name", ""), args))
        raw = json.dumps(norm)
    else:
        raw = _text(msg.get("content")).strip()
    return hashlib.sha1(raw.encode()).hexdigest() if raw else ""


def detect_loop(messages: list[dict], repeats: int = 3) -> int:
    """Return loop period (1 = same action repeated, 2 = A/B alternation) or 0."""
    sigs = [action_signature(m) for m in messages if m.get("role") == "assistant"]
    sigs = [s for s in sigs]
    if len(sigs) >= repeats and sigs[-1] and len(set(sigs[-repeats:])) == 1:
        return 1
    k = max(4, repeats + 1)
    if len(sigs) >= k:
        tail = sigs[-k:]
        a, b = tail[-1], tail[-2]
        if a and b and a != b and all(tail[-1 - i] == (a if i % 2 == 0 else b) for i in range(k)):
            return 2
    return 0


def inject_notice(messages: list[dict], period: int, repeats: int) -> None:
    text = NOTICE.format(n=repeats if period == 1 else f"{repeats}+ alternating")
    last = messages[-1]
    if last.get("role") in ("tool", "user"):
        _set_text(last, _text(last.get("content")) + "\n\n" + text)
    else:
        messages.append({"role": "user", "content": text})


# ---------- entry point ----------
def process(messages: list[dict], cfg: Config) -> tuple[list[dict], dict]:
    msgs = json.loads(json.dumps(messages))  # deep copy; never mutate caller's data
    events = {"truncated": 0, "loop_period": 0}
    if cfg.enable_trunc:
        events["truncated"] = truncate_observations(msgs, cfg.max_obs_chars)
    if cfg.enable_loop and msgs:
        p = detect_loop(msgs, cfg.loop_repeats)
        if p:
            inject_notice(msgs, p, cfg.loop_repeats)
            events["loop_period"] = p
    return msgs, events
