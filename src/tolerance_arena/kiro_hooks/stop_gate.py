# SPDX-License-Identifier: EUPL-1.2
"""Stop hook: a Kiro session may not end while the fast gate or a test floor is red.

`scripts/hook-stop-gate.sh` execs this module with the venv Python. The gate and the HEAD
lookup are injected into `run_stop_hook`, so the tests never run the real gate.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO

GATE_TIMEOUT_S = 150
MAX_BLOCKS = 2
REASON_TAIL_LINES = 40
REASON_MAX_CHARS = 2500
STATE_DIR = Path("runs") / ".hook-state"
ANONYMOUS_SESSION = "anonymous"
GATE_SCRIPT = "scripts/check-fast.sh"
FLOOR_PATTERN = re.compile(r"^MIN_TESTS=(\d+)[ \t]*$", re.MULTILINE)


@dataclass(frozen=True)
class GateRun:
    """One fast-gate run: its exit code, its combined output, and whether it timed out."""

    exit_code: int | None
    output: str
    timed_out: bool = False

    @property
    def ok(self) -> bool:
        return not self.timed_out and self.exit_code == 0


def state_path_for(session_id: str, state_dir: Path = STATE_DIR) -> Path:
    """The counter file for a session. Hashing keeps any session id inside ``state_dir``."""
    digest = hashlib.sha256(session_id.encode("utf-8")).hexdigest()
    return state_dir / digest


def session_from_stdin(text: str) -> str:
    """The session id Kiro sent, or one shared anonymous id for input that carries none."""
    try:
        payload: object = json.loads(text)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return ANONYMOUS_SESSION
    if not isinstance(payload, dict):
        return ANONYMOUS_SESSION
    session_id = payload.get("session_id")
    if not isinstance(session_id, str) or not session_id:
        return ANONYMOUS_SESSION
    return session_id


def read_count(path: Path) -> int:
    try:
        return int(path.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return 0


def write_count(path: Path, count: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(str(count), encoding="utf-8")


def floor_in(script_text: str) -> int | None:
    match = FLOOR_PATTERN.search(script_text)
    return int(match.group(1)) if match else None


def floor_problems(scripts: Mapping[str, str], head_text: Callable[[str], str | None]) -> list[str]:
    """One message per working-tree floor below its value at HEAD.

    A script that does not exist at HEAD, or has no floor there, has nothing to defend.
    """
    problems: list[str] = []
    for name in sorted(scripts):
        head_raw = head_text(name)
        if head_raw is None:
            continue
        head_floor = floor_in(head_raw)
        if head_floor is None:
            continue
        current = floor_in(scripts[name])
        if current is None:
            problems.append(f"scripts/{name}: MIN_TESTS is missing; HEAD has {head_floor}")
        elif current < head_floor:
            problems.append(
                f"scripts/{name}: MIN_TESTS lowered from {head_floor} at HEAD to {current}"
            )
    return problems


def gate_reason(run: GateRun) -> str:
    """The end of the gate output, or the timeout cause when there is none."""
    tail = "\n".join(run.output.splitlines()[-REASON_TAIL_LINES:])
    if run.timed_out:
        cause = f"{GATE_SCRIPT} timed out after {GATE_TIMEOUT_S} s"
        return f"{cause}\n{tail}"[:REASON_MAX_CHARS] if tail else cause
    if not tail:
        return f"{GATE_SCRIPT} exited {run.exit_code}"
    return tail[:REASON_MAX_CHARS]


def run_stop_hook(
    stdin_text: str,
    *,
    gate: Callable[[], GateRun],
    scripts: Mapping[str, str],
    head_text: Callable[[str], str | None],
    state_dir: Path,
    stdout: TextIO,
    stderr: TextIO,
) -> int:
    """Run both checks once and either block the stop or allow it. Always exits 0."""
    session_id = session_from_stdin(stdin_text)
    state_path = state_path_for(session_id, state_dir)
    blocks = read_count(state_path)

    run = gate()
    problems = [] if run.ok else [gate_reason(run)]
    problems.extend(floor_problems(scripts, head_text))

    if not problems:
        write_count(state_path, 0)
        return 0
    if blocks >= MAX_BLOCKS:
        print(
            f"stop gate: {GATE_SCRIPT} is still red after {MAX_BLOCKS} blocks; "
            "letting the session end",
            file=stderr,
        )
        return 0
    write_count(state_path, blocks + 1)
    print(json.dumps({"decision": "block", "reason": "\n".join(problems)}), file=stdout)
    return 0


def run_fast_gate(root: Path) -> GateRun:
    """Run `scripts/check-fast.sh` under the hook's hard timeout."""
    try:
        done = subprocess.run(
            ["bash", GATE_SCRIPT],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=GATE_TIMEOUT_S,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raw = exc.stdout
        if isinstance(raw, bytes):
            output = raw.decode("utf-8", "replace")
        else:
            output = raw or ""
        return GateRun(exit_code=None, output=output, timed_out=True)
    except OSError as exc:
        return GateRun(exit_code=None, output=f"could not run {GATE_SCRIPT}: {exc}")
    return GateRun(exit_code=done.returncode, output=f"{done.stdout}{done.stderr}")


def read_check_scripts(root: Path) -> dict[str, str]:
    return {
        path.name: path.read_text(encoding="utf-8")
        for path in sorted((root / "scripts").glob("check-*.sh"))
    }


def head_script_text(root: Path, name: str) -> str | None:
    """The HEAD version of a gate script, or None when it does not exist there."""
    done = subprocess.run(
        ["git", "-C", str(root), "show", f"HEAD:scripts/{name}"],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    return done.stdout if done.returncode == 0 else None


def main() -> int:
    root = Path(__file__).resolve().parents[3]
    return run_stop_hook(
        sys.stdin.read(),
        gate=lambda: run_fast_gate(root),
        scripts=read_check_scripts(root),
        head_text=lambda name: head_script_text(root, name),
        state_dir=root / STATE_DIR,
        stdout=sys.stdout,
        stderr=sys.stderr,
    )


if __name__ == "__main__":
    raise SystemExit(main())
