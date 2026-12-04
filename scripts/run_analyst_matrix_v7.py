# SPDX-License-Identifier: EUPL-1.2
"""Run the registered v7 campaign of the analyst evaluation: 400 runs of arm H, the hybrid.

The registration is "Amendment 2026-12-04: rung v7" in ``docs/analyst-evaluation-protocol.md``.
Arm H makes one model request, then a deterministic Nelder-Mead search spends the rest of 24 poses
through the same gateway. The runner exports the tag ``eval-v7`` with ``git archive`` and runs each
planned run on that tree in a child process with ``--hybrid``, one at a time per worker. The tag
must be a child of the tag ``eval-v6`` that changes only the files the registration allows, and its
prompt must hash to the registered value. Every run executes once. A failed run is stored as a
record that says so and counts as not scored; nothing is rerun.

Dry run, offline, no key, no socket, no spend (a stub model returns 8 fixed poses). It runs on the
working tree and writes records that carry ``dry_run: true`` into a folder named ``h-dry``:

    .venv/bin/python scripts/run_analyst_matrix_v7.py --dry-run --smoke-boxes 2 \
        --out-root "${TMPDIR:-/tmp}/v7-dry/h-dry"

Live run, three workers started as three processes (the owner session reads the key from a file
into each process and never prints it):

    GROQ_API_KEY=... TOLERANCE_ARENA_SPEND_LIMIT_USD=3 .venv/bin/python \
        scripts/run_analyst_matrix_v7.py --worker 0 --workers 3 \
        --out-root "$PWD/assets/evaluation/v7/h"

Worker I of N runs the planned runs whose position in the plan is I modulo N, with its own ledger
(``ledger-I.jsonl``) and log (``matrix-I.log``) beside the shared records
``v7-H-<set>-<box>-run<N>.json``. ``--out-root`` must be an absolute path whose last folder is ``h``
(or ``h-dry`` with ``--dry-run``): the child runs in an exported tree and writes its record to the
path it is given, so a relative path would land in that tree and vanish with it. A live run needs
``GROQ_API_KEY`` in the environment of this one process and ``TOLERANCE_ARENA_SPEND_LIMIT_USD`` set
to at most 3. The runner never reads the key from a file, never takes it from argv, never prints it
and refuses to start without it. The children inherit it through their environment. Child output
and every stored record are redacted.

The log gets a header, one line per run and, when a stratum of the worker completes, a tally block
(the block ``make_evaluation_report_v7.py`` prints). A worker stops before its next run when its
own ledger or the sum of all worker ledgers in the folder reaches the limit. A second invocation
resumes after the last stored record, runs nothing twice and never overwrites a record.
``--max-runs N`` stops cleanly after N new runs, for a smoke test.

After each run the runner checks that the record shows what arm H should show: the ablation, the
trace the model read, the hybrid block, the budget and the pose log. A record that contradicts the
design is stored, because the run was paid, and the worker stops. A live runner refuses a folder
that holds a dry-run record, and a dry run refuses a folder that holds a live one.

Replicate campaign. "Amendment 2026-12-04: rung v7, replicate campaign" registers a second campaign
of the identical design: the same tag, prompt, optimiser settings, boxes, model and run counts.
``--campaign replicate`` selects the folder ``h-rep`` (``h-rep-dry`` with ``--dry-run``), the
registration heading of that amendment, the title ``v7 replicate`` in the log and the entry
``"campaign": "replicate"`` in the ``evaluation_cell`` of each record. The spend limit of 3 USD
counts the ledgers of that folder alone. A run of one campaign refuses a folder that holds a record
of the other campaign, because the two campaigns are never pooled:

    GROQ_API_KEY=... TOLERANCE_ARENA_SPEND_LIMIT_USD=3 .venv/bin/python \
        scripts/run_analyst_matrix_v7.py --campaign replicate --worker 0 --workers 5 \
        --out-root "$PWD/assets/evaluation/v7/h-rep"

Exit status:
  0  every run that was asked for has a record: all of the worker's runs, or ``--max-runs`` new ones
  2  nothing more could start: no key, no or too high a spend limit, a relative or misnamed
     ``--out-root``, a worker outside its range, an unusable ledger, an ensemble that is not the
     registered one, no committed amendment, a missing tag, a tag that is not a child of the base
     tag or changes other files, a prompt that is not the registered one, a tree without the
     ``--hybrid`` switch, a stale raw file of this worker, a stored record that contradicts the
     design, a live and a dry-run record in one folder, or a child that refused to start
  3  the spend ledger of the worker or the campaign total stopped the matrix

A live run spends real provider quota. Do not start it without the owner's authorization.
"""

from __future__ import annotations

import argparse
import hashlib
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


V7 = _sibling("analyst_eval_v7")
EV = V7.EV
REP = _sibling("analyst_eval_v7_replicate")
REPORT = _sibling("make_evaluation_report_v7")
GEN = REPORT.GEN


class MatrixLog:
    """Every line goes to the terminal and to the log of the worker, redacted."""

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
        effort=V7.V7_EFFORT,
        python=python,
        env=env,
        secrets=secrets,
        extra_args=["--hybrid"],
    )


def _dry_run(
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
        effort=V7.V7_EFFORT,
        python=python,
        env=env,
        secrets=secrets,
        extra_args=["--hybrid", "--stub-model"],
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


def smoke_plan(plan: Sequence[Mapping[str, Any]], boxes: int) -> list[dict[str, Any]]:
    """The first ``boxes`` boxes of each stratum, one run each: a dry run touches every stratum."""
    seen: dict[str, list[str]] = {stratum: [] for stratum in V7.STRATA}
    chosen: list[dict[str, Any]] = []
    for run in plan:
        names = seen[run["stratum"]]
        if run["box_id"] not in names:
            names.append(run["box_id"])
        if names.index(run["box_id"]) < boxes and run["run"] == 1:
            chosen.append(dict(run))
    return chosen


class Matrix:
    """The state of one worker: its runs, the folder, its ledger and its log."""

    def __init__(
        self,
        *,
        plan: Sequence[Mapping[str, Any]],
        known: Sequence[Mapping[str, Any]],
        out_root: Path,
        ledger: Any,
        log: MatrixLog,
        worker: int,
        workers: int,
        limit_usd: float,
        dry_run: bool,
        campaign: Any = None,
    ) -> None:
        self.campaign = campaign if campaign is not None else REP.campaign(REP.CAMPAIGN_V7)
        self.plan = plan
        self.known = {run["name"] for run in known}
        self.out_root = out_root
        self.ledger = ledger
        self.log = log
        self.worker = worker
        self.workers = workers
        self.limit_usd = limit_usd
        self.dry_run = dry_run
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
        label = self.campaign.log_label
        return f"== {label} H {stratum} {what} (worker {self.worker} of {self.workers}) =="

    def summary_logged(self, stratum: str) -> bool:
        return self.title(stratum, "summary") in self.log.text()

    def append_block(self, stratum: str, what: str) -> None:
        block = REPORT.arm_block(
            stratum, self.stored_records(stratum), planned=len(self.runs_of(stratum))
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
        """Charge a stored record of this worker that its ledger never saw (after a crash)."""
        charged = self.ledger.names()
        for run in self.plan:
            path = _final_path(self.out_root, run)
            if path.is_file() and run["name"] not in charged:
                record = json.loads(path.read_text(encoding="utf-8"))
                self.ledger.add(run["name"], V7.run_cost_usd(record))

    def stale_raw_files(self) -> list[Path]:
        """The raw files of this worker's runs, and any raw file that names no planned run.

        The raw file of a run that belongs to another worker is that worker's run in progress.
        """
        own = {run["name"] for run in self.plan}
        stale = []
        for path in sorted(self.out_root.glob(".raw-*.json")):
            name = path.name[len(".raw-") : -len(".json")]
            if name in own or name not in self.known:
                stale.append(path)
        return stale

    def stored_view_problems(self) -> list[str]:
        """The runs of this worker whose stored record contradicts the design, with the problems."""
        found: list[str] = []
        for run in self.plan:
            path = _final_path(self.out_root, run)
            if path.is_file():
                problems = record_problems(
                    json.loads(path.read_text(encoding="utf-8")), dry_run=self.dry_run
                )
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
            "rung": V7.ARM_TAG,
            "arm": V7.ARM,
            "set": run["set"],
            "box_id": run["box_id"],
            "run": run["run"],
            "effort": V7.V7_EFFORT,
            "ablation": V7.ABLATION,
        }
        if self.campaign.mark is not None:
            record["evaluation_cell"][REP.CAMPAIGN_KEY] = self.campaign.mark
        if self.dry_run:
            record["dry_run"] = True
        cleaned = EV._redact_json(record, secrets)
        path = _final_path(self.out_root, run)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8") as handle:
            handle.write(json.dumps(cleaned, indent=2, allow_nan=False) + "\n")
        self.ledger.add(run["name"], V7.run_cost_usd(record))


def record_problems(record: Mapping[str, Any], *, dry_run: bool) -> list[str]:
    """What the record shows that contradicts arm H or the kind of run of the folder."""
    problems = V7.view_problems(record)
    flag = record.get("dry_run")
    if dry_run and flag is not True:
        problems.append("a dry-run folder holds a record that is not marked dry_run")
    if not dry_run and flag is True:
        problems.append("a live folder holds a dry-run record")
    return problems


def folder_kind_problem(out_root: Path, *, dry_run: bool, campaign: Any = None) -> str | None:
    """Why the folder cannot take this kind of run: it holds a record of the other kind.

    A record of the other campaign (a replicate record in a v7 folder, or a v7 record in the
    replicate folder) and a record of the other kind (a dry-run record in a live folder, or a live
    record in a dry folder) are refused. Every stored record is read. A record that cannot be read
    is refused too, because a guard that cannot ask must not pass.
    """
    campaign = campaign if campaign is not None else REP.campaign(REP.CAMPAIGN_V7)
    for path in sorted(out_root.glob("v7-*.json")):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return f"cannot read the stored record {path.name}: inspect it before you run again"
        mixed = REP.campaign_problem(record, campaign) if isinstance(record, dict) else None
        if mixed is not None:
            return f"{path.name}: {mixed}"
        flag = record.get("dry_run") if isinstance(record, dict) else None
        if not dry_run and flag is True:
            return (
                f"{path.name} is a dry-run record: a live run does not share a folder with one. "
                f"Dry runs belong in a folder named {campaign.dry_folder}"
            )
        if dry_run and flag is not True:
            return (
                f"{path.name} is not a dry-run record: a dry run does not share a folder with live "
                "records"
            )
    return None


def _stop_for_spend(matrix: Matrix) -> bool:
    """Log the reason and return True when the worker ledger or the campaign total is spent."""
    if matrix.ledger.exceeded():
        matrix.log.line(matrix.ledger.message(), err=True)
        return True
    try:
        total = V7.campaign_spent_usd(matrix.out_root)
    except ValueError as exc:
        matrix.log.line(f"!! the spend ledger stopped the matrix: {exc}", err=True)
        return True
    if total >= matrix.limit_usd:
        matrix.log.line(
            f"!! the spend ledger stopped the matrix: the campaign total of {total:.2f} USD over "
            f"the worker ledgers in {matrix.out_root} reached the limit of "
            f"{matrix.limit_usd:.2f} USD",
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
    """Run the planned runs of the worker that have no record, in order, until a stop."""
    new_runs = 0
    for run in matrix.plan:
        if _final_path(matrix.out_root, run).is_file():
            continue
        if max_runs is not None and new_runs >= max_runs:
            matrix.log.line(
                f"stopped after {new_runs} new runs (--max-runs); {matrix.stored_count()} of "
                f"{len(matrix.plan)} planned runs of this worker have a record"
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
                "the worker stops. Fix the cause and run the same command again to resume.",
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
            f"cost={V7.run_cost_usd(record):.4f} USD spent={matrix.ledger.spent():.2f} USD"
        )
        problems = record_problems(record, dry_run=matrix.dry_run)
        if problems:
            matrix.log.line(
                f"!! run {run['name']}: the record contradicts arm H ({'; '.join(problems)}): the "
                "record is stored, because the run was paid, and the worker stops. Find the cause "
                "before you run again.",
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

    Both tags must exist. The base tag must point to the registered commit. The tag of the campaign
    must be a child of it, a commit whose only parent is that commit, and may change only the files
    the registration allows. Then the code that runs differs from rung v6 by the hybrid and nothing
    else.
    """
    commits = {}
    for tag in (V7.BASE_TAG, V7.ARM_TAG):
        found = _git(repo, "rev-parse", "--verify", "--quiet", f"{tag}^{{commit}}")
        if found.returncode != 0:
            return f"cannot find the tag {tag} in {repo}: create the tag first"
        commits[tag] = found.stdout.strip()
    if commits[V7.BASE_TAG] != V7.BASE_COMMIT:
        return (
            f"the tag {V7.BASE_TAG} points to {commits[V7.BASE_TAG][:12]}, but the registration "
            f"fixes the commit {V7.BASE_COMMIT[:12]}"
        )
    parents = _git(repo, "rev-list", "--parents", "-n", "1", commits[V7.ARM_TAG])
    if parents.stdout.split()[1:] != [commits[V7.BASE_TAG]]:
        return (
            f"the tag {V7.ARM_TAG} must point to a child of the tag {V7.BASE_TAG}: a commit whose "
            f"only parent is {commits[V7.BASE_TAG][:12]}"
        )
    changed = _git(repo, "diff", "--name-only", commits[V7.BASE_TAG], commits[V7.ARM_TAG])
    if changed.returncode != 0:
        return (
            f"cannot list the files the tag {V7.ARM_TAG} changes: {changed.stderr.strip()[-200:]}"
        )
    return V7.changed_files_problem(changed.stdout.splitlines())


def prompt_problem(tree: Path) -> str | None:
    """Why the prompt of the exported tree is not the registered one, or ``None``."""
    path = tree / V7.PROMPT_PATH
    if not path.is_file():
        return f"{V7.ARM_TAG} holds no {V7.PROMPT_PATH}"
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != V7.PROMPT_SHA256:
        return (
            f"the prompt of {V7.ARM_TAG} hashes to {digest}, but the registration fixes "
            f"{V7.PROMPT_SHA256}"
        )
    return None


def main(
    argv: list[str] | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    run_once: RunOnce | None = None,
) -> int:
    """Run one worker. ``environ`` and ``run_once`` exist for tests."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--n1", type=Path, default=ROOT / V7.SET_FILES["n1"])
    parser.add_argument("--e1", type=Path, default=ROOT / V7.SET_FILES["e1"])
    parser.add_argument(
        "--campaign",
        choices=REP.CAMPAIGNS,
        default=REP.CAMPAIGN_V7,
        help="the campaign: v7 (folder h) or its replicate (folder h-rep), never pooled",
    )
    parser.add_argument(
        "--out-root",
        type=Path,
        required=True,
        help=f"absolute folder for records, ledgers and logs: {V7.LIVE_FOLDER} "
        f"(or {V7.DRY_FOLDER} with --dry-run), {REP.REPLICATE_LIVE_FOLDER} "
        f"(or {REP.REPLICATE_DRY_FOLDER}) for --campaign replicate",
    )
    parser.add_argument("--worker", type=int, default=0, help="the index of this worker, from 0")
    parser.add_argument("--workers", type=int, default=1, help="how many workers share the plan")
    parser.add_argument("--repo", type=Path, default=ROOT)
    parser.add_argument("--python", type=Path, default=ROOT / ".venv" / "bin" / "python")
    parser.add_argument(
        "--max-runs", type=int, default=None, help="stop cleanly after this many new runs"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="run on the working tree with a stub model: no key, no network, no spend",
    )
    parser.add_argument(
        "--smoke-boxes",
        type=int,
        default=None,
        help="dry run only: the first N boxes of each stratum, one run each",
    )
    args = parser.parse_args(argv)
    env = dict(os.environ if environ is None else environ)
    dry_run = bool(args.dry_run)
    campaign = REP.campaign(args.campaign)

    def refuse(message: str) -> int:
        print(f"!! {message}", file=sys.stderr)
        return EXIT_REFUSED

    if not args.out_root.is_absolute():
        return refuse(
            f"--out-root must be an absolute path, got {args.out_root}: the child runs in an "
            "exported tree, and a relative path would write its record there"
        )
    wanted = campaign.dry_folder if dry_run else campaign.live_folder
    if (dry_run and not args.out_root.name.endswith(campaign.dry_folder)) or (
        not dry_run and args.out_root.name != campaign.live_folder
    ):
        return refuse(
            f"--out-root {args.out_root} is not a folder of this kind of run: its last folder must "
            f"be '{wanted}', so that dry-run records never mix with live ones"
        )
    if args.smoke_boxes is not None and (not dry_run or args.smoke_boxes < 1):
        return refuse("--smoke-boxes needs --dry-run and a number of boxes of at least 1")
    if args.max_runs is not None and args.max_runs < 1:
        return refuse("--max-runs must be at least 1")
    try:
        # The range check of the shard, before anything starts.
        V7.shard([], args.worker, args.workers)
    except ValueError as exc:
        return refuse(str(exc))
    secrets: list[str] = []
    if dry_run:
        env.pop(KEY_VARIABLE, None)
        limit = V7.TOTAL_LIMIT_USD
    else:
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
                f"the campaign is {V7.TOTAL_LIMIT_USD:.2f} USD."
            )
        try:
            limit = EV.spend_limit_usd(env)
        except ValueError as exc:
            return refuse(str(exc))
        if limit > V7.TOTAL_LIMIT_USD:
            return refuse(
                f"{EV.SPEND_LIMIT_ENV} is {limit:.2f} USD, above the registered limit of "
                f"{V7.TOTAL_LIMIT_USD:.2f} USD"
            )
    try:
        ledger = EV.SpendLedger(args.out_root / V7.ledger_name(args.worker), limit_usd=limit)
        ledger.spent()
        V7.campaign_spent_usd(args.out_root)
    except ValueError as exc:
        return refuse(str(exc))
    python = args.python.absolute()
    if run_once is None and not python.is_file():
        return refuse(f"the interpreter {python} does not exist: run 'uv sync --group agents'")
    committed_at = None
    try:
        ensembles = {"n1": GEN.load(args.n1), "e1": GEN.load(args.e1)}
        V7.check_ensembles(ensembles)
        full_plan = V7.h_plan(ensembles)
        if not dry_run:
            committed_at = (
                REP.amendment_commit_time(args.repo)
                if campaign.mark is not None
                else V7.amendment_commit_time(args.repo)
            )
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as exc:
        return refuse(f"{type(exc).__name__}: {exc}")
    if committed_at is not None and datetime.now(UTC) < committed_at:
        return refuse(
            f"the clock reads {datetime.now(UTC).isoformat()}, which precedes the "
            f"{campaign.log_label} amendment commit at {committed_at.isoformat()}: a record would "
            "predate its registration"
        )
    planned = smoke_plan(full_plan, args.smoke_boxes) if args.smoke_boxes else full_plan
    own = V7.shard(planned, args.worker, args.workers)
    log = MatrixLog(args.out_root / V7.log_name(args.worker), secrets)
    matrix = Matrix(
        plan=own,
        known=full_plan,
        out_root=args.out_root,
        ledger=ledger,
        log=log,
        worker=args.worker,
        workers=args.workers,
        limit_usd=limit,
        dry_run=dry_run,
        campaign=campaign,
    )
    mixed = folder_kind_problem(args.out_root, dry_run=dry_run, campaign=campaign)
    if mixed is not None:
        return refuse(mixed)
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
            f"a stored record contradicts arm H: {contradicting[0]}. Find the cause before you "
            "run again"
        )
    run_once = run_once or (_dry_run if dry_run else _live_run)
    switch = "--stub-model" if dry_run else "--hybrid"
    with tempfile.TemporaryDirectory(prefix="v7-tree-") as tmp:
        if dry_run:
            tree = args.repo.absolute()
            head = _git(args.repo, "rev-parse", "HEAD")
            rung_sha = head.stdout.strip() if head.returncode == 0 else "working-tree"
        else:
            problem = tag_problem(args.repo)
            if problem is not None:
                return refuse(problem)
            tree = Path(tmp) / "tree"
            # The commit the tag points to, so an annotated tag gives the commit SHA.
            rung_sha = EV.export_tree(args.repo, f"{V7.ARM_TAG}^{{commit}}", tree)
            problem = prompt_problem(tree)
            if problem is not None:
                return refuse(problem)
        live_script = tree / "scripts" / "analyst_live_run.py"
        if not live_script.is_file():
            return refuse(f"{tree} holds no scripts/analyst_live_run.py")
        if switch not in live_script.read_text(encoding="utf-8"):
            return refuse(
                f"the scripts/analyst_live_run.py of {tree} has no {switch} switch: use the tag "
                f"{V7.ARM_TAG}"
            )
        matrix.reconcile_ledger()
        kind = "dry run" if dry_run else f"tag={V7.ARM_TAG}"
        if committed_at is None:
            registration = "no registration check"
        else:
            registration = f"registration commit {committed_at.isoformat()}"
        log.line(
            f"{campaign.log_label} matrix: arm=H worker={args.worker} of {args.workers} {kind} "
            f"sha={rung_sha[:12]} {registration}; {len(own)} runs for this worker of "
            f"{len(planned)} planned, {matrix.stored_count()} already stored"
        )
        all_workers = V7.campaign_spent_usd(args.out_root)
        log.line(
            f"spend limit {limit:.2f} USD, estimated spent by this worker "
            f"{ledger.spent():.2f} USD, by all workers {all_workers:.2f} USD"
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
    if code == EXIT_OK and matrix.stored_count() == len(own):
        log.line(f"OK: {len(own)} runs of worker {args.worker} have a record under {args.out_root}")
    return code


if __name__ == "__main__":
    sys.exit(main())
