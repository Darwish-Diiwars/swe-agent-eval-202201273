#!/usr/bin/env python3
"""Apply each agent patch + the hidden test patch on a fresh checkout and run the tests.

    python harness/run_eval.py --manifest manifests/assigned_instances.json --condition baseline_8k \
        --install-cmd "pip install -e ."

Resolved = model patch applies AND every FAIL_TO_PASS / tests_to_run test passes AND (benchmark
track) the PASS_TO_PASS tests still pass. Writes results/<condition>/<id>/eval.json + test.log and
results/<condition>/eval_summary.json.

LIMITATION (state it in the report): SWE-bench instances need version-specific environments. This
script uses ONE venv per instance created from --install-cmd; pytest-based repos work best
(requests, flask, pytest, sphinx...). Django/sympy use their own runners and are not handled here.
"""
import argparse
import json
import shutil
import subprocess
import sys
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORK = ROOT / "harness" / "work" / "eval"


def run(cmd, cwd=None, timeout=1800, shell=False):
    try:
        p = subprocess.run(cmd, cwd=cwd, text=True, capture_output=True, timeout=timeout, shell=shell)
        return p.returncode, p.stdout + p.stderr
    except subprocess.TimeoutExpired as e:
        return -9, f"TIMEOUT after {timeout}s\n{(e.stdout or b'')!r}"


def load(manifest: Path):
    m = json.loads(manifest.read_text())
    items = []
    for i in m["instances"]:
        if "problem_statement" in i:
            items.append({"id": i["instance_id"], "repo_url": i["repo_url"], "base": i["base_commit"],
                          "test_patch": i["test_patch"], "must_pass": i["FAIL_TO_PASS"],
                          "regress": i["PASS_TO_PASS"]})
        else:
            tp = ROOT / i["test_patch_file"]
            items.append({"id": i["instance_id"], "repo_url": m["repo_url"], "base": i["base_commit"],
                          "test_patch": tp.read_text() if tp.exists() else "",
                          "must_pass": i["tests_to_run"], "regress": []})
    return items


def evaluate(item, condition, install_cmd, p2p_cap):
    out = ROOT / "results" / condition / item["id"]
    patch = out / "model.patch"
    res = {"instance_id": item["id"], "condition": condition, "patch_applied": False,
           "f2p_passed": False, "p2p_passed": None, "resolved": False, "note": ""}
    if not patch.exists() or not patch.read_text().strip():
        res["note"] = "empty or missing patch"
        return res

    ws = WORK / condition / item["id"]
    shutil.rmtree(ws, ignore_errors=True)
    ws.parent.mkdir(parents=True, exist_ok=True)
    cache = ROOT / "harness" / "work" / "cache" / item["repo_url"].split("github.com/")[-1].replace("/", "__").removesuffix(".git")
    src = str(cache) if cache.exists() else item["repo_url"]
    run(["git", "clone", "--quiet", src, str(ws)])
    run(["git", "checkout", "--quiet", "-f", item["base"]], cwd=ws)

    log = []
    rc, o = run(["git", "apply", "--whitespace=nowarn", str(patch.resolve())], cwd=ws)
    log.append(f"$ git apply model.patch -> rc={rc}\n{o}")
    if rc != 0:
        rc, o = run(["git", "apply", "--3way", "--whitespace=nowarn", str(patch.resolve())], cwd=ws)
        log.append(f"$ git apply --3way -> rc={rc}\n{o}")
    if rc != 0:
        res["note"] = "model patch does not apply"
        (out / "test.log").write_text("\n".join(log))
        return res
    res["patch_applied"] = True

    tp = ws / "_test.patch"
    tp.write_text(item["test_patch"])
    rc, o = run(["git", "apply", "--whitespace=nowarn", str(tp)], cwd=ws)
    log.append(f"$ git apply test.patch -> rc={rc}\n{o}")
    if rc != 0:
        res["note"] = "test patch conflicts with model patch (agent edited tests?)"
        (out / "test.log").write_text("\n".join(log))
        return res

    venv_dir = ws / ".evalvenv"
    venv.create(venv_dir, with_pip=True)
    bindir = venv_dir / ("Scripts" if sys.platform == "win32" else "bin")
    py = str(bindir / "python")
    run([py, "-m", "pip", "install", "-q", "pytest"], cwd=ws)
    if install_cmd:
        rc, o = run(install_cmd.replace("pip", f'"{py}" -m pip', 1), cwd=ws, shell=True)
        log.append(f"$ {install_cmd} -> rc={rc}\n{o[-3000:]}")

    def pytest(ids):
        return run([py, "-m", "pytest", "-q", "-x", "--no-header", "-p", "no:cacheprovider", *ids], cwd=ws)

    rc, o = pytest(item["must_pass"]) if item["must_pass"] else (1, "no tests listed")
    log.append(f"$ pytest FAIL_TO_PASS -> rc={rc}\n{o[-4000:]}")
    res["f2p_passed"] = rc == 0
    if item["regress"] and res["f2p_passed"]:
        ids = item["regress"][:p2p_cap]
        rc2, o2 = pytest(ids)
        log.append(f"$ pytest PASS_TO_PASS (first {len(ids)}) -> rc={rc2}\n{o2[-4000:]}")
        res["p2p_passed"] = rc2 == 0
    res["resolved"] = res["f2p_passed"] and (res["p2p_passed"] in (True, None))
    (out / "test.log").write_text("\n".join(log))
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--condition", required=True)
    ap.add_argument("--install-cmd", default="pip install -e .")
    ap.add_argument("--p2p-cap", type=int, default=100, help="max PASS_TO_PASS tests to run (speed)")
    args = ap.parse_args()

    mp = Path(args.manifest)
    items = load(mp if mp.is_absolute() else ROOT / mp)
    summary_path = ROOT / "results" / args.condition / "eval_summary.json"
    summary = json.loads(summary_path.read_text()) if summary_path.exists() else {}
    for it in items:
        if not (ROOT / "results" / args.condition / it["id"]).exists():
            print(f"[miss] {it['id']} has no run artifacts"); continue
        r = evaluate(it, args.condition, args.install_cmd, args.p2p_cap)
        (ROOT / "results" / args.condition / it["id"] / "eval.json").write_text(json.dumps(r, indent=2))
        summary[it["id"]] = r
        print(f"[{'PASS' if r['resolved'] else 'FAIL'}] {it['id']}  {r['note']}")
    summary_path.write_text(json.dumps(summary, indent=2))
    n = len(summary)
    print(f"\nResolved {sum(v['resolved'] for v in summary.values())}/{n}")


if __name__ == "__main__":
    main()
