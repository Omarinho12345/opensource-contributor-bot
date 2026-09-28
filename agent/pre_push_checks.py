"""Pre-push gates: cheap local checks that mirror upstream CI gates.

Run inside the target repo clone, BEFORE pushing to the fork:

    python agent/pre_push_checks.py --workdir work/transformers --base upstream/main
    python agent/pre_push_checks.py --workdir work/autogpt --base upstream/dev --repo Significant-Gravitas/AutoGPT

Gates (any failure exits nonzero and blocks the push):
  1. destination — push must go to YOUR fork, never upstream: origin owner must
             differ from upstream owner, current branch must not track upstream,
             and you must not be sitting on main/master/dev.
  2. secrets — no credential files (.env, *.pem, *token*, *credentials*) and no
             token-shaped strings in the diff.
  3. base   — HEAD must descend from --base (catches branched-from-master drift
             that once dragged 66 unrelated files into a PR).
  4. diffstat — changed files vs --base must be <= --max-files (default 20).
  5. lint   — auto-detected linters (ruff / eslint / prettier) run on the
             changed files only. Detected-but-not-installed also fails, with
             the install command (a skipped lint is how CI surprises happen).

`--self-test` runs stdlib-only unit checks (no repo needed).
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from repo_policy import brief_block, get

MAX_FILES_DEFAULT = 20


def run(cmd: list[str], cwd: str) -> tuple[int, str]:
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=300)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def _short_ref(ref: str) -> str:
    return ref.split("/")[-1]


def _remote_owner(workdir: str, name: str) -> str | None:
    code, out = run(["git", "remote", "get-url", name], workdir)
    if code != 0:
        return None
    url = out.strip().removesuffix(".git")
    # git@github.com:OWNER/repo  |  https://github.com/OWNER/repo
    path = url.split(":", 1)[-1] if "@" in url else url.split("//", 1)[-1]
    parts = [p for p in path.split("/") if p]
    if len(parts) >= 2:
        return parts[-2]
    return None


def destination_ok(workdir: str) -> tuple[bool, str]:
    """The push must land on the fork, never on upstream."""
    code, out = run(["git", "rev-parse", "--abbrev-ref", "HEAD"], workdir)
    branch = out.strip() if code == 0 else ""
    if branch in ("main", "master", "dev"):
        return False, (
            f"on protected branch {branch!r} — work on a fix/feat branch."
        )
    origin = _remote_owner(workdir, "origin")
    upstream = _remote_owner(workdir, "upstream")
    if origin and upstream and origin.lower() == upstream.lower():
        return False, (
            f"origin and upstream both point at {origin!r} — "
            "origin must be YOUR fork."
        )
    code, out = run(
        ["git", "config", "--get", f"branch.{branch}.remote"], workdir)
    if code == 0 and out.strip() == "upstream":
        return False, (
            f"branch {branch!r} tracks upstream — re-track it to origin, "
            "never push to upstream."
        )
    if origin is None:
        return False, "no origin remote found."
    return True, f"push target ok (branch {branch!r}, origin {origin!r})."


SECRET_PATHS = (".env", ".pem", "token", "credential", "secret")
SECRET_PATTERNS = (
    "ghp_", "gho_", "github_pat_", "xoxb-", "xoxp-", "xoxa-",
    "sk-ant-", "AKIA", "BEGIN RSA PRIVATE KEY", "BEGIN OPENSSH PRIVATE KEY",
    "BEGIN PRIVATE KEY",
)


def secrets_ok(workdir: str, base: str) -> tuple[bool, str]:
    try:
        files = changed_files(workdir, base)
    except SystemExit as e:
        return False, str(e)
    bad_paths = [f for f in files
                 if any(s in f.lower() for s in SECRET_PATHS)]
    if bad_paths:
        return False, f"credential-looking files in diff: {bad_paths} — remove them."
    code, out = run(["git", "diff", base, "--"], workdir)
    if code != 0:
        return False, f"git diff failed: {out.strip()}"
    hits = sorted({p for p in SECRET_PATTERNS if p in out})
    if hits:
        return False, (
            f"token-shaped strings in diff ({hits}) — "
            "rotate the secret, purge it from the branch."
        )
    return True, "no secrets in changed paths or diff."


def base_ok(workdir: str, base: str) -> tuple[bool, str]:
    """HEAD must contain the base tip (i.e. branch started from base)."""
    code, out = run(["git", "merge-base", "--is-ancestor", base, "HEAD"], workdir)
    if code != 0:
        return False, f"HEAD does not descend from {base} — rebase onto {base} first."
    code, _ = run(["git", "rev-parse", "--verify", base], workdir)
    if code != 0:
        return False, f"base ref {base!r} not found — did you fetch it?"
    return True, f"HEAD descends from {base}."


def changed_files(workdir: str, base: str) -> list[str]:
    # Two-dot diff against the WORKING TREE (not base...HEAD): gates run before
    # the worker commits, so uncommitted work must be included.
    code, out = run(["git", "diff", "--name-only", base, "--"], workdir)
    if code != 0:
        raise SystemExit(f"git diff failed: {out.strip()}")
    return [l for l in out.splitlines() if l.strip()]


def untracked_py_files(workdir: str) -> list[str]:
    code, out = run(["git", "status", "--porcelain",
                     "--untracked-files=all", "--", "*.py"], workdir)
    if code != 0:
        return []
    return [l[3:] for l in out.splitlines()
            if l.startswith("?? ") and l[3:].strip()]


def diffstat_ok(workdir: str, base: str, max_files: int) -> tuple[bool, str]:
    try:
        files = changed_files(workdir, base)
    except SystemExit as e:
        return False, str(e)
    if len(files) > max_files:
        shown = "\n  ".join(files[:15])
        return False, (
            f"{len(files)} files changed vs {base} (max {max_files}) — "
            f"wrong base branch? First files:\n  {shown}"
        )
    return True, f"{len(files)} file(s) changed vs {base}."


def detect_linters(workdir: str) -> list[str]:
    """Linter names with matching repo config. Order = run order."""
    found = []

    def exists(*names: str) -> bool:
        return any(os.path.exists(os.path.join(workdir, n)) for n in names)

    def pyproject_has(section: str) -> bool:
        p = os.path.join(workdir, "pyproject.toml")
        if not os.path.exists(p):
            return False
        try:
            with open(p, encoding="utf-8", errors="replace") as f:
                return section in f.read()
        except OSError:
            return False

    if exists("ruff.toml", ".ruff.toml", "ruff.cfg") or pyproject_has("[tool.ruff]"):
        found.append("ruff")
    if exists("eslint.config.js", "eslint.config.mjs", "eslint.config.cjs",
              ".eslintrc", ".eslintrc.js", ".eslintrc.json", ".eslintrc.yml"):
        found.append("eslint")
    if (exists(".prettierrc", ".prettierrc.js", ".prettierrc.json",
               ".prettierrc.yml", "prettier.config.js")
            or pyproject_has('"prettier"') or pyproject_has("[tool.prettier]")):
        found.append("prettier")
    return found


def lint_ok(workdir: str, files: list[str]) -> tuple[bool, str]:
    linters = detect_linters(workdir)
    if not linters:
        return True, "no supported linter config detected (ruff/eslint/prettier)."
    py_files = [f for f in files if f.endswith(".py")]
    js_files = [f for f in files
                if f.endswith((".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"))]
    problems: list[str] = []
    ran: list[str] = []
    if "ruff" in linters and py_files:
        for args in (["check"], ["format", "--check"]):
            code, out = run([sys.executable, "-m", "ruff", *args, *py_files], workdir)
            if "No module named ruff" in out:
                return False, "ruff config found but ruff not installed: pip install ruff"
            if code != 0:
                problems.append(f"ruff {' '.join(args)}:\n{out.strip()}")
            else:
                ran.append(f"ruff {' '.join(args)}")
    if "eslint" in linters and js_files:
        code, out = run(["npx", "--no-install", "eslint", *js_files], workdir)
        if code != 0:
            if "could not determine executable" in out.lower():
                return False, "eslint config found but eslint not installed: npm i -D eslint"
            problems.append(f"eslint:\n{out.strip()}")
        else:
            ran.append("eslint")
    if "prettier" in linters and js_files:
        code, out = run(["npx", "--no-install", "prettier", "--check", *js_files], workdir)
        if code != 0:
            if "could not determine executable" in out.lower():
                return False, "prettier config found but prettier not installed"
            problems.append(f"prettier --check:\n{out.strip()}")
        else:
            ran.append("prettier --check")
    if problems:
        return False, "\n".join(problems)
    detail = ", ".join(ran) if ran else "no changed files for detected linters"
    return True, f"lint clean ({detail})."


def check_all(workdir: str, base: str, max_files: int) -> tuple[bool, list[str]]:
    ok_overall = True
    report: list[str] = []
    for name, (ok, msg) in (
        ("destination", destination_ok(workdir)),
        ("secrets", secrets_ok(workdir, base)),
        ("base", base_ok(workdir, base)),
        ("diffstat", diffstat_ok(workdir, base, max_files)),
    ):
        report.append(f"[{'PASS' if ok else 'FAIL'}] {name}: {msg}")
        ok_overall = ok_overall and ok
    try:
        files = changed_files(workdir, base) if ok_overall else []
    except SystemExit:
        files = []
    if ok_overall:
        ok, msg = lint_ok(workdir, files)
        report.append(f"[{'PASS' if ok else 'FAIL'}] lint: {msg}")
        ok_overall = ok_overall and ok
    untracked = untracked_py_files(workdir)
    if untracked:
        report.append(f"[warn] untracked .py files (not in diff — "
                      f"did you forget git add?): {untracked[:10]}")
    return ok_overall, report


def self_test() -> int:
    """Stdlib-only checks for the pure helpers (detection + diffstat)."""
    failures = []

    def check(name: str, cond: bool):
        print(f"[{'PASS' if cond else 'FAIL'}] {name}")
        if not cond:
            failures.append(name)

    with tempfile.TemporaryDirectory() as d:
        check("no linters in empty dir", detect_linters(d) == [])
        open(os.path.join(d, "ruff.toml"), "w").close()
        check("ruff detected via ruff.toml", detect_linters(d) == ["ruff"])
        os.remove(os.path.join(d, "ruff.toml"))
        open(os.path.join(d, "pyproject.toml"), "w").write("[tool.ruff]\n")
        check("ruff detected via pyproject", detect_linters(d) == ["ruff"])
        open(os.path.join(d, "eslint.config.js"), "w").close()
        check("ruff+eslint detected",
              detect_linters(d) == ["ruff", "eslint"])

    with tempfile.TemporaryDirectory() as d:
        run(["git", "init", "-q"], d)
        run(["git", "config", "user.email", "t@t"], d)
        run(["git", "config", "user.name", "t"], d)
        open(os.path.join(d, "a.txt"), "w").write("x")
        run(["git", "add", "."], d)
        run(["git", "commit", "-qm", "init"], d)
        run(["git", "branch", "-M", "main"], d)
        open(os.path.join(d, "b.txt"), "w").write("y")
        run(["git", "add", "."], d)
        run(["git", "commit", "-qm", "two"], d)
        check("base_ok on own branch", base_ok(d, "main")[0])
        check("short ref strips remote",
              _short_ref("upstream/dev") == "dev")
        ok, _ = diffstat_ok(d, "main~1", 20)
        check("diffstat small change passes", ok)
        ok, _ = diffstat_ok(d, "main~1", 0)
        check("diffstat max-files=0 fails on change", not ok)
        run(["git", "remote", "add", "origin",
             "https://github.com/me/repo.git"], d)
        run(["git", "remote", "add", "upstream",
             "https://github.com/other/repo.git"], d)
        run(["git", "checkout", "-qb", "fix/x"], d)
        check("destination ok on fork-like remotes",
              destination_ok(d)[0])
        run(["git", "checkout", "-q", "main"], d)
        check("destination refuses protected branch",
              not destination_ok(d)[0])
        open(os.path.join(d, ".env"), "w").write("GITHUB_TOKEN=x")
        run(["git", "add", "."], d)
        run(["git", "commit", "-qm", "three"], d)
        ok, msg = secrets_ok(d, "main~1")
        check("secrets gate catches .env", not ok and ".env" in msg)

    print(f"{len(failures)} failure(s).")
    return 1 if failures else 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workdir", required=False)
    ap.add_argument("--base", default=None,
                    help="base ref, e.g. upstream/main")
    ap.add_argument("--max-files", type=int, default=MAX_FILES_DEFAULT)
    ap.add_argument("--repo", default=None,
                    help="owner/repo: cross-check --base against repo policy")
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()

    if args.self_test:
        return self_test()
    if not args.workdir or not args.base:
        ap.error("--workdir and --base are required (or use --self-test)")

    if args.repo:
        policy = get(args.repo)
        want = policy.get("base_branch")
        if want and want != "unknown" and _short_ref(args.base) != want:
            print(f"[FAIL] base: --base {args.base!r} disagrees with repo policy "
                  f"(base_branch={want!r}). Refusing.")
            return 1
        print(f"[INFO] repo policy for {args.repo}:\n{brief_block(args.repo)}")

    ok, report = check_all(args.workdir, args.base, args.max_files)
    print("\n".join(report))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
