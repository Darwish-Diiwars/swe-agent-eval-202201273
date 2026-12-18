#!/usr/bin/env python3
"""Headless OpenHands (SDK v1.x) runner. Replaces the removed `python -m openhands.core.main` CLI.
Reads LLM settings from env vars set by harness/run_agent.py. Stuck detection is DISABLED so loops
are visible in the baseline and only our proxy intervention can break them."""
import argparse
import json
import os
import sys
import time
from pathlib import Path

os.environ.setdefault("OPENHANDS_SUPPRESS_BANNER", "1")

from openhands.sdk import LLM, Agent, Conversation, Tool  # noqa: E402
from openhands.tools.file_editor import FileEditorTool  # noqa: E402
from openhands.tools.terminal import TerminalTool  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workspace", required=True)
    ap.add_argument("--prompt-file", required=True)
    ap.add_argument("--max-iter", type=int, default=30)
    ap.add_argument("--traj-dir", required=True)
    a = ap.parse_args()

    llm = LLM(
        model=os.environ["LLM_MODEL"],
        base_url=os.environ["LLM_BASE_URL"],
        api_key=os.environ.get("LLM_API_KEY", "ollama"),
        temperature=float(os.environ.get("LLM_TEMPERATURE", "0")),
        native_tool_calling=os.environ.get("LLM_NATIVE_TOOL_CALLING", "false").lower() == "true",
        num_retries=int(os.environ.get("LLM_NUM_RETRIES", "2")),
        timeout=int(os.environ.get("LLM_TIMEOUT", "900")),
        max_output_tokens=int(os.environ.get("LLM_MAX_OUTPUT", "1024")),
        caching_prompt=False,
        drop_params=True,
    )
    agent = Agent(llm=llm, tools=[Tool(name=TerminalTool.name), Tool(name=FileEditorTool.name)])

    events = []

    def on_event(e):
        try:
            events.append(e.model_dump(mode="json"))
        except Exception as ex:
            events.append({"kind": "SerializationError", "error": str(ex)})

    traj = Path(a.traj_dir)
    traj.mkdir(parents=True, exist_ok=True)
    conv = Conversation(
        agent=agent,
        workspace=a.workspace,
        callbacks=[on_event],
        max_iteration_per_run=a.max_iter,
        stuck_detection=False,
        visualizer=None,
    )
    t0 = time.time()
    status, err = "unknown", None
    try:
        conv.send_message(Path(a.prompt_file).read_text())
        conv.run()
        status = str(conv.state.execution_status)
    except Exception as ex:
        err = f"{type(ex).__name__}: {ex}"
        status = "exception"
    finally:
        (traj / "events.json").write_text(json.dumps(events, indent=1, default=str))
        (traj / "summary.json").write_text(json.dumps({
            "status": status, "error": err, "n_events": len(events),
            "wall_seconds": round(time.time() - t0, 1)}, indent=1))
    print(f"status={status} events={len(events)} error={err}")
    sys.exit(0 if err is None else 1)


if __name__ == "__main__":
    main()
