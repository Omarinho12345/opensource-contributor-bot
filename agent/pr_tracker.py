"""PR lifecycle tracker: the bot's memory of what happened AFTER opening a PR.

Store: state/prs.json (live data, gitignored). One entry per PR:

    repo, number, url, issue_url, branch, head_sha, state, ci_attempts,
    created_at, updated_at, last_human_at, needs_human[], history[]

States: open | ci-running | ci-red | review | stalled | merged | closed.
`stalled` = open with no activity for STALE_DAYS (14).

Usage:
    python agent/pr_tracker.py --track owner/repo 123 --issue URL --branch fix/x
    python agent/pr_tracker.py --poll            # refresh all open PRs (read-only API)
    python agent/pr_tracker.py --report          # table + human action queue
    python agent/pr_tracker.py --stats           # per-repo aggregates (feeds scoring)
    python agent/pr_tracker.py --rejection-signals owner/repo 123
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gh import api_get  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STORE = os.path.join(ROOT, "state", "prs.json")
STALE_DAYS = 14

REJECTION_KEYWORDS = ("code agent", "slop", "autonomous", "unsolicited",
                      "ai-generated", "ai generated", "bot PR")


def now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def load_store() -> dict:
    if os.path.exists(STORE):
        with open(STORE, encoding="utf-8") as f:
            return json.load(f)
    return {"prs": []}


def save_store(data: dict) -> None:
    os.makedirs(os.path.dirname(STORE), exist_ok=True)
    with open(STORE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def find(data: dict, repo: str, number: int) -> dict | None:
    for pr in data["prs"]:
        if pr["repo"] == repo and pr["number"] == number:
            return pr
    return None


def set_state(pr: dict, state: str) -> None:
    if pr.get("state") != state:
        pr["state"] = state
        pr.setdefault("history", []).append({"state": state, "at": now_iso()})


def track(repo: str, number: int, issue: str = "", branch: str = "") -> dict:
    data = load_store()
    pr = find(data, repo, number)
    if pr is None:
        pr = {"repo": repo, "number": number,
              "url": f"https://github.com/{repo}/pull/{number}",
              "issue_url": issue, "branch": branch, "head_sha": "",
              "state": "open", "ci_attempts": 0, "needs_human": [],
              "history": [{"state": "open", "at": now_iso()}]}
        data["prs"].append(pr)
    else:
        if issue:
            pr["issue_url"] = issue
        if branch:
            pr["branch"] = branch
    save_store(data)
    return pr


def _conclusions(owner: str, repo: str, sha: str) -> tuple[int, int, int]:
    """(failed, successful, pending) check-runs on a commit."""
    if not sha:
        return 0, 0, 0
    status, data = api_get(f"/repos/{owner}/{repo}/commits/{sha}/check-runs",
                           {"per_page": 100})
    if status != 200 or not isinstance(data, dict):
        return 0, 0, 0
    failed = ok = pending = 0
    for cr in data.get("check_runs", []):
        if cr.get("status") not in ("completed",):
            pending += 1
        elif cr.get("conclusion") in ("success", "skipped"):
            ok += 1
        elif cr.get("conclusion") in ("neutral",):
            ok += 1
        else:
            failed += 1
    return failed, ok, pending


def _human_comments(owner: str, repo: str, number: int) -> tuple[int, str]:
    """Count non-bot comments; return (count, latest created_at or '')."""
    status, data = api_get(f"/repos/{owner}/{repo}/issues/{number}/comments",
                           {"per_page": 100})
    n, latest = 0, ""
    if status == 200 and isinstance(data, list):
        for c in data:
            login = ((c.get("user") or {}).get("login") or "")
            if "[bot]" in login or login in ("github-actions", "codecov"):
                continue
            n += 1
            if c.get("created_at", "") > latest:
                latest = c.get("created_at", "")
    return n, latest


def poll_one(pr: dict) -> str:
    """Refresh one entry from the API. Returns a one-line summary."""
    owner, repo = pr["repo"].split("/", 1)
    status, data = api_get(f"/repos/{owner}/{repo}/pulls/{pr['number']}")
    if status != 200 or not isinstance(data, dict):
        return f"{pr['repo']}#{pr['number']}: API HTTP {status} (kept old state)"
    pr["updated_at"] = data.get("updated_at", "")
    pr["head_sha"] = ((data.get("head") or {}).get("sha") or "")[:12]
    labels = [l.get("name", "") for l in data.get("labels", []) or []]
    if data.get("merged_at"):
        pr["merged_at"] = data["merged_at"]
        set_state(pr, "merged")
        return f"{pr['repo']}#{pr['number']}: MERGED"
    if data.get("state") == "closed":
        pr["closed_at"] = data.get("closed_at", "")
        set_state(pr, "closed")
        return f"{pr['repo']}#{pr['number']}: CLOSED (unmerged)"
    if any("cla" in l.lower() and "pending" in l.lower() for l in labels):
        if "sign CLA" not in pr["needs_human"]:
            pr["needs_human"].append("sign CLA")
    failed, ok, pending = _conclusions(owner, repo,
                                       (data.get("head") or {}).get("sha", ""))
    n_human, _ = _human_comments(owner, repo, pr["number"])
    pr["last_human_at"] = pr.get("last_human_at", "")
    if failed:
        set_state(pr, "ci-red")
    elif pending:
        set_state(pr, "ci-running")
    elif n_human:
        set_state(pr, "review")
    else:
        set_state(pr, "open")
    try:
        updated = dt.datetime.fromisoformat(pr["updated_at"].replace("Z", "+00:00"))
        stale = (dt.datetime.now(dt.timezone.utc) - updated).days >= STALE_DAYS
    except Exception:
        stale = False
    if stale and pr["state"] in ("open", "review"):
        set_state(pr, "stalled")
    return (f"{pr['repo']}#{pr['number']}: {pr['state']} "
            f"(checks fail={failed} ok={ok} pending={pending}, "
            f"human_comments={n_human})")


def poll() -> int:
    data = load_store()
    for pr in data["prs"]:
        if pr.get("state") in ("merged", "closed"):
            continue
        try:
            print(poll_one(pr))
        except Exception as e:  # network hiccup: keep old state
            print(f"{pr['repo']}#{pr['number']}: poll error {e} (kept old state)")
    save_store(data)
    return 0


def report() -> int:
    data = load_store()
    print(f"{'PR':42} {'STATE':10} {'CI-FIX':6} NEEDS-HUMAN")
    for pr in data["prs"]:
        print(f"{pr['repo']}#{pr['number']:<6} {pr['state']:10} "
              f"{pr.get('ci_attempts', 0):<6} {', '.join(pr.get('needs_human', []))}")
        print(f"  {pr['url']}")
    queue = [(p["repo"], p["number"], n) for p in data["prs"]
             for n in p.get("needs_human", [])
             if p.get("state") not in ("merged", "closed")]
    if queue:
        print("\nHuman action queue:")
        for repo, num, need in queue:
            print(f"  - {repo}#{num}: {need}")
    return 0


def stats() -> int:
    data = load_store()
    agg: dict[str, dict] = {}
    for pr in data["prs"]:
        a = agg.setdefault(pr["repo"], {"opened": 0, "merged": 0,
                                       "closed": 0, "ci_fixes": 0,
                                       "days_to_merge": []})
        a["opened"] += 1
        a["ci_fixes"] += pr.get("ci_attempts", 0)
        if pr.get("state") == "merged" and pr.get("merged_at"):
            a["merged"] += 1
            try:
                c = dt.datetime.fromisoformat(
                    pr["history"][0]["at"].replace("Z", "+00:00"))
                m = dt.datetime.fromisoformat(
                    pr["merged_at"].replace("Z", "+00:00"))
                a["days_to_merge"].append(round((m - c).total_seconds() / 86400, 1))
            except Exception:
                pass
        elif pr.get("state") == "closed":
            a["closed"] += 1
    print("repo: opened merged closed ci_fixes merge_rate median_days_to_merge")
    for repo, a in agg.items():
        decided = a["merged"] + a["closed"]
        rate = (a["merged"] / decided) if decided else 0.0
        days = sorted(a["days_to_merge"])
        med = days[len(days) // 2] if days else "-"
        print(f"{repo}: {a['opened']} {a['merged']} {a['closed']} "
              f"{a['ci_fixes']} {rate:.2f} {med}")
    return 0


def rejection_signals(repo: str, number: int) -> int:
    """Suggest policy updates for a closed-unmerged PR (P2 learning)."""
    owner, name = repo.split("/", 1)
    status, data = api_get(f"/repos/{owner}/{name}/pulls/{number}")
    if status != 200 or not isinstance(data, dict):
        print(f"API HTTP {status}")
        return 1
    labels = [l.get("name", "") for l in data.get("labels", []) or []]
    print(f"state={data.get('state')} merged={data.get('merged')}")
    print(f"labels={labels}")
    sugg = []
    if any("slop" in l.lower() or "spam" in l.lower() for l in labels):
        sugg.append("ai_policy=hostile (maintainer applied slop/spam label)")
    _, comments = api_get(f"/repos/{owner}/{name}/issues/{number}/comments",
                          {"per_page": 100})
    if isinstance(comments, list):
        for c in comments:
            body = (c.get("body") or "").lower()
            login = ((c.get("user") or {}).get("login") or "")
            if any(k in body for k in REJECTION_KEYWORDS):
                sugg.append(f"ai_policy=hostile? ({login}: "
                            f"{(c.get('body') or '')[:100]!r})")
                break
    if sugg:
        print("Suggested policy updates:")
        for s in sugg:
            print(f"  - {s}")
    else:
        print("No rejection signals found.")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--track", metavar="OWNER/REPO")
    ap.add_argument("--number", type=int, default=0)
    ap.add_argument("--issue", default="")
    ap.add_argument("--branch", default="")
    ap.add_argument("--poll", action="store_true")
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--stats", action="store_true")
    ap.add_argument("--rejection-signals", metavar="OWNER/REPO")
    args = ap.parse_args()
    if args.track:
        if not args.number:
            ap.error("--track needs --number")
        pr = track(args.track, args.number, args.issue, args.branch)
        print(f"Tracking {pr['url']} (state={pr['state']}).")
        return 0
    if args.poll:
        return poll()
    if args.report:
        return report()
    if args.stats:
        return stats()
    if args.rejection_signals:
        if not args.number:
            ap.error("--rejection-signals needs --number")
        return rejection_signals(args.rejection_signals, args.number)
    ap.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
