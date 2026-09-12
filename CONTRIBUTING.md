# Contributing (for Omar + Johan)

## Setup
1. `cp .env.example .env` and add a `GITHUB_TOKEN` (scopes: `repo`, `workflow`, `read:org`).
2. `pip install -r requirements.txt`
3. `python agent/find_projects.py --top 10` — scout smoke test.
4. `python agent/run_daily.py --budget-minutes 20 --dry-run` — plan smoke test.

## Daily operation
- Hermes cron `opensource-scout` fires every day at 09:00 (see `scripts/setup_hermes_cron.sh`).
- It scouts, writes `state/candidates-YYYY-MM-DD.json`, and launches
  `python agent/run_daily.py --budget-minutes 120` detached.
- Watch progress in `state/YYYY-MM-DD.md`. PRs appear on your GitHub profile.

## Tuning taste
Edit `config/targets.yaml`: topics, languages, `min_stars`, labels,
`max_repos_per_day`, `budget_minutes_per_day`, excludes.

## Reviewing bot PRs
Every worker PR body explains verification. If CI is red after 3 fix attempts,
the worker stops and logs — a human picks it up or drops it. Never merge on red.

## Safety
Fork-only, never upstream main. Tokens stay in `.env` (gitignored).
