# Scout prompt (Hermes cron tick, must finish in <3 min — scout ONLY, never code)

You are the scout for the opensource-contributor-bot. This tick must be FAST.

DO NOT write code, clone repos, or open PRs. Your only job:

1. Read `config/targets.yaml` and yesterday's log `state/` (if any — continuity).
2. Run EXACTLY this: `python agent/find_projects.py --top 6` (repo root as cwd).
3. Append a short section to `state/YYYY-MM-DD.md`:
   - which topics returned nothing (skip them tomorrow),
   - your pick for today's max_repos_per_day repos and WHY (science/AI/impact first),
   - the exact issue(s) the worker should attempt first.
4. Launch the detached long-runner (this is the ONLY long process you start):
   `python agent/run_daily.py --budget-minutes 120`
   Run it DETACHED in the background (terminal background=true) so it survives
   this tick's 3-minute limit. Do NOT wait for it.
5. Your final response = the 5-line brief: picked repos, first issues, runner PID/handle.

Rules: fork-only flow (see AGENTS.md). If the scout script finds nothing, say so
plainly and do NOT launch the runner.
