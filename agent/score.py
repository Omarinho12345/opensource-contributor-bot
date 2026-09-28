"""Expected-value scoring for candidates (P2: learn from history).

score = p_merge(repo) * log10(stars + 1), where p_merge comes from the
tracker (`pr_tracker.py --stats` equivalent) and defaults to 0.5 for unknown
repos. Repos with ai_policy banned score 0 (never picked); hostile ones are
halved unless --allow-hostile.

Usage:
    python agent/score.py --candidates state/candidates-2026-09-25.json [--allow-hostile]
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pr_tracker import load_store  # noqa: E402
from repo_policy import get as policy_get  # noqa: E402


def merge_prob(repo: str, data: dict) -> float:
    merged = closed = 0
    for pr in data.get("prs", []):
        if pr.get("repo") != repo:
            continue
        if pr.get("state") == "merged":
            merged += 1
        elif pr.get("state") == "closed":
            closed += 1
    decided = merged + closed
    if not decided:
        return 0.5
    return merged / decided


def score_candidate(c: dict, probs: dict[str, float],
                    allow_hostile: bool = False) -> tuple[float, str]:
    repo = c["repo"]
    try:
        stance = policy_get(repo).get("ai_policy")
    except Exception:
        stance = "unknown"
    if stance == "banned":
        return 0.0, "banned policy"
    p = probs.get(repo, 0.5)
    if stance == "hostile" and not allow_hostile:
        return 0.0, "hostile policy (needs --allow-hostile)"
    impact = math.log10(c.get("stars", 0) + 1)
    inviting = min(c.get("inviting_issues", 0), 20)
    s = round(p * impact * (1 + inviting / 20.0), 3)
    why = f"p_merge={p:.2f} stars={c.get('stars', 0)} inviting={inviting}"
    return s, why


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--candidates", required=True)
    ap.add_argument("--allow-hostile", action="store_true")
    args = ap.parse_args()
    with open(args.candidates, encoding="utf-8") as f:
        data = json.load(f)
    tracked = load_store()
    repos = {p["repo"] for p in tracked.get("prs", [])}
    probs = {r: merge_prob(r, tracked) for r in repos}
    ranked = []
    for c in data.get("candidates", []):
        s, why = score_candidate(c, probs, args.allow_hostile)
        ranked.append((s, c["repo"], why))
    ranked.sort(reverse=True)
    print("score repo — why")
    for s, repo, why in ranked:
        print(f"{s:.3f} {repo} — {why}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
