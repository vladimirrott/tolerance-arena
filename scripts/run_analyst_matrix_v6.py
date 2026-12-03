# SPDX-License-Identifier: EUPL-1.2
"""Run one arm of the registered v6 campaign of the analyst evaluation: 200 live runs.

The registration is "Amendment 2026-12-03: rung v6" in ``docs/analyst-evaluation-protocol.md``.
Three arms run on the same 40 boxes and the same code. Arm U is the control, arm K returns no
coverage block with its evaluation results and arm O returns the result id and the status only.
One invocation runs one arm, so the three arms run as three processes. The runner exports the tag
``eval-v6`` with ``git archive`` and runs each planned run on that tree in a child process, one at
a time, box by box, run index by run index. The tag must be a child of the tag ``eval-v5``. Every
run executes once. A failed run is stored as a record that says so and counts as not scored;
nothing is rerun.

    GROQ_API_KEY=... TOLERANCE_ARENA_SPEND_LIMIT_USD=5 .venv/bin/python \
        scripts/run_analyst_matrix_v6.py --arm k \
        --ensemble assets/evaluation/v6/ensemble.json \
        --out-root "$PWD/assets/evaluation/v6/k"

``--arm`` is ``u``, ``k`` or ``o``. ``--out-root`` must be an absolute path whose last folder is
the arm name: the child runs in an exported tree and writes its record to the path it is given, so
a relative path would land in that tree and vanish with it. ``GROQ_API_KEY`` must be set in the
environment of this one process. The runner never reads it from a file, never takes it from argv,
never prints it, and refuses to start without it. The children inherit it through their
environment. Child output and every stored record are redacted.

Records go to ``<out-root>/v6-<ARM>-<box>-run<N>.json``, beside ``ledger.jsonl`` and
``matrix.log``. The log gets a header, one line per run and, when a stratum completes, a tally
block (the block ``make_evaluation_report_v6.py`` prints). The runner refuses to start without
``TOLERANCE_ARENA_SPEND_LIMIT_USD`` and refuses a limit above 5 USD, the registered limit of one
arm. It stops before the next run when the ledger of the arm, plus ``--spent-before-usd``, reaches
that limit, and when the ledgers of the three arm folders next to ``--out-root`` reach 12 USD
together. A second invocation resumes after the last stored record, runs nothing twice and never
overwrites a record. ``--max-runs N`` stops cleanly after N new runs, for a smoke test.

After each run the runner checks that the record shows what its arm should show: the ablation it
names and the tool results in its trace. A record that contradicts its arm is stored, because the
run was paid, and the arm stops.

Exit status:
  0  every run that was asked for has a record: all 200, or ``--max-runs`` new ones
  2  nothing more could start: no key, no or too high a spend limit, a relative or misnamed
     ``--out-root``, an unusable ledger, an ensemble that does not fit, no committed amendment, a
     missing tag or a tag that is not a child of the base tag, a tree without the ``--ablation``
     switch, a stale raw file, a stored record that contradicts its arm, or a child that refused
     to start
  3  the spend ledger of the arm or the campaign total stopped the matrix

The matrix spends real provider quota. Do not run it without the owner's authorization.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = Path(__file__).resolve().parent
KEY_VARIABLE = "GROQ_API_KEY"
EXIT_OK, EXIT_REFUSED, EXIT_SPEND = 0, 2, 3
RunOnce = Callable[..., tuple[int, str]]


def _sibling(name: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


V6 = _sibling("analyst_eval_v6")
EV = V6.EV
REPORT = _sibling("make_evaluation_report_v6")
GEN = _sibling("make_eval_ensemble")
ARM_OF_FOLDER = {folder: arm for arm, folder in V6.FOLDER_OF_ARM.items()}


class MatrixLog:
    """Every line goes to the terminal and to ``matrix.log``, redacted."""

    def __init__(self, path: Path, secrets: Sequence[str]) -> None:
        self.path = path
        self.secrets = list(secrets)

    def line(self, text: str, *, err: bool = False) -> None:
        text = EV.redact(text, self.secrets)
        print(text, file=sys.stderr if err else sys.stdout, flush=True)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(text + "\n")

    def text(self) -> str:
        return self.path.read_text(encoding="utf-8") if self.path.is_file() else ""


def _live_run(
    *,
    run: Mapping[str, Any],
    out: Path,
    tree: Path,
    python: Path,
    env: Mapping[str, str],
    secrets: Sequence[str],
) -> tuple[int, str]:
    return EV.run_live_once(
        tree=tree,
        out_path=out,
        box=run["box"],
        effort=V6.V6_EFFORT,
        python=python,
        env=env,
        secrets=secrets,
        extra_args=["--ablation", V6.ABLATION_OF_ARM[run["arm"]]],
    )


def _final_path(out_root: Path, run: Mapping[str, Any]) -> Path:
    return out_root / f"{run['name']}.json"


def _raw_path(out_root: Path, run: Mapping[str, Any]) -> Path:
    return out_root / f".raw-{run['name']}.json"


def _runner_error_record(rc: int, output: str, why: str) -> dict[str, Any]:
    return {
        "label": "RUNNER ERROR: the child process wrote no usable record",
        "status": "runner_error",
        "error_code": f"child_exit_{rc}",
        "detail": f"{why}: {output[-300:]}",
        "started_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "outcome": None,
        "measured": [],
        "usage": None,
        "budget": None,
        "analysis": None,
        "analysis_source": None,
        "parameter_box": None,
    }


def _read_raw(raw: Path) -> dict[str, Any] | None:
    try:
        record = json.loads(raw.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return record if isinstance(record, dict) and isinstance(record.get("status"), str) else None


class Matrix:
    """The state of one invocation: the plan of one arm, the folder, the ledger and the log."""

    def __init__(
        self,
        *,
        plan: Sequence[Mapping[str, Any]],
        out_root: Path,
        ledger: Any,
        log: MatrixLog,
    ) -> None:
        self.plan = plan
        self.out_root = out_root
        self.ledger = ledger
        self.log = log
        self.arm = plan[0]["arm"]
        self.strata = list(dict.fromkeys(run["stratum"] for run in plan))

    def runs_of(self, stratum: str) -> list[Mapping[str, Any]]:
        return [run for run in self.plan if run["stratum"] == stratum]

    def stored_count(self) -> int:
        return sum(1 for run in self.plan if _final_path(self.out_root, run).is_file())

    def stored_records(self, stratum: str) -> list[dict[str, Any]]:
        return [
            json.loads(_final_path(self.out_root, run).read_text(encoding="utf-8"))
            for run in self.runs_of(stratum)
            if _final_path(self.out_root, run).is_file()
        ]

    def complete(self, stratum: str) -> bool:
        return all(_final_path(self.out_root, run).is_file() for run in self.runs_of(stratum))

    def title(self, stratum: str, what: str) -> str:
        return f"== v6 {self.arm} {stratum} {what} =="

    def summary_logged(self, stratum: str) -> bool:
        return self.title(stratum, "summary") in self.log.text()

    def append_block(self, stratum: str, what: str) -> None:
        block = REPORT.arm_block(
            self.arm,
            stratum,
            self.stored_records(stratum),
            planned=len(self.runs_of(stratum)),
        )
        self.log.line(self.title(stratum, what))
        self.log.line(block)

    def flush_summaries(self) -> None:
        for stratum in self.strata:
            if self.complete(stratum) and not self.summary_logged(stratum):
                self.append_block(stratum, "summary")

    def flush_partial(self) -> None:
        """After a stop, a block for each stratum that has records and no summary."""
        for stratum in self.strata:
            if self.stored_records(stratum) and not self.summary_logged(stratum):
                self.append_block(stratum, "stopped by the spend ledger")

    def reconcile_ledger(self) -> None:
        """Charge a stored record that the ledger never saw, for example after a crash."""
        charged = self.ledger.names()
        for run in self.plan:
            path = _final_path(self.out_root, run)
            if path.is_file() and run["name"] not in charged:
                record = json.loads(path.read_text(encoding="utf-8"))
                self.ledger.add(run["name"], V6.run_cost_usd(record))

    def stale_raw_files(self) -> list[Path]:
        return sorted(self.out_root.glob(".raw-*.json"))

    def stored_view_problems(self) -> list[str]:
        """The runs whose stored record contradicts the arm, each with its problems."""
        found: list[str] = []
        for run in self.plan:
            path = _final_path(self.out_root, run)
            if path.is_file():
                problems = V6.view_problems(self.arm, json.loads(path.read_text(encoding="utf-8")))
                if problems:
                    found.append(f"{run['name']}: {'; '.join(problems)}")
        return found

    def store(
        self,
        run: Mapping[str, Any],
        record: dict[str, Any],
        *,
        rung_sha: str,
        secrets: Sequence[str],
    ) -> None:
        """Write the final record of ``run``. An existing record is never replaced."""
        record["rung_sha"] = rung_sha
        record["evaluation_cell"] = {
            "rung": V6.ARM_TAG,
            "arm": run["arm"],
            "box_id": run["box_id"],
            "run": run["run"],
            "effort": V6.V6_EFFORT,
            "ablation": V6.ABLATION_OF_ARM[run["arm"]],
        }
        cleaned = EV._redact_json(record, secrets)
        path = _final_path(self.out_root, run)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8") as handle:
            handle.write(json.dumps(cleaned, indent=2, allow_nan=False) + "\n")
        self.ledger.add(run["name"], V6.run_cost_usd(record))


def _stop_for_spend(matrix: Matrix) -> bool:
    """Log the reason and return True when the arm ledger or the campaign total is spent."""
    if matrix.ledger.exceeded():
        matrix.log.line(matrix.ledger.message(), err=True)
        return True
    total = V6.campaign_spent_usd(matrix.out_root.parent)
    if total >= V6.TOTAL_LIMIT_USD:
        matrix.log.line(
            f"!! the spend ledger stopped the matrix: the campaign total of {total:.2f} USD over "
            f"the arm folders next to {matrix.out_root} reached the campaign limit of "
            f"{V6.TOTAL_LIMIT_USD:.2f} USD",
            err=True,
        )
        return True
    return False


def run_matrix(
    matrix: Matrix,
    *,
    run_once: RunOnce,
    tree: Path,
    python: Path,
    env: Mapping[str, str],
    secrets: Sequence[str],
    rung_sha: str,
    max_runs: int | None,
) -> int:
    """Run every planned run that has no record, in order, until the ledger or a refusal stops."""
    new_runs = 0
    for run in matrix.plan:
        if _final_path(matrix.out_root, run).is_file():
            continue
        if max_runs is not None and new_runs >= max_runs:
            matrix.log.line(
                f"stopped after {new_runs} new runs (--max-runs); {matrix.stored_count()} of "
                f"{len(matrix.plan)} planned runs have a record"
            )
            return EXIT_OK
        if _stop_for_spend(matrix):
            matrix.flush_partial()
            return EXIT_SPEND
        raw = _raw_path(matrix.out_root, run)
        raw.parent.mkdir(parents=True, exist_ok=True)
        rc, output = run_once(run=run, out=raw, tree=tree, python=python, env=env, secrets=secrets)
        output = EV.redact(output, secrets)
        for text in output.splitlines():
            matrix.log.line(text)
        if rc == 2:
            raw.unlink(missing_ok=True)
            matrix.log.line(
                f"!! run {run['name']}: the child refused to start (exit 2) and wrote no record: "
                "the matrix stops. Fix the cause and run the same command again to resume.",
                err=True,
            )
            return EXIT_REFUSED
        record = _read_raw(raw)
        raw.unlink(missing_ok=True)
        if record is None:
            record = _runner_error_record(rc, output, "no usable record")
        matrix.store(run, record, rung_sha=rung_sha, secrets=secrets)
        new_runs += 1
        matrix.log.line(
            f"run {run['name']}: status={record.get('status')} "
            f"cost={V6.run_cost_usd(record):.4f} USD spent={matrix.ledger.spent():.2f} USD"
        )
        problems = V6.view_problems(matrix.arm, record)
        if problems:
            matrix.log.line(
                f"!! run {run['name']}: the record contradicts arm {matrix.arm} "
                f"({'; '.join(problems)}): the record is stored, because the run was paid, and "
                "the matrix stops. Find the cause before you run again.",
                err=True,
            )
            return EXIT_REFUSED
        matrix.flush_summaries()
    matrix.flush_summaries()
    return EXIT_OK


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        text=True,
        capture_output=True,
        env=EV._clean_env(),
    )


def tag_problem(repo: Path) -> str | None:
    """Why the tags of the campaign cannot run, or ``None``.

    Both tags must exist and the tag of the campaign must be a child of the base tag: a commit
    whose only parent is the commit of the base tag. Then the code that runs differs from rung v5
    by the commit that adds the switches and nothing else.
    """
    commits = {}
    for tag in (V6.BASE_TAG, V6.ARM_TAG):
        found = _git(repo, "rev-parse", "--verify", "--quiet", f"{tag}^{{commit}}")
        if found.returncode != 0:
            return f"cannot find the tag {tag} in {repo}: create the tag first"
        commits[tag] = found.stdout.strip()
    parents = _git(repo, "rev-list", "--parents", "-n", "1", commits[V6.ARM_TAG])
    if parents.stdout.split()[1:] != [commits[V6.BASE_TAG]]:
        return (
            f"the tag {V6.ARM_TAG} must point to a child of the tag {V6.BASE_TAG}: a commit whose "
            f"only parent is {commits[V6.BASE_TAG][:12]}"
        )
    return None


def main(
    argv: list[str] | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    run_once: RunOnce | None = None,
) -> int:
    """Run one arm. ``environ`` and ``run_once`` exist for tests."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--arm", choices=tuple(ARM_OF_FOLDER), required=True)
    parser.add_argument("--ensemble", type=Path, required=True, help="the registered ensemble file")
    parser.add_argument(
        "--out-root",
        type=Path,
        required=True,
        help="absolute folder for records, ledger and log; its name is the arm: u, k or o",
    )
    parser.add_argument("--repo", type=Path, default=ROOT)
    parser.add_argument("--python", type=Path, default=ROOT / ".venv" / "bin" / "python")
    parser.add_argument(
        "--spent-before-usd",
        type=float,
        default=0.0,
        help="estimated spend before this arm that counts toward the limit of this arm",
    )
    parser.add_argument(
        "--max-runs", type=int, default=None, help="stop cleanly after this many new runs"
    )
    args = parser.parse_args(argv)
    arm = ARM_OF_FOLDER[args.arm]
    env = dict(os.environ if environ is None else environ)

    def refuse(message: str) -> int:
        print(f"!! {message}", file=sys.stderr)
        return EXIT_REFUSED

    if not args.out_root.is_absolute():
        return refuse(
            f"--out-root must be an absolute path, got {args.out_root}: the child runs in an "
            "exported tree, and a relative path would write its record there"
        )
    if args.out_root.name != args.arm:
        return refuse(
            f"--out-root {args.out_root} is not the folder of arm {arm}: its last folder must be "
            f"'{args.arm}', so that the three arms keep their records, ledgers and logs apart"
        )
    if args.max_runs is not None and args.max_runs < 1:
        return refuse("--max-runs must be at least 1")
    key = env.get(KEY_VARIABLE)
    if not key:
        return refuse(
            f"{KEY_VARIABLE} is not set: no live call was made. Set it in the environment of "
            "this one process."
        )
    secrets = [key]
    if EV.SPEND_LIMIT_ENV not in env:
        return refuse(
            f"{EV.SPEND_LIMIT_ENV} is not set: no live call was made. The registered limit of "
            f"one arm is {V6.PER_ARM_LIMIT_USD:.2f} USD."
        )
    try:
        limit = EV.spend_limit_usd(env)
        if limit > V6.PER_ARM_LIMIT_USD:
            return refuse(
                f"{EV.SPEND_LIMIT_ENV} is {limit:.2f} USD, above the registered per-arm limit of "
                f"{V6.PER_ARM_LIMIT_USD:.2f} USD"
            )
        ledger = EV.SpendLedger(
            args.out_root / "ledger.jsonl", limit_usd=limit, before_usd=args.spent_before_usd
        )
        ledger.spent()
        V6.campaign_spent_usd(args.out_root.parent)
    except ValueError as exc:
        return refuse(str(exc))
    python = args.python.absolute()
    if run_once is None and not python.is_file():
        return refuse(f"the interpreter {python} does not exist: run 'uv sync --group agents'")
    try:
        ensemble = GEN.load(args.ensemble)
        plan = V6.v6_plan(ensemble, arm)
        if V6.ensemble_digest(ensemble) != V6.ENSEMBLE_CONTENT_SHA256:
            return refuse(
                f"the boxes in {args.ensemble} are not the registered ones: the amendment fixes "
                f"the content digest {V6.ENSEMBLE_CONTENT_SHA256}"
            )
        committed_at = V6.amendment_commit_time(args.repo)
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as exc:
        return refuse(f"{type(exc).__name__}: {exc}")
    if datetime.now(UTC) < committed_at:
        return refuse(
            f"the clock reads {datetime.now(UTC).isoformat()}, which precedes the v6 amendment "
            f"commit at {committed_at.isoformat()}: a record would predate its registration"
        )
    log = MatrixLog(args.out_root / "matrix.log", secrets)
    matrix = Matrix(plan=plan, out_root=args.out_root, ledger=ledger, log=log)
    stale = matrix.stale_raw_files()
    if stale:
        names = ", ".join(path.name for path in stale)
        return refuse(
            f"stale raw file {names}: a run may have started and spent quota. Inspect it, then "
            "remove it before you run again"
        )
    contradicting = matrix.stored_view_problems()
    if contradicting:
        return refuse(
            f"a stored record contradicts arm {arm}: {contradicting[0]}. Find the cause before "
            "you run again"
        )
    problem = tag_problem(args.repo)
    if problem is not None:
        return refuse(problem)
    run_once = run_once or _live_run
    with tempfile.TemporaryDirectory(prefix="v6-tree-") as tmp:
        tree = Path(tmp) / "tree"
        # The commit the tag points to, so an annotated tag gives the commit SHA.
        rung_sha = EV.export_tree(args.repo, f"{V6.ARM_TAG}^{{commit}}", tree)
        live_script = tree / "scripts" / "analyst_live_run.py"
        if not live_script.is_file():
            return refuse(f"{V6.ARM_TAG} holds no scripts/analyst_live_run.py")
        if "--ablation" not in live_script.read_text(encoding="utf-8"):
            return refuse(
                f"{V6.ARM_TAG} holds a scripts/analyst_live_run.py without the --ablation switch: "
                "tag the commit that adds the switches"
            )
        matrix.reconcile_ledger()
        log.line(
            f"v6 matrix: arm={arm} ablation={V6.ABLATION_OF_ARM[arm]} tag={V6.ARM_TAG} "
            f"sha={rung_sha[:12]} registration commit {committed_at.isoformat()}; "
            f"{len(plan)} planned runs, {matrix.stored_count()} already stored"
        )
        log.line(
            f"spend limit {limit:.2f} USD, spent before {args.spent_before_usd:.2f} USD, "
            f"estimated spent so far {ledger.spent():.2f} USD"
        )
        code = run_matrix(
            matrix,
            run_once=run_once,
            tree=tree,
            python=python,
            env=env,
            secrets=secrets,
            rung_sha=rung_sha,
            max_runs=args.max_runs,
        )
    if code == EXIT_OK and matrix.stored_count() == len(plan):
        log.line(f"OK: {len(plan)} planned runs have a record under {args.out_root}")
    return code


if __name__ == "__main__":
    sys.exit(main())
