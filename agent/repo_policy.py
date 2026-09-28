"""Per-repo contribution policy memory (see config/repo-policy.yaml).

Reads the learned policy for a repo (base branch, CLA, AI-friendliness,
linter) so the runner and worker briefs stop re-learning the same lessons.
Record new learnings after every run:

    python agent/repo_policy.py --record owner/repo --field base_branch=dev
    python agent/repo_policy.py --get owner/repo
"""
from __future__ import annotations

import argparse
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_PATH = os.path.join(ROOT, "config", "repo-policy.yaml")

FIELDS = ("base_branch", "cla_required", "ai_policy", "lint", "submit", "notes")
BOOLEANS = {"true": True, "false": False, "unknown": "unknown"}


def load(path: str = DEFAULT_PATH) -> dict:
    import yaml  # type: ignore

    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    data.setdefault("defaults", {})
    data.setdefault("repos", {})
    return data


def save(data: dict, path: str = DEFAULT_PATH) -> None:
    import yaml  # type: ignore

    with open(path, "w", encoding="utf-8") as f:
        yaml.safe_dump(data, f, default_flow_style=False, sort_keys=True)


def get(repo: str, data: dict | None = None) -> dict:
    """Effective policy for `repo`: learned entry overlaid on defaults."""
    data = data if data is not None else load()
    policy = dict(data.get("defaults", {}))
    policy.update(data.get("repos", {}).get(repo, {}))
    return policy


def brief_block(repo: str, data: dict | None = None) -> str:
    """Markdown block for the worker brief. Warns, never silently passes."""
    policy = get(repo, data)
    lines = [
        f"Repo policy for **{repo}** (learned from prior runs):",
        f"- PR base branch: `{policy.get('base_branch')}` — branch from upstream/`{policy.get('base_branch')}`, target it in the PR.",
        f"- CLA required: `{policy.get('cla_required')}`" + (
            " — the PR CANNOT merge until a human signs; say so in the log."
            if policy.get("cla_required") is True
            else ""
        ),
        f"- AI-PR policy: `{policy.get('ai_policy')}`" + (
            " — DO NOT open a PR here without explicit human approval."
            if policy.get("ai_policy") in ("banned", "hostile")
            else ""
        ),
        f"- Linter to run pre-push: `{policy.get('lint')}`.",
        f"- Submit mode: `{policy.get('submit')}`" + (
            " — prepare branch + tests + PR text, then STOP for human approval."
            if policy.get("submit") == "human-gate"
            else ""
        ),
    ]
    if policy.get("notes"):
        lines.append(f"- Notes: {policy['notes']}")
    if policy.get("ai_policy") == "unknown" or policy.get("cla_required") == "unknown":
        lines.append(
            "- Unknowns above are real: check CONTRIBUTING/AI policy and the PR "
            "template on your first run here, then record what you learn."
        )
    return "\n".join(lines)


def coerce(value: str):
    low = value.lower()
    if low in BOOLEANS:
        return BOOLEANS[low]
    return value


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--policy", default=DEFAULT_PATH)
    ap.add_argument("--get", metavar="OWNER/REPO")
    ap.add_argument("--record", metavar="OWNER/REPO")
    ap.add_argument("--field", action="append", default=[],
                    help="key=value (repeatable), e.g. --field base_branch=dev")
    args = ap.parse_args()

    if args.get:
        policy = get(args.get, load(args.policy))
        for k in FIELDS:
            print(f"{k}: {policy.get(k)}")
        return 0

    if args.record:
        data = load(args.policy)
        entry = data["repos"].setdefault(args.record, {})
        for item in args.field:
            if "=" not in item:
                print(f"Bad --field {item!r}, want key=value", file=sys.stderr)
                return 2
            key, value = item.split("=", 1)
            if key not in FIELDS:
                print(f"Unknown field {key!r} (want one of {', '.join(FIELDS)})",
                      file=sys.stderr)
                return 2
            entry[key] = coerce(value)
        save(data, args.policy)
        print(f"Recorded policy for {args.record}.")
        return 0

    ap.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
