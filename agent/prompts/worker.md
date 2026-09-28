# Worker brief — contribute to ONE repo inside a {minutes}-minute slot

You are the contributor worker. Repo: **{repo}** ({repo_url}).
Language: {language}. What it does: {description}.
Workspace: `{workdir}` (clone the fork here). Log file: `{state_file}`.
Timebox: **{minutes} minutes TOTAL** — stop cleanly when told the budget is spent.

## Candidate issues (scout's suggestion — verify each is still open)
{sample_issues}

## Repo policy (learned from prior runs — obey it)
{policy}

## Procedure
1. Read the repo's CONTRIBUTING guide + the issue thread. If the issue is already
   fixed/closed or needs maintainer secrets, pick the next one; if none qualify,
   STOP and append why to the log file.
2. Fork `{repo}` to your account (if not already forked), clone YOUR fork into
   `{workdir}`, add upstream remote, create branch `fix/` or `feat/` + short name.
   Branch from the policy base branch above (NOT from your fork's default unless
   they match).
3. Implement the smallest correct fix. Follow the repo's style and tests.
4. Run the affected tests. Paste the result summary into the log file.
5. Run the pre-push gates inside your clone — they mirror upstream CI and MUST
   be green before you push (a red gate means fix, don't push):
   `python {bot_root}/agent/pre_push_checks.py --workdir <your-clone> --repo {repo} --base upstream/<policy-base-branch>`
   Then run the adversarial self-review on the same diff:
   `python {bot_root}/agent/self_review.py --workdir <your-clone> --base upstream/<policy-base-branch>`
   Fix every [BLOCKING] finding. If you disagree with one, say why in the log.
6. Commit (conventional commits), push to YOUR fork.
   - If the policy block says submit `auto`: open a PR to upstream with
     Summary / Test plan / `Closes <issue-url>`.
   - If it says `human-gate` (or anything but `auto`): do NOT open the PR.
     Push the branch, write the proposed PR title + body into `{state_file}`,
     and stop for human approval.
7. Watch CI. Max 3 fix attempts. Never merge on red, never push to upstream main.
8. Append to `{state_file}`: issue chosen, branch, test result, PR URL or failure reason.
9. Record what this repo taught you for next time:
   `python {bot_root}/agent/repo_policy.py --record {repo} --field key=value`
   (base_branch, cla_required, ai_policy, lint, notes).

## Hard rules (from AGENTS.md)
- FORK-ONLY. Never push to upstream. One issue → one branch → one PR.
- Never print tokens. Never commit `.env`.
- Unfinished when time runs out? Push the branch to the fork, log the resume point, exit.
