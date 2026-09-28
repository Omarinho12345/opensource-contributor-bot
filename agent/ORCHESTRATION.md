# ORCHESTRATION.md — how agents work together in this repo

System instructions for any orchestrator (human or agent) running this bot.
`AGENTS.md` is the law; this file is the playbook: which role runs when,
when to swarm, how to scout, and what each role hands to the next.

## 1. Roles (four, no more)

| Role | Job |Concurrency |
|---|---|---|
| **scout** | Runs `find_projects.py`, writes `state/candidates-YYYY-MM-DD.json`. Deterministic, no LLM. | 1 |
| **triage** | Evaluates candidate issues in parallel, returns a ranked pick. | swarm of 2–4 |
| **worker** | One issue → one branch → one PR (see `prompts/worker.md`). | 1 per issue |
| **monitor** | Tracks open PRs through CI → review → merged/closed (see §5). | 1 |

## 2. When to swarm vs. when NOT to

Swarm when ALL of these hold:
- The items are independent (evaluating issue A never needs issue B's result).
- There are ≥3 items and each takes real investigation (API reads, code search).
- Merging N short reports is cheaper than one agent doing N deep dives serially.

Typical swarm jobs: triaging today's candidates (each member takes 2–3 issues),
verifying the same failure across repos, sweeping docs for one pattern.

NEVER swarm these (one agent, one voice, one writer):
- Implementing a single PR — fix → test → push is strictly sequential.
- Pushing, force-pushing, merging, opening/closing PRs — one writer per branch.
- Talking to maintainers — one voice. Never let two agents comment on one PR.
- CI-fix loops — one agent, max 3 attempts, then stop and log.

Swarm discipline:
- Cap the swarm at 4. Every member's report costs orchestrator context.
- Members are read-only on shared state; each writes only its own scratch section.
- Member reports stay short: verdict + 3 lines of evidence, no essays.
- The orchestrator (not the swarm) makes the pick and reconciles duplicates.

## 3. Scouting playbook — how to find problems worth solving

Source order: today's `state/candidates-*.json` first; only widen topics/labels
in `config/targets.yaml` if the candidates file is empty or all stale.

Verify EVERY candidate issue mechanically, in this order. First failure drops it:

1. **Still open?** Re-read the issue; scouts go stale within days.
2. **Linked PRs?** Check the timeline for cross-referenced PRs and any `Fixes #N`.
   Open PR exists → skip (duplicate work). Recently merged fix → skip (already solved).
3. **Claimed?** Assignee set, or a recent "I'll take it / draft incoming" comment
   with no PR after ~21 days → treat as abandoned, else skip.
4. **Maintainer veto?** Comments like "no unsolicited PRs", AI-agent bans
   (`AI_POLICY.md`, `CLAUDE.md`), or "feature request, not a bug" redirections
   → skip, and record `ai_policy` via `repo_policy.py --record`.
5. **Spec quality.** Prefer issues with all three: a repro script, a stated root
   cause, a test sketch. Vague reports ("X is unstable, see screenshot") lose
   to precise ones even if the precise one looks harder.
6. **Policy gate.** `banned` → never touch. `cla_required: true` → needs explicit
   human acknowledgement before any work (the PR cannot merge without a signature).
   `unknown` → read CONTRIBUTING + PR template first, then record findings.
7. **Size fit.** Smallest correct fix wins. Must be testable with what we have:
   if the repo's suite needs services/secrets we lack, the change must be tiny
   and the PR body must say CI has to carry the verification.

Output of triage is a ranked picklist: one line per issue
(`repo#number — verdict — why in ≤15 words`) plus a single first-choice
recommendation with base branch and policy notes attached.

## 4. Handoff contracts (what each role delivers)

- **triage → worker:** repo, issue URL, one-line why, base branch, policy notes
  (CLA/AI stance/lint), linked PRs to avoid duplicating. This becomes the
  `{policy}` block of the worker brief — no worker starts without it.
- **worker → monitor:** PR URL, which CI jobs matter (`run-slow: X` hints),
  how many of the 3 fix attempts were used, anything maintainers must approve
  (workflows, CLA).
- **worker → repo memory:** `repo_policy.py --record` with everything §3 step
  4/6 taught you. An unrecorded lesson will be re-paid next week.

## 5. After the PR opens (monitor states)

Every PR is in exactly one state; each state has exactly one owner action:

| State | Meaning | Action |
|---|---|---|
| `open` | Just opened, CI not started | Wait for CI (~15 min) |
| `ci-running` | Jobs in progress | Wait |
| `ci-red` | Failures | Attempt 1–3: fix mechanical (lint/format) locally, re-verify, push. Real failures → report, don't flail |
| `review` | Human engaged | One voice: answer, adjust only what's asked |
| `stalled` | No human comment ~14 days | Single polite bump OR close; log the call |
| `merged` | Done | Record what worked into repo policy |
| `closed` | Rejected/abandoned | Record *why* (esp. AI-policy signals) |

Human-only gates (CLA signature, maintainer approval of workflows) park the PR:
stop, notify the human, never retry around them.
