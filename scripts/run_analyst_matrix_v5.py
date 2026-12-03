# SPDX-License-Identifier: EUPL-1.2
"""Run one set of the registered v5 campaign of the analyst evaluation: 400 live runs.

The registration is "Amendment 2026-12-03: rung v5" in ``docs/analyst-evaluation-protocol.md``. Two
arms run on the same boxes. Arm S runs the commit of the tag ``eval-v4`` and arm U the commit of
the tag ``eval-v5``. The runner exports both tags with ``git archive`` into two trees and runs each
planned run on the tree of its arm, one child process at a time, box by box, run index by run
index, arm S then arm U. Every run executes once. A failed run is stored as a record that says so
and counts as not scored; nothing is rerun.

    GROQ_API_KEY=... .venv/bin/python scripts/run_analyst_matrix_v5.py --set e1 \
        --ensemble assets/evaluation/v5/ensemble.json --out-root "$PWD/assets/evaluation/v5/e1"

``--set`` names the ensemble (``e1`` or ``n1``). ``--out-root`` must be an absolute path: the child
runs in an exported tree and writes its record to the path it is given, so a relative path would
land in that tree and vanish with it. ``GROQ_API_KEY`` must be set in the environment of this one
process. The runner never reads it from a file, never takes it from argv, never prints it, and
refuses to start without it. The children inherit it through their environment. Child output and
every stored record are redacted.

Records go to ``<out-root>/v5-<arm>-<set>-<box>-run<N>.json``, beside ``ledger.jsonl`` and
``matrix.log``. The log gets a header, one line per run and, when a stratum completes, a tally
block per arm (the block ``make_evaluation_report_v5.py`` prints). The spend ledger adds the
estimated cost of each run. The runner stops before the next run when the ledger's estimate, plus
``--spent-before-usd``, reaches ``TOLERANCE_ARENA_SPEND_LIMIT_USD`` (22.5 USD by default). The
ledger of one set holds that set only: pass the total of the other set and of earlier work as
``--spent-before-usd``. A second invocation resumes after the last stored record, runs nothing
twice and never overwrites a record. ``--max-runs N`` stops cleanly after N new runs, for a smoke
test.

Exit status:
  0  every run that was asked for has a record: all 400, or ``--max-runs`` new ones
  2  nothing more could start: no key, a relative ``--out-root``, an unusable limit or ledger, an
     ensemble that does not fit, no committed amendment, a missing tag, a stale raw file, or a
     child that refused to start
  3  the spend ledger stopped the matrix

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


V5 = _sibling("analyst_eval_v5")
EV = V5.EV
REPORT = _sibling("make_evaluation_report_v5")
GEN = _sibling("make_eval_ensemble")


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
        effort=V5.V5_EFFORT,
        python=python,
        env=env,
        secrets=secrets,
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
    """The state of one invocation: the plan of one set, the folder, the ledger and the log."""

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
        self.set_id = plan[0]["set"]
        self.strata = list(dict.fromkeys(run["stratum"] for run in plan))

    def runs_of(self, stratum: str, arm: str | None = None) -> list[Mapping[str, Any]]:
        return [
            run
            for run in self.plan
            if run["stratum"] == stratum and (arm is None or run["arm"] == arm)
        ]

    def stored_count(self) -> int:
        return sum(1 for run in self.plan if _final_path(self.out_root, run).is_file())

    def stored_records(self, stratum: str, arm: str) -> list[dict[str, Any]]:
        return [
            json.loads(_final_path(self.out_root, run).read_text(encoding="utf-8"))
            for run in self.runs_of(stratum, arm)
            if _final_path(self.out_root, run).is_file()
        ]

    def complete(self, stratum: str) -> bool:
        return all(_final_path(self.out_root, run).is_file() for run in self.runs_of(stratum))

    def title(self, stratum: str, arm: str, what: str) -> str:
        return f"== v5 {self.set_id} {stratum} arm {arm} {what} =="

    def summary_logged(self, stratum: str, arm: str) -> bool:
        return self.title(stratum, arm, "summary") in self.log.text()

    def append_block(self, stratum: str, arm: str, what: str) -> None:
        block = REPORT.arm_block(
            self.set_id,
            stratum,
            arm,
            self.stored_records(stratum, arm),
            planned=len(self.runs_of(stratum, arm)),
        )
        self.log.line(self.title(stratum, arm, what))
        self.log.line(block)

    def flush_summaries(self) -> None:
        for stratum in self.strata:
            if not self.complete(stratum):
                continue
            for arm in V5.ARMS:
                if not self.summary_logged(stratum, arm):
                    self.append_block(stratum, arm, "summary")

    def flush_partial(self) -> None:
        """After a stop, a block for each arm and stratum that has records and no summary."""
        for stratum in self.strata:
            for arm in V5.ARMS:
                if self.stored_records(stratum, arm) and not self.summary_logged(stratum, arm):
                    self.append_block(stratum, arm, "stopped by the spend ledger")

    def reconcile_ledger(self) -> None:
        """Charge a stored record that the ledger never saw, for example after a crash."""
        charged = self.ledger.names()
        for run in self.plan:
            path = _final_path(self.out_root, run)
            if path.is_file() and run["name"] not in charged:
                record = json.loads(path.read_text(encoding="utf-8"))
                self.ledger.add(run["name"], V5.run_cost_usd(record))

    def stale_raw_files(self) -> list[Path]:
        return sorted(self.out_root.glob(".raw-*.json"))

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
            "rung": V5.ARMS[run["arm"]],
            "arm": run["arm"],
            "set": run["set"],
            "box_id": run["box_id"],
            "run": run["run"],
            "effort": V5.V5_EFFORT,
        }
        cleaned = EV._redact_json(record, secrets)
        path = _final_path(self.out_root, run)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8") as handle:
            handle.write(json.dumps(cleaned, indent=2, allow_nan=False) + "\n")
        self.ledger.add(run["name"], V5.run_cost_usd(record))


def run_matrix(
    matrix: Matrix,
    *,
    run_once: RunOnce,
    trees: Mapping[str, Path],
    python: Path,
    env: Mapping[str, str],
    secrets: Sequence[str],
    rung_shas: Mapping[str, str],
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
        if matrix.ledger.exceeded():
            matrix.log.line(matrix.ledger.message(), err=True)
            matrix.flush_partial()
            return EXIT_SPEND
        raw = _raw_path(matrix.out_root, run)
        raw.parent.mkdir(parents=True, exist_ok=True)
        arm = run["arm"]
        rc, output = run_once(
            run=run, out=raw, tree=trees[arm], python=python, env=env, secrets=secrets
        )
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
        matrix.store(run, record, rung_sha=rung_shas[arm], secrets=secrets)
        new_runs += 1
        matrix.log.line(
            f"run {run['name']}: status={record.get('status')} "
            f"cost={V5.run_cost_usd(record):.4f} USD spent={matrix.ledger.spent():.2f} USD"
        )
        matrix.flush_summaries()
    matrix.flush_summaries()
    return EXIT_OK


def main(
    argv: list[str] | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    run_once: RunOnce | None = None,
) -> int:
    """Run one set. ``environ`` and ``run_once`` exist for tests."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--set", dest="set_id", choices=V5.SETS, required=True)
    parser.add_argument("--ensemble", type=Path, required=True, help="the ensemble file of the set")
    parser.add_argument(
        "--out-root", type=Path, required=True, help="absolute folder for records, ledger and log"
    )
    parser.add_argument("--repo", type=Path, default=ROOT)
    parser.add_argument("--python", type=Path, default=ROOT / ".venv" / "bin" / "python")
    parser.add_argument(
        "--spent-before-usd",
        type=float,
        default=0.0,
        help="estimated spend of the whole project before this set",
    )
    parser.add_argument(
        "--max-runs", type=int, default=None, help="stop cleanly after this many new runs"
    )
    args = parser.parse_args(argv)
    env = dict(os.environ if environ is None else environ)

    def refuse(message: str) -> int:
        print(f"!! {message}", file=sys.stderr)
        return EXIT_REFUSED

    if not args.out_root.is_absolute():
        return refuse(
            f"--out-root must be an absolute path, got {args.out_root}: the child runs in an "
            "exported tree, and a relative path would write its record there"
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
    try:
        limit = EV.spend_limit_usd(env)
        ledger = EV.SpendLedger(
            args.out_root / "ledger.jsonl", limit_usd=limit, before_usd=args.spent_before_usd
        )
        ledger.spent()
    except ValueError as exc:
        return refuse(str(exc))
    python = args.python.absolute()
    if run_once is None and not python.is_file():
        return refuse(f"the interpreter {python} does not exist: run 'uv sync --group agents'")
    try:
        ensemble = GEN.load(args.ensemble)
        plan = V5.v5_plan(ensemble, args.set_id)
        committed_at = V5.amendment_commit_time(args.repo)
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as exc:
        return refuse(f"{type(exc).__name__}: {exc}")
    if datetime.now(UTC) < committed_at:
        return refuse(
            f"the clock reads {datetime.now(UTC).isoformat()}, which precedes the v5 amendment "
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
    run_once = run_once or _live_run
    with tempfile.TemporaryDirectory(prefix="v5-trees-") as tmp:
        trees: dict[str, Path] = {}
        rung_shas: dict[str, str] = {}
        for arm, tag in V5.ARMS.items():
            tree = Path(tmp) / f"tree-{arm}"
            try:
                # The commit the tag points to, so an annotated tag gives the commit SHA.
                rung_shas[arm] = EV.export_tree(args.repo, f"{tag}^{{commit}}", tree)
            except subprocess.CalledProcessError:
                return refuse(f"cannot export {tag} from {args.repo}: create the tag first")
            if not (tree / "scripts" / "analyst_live_run.py").is_file():
                return refuse(f"{tag} holds no scripts/analyst_live_run.py")
            trees[arm] = tree
        matrix.reconcile_ledger()
        arms = " ".join(f"{arm}={tag} sha={rung_shas[arm][:12]}" for arm, tag in V5.ARMS.items())
        log.line(
            f"v5 matrix: set={args.set_id} {arms} registration commit "
            f"{committed_at.isoformat()}; {len(plan)} planned runs, {matrix.stored_count()} "
            "already stored"
        )
        log.line(
            f"spend limit {limit:.2f} USD, spent before {args.spent_before_usd:.2f} USD, "
            f"estimated spent so far {ledger.spent():.2f} USD"
        )
        code = run_matrix(
            matrix,
            run_once=run_once,
            trees=trees,
            python=python,
            env=env,
            secrets=secrets,
            rung_shas=rung_shas,
            max_runs=args.max_runs,
        )
    if code == EXIT_OK and matrix.stored_count() == len(plan):
        log.line(f"OK: {len(plan)} planned runs have a record under {args.out_root}")
    return code


if __name__ == "__main__":
    sys.exit(main())
