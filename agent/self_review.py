"""Pre-submit adversarial review: read the diff like a hostile maintainer.

Usage (inside the target clone, before pushing):

    python agent/self_review.py --workdir work/transformers --base upstream/main

Reads ONLY the diff vs --base and answers: would a busy maintainer merge this,
or close it as slop? Blocking findings exit nonzero. Warnings are advice.

Blocking:
  - src/ changed with no test changes (docs-only PRs: pass --docs-only).
  - leftover dev debris: TODO/FIXME/XXX/HACK, print/console.log/dbg! in src,
    commented-out code blocks.
  - secrets (delegates to pre_push_checks.SECRET_PATTERNS).
  - a single file with >2000 added lines (vendored/generated dump?).

Warnings (never block alone):
  - total diff >400 lines — split it.
  - more than 3 commits — squash.
  - test-only changes with no src changes — say why in the PR body.

`--self-test` runs stdlib-only unit checks.
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pre_push_checks import SECRET_PATTERNS, run  # noqa: E402

SRC_EXTS = (".py", ".js", ".jsx", ".ts", ".tsx", ".go", ".rs", ".java", ".rb")
TEST_HINTS = ("test", "spec", "__tests__", "conftest")
DEBRIS = re.compile(r"\b(TODO|FIXME|XXX|HACK)\b")
PRINTS = re.compile(r"(^\s*print\(|console\.log\(|dbg!\(|println!\(|eprintln!\()")
COMMENTED_CODE = re.compile(r"^\s*[#/;*]+\s*(if|for|while|return|import|from|function|const|let)\b.*[;:{([]\s*$")


def diff_text(workdir: str, base: str) -> str:
    # Working-tree diff (see pre_push_checks.changed_files): review runs pre-commit.
    code, out = run(["git", "diff", base, "--"], workdir)
    if code != 0:
        raise SystemExit(f"git diff failed: {out.strip()}")
    return out


def numstat(workdir: str, base: str) -> list[tuple[int, int, str]]:
    code, out = run(["git", "diff", "--numstat", base, "--"], workdir)
    if code != 0:
        raise SystemExit(f"git numstat failed: {out.strip()}")
    rows = []
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) == 3:
            try:
                rows.append((int(parts[0]), int(parts[1]), parts[2]))
            except ValueError:
                rows.append((0, 0, parts[2]))  # binary
    return rows


def is_test(path: str) -> bool:
    low = path.lower()
    return any(h in low for h in TEST_HINTS)


def is_src(path: str) -> bool:
    return path.endswith(SRC_EXTS) and not is_test(path)


def review(workdir: str, base: str, docs_only: bool = False
           ) -> tuple[bool, list[str]]:
    blocking: list[str] = []
    warnings: list[str] = []
    try:
        text = diff_text(workdir, base)
        stats = numstat(workdir, base)
    except SystemExit as e:
        return False, [str(e)]
    if not stats:
        return False, ["empty diff — nothing to review."]

    src_files = [p for _, _, p in stats if is_src(p)]
    test_files = [p for _, _, p in stats if is_test(p)]
    total_add = sum(a for a, _, _ in stats)

    if src_files and not test_files and not docs_only:
        blocking.append(
            f"src changed ({len(src_files)} file(s)) with no test changes — "
            "add a regression test or re-run with --docs-only for docs PRs."
        )
    for added, _, path in stats:
        if added > 2000:
            blocking.append(
                f"{path}: +{added} lines in one file — generated/vendored dump?")

    added: list[tuple[str, str]] = []  # (path, line)
    current = ""
    for line in text.splitlines():
        if line.startswith("+++ b/"):
            current = line[6:]
        elif line.startswith("+") and not line.startswith("+++"):
            added.append((current, line[1:]))
    debris = sorted({l.strip()[:80] for _, l in added if DEBRIS.search(l)})
    if debris:
        blocking.append(f"dev debris left in diff: {debris[:5]}")
    prints = sorted({l.strip()[:80] for p, l in added
                     if is_src(p) and PRINTS.search(l)})
    if prints:
        blocking.append(f"debug prints left in diff: {prints[:5]}")
    commented = [l.strip()[:80] for _, l in added
                 if COMMENTED_CODE.search(l)]
    if len(commented) >= 3:
        blocking.append(f"commented-out code ({len(commented)} lines) — delete it.")
    hits = sorted({p for p in SECRET_PATTERNS if p in text})
    if hits:
        blocking.append(f"secret-shaped strings in diff: {hits}.")

    code, out = run(["git", "rev-list", "--count", f"{base}..HEAD"], workdir)
    try:
        ncommits = int(out.strip()) if code == 0 else 1
    except ValueError:
        ncommits = 1
    if total_add > 400:
        warnings.append(f"+{total_add} lines total — consider splitting the PR.")
    if ncommits > 3:
        warnings.append(f"{ncommits} commits — squash to one.")
    if test_files and not src_files and not docs_only:
        warnings.append("test-only change — explain why in the PR body.")

    report = [f"diff: {len(stats)} file(s), +{total_add} lines, "
              f"{len(src_files)} src, {len(test_files)} test, {ncommits} commit(s)."]
    report += [f"[BLOCKING] {b}" for b in blocking]
    report += [f"[warn] {w}" for w in warnings]
    if not blocking and not warnings:
        report.append("clean — I would merge this.")
    return not blocking, report


def self_test() -> int:
    failures = []

    def check(name: str, cond: bool):
        print(f"[{'PASS' if cond else 'FAIL'}] {name}")
        if not cond:
            failures.append(name)

    with tempfile.TemporaryDirectory() as d:
        run(["git", "init", "-q"], d)
        run(["git", "config", "user.email", "t@t"], d)
        run(["git", "config", "user.name", "t"], d)
        open(os.path.join(d, "a.py"), "w").write("x = 1\n")
        run(["git", "add", "."], d)
        run(["git", "commit", "-qm", "init"], d)
        run(["git", "branch", "-M", "main"], d)
        # src change, no test -> blocking
        open(os.path.join(d, "a.py"), "w").write("x = 1\nprint(x)  # TODO fix\n")
        run(["git", "add", "."], d)
        run(["git", "commit", "-qm", "two"], d)
        ok, report = review(d, "main~1")
        check("src-without-test blocks", not ok)
        check("debris flagged", any("debris" in r for r in report))
        check("debug print flagged", any("debug prints" in r for r in report))
        # add a test -> debris still blocks (honest), so fix debris too
        open(os.path.join(d, "a.py"), "w").write("x = 1\n")
        open(os.path.join(d, "test_a.py"), "w").write("def test_x():\n    pass\n")
        run(["git", "add", "."], d)
        run(["git", "commit", "-qm", "three"], d)
        ok, _ = review(d, "main~1")
        check("cumulative diff passes once debris fixed", ok)
        ok2, _ = review(d, "HEAD~1")
        check("src+test incremental diff passes", ok2)

    print(f"{len(failures)} failure(s).")
    return 1 if failures else 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workdir", required=False)
    ap.add_argument("--base", default=None)
    ap.add_argument("--docs-only", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()
    if args.self_test:
        return self_test()
    if not args.workdir or not args.base:
        ap.error("--workdir and --base are required (or use --self-test)")
    ok, report = review(args.workdir, args.base, args.docs_only)
    print("\n".join(report))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
