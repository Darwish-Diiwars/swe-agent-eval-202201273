#!/usr/bin/env python3
"""Deterministic, ID-seeded sampling of SWE-bench Lite (Part 1).

Usage:
    python manifests/sample_benchmark.py --seed 202201273 --n 4
    python manifests/sample_benchmark.py --repos psf/requests pallets/flask   # optional filter

Determinism: instances are sorted by instance_id, then sampled with
random.Random(seed).sample(), so the same seed + same dataset revision always
gives the same 4 instances. The dataset revision is recorded in the output.
"""
import argparse
import json
import random
from pathlib import Path

DATASET = "princeton-nlp/SWE-bench_Lite"
SPLIT = "test"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=202201273, help="University ID")
    ap.add_argument("--n", type=int, default=4)
    ap.add_argument("--repos", nargs="*", default=None,
                    help="Optional repo filter applied BEFORE sampling (document it in the report)")
    ap.add_argument("--out", default=str(Path(__file__).with_name("assigned_instances.json")))
    args = ap.parse_args()

    from datasets import load_dataset  # pip install datasets

    ds = load_dataset(DATASET, split=SPLIT)
    rows = sorted(ds, key=lambda r: r["instance_id"])
    if args.repos:
        rows = [r for r in rows if r["repo"] in set(args.repos)]
    picked = random.Random(args.seed).sample(rows, args.n)

    def loads(v):
        return json.loads(v) if isinstance(v, str) else v

    out = {
        "dataset": DATASET,
        "split": SPLIT,
        "seed": args.seed,
        "repo_filter": args.repos,
        "pool_size": len(rows),
        "instances": [
            {
                "instance_id": r["instance_id"],
                "repo": r["repo"],
                "repo_url": f"https://github.com/{r['repo']}.git",
                "base_commit": r["base_commit"],
                "problem_statement": r["problem_statement"],
                "test_patch": r["test_patch"],
                "FAIL_TO_PASS": loads(r["FAIL_TO_PASS"]),
                "PASS_TO_PASS": loads(r["PASS_TO_PASS"]),
                "version": r.get("version"),
            }
            for r in picked
        ],
    }
    Path(args.out).write_text(json.dumps(out, indent=2))
    print(f"Wrote {args.out}")
    for i in out["instances"]:
        print(" -", i["instance_id"])


if __name__ == "__main__":
    main()
