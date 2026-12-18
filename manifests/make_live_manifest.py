#!/usr/bin/env python3
"""Build live_repo_manifest.json + test patches from 4 merged PR numbers (public GitHub API)."""
import argparse
import datetime as dt
import json
import os
import re
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEST_RX = re.compile(r"(^|/)(tests?|testing)/|(^|/)test_[^/]*\.py$|_test\.py$|\.test\.[jt]sx?$|_test\.go$")
CLOSES_RX = re.compile(r"(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s*:?\s+(?:[\w.-]+/[\w.-]+)?#(\d+)", re.I)


def api(path, accept="application/vnd.github+json"):
    req = urllib.request.Request(f"https://api.github.com/{path}", headers={"Accept": accept, "User-Agent": "swe403"})
    if os.environ.get("GITHUB_TOKEN"):
        req.add_header("Authorization", f"Bearer {os.environ['GITHUB_TOKEN']}")
    with urllib.request.urlopen(req, timeout=60) as r:
        data = r.read().decode()
    return data if "diff" in accept else json.loads(data)


def split_diff(diff: str):
    """Return (test_patch, source_patch, test_files) by splitting on 'diff --git' blocks."""
    blocks = re.split(r"(?m)^(?=diff --git )", diff)
    tests, src, files = [], [], []
    for b in blocks:
        if not b.strip():
            continue
        m = re.match(r"diff --git a/(\S+) b/(\S+)", b)
        path = m.group(2) if m else ""
        if TEST_RX.search(path):
            tests.append(b)
            files.append(path)
        else:
            src.append(b)
    return "".join(tests), "".join(src), files


def linked_issue(repo, pr):
    text = f"{pr.get('title','')}\n{pr.get('body') or ''}"
    m = CLOSES_RX.search(text)
    if not m:
        return None, f"{pr['title']}\n\n{pr.get('body') or ''}", False
    n = m.group(1)
    try:
        iss = api(f"repos/{repo}/issues/{n}")
        return f"https://github.com/{repo}/issues/{n}", f"{iss['title']}\n\n{iss.get('body') or ''}", True
    except Exception:
        return f"https://github.com/{repo}/issues/{n}", f"{pr['title']}\n\n{pr.get('body') or ''}", False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    ap.add_argument("--prs", nargs=4, type=int, required=True)
    ap.add_argument("--test-cmd", dest="test_cmd", default="python -m pytest -q")
    ap.add_argument("--install-cmd", default="pip install -e .")
    a = ap.parse_args()

    repo_info = api(f"repos/{a.repo}")
    warns = []
    if repo_info["stargazers_count"] < 500:
        warns.append(f"repo has only {repo_info['stargazers_count']} stars (<500)")
    out_dir = ROOT / "manifests" / "live_patches"
    out_dir.mkdir(parents=True, exist_ok=True)
    cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=183)

    insts = []
    for i, n in enumerate(a.prs, 1):
        pr = api(f"repos/{a.repo}/pulls/{n}")
        iid = f"live-{i}"
        if not pr.get("merged_at"):
            warns.append(f"PR #{n} is NOT merged")
            continue
        merged = dt.datetime.fromisoformat(pr["merged_at"].replace("Z", "+00:00"))
        if merged < cutoff:
            warns.append(f"PR #{n} merged {pr['merged_at']} (>6 months ago)")
        commit = api(f"repos/{a.repo}/commits/{pr['merge_commit_sha']}")
        base = commit["parents"][0]["sha"]
        diff = api(f"repos/{a.repo}/commits/{pr['merge_commit_sha']}", accept="application/vnd.github.v3.diff")  # same commit as base (parent[0]) -> consistent patch
        test_patch, gold, test_files = split_diff(diff)
        if not test_files:
            warns.append(f"PR #{n} has no test files in its diff (needs regression tests)")
        (out_dir / f"{iid}.test.patch").write_text(test_patch)
        (out_dir / f"{iid}.gold.patch").write_text(gold)
        issue_url, prompt, has_issue = linked_issue(a.repo, pr)
        if not has_issue:
            warns.append(f"PR #{n}: no linked issue found, used PR title/body as prompt - replace with the issue text if one exists")
        insts.append({
            "instance_id": iid, "pr_url": pr["html_url"], "issue_url": issue_url,
            "base_commit": base, "merged_at": pr["merged_at"], "issue_prompt": prompt.strip(),
            "test_patch_file": f"manifests/live_patches/{iid}.test.patch",
            "tests_to_run": test_files,
        })
        print(f"[ok] {iid} PR #{n} base={base[:10]} tests={test_files}")

    manifest = {
        "claimed_repo": f"https://github.com/{a.repo}", "repo_url": f"https://github.com/{a.repo}.git",
        "stars_at_claim_time": repo_info["stargazers_count"],
        "claimed_on": dt.date.today().isoformat(),
        "install_command": a.install_cmd,
        "instances": insts,
    }
    manifest["test_command"] = a.test_cmd
    (ROOT / "manifests" / "live_repo_manifest.json").write_text(json.dumps(manifest, indent=2))
    print("Wrote manifests/live_repo_manifest.json")
    for w in warns:
        print("WARNING:", w, file=sys.stderr)
    if warns:
        sys.exit(2)


if __name__ == "__main__":
    main()
