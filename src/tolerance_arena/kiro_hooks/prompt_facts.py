# SPDX-License-Identifier: EUPL-1.2
"""UserPromptSubmit facts: current Git state and the three gate floors.

The hook carries facts only, never an instruction. Any failure prints nothing and exits 0, because
blocking a prompt costs more than a missing fact. The wrapper is
``scripts/hook-prompt-facts.sh``.
"""

from __future__ import annotations

import re
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import TextIO

GIT_TIMEOUT_S = 0.4
FLOOR_PATTERN = re.compile(r"^MIN_TESTS=(\d+)[ \t]*$", re.MULTILINE)
SHORT_SHA = re.compile(r"[0-9a-f]{7}")
FLOOR_SCRIPTS = (
    ("fast", "check-fast.sh"),
    ("geometry", "check-geometry.sh"),
    ("agents", "check-agents.sh"),
)


def git_output(root: Path, *args: str) -> str | None:
    """One Git query, or None when Git fails, is absent or exceeds the hook's time budget."""
    try:
        done = subprocess.run(
            ["git", "-C", str(root), *args],
            capture_output=True,
            text=True,
            timeout=GIT_TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 else None


def _read_script(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _facts(
    root: Path,
    git: Callable[..., str | None],
    read_script: Callable[[Path], str],
) -> list[str]:
    sha = git(root, "rev-parse", "--short", "HEAD")
    if sha is None or SHORT_SHA.fullmatch(sha.strip()) is None:
        return []
    status = git(root, "status", "--porcelain=v2", "--branch", "--untracked-files=all")
    if status is None:
        return []
    branch: str | None = None
    dirty = 0
    for line in status.splitlines():
        if line.startswith("# branch.head "):
            branch = line.removeprefix("# branch.head ")
        elif line and not line.startswith("#"):
            dirty += 1
    if not branch:
        return []
    floors: list[str] = []
    for label, name in FLOOR_SCRIPTS:
        match = FLOOR_PATTERN.search(read_script(root / "scripts" / name))
        if match is None:
            return []
        floors.append(f"{label} {int(match.group(1))}")
    return [
        f"repo: {sha.strip()} on {branch}, {dirty} uncommitted files",
        f"floors: {', '.join(floors)}",
    ]


def collect_prompt_facts(
    root: Path,
    *,
    git: Callable[..., str | None] | None = None,
    read_script: Callable[[Path], str] | None = None,
) -> list[str]:
    """The two facts lines, or no lines at all on any failure."""
    try:
        return _facts(root, git or git_output, read_script or _read_script)
    except Exception:
        return []


def emit_prompt_facts(
    root: Path,
    *,
    git: Callable[..., str | None] | None = None,
    read_script: Callable[[Path], str] | None = None,
    stdout: TextIO | None = None,
) -> int:
    """Print facts when every one is available. Always exits 0 and never writes to stderr."""
    try:
        facts = collect_prompt_facts(root, git=git, read_script=read_script)
        if facts:
            print("\n".join(facts), file=sys.stdout if stdout is None else stdout)
    except Exception:
        pass
    return 0


def main() -> int:
    # The wrapper changes to the repository root first. Using cwd also lets a scratch copy report
    # its own Git state instead of the checkout that supplied the editable Python install.
    return emit_prompt_facts(Path.cwd())


if __name__ == "__main__":
    raise SystemExit(main())
