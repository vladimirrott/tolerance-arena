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
    for mutant in MUTANTS:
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
