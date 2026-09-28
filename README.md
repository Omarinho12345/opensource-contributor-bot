# opensource-contributor-bot

Daily AI contributor built on the **Hermes harness**. Every day it finds
important open-source projects (science, AI, and high-impact work in general),
picks beginner-friendly but meaningful issues, and contributes real code —
up to **2 hours per day** — via fork + pull request. Nothing is ever pushed
directly to upstream.

Private repo. Maintained by Omar + Johan.

## How it works

```
                ┌─────────────────────────────────────────┐
                │  Hermes cron  (daily, 09:00)             │
                │  prompt: agent/prompts/scout.md          │
                │  continuity: on (remembers yesterday)    │
                └───────────────┬─────────────────────────┘
                                │ tick (≤3 min: scout only)
                                ▼
                ┌─────────────────────────────────────────┐
                │  agent/find_projects.py                  │
                │  GitHub API search, no LLM, deterministic│
                │  → state/candidates-YYYY-MM-DD.json      │
                └───────────────┬─────────────────────────┘
                                │
                                ▼
                ┌─────────────────────────────────────────┐
                │  agent/run_daily.py --budget-minutes 120 │
                │  detached long-runner (NOT inside cron)  │
                │  spawns: hermes chat -q worker.md        │
                │  per repo until the 2h budget is spent   │
                └───────────────┬─────────────────────────┘
                                │ fork → branch → fix → test → PR
                                ▼
                     upstream repos get real PRs
```

Why two stages? Hermes cron ticks have a **3-minute hard limit** — enough to
*scout*, never enough to *contribute*. So cron scouts and launches the
detached 2-hour runner. The runner is a normal Python process on your machine
(Omar's Windows box), each work unit executed by a full Hermes agent
(`hermes chat -q`), which keeps tool access, memory, and skills.

## Quick start

```bash
cd opensource-contributor-bot
cp .env.example .env        # add GITHUB_TOKEN (repo + workflow scopes)
pip install -r requirements.txt

# 1. Scout only (fast, shows what would be picked today)
python agent/find_projects.py --top 10

# 2. Full daily run (up to 2h, detached recommended)
python agent/run_daily.py --budget-minutes 120

# 3. Install the daily Hermes cron (scout @ 09:00, launches runner)
bash scripts/setup_hermes_cron.sh
```

Windows (git-bash is fine for all of the above). The runner also works from
PowerShell: `python agent/run_daily.py`.

## Repo layout

| Path | What |
|---|---|
| `agent/run_daily.py` | Daily orchestrator, owns the 2h budget |
| `agent/find_projects.py` | Deterministic GitHub scout (no LLM) |
| `agent/repo_policy.py` | Per-repo policy memory (`--get`, `--record`) |
| `agent/pre_push_checks.py` | Pre-push gates: destination/secrets/base/diffstat/lint (`--self-test`) |
| `agent/self_review.py` | Adversarial pre-submit review of the diff (`--self-test`) |
| `agent/pr_tracker.py` | PR lifecycle: `--track`, `--poll`, `--report`, `--stats` |
| `agent/digest.py` | Daily human digest + action queue |
| `agent/onboard.py` | New-repo onboarding to a policy draft (`--write` to save) |
| `agent/score.py` | Expected-value ranking of scout candidates |
| `agent/backtest.py` | Replay scout history vs tracked outcomes |
| `agent/ORCHESTRATION.md` | System playbook: roles, swarm rules, scouting, handoffs |
| `agent/prompts/scout.md` | Prompt used by the cron tick |
| `agent/prompts/worker.md` | Prompt used per contribution (`hermes chat -q`) |
| `config/targets.yaml` | Topics, languages, thresholds — edit your taste |
| `config/repo-policy.yaml` | Learned per-repo policy (base branch, CLA, AI stance, lint, submit mode) |
| `config/archetypes.yaml` | Issue archetypes + playbooks triage assigns to workers |
| `scripts/setup_hermes_cron.sh` | Installs the daily Hermes cron job |
| `state/` | Daily logs + candidates (gitignored except `.gitkeep`) |
| `AGENTS.md` | Hard rules every worker agent must obey |
| `CONTRIBUTING.md` | Human guide for Omar + Johan |

## Safety rules (enforced in `AGENTS.md` + worker prompt)

- Fork-only. Never push to upstream `main`.
- One issue → one branch → one PR. Conventional commits.
- Pre-push gates + adversarial self-review must pass before pushing.
- `human-gate` repos: prepare branch + PR text, stop for human approval.
- Run the repo's tests before opening a PR.
- Max 3 CI-fix attempts, then stop and log.
- Stop when the 2h budget is spent, mid-work is committed to the fork and logged.
- Every run writes `state/YYYY-MM-DD.md` — what was picked, what was skipped, PR URLs.

## After the PR opens

Track it: `python agent/pr_tracker.py --track owner/repo 123 --issue URL --branch fix/x`,
then `python agent/pr_tracker.py --poll` refreshes states (open → ci-red →
review → stalled → merged/closed). `python agent/digest.py` prints your morning
action queue. `python agent/pr_tracker.py --stats` feeds per-repo merge rates
back into scout scoring (`agent/score.py`).

## Other harnesses (opencode / Claude Code)

Only the worker CLI is Hermes-specific. The scout, the briefs, the 2h budget,
the state logs and the fork-only flow are harness-agnostic — swap the worker
with one flag (or one env var):

```bash
python agent/run_daily.py --harness opencode --budget-minutes 120
WORKER_HARNESS=claude python agent/run_daily.py
```

| Harness | Worker command | Model override |
|---|---|---|
| `auto` (default) | first installed of hermes → opencode → claude | — |
| `hermes` | `hermes chat -q "<brief>"` | `HERMES_WORKER_PROVIDER` / `HERMES_WORKER_MODEL` |
| `opencode` | `opencode run "<brief>" --title contribute <repo>` | `OPENCODE_WORKER_MODEL=provider/model` |
| `claude` | `claude -p "<brief>" --dangerously-skip-permissions` | `CLAUDE_WORKER_MODEL` |

`auto` means a fresh clone on a machine without Hermes still works: it runs on
whatever agent CLI is installed. If none is found it exits with a clear error.

Notes:
- The brief is passed as argv in all three cases (≈3 KB, no temp files).
- opencode reads `AGENTS.md` from the cwd itself, so the fork-only rules apply
  with no extra prompting.
- The Hermes cron can stay as the **clock** even if the worker runs elsewhere —
  only the runner's worker command changes. To drop Hermes entirely, schedule
  `opencode run "$(cat agent/prompts/scout.md)"` daily with Task Scheduler.
- Prereqs per harness: opencode → `opencode auth login` (+ working session DB);
  claude → `/login`. Verify with the `--dry-run` flag first: it prints today's
  plan without spending budget.

## "Clone it and use it" — what a fresh clone has, and what it doesn't

A plain `git clone` is enough for any agent (Hermes, opencode, Claude Code, …):
`README.md` + `AGENTS.md` are the contract it reads, and the scripts are plain
Python (no framework imports). Files that travel: `agent/`, `config/targets.yaml`,
`config/repo-policy.yaml`, `AGENTS.md`, `CONTRIBUTING.md`, `requirements.txt`.

gitignored, so **not** in a clone:

| Missing from a clone | Why it matters | On the new machine |
|---|---|---|
| `.env` (`GITHUB_TOKEN`) | no fork/push/PR without it | `cp .env.example .env`, paste a PAT (scopes: `repo`, `workflow`, `read:org`) |
| `state/*` (logs, candidates) | no memory of yesterday's picks | optional: copy `state/` over for continuity, else it starts fresh |
| `work/` (fork clones) | re-cloned on demand | nothing |
| `.venv` | dependencies | `pip install -r requirements.txt` |

So a new machine needs exactly three things: access to this private repo, a PAT
in `.env`, and one agent CLI installed + logged in. Then
`python agent/run_daily.py --dry-run` (free) and the real run.

## Config

Edit `config/targets.yaml`: topics (`machine-learning`, `climate`,
`bioinformatics`, ...), languages, `min_stars`, `max_repos_per_day`,
`labels` (`good first issue`, `help wanted`, `documentation`).
