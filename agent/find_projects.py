"""Deterministic scout: find important science/AI repos with contributor-friendly issues.

No LLM. Reads config/targets.yaml, queries the GitHub search API,
scores candidates, writes state/candidates-YYYY-MM-DD.json and prints the top N.

Token: uses GITHUB_TOKEN env var if set, else .env file next to repo root,
else unauthenticated (60 req/h — fine for 1 scout run, but set a token).
Never prints the token.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import time
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE = os.path.join(ROOT, "state")

API = "https://api.github.com"


def load_targets(path: str) -> dict:
    try:
        import yaml  # type: ignore
    except ImportError:
        print("Missing dependency: pyyaml. Run: pip install -r requirements.txt", file=sys.stderr)
        sys.exit(2)
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def load_dotenv() -> None:
    env_path = os.path.join(ROOT, ".env")
    if os.path.exists(env_path) and not os.environ.get("GITHUB_TOKEN"):
        with open(env_path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line.startswith("GITHUB_TOKEN=") and len(line) > 13:
                    os.environ["GITHUB_TOKEN"] = line.split("=", 1)[1].strip().strip("'\"")


def api_get(path: str, params: dict | None = None) -> tuple[int, dict | list]:
    url = API + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={
        "Accept": "application/vnd.github.v3+json",
        "User-Agent": "opensource-contributor-bot",
    })
    token = os.environ.get("GITHUB_TOKEN", "")
    if token and token != "put-your-token-here":
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:  # type: ignore[attr-defined]
        try:
            body = json.loads(e.read().decode("utf-8"))
        except Exception:
            body = {"message": str(e)}
        return e.code, body


def search_repos_for_topic(topic: str, cfg: dict) -> list[dict]:
    """Top maintained repos for one topic."""
    q = f"topic:{topic} stars:>={cfg['min_stars']} pushed:>{pushed_after(cfg)}"
    langs = cfg.get("languages") or []
    # GitHub search supports one language: qualifier per query; run per-language
    # only for the first topic batch would explode — instead filter client-side.
    status, data = api_get("/search/repositories", {
        "q": q, "sort": "stars", "order": "desc", "per_page": 10,
    })
    if status != 200 or not isinstance(data, dict):
        print(f"  ! topic {topic}: HTTP {status} {(data or {}).get('message', '') if isinstance(data, dict) else ''}")
        return []
    items = data.get("items", [])
    if langs:
        items = [r for r in items if (r.get("language") or "") in langs]
    return items


def pushed_after(cfg: dict) -> str:
    days = int(cfg.get("pushed_within_days", 90))
    return (dt.date.today() - dt.timedelta(days=days)).isoformat()


def count_inviting_issues(full_name: str, labels: list[str]) -> tuple[int, list[dict]]:
    """Count open issues carrying contributor-friendly labels; return count + samples."""
    total = 0
    samples: list[dict] = []
    for label in labels:
        q = f"repo:{full_name} is:issue is:open label:\"{label}\""
        status, data = api_get("/search/issues", {"q": q, "per_page": 5})
        if status != 200 or not isinstance(data, dict):
            continue
        total += int(data.get("total_count", 0))
        for it in data.get("items", [])[:2]:
            samples.append({
                "number": it.get("number"),
                "title": it.get("title"),
                "url": it.get("html_url"),
                "label": label,
                "comments": it.get("comments", 0),
            })
        time.sleep(1)  # stay kind to the rate limiter
    return total, samples


def score(repo: dict, inviting: int) -> float:
    stars = repo.get("stargazers_count", 0)
    forks = repo.get("forks_count", 0)
    open_issues = repo.get("open_issues_count", 0)
    # Prefer widely-used repos that actually welcome contributors.
    s = min(stars, 100_000) / 1000.0 + min(forks, 20_000) / 500.0
    s += min(inviting, 20) * 5.0
    if open_issues > 2000:  # unmaintained-issue-pile penalty
        s -= 10.0
    return round(s, 2)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--top", type=int, default=6)
    ap.add_argument("--config", default=os.path.join(ROOT, "config", "targets.yaml"))
    args = ap.parse_args()

    load_dotenv()
    cfg = load_targets(args.config)
    excluded = set(cfg.get("exclude_repos", []) or [])
    excluded_lic = set(cfg.get("exclude_licenses", []) or [])
    labels: list[str] = cfg.get("labels", []) or ["good first issue", "help wanted"]

    seen: dict[str, dict] = {}
    topics: list[str] = cfg.get("topics", []) or []
    print(f"Scouting {len(topics)} topics (min stars {cfg.get('min_stars')}) ...")
    for topic in topics:
        for repo in search_repos_for_topic(topic, cfg):
            full = repo.get("full_name", "")
            if not full or full in seen or full in excluded:
                continue
            lic = (repo.get("license") or {}).get("spdx_id", "")
            if lic in excluded_lic:
                continue
            repo["_via_topic"] = topic
            seen[full] = repo
        time.sleep(1)

    print(f"Found {len(seen)} maintained candidate repos. Checking inviting issues ...")
    candidates = []
    for full, repo in seen.items():
        inviting, samples = count_inviting_issues(full, labels)
        if inviting <= 0:
            continue
        candidates.append({
            "repo": full,
            "url": repo.get("html_url"),
            "description": (repo.get("description") or "")[:200],
            "stars": repo.get("stargazers_count", 0),
            "language": repo.get("language"),
            "license": ((repo.get("license") or {}).get("spdx_id")) or "?",
            "via_topic": repo.get("_via_topic"),
            "inviting_issues": inviting,
            "sample_issues": samples,
            "score": score(repo, inviting),
        })

    candidates.sort(key=lambda c: c["score"], reverse=True)
    top = candidates[: max(1, int(cfg.get("max_repos_per_day", 2)) * 3)]

    os.makedirs(STATE, exist_ok=True)
    today = dt.date.today().isoformat()
    out_path = os.path.join(STATE, f"candidates-{today}.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump({"date": today, "candidates": top}, f, indent=2)

    show = top[: args.top]
    print(f"\nTop {len(show)} for {today} (saved {out_path}):")
    for i, c in enumerate(show, 1):
        print(f"{i}. {c['repo']}  stars={c['stars']}  [{c['language']}]  inviting:{c['inviting_issues']}  score:{c['score']}")
        print(f"   {c['description']}")
        for s in c["sample_issues"][:2]:
            print(f"   - #{s['number']} [{s['label']}] {s['title']}  {s['url']}")
    if not show:
        print("No repos with inviting issues today. Try widening topics/labels in config/targets.yaml.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
