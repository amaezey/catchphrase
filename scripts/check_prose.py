#!/usr/bin/env python3
"""Vale's prose rules on what a commit adds to the Markdown files.

Vale reads the repository's .vale.ini, which also names any folder it leaves alone. An error stops the
commit only where it falls on a line the commit adds or changes. So a new file is checked whole, and the
errors an old file already has never stop a small correction to it. Warnings on those lines are counted
but do not stop the commit.

    python3 scripts/check_prose.py --staged          the Markdown files staged for commit (.githooks/pre-commit)
    python3 scripts/check_prose.py FILE [FILE ...]   each file whole
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True, text=True).stdout


def added_lines(diff: str) -> set[int]:
    """The line numbers, in the new file, that a diff with no context lines adds or changes."""
    lines: set[int] = set()
    for line in diff.splitlines():
        hunk = HUNK.match(line)
        if hunk:
            start, count = int(hunk.group(1)), int(hunk.group(2) or "1")
            lines.update(range(start, start + count))
    return lines


def find_vale() -> str:
    """Vale on PATH, or where Homebrew installs it (a hook started by an app can get a short PATH)."""
    for candidate in (shutil.which("vale"), "/opt/homebrew/bin/vale", "/usr/local/bin/vale"):
        if candidate and os.access(candidate, os.X_OK):
            return candidate
    sys.exit("check_prose: Vale is not installed, so the prose rules cannot run (brew install vale).")


def vale(paths: list[str]) -> dict[str, list[dict]]:
    """Vale's alerts for each path under the repository's .vale.ini, fetching its styles once if missing."""
    if not paths:
        return {}
    exe = find_vale()
    command = [exe, f"--config={ROOT / '.vale.ini'}", "--output=JSON", "--no-exit", *paths]
    run = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=False)
    if run.returncode != 0:
        subprocess.run([exe, "sync"], cwd=ROOT, capture_output=True, check=False)
        run = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=False)
    if run.returncode != 0:
        sys.exit(f"check_prose: Vale did not run.\n{run.stderr or run.stdout}")
    found = json.loads(run.stdout or "{}")
    return {os.path.normpath(path): alerts for path, alerts in found.items()}


def main(argv: list[str]) -> int:
    staged = argv == ["--staged"]
    if staged:
        listing = git("diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z", "--", "*.md")
        names = [p for p in listing.split("\0") if p]
        unstaged = [p for p in names if git("diff", "--name-only", "--", p).strip()]
        if unstaged:
            print("check_prose: these files have unstaged changes. Stage or stash them, so Vale reads what is committed:", file=sys.stderr)
            print("\n".join(unstaged), file=sys.stderr)
            return 1
        scope: dict[str, set[int] | None] = {
            p: added_lines(git("diff", "--cached", "-U0", "--no-color", "--no-ext-diff", "--", p)) for p in names
        }
    elif argv and not argv[0].startswith("-"):
        scope = dict.fromkeys(os.path.relpath(os.path.abspath(p), ROOT) for p in argv)
    else:
        print(__doc__, file=sys.stderr)
        return 2
    found = vale(list(scope))
    errors: list[str] = []
    warnings = 0
    for path, lines in scope.items():
        for alert in found.get(os.path.normpath(path), []):
            if lines is not None and alert["Line"] not in lines:
                continue
            if alert["Severity"] == "error":
                errors.append(f"{path}:{alert['Line']}  {alert['Check']}  {alert['Message']}")
            else:
                warnings += 1
    where = "on the lines this commit adds or changes" if staged else "in these files"
    if errors:
        print("\n".join(errors), file=sys.stderr)
        print(f"check_prose: {len(errors)} Vale error(s) {where}. Rewrite those lines; the rules are in .vale.ini.", file=sys.stderr)
    if warnings:
        print(f"check_prose: {warnings} Vale warning(s) {where}, which do not block. `vale FILE` lists them.", file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
