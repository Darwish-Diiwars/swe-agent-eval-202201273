#!/usr/bin/env python3
"""Merge hand-written failure labels (from reading each trajectory) into analysis/failure_taxonomy.csv.
Run AFTER parse_trajectories.py, which regenerates the auto columns:
    python analysis/parse_trajectories.py --conditions baseline_16k intervention_16k baseline_8k
    python analysis/apply_manual_labels.py
Event indices refer to results/<cond>/<id>/trajectory/events.json."""
import csv
from pathlib import Path

CSV = Path(__file__).resolve().parent / "failure_taxonomy.csv"
LABELS = {
 ("baseline_16k", "live-1"): "edit/view loop: str_replace old_str never matches the file (escaped regex string), alternating with view; events 16, 18, 20; never edits source",
 ("intervention_16k", "live-1"): "view loop: same view of _string_parsers.py at events 16, 18, 20; loop detector flagged it only at the last call (period 1), too late for the 10-step budget",
 ("baseline_16k", "live-2"): "premature termination: existing tests pass after installing freezegun (events 2-7), agent calls finish at event 8 claiming the bug is not reproducible; never wrote a repro from the issue",
 ("intervention_16k", "live-2"): "premature termination: same path as baseline, ends with a prose message and no tool call at event 8; proxy mitigations never fired",
 ("baseline_16k", "pylint-dev__pylint-7080"): "context truncation then malformed tool calls: task prompt is 15,173 of 16,384 tokens at call 1, drops to 10,302 at call 2 while messages grew; events 8-14 repeat file_editor calls missing path/command",
 ("intervention_16k", "pylint-dev__pylint-7080"): "context truncation then malformed tool calls: 16,224 tokens (99% of ctx) at call 2, drops to 7,466 at call 3; events 16-20 repeat str_replace with null old_str; loop detector never fired (loop_period 0)",
 ("baseline_16k", "pytest-dev__pytest-5413"): "infinite edit loop from event 8: identical str_replace of 'import imp' in a self-created scratch file test_bug.py (text not in file); source never edited",
 ("intervention_16k", "pytest-dev__pytest-5413"): "infinite edit loop (same as baseline): events 16, 18, 20; detector flagged loop_period 1 at calls 8-10 and injected a notice, agent repeated the same call anyway",
 ("baseline_8k", "live-1"): "context truncation then malformed tool call: first call 7,939 of 8,192 tokens, drops 8,144 -> 5,914 at call 3 while messages grew; event 20 str_replace with null old_str",
}
rows = list(csv.DictReader(CSV.open()))
for r in rows:
    r["manual_label"] = LABELS.get((r["condition"], r["instance_id"]), r["manual_label"])
with CSV.open("w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0].keys())); w.writeheader(); w.writerows(rows)
print("labelled", sum(1 for r in rows if r["manual_label"]), "of", len(rows))
