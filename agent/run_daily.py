"""Daily runner: spend up to --budget-minutes contributing via full Hermes agents.

Flow:
  1. Run find_projects.py (or reuse today's state/candidates-YYYY-MM-DD.json).
  2. For each candidate (up to max_repos_per_day): build a worker brief from
     agent/prompts/worker.md + the repo + sample issues, then run it as a full
     agent CLI:  `hermes chat -q "<brief>"`  (default harness).
     Swap harness with `--harness opencode|claude` or env WORKER_HARNESS=opencode.
  3. Stop when the budget is spent. Log everything to state/YYYY-MM-DD.md.

Designed to run DETACHED (cron ticks die after 3 min — this runner lives for
up to 2h). Launch it from the Hermes cron scout, or manually:

    python agent/run_daily.py --budget-minutes 120
    python agent/run_daily.py --budget-minutes 20 --dry-run   # print plan only
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE = os.path.join(ROOT, "state")
WORKER_PROMPT = os.path.join(ROOT, "agent", "prompts", "worker.md")


def load_yaml(path: str) -> dict:
    import yaml  # type: ignore
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def today() -> str:
    return dt.date.today().isoformat()


def log(state_file: str, line: str) -> None:
    stamp = dt.datetime.now().strftime("%H:%M:%S")
    with open(state_file, "a", encoding="utf-8") as f:
        f.write(f"[{stamp}] {line}\n")
    print(f"[{stamp}] {line}")


def ensure_candidates(top: int) -> dict:
    """Return today's candidates, running the scout first if needed."""
    path = os.path.join(STATE, f"candidates-{today()}.json")
    if not os.path.exists(path):
        print("No candidates for today — running scout ...")
        r = subprocess.run([sys.executable, os.path.join(ROOT, "agent", "find_projects.py"),
                            "--top", str(top)], cwd=ROOT)
        if r.returncode != 0 and not os.path.exists(path):
            raise SystemExit("Scout found nothing. Widen config/targets.yaml and retry.")
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def build_brief(candidate: dict, minutes: int) -> str:
    with open(WORKER_PROMPT, encoding="utf-8") as f:
        template = f.read()
    samples = "\n".join(
        f"- #{s['number']} [{s['label']}] {s['title']} — {s['url']}"
        for s in candidate.get("sample_issues", [])[:4]
    ) or "(pick any open `good first issue` / `help wanted` issue yourself)"
    try:
        from repo_policy import brief_block
        policy = brief_block(candidate["repo"])
    except Exception:
        policy = "(repo policy unavailable — check CONTRIBUTING/AI policy yourself.)"
    return template.format(
        repo=candidate["repo"],
        repo_url=candidate["url"],
        language=candidate.get("language") or "unknown",
        description=candidate.get("description") or "",
        sample_issues=samples,
        minutes=minutes,
        workdir=os.path.join(ROOT, "work"),
        state_file=os.path.join(STATE, f"{today()}.md"),
        bot_root=ROOT,
        policy=policy,
    )


# Harness = the agent CLI that runs one worker slot. Everything else in this
# repo (scout, briefs, state logs, fork flow) is harness-agnostic: the worker
# gets the same markdown brief and the same AGENTS.md rules either way.
HARNESS_BIN = {"hermes": "hermes", "opencode": "opencode", "claude": "claude"}
HARNESS_ORDER = ("hermes", "opencode", "claude")  # auto-detect preference


def pick_harness(preferred: str) -> str:
    """Resolve 'auto' to the first agent CLI actually installed here.

    Makes a fresh `git clone` on a machine without Hermes work as-is: run
    `python agent/run_daily.py` and it uses whatever agent CLI is present.
    """
    if preferred != "auto":
        return preferred
    for h in HARNESS_ORDER:
        if resolve_exe(HARNESS_BIN[h]):
            return h
    raise SystemExit(
        "ERROR: --harness auto found no agent CLI on PATH "
        "(need one of: hermes, opencode, claude). Install one or pass --harness explicitly."
    )


def resolve_exe(name: str) -> str | None:
    """Real executable for `name`; on Windows unpacks npm .cmd shims.

    `shutil.which("opencode")` returns an `opencode.CMD` batch shim, which
    CreateProcess cannot start (WinError 193). The shim is a 6-line cmd script
    that points at the real binary, so read the path out of it.
    """
    found = shutil.which(name)
    if not found:
        return None
    if os.name == "nt" and found.lower().endswith((".cmd", ".bat")):
        try:
            with open(found, encoding="utf-8", errors="ignore") as f:
                for m in re.finditer(r'"([^"]*\.exe)"', f.read()):
                    cand = m.group(1).replace("%dp0%", os.path.dirname(found))
                    if os.path.exists(cand):
                        return cand
        except OSError:
            pass
    return found


def build_worker_cmd(harness: str, brief: str, repo: str) -> list[str]:
    """Command line for one worker slot on `harness` (hermes|opencode|claude)."""
    binary = HARNESS_BIN.get(harness)
    if binary is None:
        raise SystemExit(f"ERROR: unknown harness {harness!r} (hermes|opencode|claude)")
    exe = resolve_exe(binary)
    if not exe:
        raise SystemExit(f"ERROR: `{binary}` CLI not on PATH — install it or pick another --harness.")

    if harness == "hermes":
        # Model comes from the profile default (muse-spark contributor tier).
        # Override per-run without code changes:
        #   HERMES_WORKER_PROVIDER=opencode-free HERMES_WORKER_MODEL=<id>
        cmd = [exe, "chat", "-q", brief]
        provider = os.environ.get("HERMES_WORKER_PROVIDER", "")
        model = os.environ.get("HERMES_WORKER_MODEL", "")
        if provider:
            cmd += ["--provider", provider]
        if model:
            cmd += ["-m", model]
        return cmd

    if harness == "opencode":
        # opencode reads AGENTS.md in the cwd by itself, so the fork-only rules
        # apply without prompt plumbing. Model: OPENCODE_WORKER_MODEL=provider/model
        cmd = [exe, "run", brief, "--title", f"contribute {repo}"]
        model = os.environ.get("OPENCODE_WORKER_MODEL", "")
        if model:
            cmd += ["-m", model]
        return cmd

    # claude (Claude Code): -p = headless print mode
    cmd = [exe, "-p", brief, "--dangerously-skip-permissions"]
    model = os.environ.get("CLAUDE_WORKER_MODEL", "")
    if model:
        cmd += ["--model", model]
    return cmd


def run_worker(brief: str, minutes: int, state_file: str, repo: str, harness: str = "hermes") -> int:
    cmd = build_worker_cmd(harness, brief, repo)
    timeout = minutes * 60 + 120
    log(state_file, f"WORKER START {repo} (slot {minutes} min)")
    try:
        r = subprocess.run(cmd,
                           cwd=ROOT, timeout=timeout,
                           capture_output=True, text=True)
        tail = (r.stdout or "")[-1500:]
        log(state_file, f"WORKER END {repo} exit={r.returncode} tail: {tail!r}")
        if r.stderr:
            log(state_file, f"WORKER STDERR tail: {(r.stderr or '')[-500:]!r}")
        return r.returncode
    except subprocess.TimeoutExpired:
        log(state_file, f"WORKER TIMEOUT {repo} after {minutes} min slot — moving on.")
        return 124


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--budget-minutes", type=int, default=120)
    ap.add_argument("--harness", default=os.environ.get("WORKER_HARNESS", "auto"),
                    choices=["auto", "hermes", "opencode", "claude"],
                    help="agent CLI per worker slot; auto = first one installed (default: auto, or $WORKER_HARNESS)")
    ap.add_argument("--config", default=os.path.join(ROOT, "config", "targets.yaml"))
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--allow-hostile", action="store_true",
                    help="also work repos whose policy says ai_policy=hostile "
                    "(banned repos are always skipped)")
    args = ap.parse_args()
    harness = pick_harness(args.harness)

    cfg = load_yaml(args.config)
    per_repo = max(20, args.budget_minutes // max(1, int(cfg.get("max_repos_per_day", 2))))
    data = ensure_candidates(top=int(cfg.get("max_repos_per_day", 2)) * 3)
    candidates = data.get("candidates", [])[: int(cfg.get("max_repos_per_day", 2))]

    # P0 enforcement: policy is a lock, not advice. Banned repos are always
    # skipped; hostile ones need --allow-hostile.
    try:
        from repo_policy import get as policy_get
    except Exception:
        policy_get = None  # type: ignore
    skipped: list[str] = []
    kept: list[dict] = []
    for c in candidates:
        stance = (policy_get(c["repo"]).get("ai_policy")
                  if policy_get else "unknown")
        if stance == "banned":
            skipped.append(f"{c['repo']} (ai_policy=banned)")
        elif stance == "hostile" and not args.allow_hostile:
            skipped.append(f"{c['repo']} (ai_policy=hostile, needs --allow-hostile)")
        else:
            kept.append(c)
    candidates = kept

    state_file = os.path.join(STATE, f"{today()}.md")
    os.makedirs(STATE, exist_ok=True)
    os.makedirs(os.path.join(ROOT, "work"), exist_ok=True)
    if not os.path.exists(state_file):
        with open(state_file, "w", encoding="utf-8") as f:
            f.write(f"# {today()} — contributor-bot run (budget {args.budget_minutes} min, harness {harness})\n\n")
    for s in skipped:
        log(state_file, f"SKIP {s}")

    if args.dry_run:
        print(f"Plan for {today()} (budget {args.budget_minutes} min, {per_repo} min/repo, harness {harness}):")
        for c in candidates:
            print(f" - {c['repo']} ★{c['stars']} inviting:{c['inviting_issues']}")
        return 0

    deadline = time.time() + args.budget_minutes * 60
    for c in candidates:
        remaining = int((deadline - time.time()) // 60)
        if remaining < 10:
            log(state_file, f"Budget spent ({args.budget_minutes} min). Stopping.")
            break
        slot = min(per_repo, remaining)
        brief = build_brief(c, slot)
        run_worker(brief, slot, state_file, c["repo"], harness=harness)

    log(state_file, "DAILY RUN COMPLETE.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
