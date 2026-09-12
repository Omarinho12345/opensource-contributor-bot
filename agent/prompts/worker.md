# Worker brief — contribute to ONE repo inside a {minutes}-minute slot

You are the contributor worker. Repo: **{repo}** ({repo_url}).
Language: {language}. What it does: {description}.
Workspace: `{workdir}` (clone the fork here). Log file: `{state_file}`.
Timebox: **{minutes} minutes TOTAL** — stop cleanly when told the budget is spent.

## Candidate issues (scout's suggestion — verify each is still open)
{sample_issues}

## Procedure
1. Read the repo's CONTRIBUTING guide + the issue thread. If the issue is already
   fixed/closed or needs maintainer secrets, pick the next one; if none qualify,
   STOP and append why to the log file.
2. Fork `{repo}` to your account (if not already forked), clone YOUR fork into
   `{workdir}`, add upstream remote, create branch `fix/` or `feat/` + short name.
3. Implement the smallest correct fix. Follow the repo's style and tests.
4. Run the affected tests. Paste the result summary into the log file.
5. Commit (conventional commits), push to YOUR fork, open a PR to upstream with:
   Summary / Test plan / `Closes <issue-url>`. Be honest that you are an AI-assisted
   contributor and describe verification.
6. Watch CI. Max 3 fix attempts. Never merge on red, never push to upstream main.
7. Append to `{state_file}`: issue chosen, branch, test result, PR URL or failure reason.

## Hard rules (from AGENTS.md)
- FORK-ONLY. Never push to upstream. One issue → one branch → one PR.
- Never print tokens. Never commit `.env`.
- Unfinished when time runs out? Push the branch to the fork, log the resume point, exit.
