"""Repo onboarding: seed a policy entry for a new repo in ~2 minutes.

Reads repo metadata + key files via the read-only GitHub API (no clone) and
prints a draft `config/repo-policy.yaml` entry. `--write` merges it in —
ALWAYS review the draft first; detectors guess, they don't know.

    python agent/onboard.py owner/repo [--write]

Detects: default branch (PR base), CLA assistant config / CLA.md (cla_required),
AI-policy files and ban keywords (ai_policy), ruff/eslint/prettier configs,
CONTRIBUTING + PR template presence.
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gh import api_get  # noqa: E402
from repo_policy import load as load_policy, save as save_policy  # noqa: E402

AI_BAN_KEYWORDS = ("autonomous", "no ai ", "no ai,", "ai-generated PRs will be closed",
                   "will be closed on sight", "do not submit ai")
AI_SKEPTIC_KEYWORDS = ("code agent", "slop", "unsolicited")


def file_exists(owner: str, repo: str, path: str) -> tuple[bool, str]:
    status, data = api_get(f"/repos/{owner}/{repo}/contents/{path}")
    if status == 200 and isinstance(data, dict):
        dl = data.get("download_url") or ""
        return True, dl
    return False, ""


def fetch_text(url: str, limit: int = 6000) -> str:
    import urllib.request
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "bot-onboard"})
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.read().decode("utf-8", errors="replace")[:limit]
    except Exception:
        return ""


def onboard(repo: str) -> dict:
    owner, name = repo.split("/", 1)
    status, meta = api_get(f"/repos/{owner}/{name}")
    if status != 200 or not isinstance(meta, dict):
        raise SystemExit(f"repo lookup failed: HTTP {status}")
    entry: dict = {"base_branch": meta.get("default_branch", "main"),
                   "cla_required": "unknown", "ai_policy": "unknown",
                   "lint": "unknown", "notes": ""}
    notes: list[str] = []

    for path in ("CLA.md", ".github/CLA.md", "cla.md"):
        ok, _ = file_exists(owner, name, path)
        if ok:
            entry["cla_required"] = True
            notes.append(f"CLA file present ({path}) — signature will gate merge.")
            break
    status_c, _ = file_exists(owner, name, ".github/workflows/cla.yml")
    status_c2, _ = file_exists(owner, name, ".github/workflows/cla-assistant.yml")
    if status_c or status_c2:
        entry["cla_required"] = True
        notes.append("CLA-assistant workflow present — signature will gate merge.")

    policy_text = ""
    for path in ("AI_POLICY.md", "CLAUDE.md", "AGENTS.md"):
        ok, dl = file_exists(owner, name, path)
        if ok and dl:
            policy_text += "\n" + fetch_text(dl).lower()
    low = policy_text.lower()
    if any(k in low for k in AI_BAN_KEYWORDS):
        entry["ai_policy"] = "banned"
        notes.append("AI ban language found in repo policy files.")
    elif any(k in low for k in AI_SKEPTIC_KEYWORDS):
        entry["ai_policy"] = "ok-with-quality"
        notes.append("Maintainers mention agent slop — quality bar is high.")

    for path, lint in (("ruff.toml", "ruff"), (".ruff.toml", "ruff"),
                       ("pyproject.toml", "ruff"), ("eslint.config.js", "eslint"),
                       (".eslintrc.json", "eslint"), (".prettierrc.json", "prettier")):
        ok, dl = file_exists(owner, name, path)
        if not ok:
            continue
        if path == "pyproject.toml":
            if "[tool.ruff]" not in fetch_text(dl, 20000):
                continue
        entry["lint"] = lint
        break

    ok, _ = file_exists(owner, name, "CONTRIBUTING.md")
    if ok:
        notes.append("CONTRIBUTING.md exists — worker must read it first.")
    ok, _ = file_exists(owner, name, ".github/PULL_REQUEST_TEMPLATE.md")
    if ok:
        notes.append("PR template exists — follow its sections.")
    entry["notes"] = " ".join(notes)
    return entry


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("repo")
    ap.add_argument("--write", action="store_true")
    args = ap.parse_args()
    entry = onboard(args.repo)
    import yaml  # type: ignore
    print(yaml.safe_dump({args.repo: entry}, default_flow_style=False,
                         sort_keys=True))
    if args.write:
        data = load_policy()
        data["repos"].setdefault(args.repo, {}).update(entry)
        save_policy(data)
        print(f"Merged into config/repo-policy.yaml — please review the diff.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
