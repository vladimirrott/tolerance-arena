# SPDX-License-Identifier: EUPL-1.2
"""Run the registered v4 matrix of the analyst evaluation: cells A, B and C, 160 live runs.

The registration is "Amendment 2026-12-03: rung v4" in ``docs/analyst-evaluation-protocol.md``.
The runner exports the annotated tag ``eval-v4`` with ``git archive`` and runs the exported code,
one child process at a time, in the registered order: cell A (full box, 20 runs), cell B
(off-lattice box, 20 runs), then cell C (40 ensemble boxes, 3 runs each). Every run executes once.
A failed run is stored as a record that says so and counts as not scored; nothing is rerun.

    GROQ_API_KEY=... .venv/bin/python scripts/run_analyst_matrix_v4.py [--spent-before-usd USD]

``GROQ_API_KEY`` must be set in the environment of this one process. The runner never reads it from
a file, never takes it from argv, never prints it, and refuses to start without it. The children
inherit it through their environment. Child output and every stored record are redacted.

Records go to ``assets/evaluation/v4/<cell folder>/v4-<cell>-<box>-run<index>.json``. The matrix
log ``matrix.log`` in the same folder gets a header per cell, one line per run and a tally block
when a cell completes (the same block ``make_evaluation_report.py`` prints). A spend ledger,
``ledger.jsonl``, adds the estimated cost of each run. The runner stops before the next run when the
ledger's estimate, plus ``--spent-before-usd``, reaches ``TOLERANCE_ARENA_SPEND_LIMIT_USD``
(22.5 USD by default). A second invocation resumes after the last stored record and runs nothing
twice.

Exit status:
  0  every planned run has a record
  2  nothing more could start: no key, an unusable limit or ledger, no committed amendment, no
     ``eval-v4`` tag, a stale raw file, or a child that refused to start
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
MAX_REQUESTS_PER_RUN = 4  # the analyst budget on main
CELLS = "ABC"
RunOnce = Callable[..., tuple[int, str]]


def _sibling(name: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


EV = _sibling("analyst_eval")
REPORT = _sibling("make_evaluation_report")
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
        effort=EV.V4_EFFORT,
        python=python,
        env=env,
        secrets=secrets,
    )


def _final_path(out_root: Path, run: Mapping[str, Any]) -> Path:
    return out_root / run["folder"] / f"{run['name']}.json"


def _raw_path(out_root: Path, run: Mapping[str, Any]) -> Path:
    return out_root / run["folder"] / f".raw-{run['name']}.json"


def _cost(record: Mapping[str, Any]) -> float:
    """The estimate for a record. A run that left no record may have made every request."""
    if record.get("status") == "runner_error":
        return MAX_REQUESTS_PER_RUN * EV.FALLBACK_USD_PER_REQUEST
    return float(EV.record_cost_usd(record))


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


def _cell_header(cell: str, stored: int) -> str:
    planned = EV.V4_RUNS[cell]
    if cell in EV.V4_BOXES:
        box = f"box={EV.V4_BOXES[cell][0]}"
    else:
        box = "boxes=ensemble"
    resumed = f" (resumed after {stored} stored)" if stored else ""
    return (
        f"== v4 cell {cell}/{len(CELLS)}: rung={EV.V4_RUNG} {box} effort={EV.V4_EFFORT} "
        f"runs={planned}{resumed} =="
    )


class Matrix:
    """The state of one invocation: the plan, the folders, the ledger and the log."""

    def __init__(
        self,
        *,
        plan: Sequence[Mapping[str, Any]],
        ensemble: Mapping[str, Any],
        out_root: Path,
        ledger: Any,
        log: MatrixLog,
    ) -> None:
        self.plan = plan
        self.ensemble = ensemble
        self.out_root = out_root
        self.ledger = ledger
        self.log = log

    def runs_of(self, cell: str) -> list[Mapping[str, Any]]:
        return [run for run in self.plan if run["cell"] == cell]

    def stored_records(self, cell: str) -> list[dict[str, Any]]:
        return [
            json.loads(_final_path(self.out_root, run).read_text(encoding="utf-8"))
            for run in self.runs_of(cell)
            if _final_path(self.out_root, run).is_file()
        ]

    def complete(self, cell: str) -> bool:
        return all(_final_path(self.out_root, run).is_file() for run in self.runs_of(cell))

    def summary_logged(self, cell: str) -> bool:
        return f"== v4 cell {cell}/{len(CELLS)} summary ==" in self.log.text()

    def append_block(self, cell: str, title: str) -> None:
        block = REPORT.v4_cell_block(
            cell,
            self.stored_records(cell),
            ensemble=self.ensemble,
            baselines=REPORT.ensemble_baselines(self.ensemble),
        )
        self.log.line(f"== v4 cell {cell}/{len(CELLS)} {title} ==")
        self.log.line(block)

    def flush_summaries(self) -> None:
        for cell in CELLS:
            if self.complete(cell) and not self.summary_logged(cell):
                self.append_block(cell, "summary")

    def reconcile_ledger(self) -> None:
        """Charge a stored record that the ledger never saw, for example after a crash."""
        charged = self.ledger.names()
        for run in self.plan:
            path = _final_path(self.out_root, run)
            if path.is_file() and run["name"] not in charged:
                record = json.loads(path.read_text(encoding="utf-8"))
                self.ledger.add(run["name"], _cost(record))

    def stale_raw_files(self) -> list[Path]:
        return sorted(self.out_root.glob("cell-*/.raw-*.json"))

    def store(
        self,
        run: Mapping[str, Any],
        record: dict[str, Any],
        *,
        rung: str,
        rung_sha: str,
        secrets: Sequence[str],
    ) -> None:
        record["rung_sha"] = rung_sha
        record["evaluation_cell"] = {
            "rung": rung,
            "cell": run["cell"],
            "box_id": run["box_id"],
            "run": run["run"],
            "effort": EV.V4_EFFORT,
        }
        cleaned = EV._redact_json(record, secrets)
        path = _final_path(self.out_root, run)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(cleaned, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        self.ledger.add(run["name"], _cost(record))


def run_matrix(
    matrix: Matrix,
    *,
    run_once: RunOnce,
    tree: Path,
    python: Path,
    env: Mapping[str, str],
    secrets: Sequence[str],
    rung: str,
    rung_sha: str,
) -> int:
    """Run every planned run that has no record, in order, until the ledger or a refusal stops."""
    started: set[str] = set()
    for run in matrix.plan:
        if _final_path(matrix.out_root, run).is_file():
            continue
        cell = run["cell"]
        if matrix.ledger.exceeded():
            matrix.log.line(matrix.ledger.message(), err=True)
            if matrix.stored_records(cell) and not matrix.summary_logged(cell):
                matrix.append_block(cell, "stopped by the spend ledger")
            return EXIT_SPEND
        if cell not in started:
            started.add(cell)
            stored = len(matrix.stored_records(cell))
            matrix.log.line(_cell_header(cell, stored))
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
        matrix.store(run, record, rung=rung, rung_sha=rung_sha, secrets=secrets)
        matrix.log.line(
            f"run {run['name']}: status={record.get('status')} "
            f"cost={_cost(record):.4f} USD spent={matrix.ledger.spent():.2f} USD"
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
    """Run the matrix. ``environ`` and ``run_once`` exist for tests."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--rung", default=EV.V4_RUNG, help="tag to export and run")
    parser.add_argument("--repo", type=Path, default=ROOT)
    parser.add_argument("--out-root", type=Path, default=ROOT / "assets" / "evaluation" / "v4")
    parser.add_argument(
        "--ensemble", type=Path, default=ROOT / "assets" / "evaluation" / "v4" / "ensemble.json"
    )
    parser.add_argument("--python", type=Path, default=ROOT / ".venv" / "bin" / "python")
    parser.add_argument(
        "--spent-before-usd",
        type=float,
        default=0.0,
        help="estimated spend of the whole project before this matrix",
    )
    args = parser.parse_args(argv)
    env = dict(os.environ if environ is None else environ)

    def refuse(message: str) -> int:
        print(f"!! {message}", file=sys.stderr)
        return EXIT_REFUSED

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
        plan = EV.v4_plan(ensemble)
        committed_at = EV.amendment_commit_time(args.repo)
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as exc:
        return refuse(f"{type(exc).__name__}: {exc}")
    if datetime.now(UTC) < committed_at:
        return refuse(
            f"the clock reads {datetime.now(UTC).isoformat()}, which precedes the v4 amendment "
            f"commit at {committed_at.isoformat()}: a record would predate its registration"
        )
    log = MatrixLog(args.out_root / "matrix.log", secrets)
    matrix = Matrix(plan=plan, ensemble=ensemble, out_root=args.out_root, ledger=ledger, log=log)
    stale = matrix.stale_raw_files()
    if stale:
        names = ", ".join(path.name for path in stale)
        return refuse(
            f"stale raw file {names}: a run may have started and spent quota. Inspect it, then "
            "remove it before you run again"
        )
    run_once = run_once or _live_run
    with tempfile.TemporaryDirectory(prefix="v4-tree-") as tmp:
        tree = Path(tmp) / "tree"
        try:
            rung_sha = EV.export_tree(args.repo, args.rung, tree)
        except subprocess.CalledProcessError:
            return refuse(f"cannot export {args.rung} from {args.repo}: create the tag first")
        if not (tree / "scripts" / "analyst_live_run.py").is_file():
            return refuse(f"{args.rung} holds no scripts/analyst_live_run.py")
        matrix.reconcile_ledger()
        already = sum(1 for run in plan if _final_path(args.out_root, run).is_file())
        log.line(
            f"v4 matrix: rung={args.rung} sha={rung_sha[:12]} registration commit "
            f"{committed_at.isoformat()}; {len(plan)} planned runs, {already} already stored"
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
            rung=args.rung,
            rung_sha=rung_sha,
        )
    if code == EXIT_OK:
        log.line(f"OK: {len(plan)} planned runs have a record under {args.out_root}")
    return code


if __name__ == "__main__":
    sys.exit(main())
