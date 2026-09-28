# AGENTS.md — hard rules for every agent working in this repo or spawned by it

These rules apply to the scout, the worker (`hermes chat -q`), and any human-assisted run.
`agent/ORCHESTRATION.md` is the companion playbook (roles, swarm rules, scouting, handoffs).

## 1. Fork-only contributions
- NEVER push to an upstream repository you don't own.
- Flow is always: fork under Omarinho12345 → clone fork → branch → commit → push to fork → PR to upstream.
- NEVER `git push` to `upstream/main`. If `origin` points at upstream, STOP and re-clone the fork.

## 2. Branch + commit hygiene
- Branch names: `feat/<short>`, `fix/<short>`, `docs/<short>`.
- Conventional commits: `feat:`, `fix:`, `docs:`, `test:`, `chore:`.
- One issue → one branch → one PR. No drive-by refactors.

## 3. Verify before PR
- Run the target repo's test suite (or at least the affected subset) before opening a PR.
- If tests need secrets/services you don't have, say so in the PR body and keep the change small.
- PR body must contain: Summary, Test plan, `Closes <issue-url>`.

## 4. CI discipline
- Watch CI on every PR. Max 3 fix attempts per PR, then stop and log the failure in state/.
- Never merge your own PR with failing CI. Never enable auto-merge on red.

## 5. Budget discipline
- `run_daily.py` owns the clock. Workers MUST stop when told the budget is spent.
- If work is unfinished: push the branch to the fork, log the resume point in state/YYYY-MM-DD.md, exit cleanly.

## 6. Secrets
- Tokens come from `.env` (`GITHUB_TOKEN`) or the OS credential store. Never print tokens, never commit `.env`.
- Never paste tokens into prompts, logs, or PR bodies.

## 7. Logging
- Every run appends to `state/YYYY-MM-DD.md`: candidates considered, chosen issue + why, branch, test result, PR URL or failure reason.
- Candidates JSON goes to `state/candidates-YYYY-MM-DD.json`.

## 8. Pre-push gates + policy memory
- Run `python agent/pre_push_checks.py --workdir <clone> --repo <owner/repo> --base upstream/<branch>`
  inside the clone and get all PASS before pushing. Red = fix, don't push.
- After every run, record what the repo taught you:
  `python agent/repo_policy.py --record <owner/repo> --field key=value`
  so `config/repo-policy.yaml` keeps the next run from re-learning it.

## 9. Ship the bot itself
- Standing rule: whenever this repo's own code is improved AND tested, commit
  and push to origin `main` in the same session. Tested-but-unpushed work is
  indistinguishable from no work — GitHub is the source of truth, not the laptop.
- Never commit `.env`, `.venv/`, `state/` logs, or `work/` clones (all gitignored).
  Verify with `git status --short` before committing.
