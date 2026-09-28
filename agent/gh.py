"""Tiny shared GitHub API helper for bot scripts (read-only friendly).

Token: GITHUB_TOKEN env var, else .env next to the repo root. Never printed.
Only stdlib (urllib) — no new dependencies.
"""
from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
API = "https://api.github.com"


def token() -> str:
    tok = os.environ.get("GITHUB_TOKEN", "")
    if not tok:
        env_path = os.path.join(ROOT, ".env")
        if os.path.exists(env_path):
            with open(env_path, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line.startswith("GITHUB_TOKEN=") and len(line) > 13:
                        tok = line.split("=", 1)[1].strip().strip("'\"")
                        break
    return "" if tok == "put-your-token-here" else tok


def api_get(path: str, params: dict | None = None) -> tuple[int, object]:
    url = API + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={
        "Accept": "application/vnd.github.v3+json",
        "User-Agent": "opensource-contributor-bot",
    })
    tok = token()
    if tok:
        req.add_header("Authorization", f"Bearer {tok}")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:  # type: ignore[attr-defined]
        try:
            body = json.loads(e.read().decode("utf-8"))
        except Exception:
            body = {"message": str(e)}
        return e.code, body
