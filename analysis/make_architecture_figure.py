#!/usr/bin/env python3
"""Draws the system architecture figure used in the report -> report/figures/architecture.png

    python analysis/make_architecture_figure.py
"""
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch

ROOT = Path(__file__).resolve().parent.parent
fig, ax = plt.subplots(figsize=(10, 4.6))
ax.set_xlim(0, 100); ax.set_ylim(0, 46); ax.axis("off")


def box(x, y, w, h, text, fc="#e8f0fe", ec="#3367d6", fs=8.5, bold=False):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.4,rounding_size=1.2", fc=fc, ec=ec, lw=1.3))
    ax.text(x + w / 2, y + h / 2, text, ha="center", va="center", fontsize=fs,
            fontweight="bold" if bold else "normal")


def arrow(x1, y1, x2, y2, label="", dy=1.6):
    ax.annotate("", xy=(x2, y2), xytext=(x1, y1), arrowprops=dict(arrowstyle="->", lw=1.3, color="#333"))
    if label:
        ax.text((x1 + x2) / 2, (y1 + y2) / 2 + dy, label, ha="center", fontsize=7)


# Docker sandbox (agent)
ax.add_patch(FancyBboxPatch((1, 8), 33, 34, boxstyle="round,pad=0.4,rounding_size=1.5",
                            fc="#fff8e1", ec="#f9a825", lw=1.5, ls="--"))
ax.text(17.5, 39.5, "Docker sandbox (swe-agent:1)", ha="center", fontsize=9, fontweight="bold")
box(5, 24, 25, 11, "OpenHands SDK v1\nAgent loop\n(openhands_runner.py)", bold=True)
box(5, 11, 11.5, 9, "Terminal\ntool", fc="#f1f8e9", ec="#689f38")
box(18.5, 11, 11.5, 9, "File-editor\ntool", fc="#f1f8e9", ec="#689f38")
ax.annotate("", xy=(10.7, 20.4), xytext=(14, 23.6), arrowprops=dict(arrowstyle="<->", lw=1))
ax.annotate("", xy=(24.2, 20.4), xytext=(21, 23.6), arrowprops=dict(arrowstyle="<->", lw=1))

# Proxy
ax.add_patch(FancyBboxPatch((42, 8), 25, 34, boxstyle="round,pad=0.4,rounding_size=1.5",
                            fc="#fce4ec", ec="#c2185b", lw=1.5))
ax.text(54.5, 39.5, "Reliability proxy (Python)", ha="center", fontsize=9, fontweight="bold")
box(45, 28, 19, 8, "Loop detector\n(course-correction prompt)", fc="#fff", ec="#c2185b", fs=7.5)
box(45, 18, 19, 8, "Observation\ntruncation", fc="#fff", ec="#c2185b", fs=7.5)
box(45, 10.5, 19, 5.5, "JSONL logger\n(tokens, latency)", fc="#fff", ec="#c2185b", fs=7.5)

# Ollama
ax.add_patch(FancyBboxPatch((75, 8), 24, 34, boxstyle="round,pad=0.4,rounding_size=1.5",
                            fc="#e0f2f1", ec="#00796b", lw=1.5))
ax.text(87, 39.5, "Ollama (CPU)", ha="center", fontsize=9, fontweight="bold")
box(78, 22, 18, 12, "qwen2.5-coder:7b\nnum_ctx 8K / 16K\ntemp 0", fc="#fff", ec="#00796b", fs=8)
ax.text(87, 15, "OpenAI-compatible\n/v1/chat/completions", ha="center", fontsize=7.5)

arrow(30.4, 31, 41.6, 31, "openai/<model>\nrequests", dy=1.2)
arrow(41.6, 27, 30.4, 27, "", 0)
arrow(67.4, 31, 74.6, 31, "", 0)
arrow(74.6, 27, 67.4, 27, "", 0)

ax.text(50, 3.5, "Baseline: proxy on :8000 with mitigations OFF (log only)    |    "
        "Intervention: proxy on :8001 with loop breaker + observation truncation ON",
        ha="center", fontsize=7.5, style="italic")
ax.text(50, 0.6, "Evaluation: run_eval.py applies model.patch + hidden test patch in a fresh checkout and runs pytest",
        ha="center", fontsize=7.5, style="italic")

out = ROOT / "report" / "figures" / "architecture.png"
out.parent.mkdir(parents=True, exist_ok=True)
fig.savefig(out, dpi=200, bbox_inches="tight")
print("wrote", out)
