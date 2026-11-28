# SPDX-License-Identifier: EUPL-1.2
"""Remove each guard once and confirm that a test fails.

Works on a copy of the tree, never on the checkout. For every mutant it asserts that the edit
matched exactly once, writes it, reads it back, clears bytecode, runs the whole suite under a time
and address-space cap, then restores the pristine bytes and compares hashes. A capped run is its own
outcome and never counts as a kill. The control run must pass before the batch and after it.

    .venv/bin/python scripts/mutation_check.py --workdir <empty scratch dir>
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import resource
import shutil
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ADDRESS_SPACE_BYTES = 10 << 30
RUN_TIMEOUT_S = 300


@dataclass(frozen=True)
class Mutant:
    name: str
    path: str
    old: str
    new: str
    note: str


MUTANTS = [
    # verify.py: the verdict rules and the fail-closed paths
    Mutant(
        "V01",
        "src/tolerance_arena/verify.py",
        '"requirement_verdict": "indeterminate",',
        '"requirement_verdict": "satisfied",',
        "failed query reports satisfied",
    ),
    Mutant(
        "V02",
        "src/tolerance_arena/verify.py",
        '"minimum_distance_mm": None,',
        '"minimum_distance_mm": reference,',
        "failed query borrows the oracle value",
    ),
    Mutant(
        "V03",
        "src/tolerance_arena/verify.py",
        "if distance_mm <= MINIMUM_CLEARANCE_MM + AMBIGUITY_BAND_MM:",
        "if distance_mm < MINIMUM_CLEARANCE_MM + AMBIGUITY_BAND_MM:",
        "upper band edge open",
    ),
    Mutant(
        "V04",
        "src/tolerance_arena/verify.py",
        "if distance_mm < MINIMUM_CLEARANCE_MM - AMBIGUITY_BAND_MM:",
        "if distance_mm <= MINIMUM_CLEARANCE_MM - AMBIGUITY_BAND_MM:",
        "lower band edge closed",
    ),
    Mutant(
        "V05",
        "src/tolerance_arena/verify.py",
        "if not agrees:",
        "if False:",
        "classify ignores kernel/oracle mismatch",
    ),
    Mutant(
        "V06",
        "src/tolerance_arena/verify.py",
        "agrees = difference <= ORACLE_TOLERANCE_MM",
        "agrees = True",
        "evaluate never compares with the oracle",
    ),
    Mutant(
        "V07",
        "src/tolerance_arena/verify.py",
        "and not measurement.inner_solution",
        "and True",
        "inclusion evidence ignored",
    ),
    Mutant(
        "V08",
        "src/tolerance_arena/verify.py",
        'if "violated" in verdict_list:',
        'if "violated" in verdict_list and "indeterminate" not in verdict_list:',
        "indeterminate hides a violation",
    ),
    Mutant(
        "V09",
        "src/tolerance_arena/verify.py",
        "if not angles or not offsets:",
        "if False:",
        "empty grid accepted",
    ),
    Mutant(
        "V10",
        "src/tolerance_arena/verify.py",
        "Field(strict=True, ge=ANGLE_RANGE_DEG[0]",
        "Field(ge=ANGLE_RANGE_DEG[0]",
        "angle coerced, booleans and strings pass",
    ),
    Mutant(
        "V11",
        "src/tolerance_arena/verify.py",
        "Field(strict=True, ge=OFFSET_RANGE_MM[0]",
        "Field(ge=OFFSET_RANGE_MM[0]",
        "offset coerced, booleans and strings pass",
    ),
    Mutant(
        "V12",
        "src/tolerance_arena/verify.py",
        'if relation == "separated":',
        "if True:",
        "unknown relation can be satisfied",
    ),
    Mutant(
        "V13",
        "src/tolerance_arena/verify.py",
        'if relation != "separated":',
        "if False:",
        "violated drops relation_unclassified",
    ),
    Mutant(
        "V14",
        "src/tolerance_arena/verify.py",
        "except FixtureError as exc:",
        "except ZeroDivisionError as exc:",
        "fixture failure escapes as an exception",
    ),
    Mutant(
        "V15",
        "src/tolerance_arena/verify.py",
        'if not set(verdict_list) <= {"satisfied", "violated", "indeterminate"}:',
        "if False:",
        "unknown verdict accepted",
    ),
    Mutant(
        "V16",
        "src/tolerance_arena/verify.py",
        "min(distances) if distances else None",
        "max(distances) if distances else None",
        "sweep reports the largest gap",
    ),
    Mutant(
        "V17",
        "src/tolerance_arena/verify.py",
        "if not verdict_list:",
        "if False:",
        "empty campaign passes vacuously",
    ),
    # native.py: the kernel adapter
    Mutant(
        "N01",
        "src/tolerance_arena/native.py",
        "if performed is False or not done:",
        "if False:",
        "IsDone not checked",
    ),
    Mutant(
        "N02",
        "src/tolerance_arena/native.py",
        "if count < 1:",
        "if False:",
        "NbSolution not checked",
    ),
    Mutant(
        "N03",
        "src/tolerance_arena/native.py",
        "if not math.isfinite(value):",
        "if False:",
        "non-finite distance accepted",
    ),
    Mutant(
        "N04",
        "src/tolerance_arena/native.py",
        "if value < 0.0:",
        "if False:",
        "negative distance accepted",
    ),
    Mutant(
        "N05",
        "src/tolerance_arena/native.py",
        "if shape is None or not shape:",
        "if False:",
        "empty shape accepted",
    ),
    Mutant(
        "N06",
        "src/tolerance_arena/native.py",
        "Extrema_ExtFlag.Extrema_ExtFlag_MIN",
        "Extrema_ExtFlag.Extrema_ExtFlag_MAX",
        "kernel asked for the maximum distance",
    ),
    Mutant(
        "N07",
        "src/tolerance_arena/native.py",
        "inner = bool(kernel.InnerSolution()) if done and count >= 1 else False",
        "inner = False",
        "inclusion flag never read",
    ),
    # fixture.py: the solids are what the spec says
    Mutant(
        "F01",
        "src/tolerance_arena/fixture.py",
        "if not solid.is_valid:",
        "if False:",
        "invalid solid accepted",
    ),
    Mutant(
        "F02",
        "src/tolerance_arena/fixture.py",
        "if not abs(solid.volume - expected_volume) <= VOLUME_RELATIVE_TOLERANCE"
        " * expected_volume:",
        "if False:",
        "volume not checked",
    ),
    Mutant(
        "F03",
        "src/tolerance_arena/fixture.py",
        "if not abs(got - want) <= tol:",
        "if False:",
        "axial interval, width and centre not checked",
    ),
    # oracle.py: the independent formula refuses bad input
    Mutant(
        "O01",
        "src/tolerance_arena/oracle.py",
        "if any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in values):",
        "if False:",
        "oracle accepts booleans and strings",
    ),
    Mutant(
        "O02",
        "src/tolerance_arena/oracle.py",
        "if not all(math.isfinite(v) for v in values):",
        "if False:",
        "oracle accepts non-finite values",
    ),
    Mutant(
        "O03",
        "src/tolerance_arena/oracle.py",
        "<= ANGLE_RANGE_DEG[1]:",
        "< ANGLE_RANGE_DEG[1]:",
        "oracle rejects the 90 degree corner",
    ),
    # cli.py: exit codes and what is printed
    Mutant(
        "C01",
        "src/tolerance_arena/cli.py",
        "_EXIT_CODES.get(outcome, FAIL_CLOSED)",
        "_EXIT_CODES.get(outcome, 0)",
        "unknown outcome exits 0",
    ),
    Mutant(
        "C02", "src/tolerance_arena/cli.py", '"violated": 1,', '"violated": 0,', "violated exits 0"
    ),
    Mutant(
        "C03",
        "src/tolerance_arena/cli.py",
        "file=sys.stderr)\n        return FAIL_CLOSED\n\n\nif",
        "file=sys.stderr)\n        return 1\n\n\nif",
        "unexpected error exits 1",
    ),
    Mutant(
        "C04",
        "src/tolerance_arena/cli.py",
        "if not _DECIMAL.fullmatch(text):",
        "if False:",
        "numbers parsed by float(): underscores and spaces pass",
    ),
    Mutant(
        "C05",
        "src/tolerance_arena/cli.py",
        "return exc.code if isinstance(exc.code, int) else FAIL_CLOSED",
        "return 0",
        "usage errors exit 0",
    ),
    Mutant(
        "C06",
        "src/tolerance_arena/cli.py",
        '| {"environment": v.environment(), "scope_statement": VERIFY_SCOPE}',
        '| {"environment": v.environment()}',
        "verify JSON drops the scope statement",
    ),
    Mutant(
        "C07",
        "src/tolerance_arena/cli.py",
        "return exit_code_for(swept.campaign_conclusion)",
        "return 0",
        "sweep always exits 0",
    ),
    Mutant(
        "C08",
        "src/tolerance_arena/cli.py",
        "return exit_code_for(result.requirement_verdict)",
        "return 0",
        "verify always exits 0",
    ),
    Mutant(
        "W01",
        "src/tolerance_arena/worker.py",
        "child_end.close()",
        "pass",
        "parent keeps the child's pipe end, so a dead child never reads as EOF",
    ),
    Mutant(
        "W02",
        "src/tolerance_arena/worker.py",
        "if isinstance(reply_id, bool) or reply_id != request_id:",
        "if False:",
        "reply id not checked",
    ),
    Mutant(
        "W03",
        "src/tolerance_arena/worker.py",
        "if not _is_finite_number(distance) or distance < 0:  # type: ignore[operator]",
        "if False:  # type: ignore[operator]",
        "any distance accepted",
    ),
    Mutant(
        "W04",
        "src/tolerance_arena/worker.py",
        "or distance < 0:  # type: ignore[operator]",
        ":  # type: ignore[operator]",
        "negative distance accepted",
    ),
    Mutant(
        "W05",
        "src/tolerance_arena/worker.py",
        "process.terminate()",
        "pass",
        "reap never sends SIGTERM",
    ),
    Mutant(
        "W06",
        "src/tolerance_arena/worker.py",
        "process.kill()",
        "pass",
        "reap never sends SIGKILL",
    ),
    Mutant(
        "W07",
        "src/tolerance_arena/worker.py",
        "process.join(limits.terminate_grace_s)",
        "pass",
        "reap does not wait for the terminate grace",
    ),
    Mutant(
        "W08",
        "src/tolerance_arena/worker.py",
        "process.join(limits.kill_wait_s)",
        "pass",
        "reap does not wait after SIGKILL",
    ),
    Mutant(
        "W09",
        "src/tolerance_arena/worker.py",
        'if process.is_alive():\n        pid = getattr(process, "pid", None)',
        'if False:\n        pid = getattr(process, "pid", None)',
        "a process that survives SIGKILL is not reported",
    ),
    Mutant(
        "W10",
        "src/tolerance_arena/worker.py",
        "kind, raw = self._receive(self.limits.deadline_s)",
        "kind, raw = self._receive(3600.0)",
        "query deadline replaced by an hour",
    ),
    Mutant(
        "W11",
        "src/tolerance_arena/worker.py",
        "if self._process is not None and not self._process.is_alive():",
        "if False:",
        "a worker that died while idle is not noticed",
    ),
    Mutant(
        "W12",
        "src/tolerance_arena/worker.py",
        'if exc.reason_code == "worker_protocol_error":',
        "if False:",
        "a worker that lied is kept",
    ),
    Mutant(
        "W13",
        "src/tolerance_arena/worker.py",
        "self._lock = threading.Lock()",
        'self._lock = type("L", (), {"__enter__": lambda s: 0, "__exit__": lambda s, *a: 0})()',
        "no lock around a query",
    ),
    Mutant(
        "W14",
        "src/tolerance_arena/worker.py",
        "if self._quarantined:",
        "if False:",
        "a quarantined slot is reused",
    ),
    Mutant(
        "W15",
        "src/tolerance_arena/worker.py",
        "self._quarantined = True",
        "self._quarantined = False",
        "a failed reap does not quarantine",
    ),
    Mutant(
        "W16",
        "src/tolerance_arena/worker.py",
        'raise NativeQueryError("worker_closed", "the worker was closed")',
        "pass",
        "a closed worker still answers",
    ),
    Mutant(
        "W17",
        "src/tolerance_arena/worker.py",
        'return "oversized", b""',
        'return "closed", b""',
        "an oversized reply reads as a crash",
    ),
    Mutant(
        "W18",
        "src/tolerance_arena/worker.py",
        "except (EOFError, ConnectionError):",
        "except EOFError:",
        "a connection reset reads as an oversized reply",
    ),
    Mutant(
        "W19",
        "src/tolerance_arena/worker.py",
        '_REASON_CODE = re.compile(r"[a-z][a-z0-9_]{0,63}")',
        '_REASON_CODE = re.compile(r".*", re.S)',
        "free text accepted as a reason code",
    ),
    Mutant(
        "W20",
        "src/tolerance_arena/worker.py",
        "detail = detail[:MAX_DETAIL_CHARS]",
        "detail = detail",
        "error detail not truncated",
    ),
    Mutant(
        "W21",
        "src/tolerance_arena/worker.py",
        "if len(raw) > max_bytes:",
        "if False:",
        "message size limit not enforced",
    ),
    Mutant(
        "W22",
        "src/tolerance_arena/worker.py",
        'message = json.loads(raw.decode("utf-8"), parse_constant=_reject_constant)',
        'message = json.loads(raw.decode("utf-8"))',
        "NaN and Infinity accepted on the wire",
    ),
    Mutant(
        "W23",
        "src/tolerance_arena/worker.py",
        'multiprocessing.get_context("spawn")',
        'multiprocessing.get_context("fork")',
        "worker forked instead of spawned",
    ),
    Mutant(
        "W24",
        "src/tolerance_arena/worker.py",
        'if kind != "message":',
        "if False:",
        "start-up failure not classified",
    ),
    Mutant(
        "W25",
        "src/tolerance_arena/worker.py",
        'if ready.get("type") != "ready":',
        "if False:",
        "first message not required to be ready",
    ),
    Mutant(
        "W26",
        "src/tolerance_arena/worker.py",
        'if request.get("type") == "shutdown":',
        "if False:",
        "child ignores the shutdown message",
    ),
    Mutant(
        "W27",
        "src/tolerance_arena/worker.py",
        'request_id = request.get("id")',
        "request_id = None",
        "child never echoes the request id",
    ),
    Mutant(
        "W28",
        "src/tolerance_arena/worker.py",
        'self._conn.send_bytes(encode_message({"type": "shutdown"}))',
        "pass",
        "close sends no shutdown message",
    ),
    Mutant(
        "W29",
        "src/tolerance_arena/worker.py",
        "self._process.join(self.limits.terminate_grace_s)",
        "pass",
        "close does not wait for a clean exit",
    ),
    Mutant(
        "W30",
        "src/tolerance_arena/worker.py",
        "except OSError as exc:\n                code = self._discard()",
        "except ZeroDivisionError as exc:\n                code = self._discard()",
        "a failed send is not handled",
    ),
    Mutant(
        "W31",
        "src/tolerance_arena/worker.py",
        "except (TypeError, ValueError) as exc:",
        "except ZeroDivisionError as exc:",
        "a reply that cannot be encoded kills the child",
    ),
    Mutant(
        "W32",
        "src/tolerance_arena/worker.py",
        "except Exception as exc:  # noqa: BLE001 - reported to the parent, never swallowed",
        "except ZeroDivisionError as exc:  # noqa: BLE001",
        "a handler exception kills the child",
    ),
    Mutant(
        "W33",
        "src/tolerance_arena/worker.py",
        "except FixtureError as exc:\n        return",
        "except ZeroDivisionError as exc:\n        return",
        "child does not turn a fixture error into a reply",
    ),
    Mutant(
        "W34",
        "src/tolerance_arena/worker.py",
        "or value <= 0",
        "or False",
        "a zero limit accepted",
    ),
    Mutant(
        "W35",
        "src/tolerance_arena/worker.py",
        "or not math.isfinite(value)",
        "or False",
        "a non-finite limit accepted",
    ),
    Mutant(
        "W36",
        "src/tolerance_arena/worker.py",
        "if isinstance(size, bool) or not isinstance(size, int) or size < 1024:",
        "if False:",
        "message size limit not validated",
    ),
    Mutant(
        "N07",
        "src/tolerance_arena/native.py",
        "if not _is_valid(label, shape):",
        "if False:",
        "invalid shape accepted",
    ),
    Mutant(
        "N08",
        "src/tolerance_arena/native.py",
        'raise NativeQueryError("kernel_exception", detail) from exc',
        'raise NativeQueryError("invalid_shape", detail) from exc',
        "a failing validity check reads as an invalid shape",
    ),
]


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def cap_resources() -> None:
    resource.setrlimit(resource.RLIMIT_AS, (ADDRESS_SPACE_BYTES, ADDRESS_SPACE_BYTES))


def run_suite(tree: Path) -> tuple[str, str, list[str], int | None]:
    """Run the whole suite in ``tree``. Returns (outcome, summary, failing tests, passed count)."""
    for cache in tree.rglob("__pycache__"):
        shutil.rmtree(cache, ignore_errors=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env.pop("PYTHONPATH", None)
    cmd = [
        ROOT / ".venv/bin/python",
        "-m",
        "pytest",
        "-q",
        "-p",
        "no:cacheprovider",
        "--maxfail=4",
        "-rf",
        "tests",
    ]
    proc = subprocess.Popen(
        [str(c) for c in cmd],
        cwd=tree,
        env=env,
        text=True,
        start_new_session=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        preexec_fn=cap_resources,
    )
    try:
        out, _ = proc.communicate(timeout=RUN_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.communicate()
        return "CAPPED", f"no result in {RUN_TIMEOUT_S}s", [], None
    failing = re.findall(r"^FAILED (\S+)", out, flags=re.M)
    passed = re.search(r"(\d+) passed", out)
    count = int(passed.group(1)) if passed else None
    if "MemoryError" in out and proc.returncode != 0 and not failing:
        return "CAPPED", "MemoryError under the address-space cap", [], count
    if proc.returncode == 0:
        return "PASS", f"{count} passed", [], count
    if failing:
        return "RED", f"rc={proc.returncode}", failing, count
    return "BROKEN", f"rc={proc.returncode}: " + out.strip().splitlines()[-1][:120], [], count


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "mutation check").splitlines()[0])
    parser.add_argument("--workdir", type=Path, required=True, help="empty scratch directory")
    parser.add_argument("--only", help="run only the mutants whose name matches this regex")
    args = parser.parse_args()
    work = args.workdir.resolve()
    if work.exists() and any(work.iterdir()):
        print(f"!! {work} is not empty", file=sys.stderr)
        return 2
    work.mkdir(parents=True, exist_ok=True)
    tree = work / "tree"
    shutil.copytree(
        ROOT,
        tree,
        ignore=shutil.ignore_patterns(".venv", ".git", "__pycache__", "runs", ".ruff_cache"),
    )

    # The contract tests ask git about the tree, so the copy needs a repository of its own.
    git_env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    subprocess.run(["git", "init", "-q", str(tree)], env=git_env, check=True)
    if not (tree / ".git").is_dir():
        print(f"!! no repository created in {tree}", file=sys.stderr)
        return 2

    state, summary, failing, baseline = run_suite(tree)
    print(f"control before: {state} ({summary})", flush=True)
    if state != "PASS" or not baseline:
        print("!! the pristine copy does not pass: no mutant result would mean anything")
        for name in failing:
            print(f"   failing: {name}")
        return 2

    rows: list[tuple[str, str, str, str]] = []
    chosen = [m for m in MUTANTS if not args.only or re.search(args.only, m.name)]
    if not chosen:
        print(f"!! --only {args.only!r} selects no mutant", file=sys.stderr)
        return 2
    for mutant in chosen:
        target = tree / mutant.path
        pristine = target.read_bytes()
        pristine_hash = sha(pristine)
        text = pristine.decode()
        if text.count(mutant.old) != 1:
            rows.append(
                (mutant.name, "INVALID", mutant.note, f"pattern matched {text.count(mutant.old)}x")
            )
            continue
        target.write_text(text.replace(mutant.old, mutant.new))
        landed = target.read_text()
        if mutant.new not in landed or landed == text:
            target.write_bytes(pristine)
            rows.append((mutant.name, "INVALID", mutant.note, "edit did not land"))
            continue
        time.sleep(2)  # an equal-size edit inside one second would reuse stale bytecode
        state, summary, failing, _ = run_suite(tree)
        target.write_bytes(pristine)
        if sha(target.read_bytes()) != pristine_hash:
            print(f"!! restore of {mutant.path} failed", file=sys.stderr)
            return 2
        status = {"RED": "KILLED", "PASS": "SURVIVED"}.get(state, state)
        detail = ", ".join(failing[:2]) if failing else summary
        rows.append((mutant.name, status, mutant.note, detail))
        print(f"{mutant.name} {status:9} {mutant.note} :: {detail[:150]}", flush=True)

    state, summary, _, after = run_suite(tree)
    print(f"control after: {state} ({summary})", flush=True)

    tally = {
        s: sum(1 for r in rows if r[1] == s)
        for s in ("KILLED", "SURVIVED", "CAPPED", "INVALID", "BROKEN")
    }
    print(f"mutants: {len(rows)}  " + "  ".join(f"{k}={v}" for k, v in tally.items()))
    for name, status, note, detail in rows:
        if status != "KILLED":
            print(f"  {status}: {name} {note} :: {detail}")
    clean = state == "PASS" and after == baseline and len(rows) == tally["KILLED"]
    print("RESULT:", "every mutant killed, controls clean" if clean else "NOT CLEAN")
    return 0 if clean else 1


if __name__ == "__main__":
    sys.exit(main())
