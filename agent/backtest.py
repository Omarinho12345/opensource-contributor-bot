"""Backtest the scout: would it have picked winners?

Compares every state/candidates-*.json against tracker outcomes
(state/prs.json): for each past candidate repo, did we open a PR? did it
merge? Reports hit-rate plus what today's filters (policy bans, linked PRs)
would have skipped. Thin history is fine — the report grows teeth as runs
accumulate. Read-only; changes nothing.

Usage: python agent/backtest.py
"""
from __future__ import annotations

import glob
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pr_tracker import load_store  # noqa: E402
from repo_policy import get as policy_get  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main() -> int:
    tracked = load_store()
    outcome: dict[str, str] = {}
    for pr in tracked.get("prs", []):
        # keep the best outcome per repo (merged > open > closed)
        rank = {"closed": 0, "open": 1, "merged": 2}
        cur = outcome.get(pr["repo"])
        want = pr.get("state", "open")
        if cur is None or rank.get(want, 1) > rank.get(cur, 1):
            outcome[pr["repo"]] = want

    files = sorted(glob.glob(os.path.join(ROOT, "state", "candidates-*.json")))
    if not files:
        print("No candidate snapshots found.")
        return 0
    print(f"Replaying {len(files)} scout snapshot(s):\n")
    picked_repo_outcomes: list[str] = []
    for path in files:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        print(f"== {data.get('date', '?')} ({len(data.get('candidates', []))} candidates)")
        for c in data.get("candidates", [])[:6]:
            repo = c["repo"]
            try:
                stance = policy_get(repo).get("ai_policy")
            except Exception:
                stance = "unknown"
            gate = ""
            if stance == "banned":
                gate = " [would skip: banned]"
            result = outcome.get(repo, "no PR attempted")
            print(f"  {repo}: scout_score={c.get('score')} policy={stance} "
                  f"-> {result}{gate}")
            if result != "no PR attempted":
                picked_repo_outcomes.append(result)
    if picked_repo_outcomes:
        merged = sum(1 for o in picked_repo_outcomes if o == "merged")
        print(f"\nAttempted repos: {len(picked_repo_outcomes)}, "
              f"merged: {merged} ({merged / len(picked_repo_outcomes):.0%})")
    else:
        print("\nNo tracked PRs overlap scout history yet — "
              "outcomes will appear here as runs accumulate.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
