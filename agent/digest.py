"""Daily human digest: one short message with everything needing Omar/Johan.

Reads state/prs.json (tracker), today's state log, and today's candidates.
Prints markdown: what ran, PR watch table, and the human action queue
(CLA signatures, workflow approvals, stalled PRs, CI-red needing a call).

Usage: python agent/digest.py [--date YYYY-MM-DD]
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE = os.path.join(ROOT, "state")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=dt.date.today().isoformat())
    args = ap.parse_args()

    print(f"# Contributor-bot digest — {args.date}\n")

    log_path = os.path.join(STATE, f"{args.date}.md")
    if os.path.exists(log_path):
        with open(log_path, encoding="utf-8") as f:
            lines = [l.rstrip() for l in f if l.strip()]
        print("## What ran")
        for line in lines[1:12]:  # skip title, cap length
            print(f"- {line[:160]}")
        print()
    else:
        print("## What ran\n- (no run log for this date)\n")

    prs_path = os.path.join(STATE, "prs.json")
    try:
        with open(prs_path, encoding="utf-8") as f:
            prs = json.load(f).get("prs", [])
    except (OSError, json.JSONDecodeError):
        prs = []

    live = [p for p in prs if p.get("state") not in ("merged", "closed")]
    done = [p for p in prs if p.get("state") in ("merged", "closed")]
    print("## PR watch")
    if not prs:
        print("- (nothing tracked yet — run `pr_tracker.py --track` after opening)")
    for p in live:
        print(f"- {p['repo']}#{p['number']}: **{p['state']}** "
              f"(CI fixes used: {p.get('ci_attempts', 0)}/3) — {p['url']}")
    for p in done:
        print(f"- {p['repo']}#{p['number']}: {p['state']} — {p['url']}")
    print()

    print("## Your action queue")
    actions = []
    for p in live:
        tag = f"{p['repo']}#{p['number']}"
        for need in p.get("needs_human", []):
            actions.append(f"{tag}: {need}")
        if p.get("state") == "ci-red":
            actions.append(f"{tag}: CI red — decide fix (attempts left: "
                           f"{3 - p.get('ci_attempts', 0)}) or abandon")
        if p.get("state") == "stalled":
            actions.append(f"{tag}: stalled ~14d — one polite bump or close")
        if p.get("state") == "review":
            actions.append(f"{tag}: maintainer engaged — answer, don't pester")
    if actions:
        for a in actions:
            print(f"- [ ] {a}")
    else:
        print("- (nothing needs you)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
