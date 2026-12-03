# SPDX-License-Identifier: EUPL-1.2
"""Run the registered analyst evaluation and print its raw tallies (issue 34, AT-06).

The protocol in ``docs/analyst-evaluation-protocol.md`` is the contract. This runner exports one
rung with ``git archive``, runs ``scripts/analyst_live_run.py`` on that export, and tallies the
records it writes. The tally code imports without a provider call, so the registration, the
not-scored causes and the Wilson interval are testable offline.

A run with zero model calls, a provider error or a rate limit is not scored. The tally counts it by
cause and never as ``no_failure_found``; the runner replaces it up to three times per cell. The
protocol commit must precede every record, so a run made before registration is refused.

The provider key comes from the environment and is never placed in argv. Child output and the
written records are redacted before they are printed or kept.

    .venv/bin/python scripts/analyst_eval.py --rung <commit> --box full --effort low \
        --runs 10 --out-dir runs/eval-v3-full-low

Live runs need the owner's authorization and a stated budget. This script makes no provider call of
its own; the child script does, and only when the caller runs it.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import random
import statistics
import subprocess
import sys
import tarfile
import tempfile
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PROTOCOL_PATH = Path("docs/analyst-evaluation-protocol.md")
MODEL_ID = "qwen/qwen3.8-27b"
TEMPERATURE = 0.2
RUNS_PER_CELL = 10
MAX_REPLACEMENTS = 3
MAX_LIVE_RUNS = 160
TOKEN_BUDGET = 1_900_000
BASELINE_SEEDS = tuple(range(100))
RUNGS = ("v0", "v1", "v2", "v3")
BOXES = {
    "full": (0.0, 90.0, -1.2, 1.2),
    "off-lattice": (0.0, 60.0, -1.2, 1.2),
}
EFFORTS = ("none", "default", "low", "medium", "high")
NOT_SCORED_CAUSES = ("zero_model_calls", "provider_error", "rate_limit")
REDACTED = "[redacted]"


def wilson_95(k: int, n: int) -> tuple[float, float]:
    """The Wilson 95 percent interval for ``k`` successes in ``n`` trials.

    The protocol prints three decimals. The lower bound is rounded and the upper bound is
    truncated, which gives its registered values: 0 of 10 is [0, 0.277], 5 of 10 is
    [0.237, 0.763] and 10 of 10 is [0.722, 1].
    """
    if n <= 0:
        return (0.0, 1.0)
    if k < 0 or k > n:
        raise ValueError(f"{k} successes in {n} trials is not a proportion")
    z = 1.96
    proportion = k / n
    denominator = 1.0 + z * z / n
    centre = (proportion + z * z / (2 * n)) / denominator
    half = z * math.sqrt(proportion * (1 - proportion) / n + z * z / (4 * n * n)) / denominator
    low = max(0.0, centre - half)
    high = min(1.0, centre + half)
    return (round(low, 3), math.floor(high * 1000) / 1000)


def not_scored_cause(record: Mapping[str, Any]) -> str | None:
    """Why a record is not scored, or ``None`` when it counts."""
    budget = record.get("budget")
    used: Any = None
    if isinstance(budget, Mapping):
        requests = budget.get("model_requests")
        if isinstance(requests, Mapping):
            used = requests.get("used")
    if used == 0:
        return "zero_model_calls"
    status = record.get("status")
    if status == "provider_error":
        return "provider_error"
    if status == "provider_rate_limited":
        return "rate_limit"
    return None


def parse_timestamp(value: str) -> datetime:
    """Parse an ISO-8601 timestamp with a timezone and return it in UTC."""
    if not isinstance(value, str):
        raise ValueError("timestamp must be a string")
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        raise ValueError(f"timestamp has no timezone: {value!r}")
    return parsed.astimezone(UTC)


def _clean_env() -> dict[str, str]:
    return {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}


def protocol_commit_time(repo: Path, path: Path = PROTOCOL_PATH) -> datetime:
    """The committer time of the first commit of the protocol file."""
    result = subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "log",
            "--follow",
            "--format=%cI",
            "--reverse",
            "--",
            str(path),
        ],
        check=True,
        text=True,
        capture_output=True,
        env=_clean_env(),
    )
    commits = [line for line in result.stdout.splitlines() if line.strip()]
    if not commits:
        raise ValueError(f"{path} has no commit: register the protocol before any run")
    return parse_timestamp(commits[0])


def check_registration(record: Mapping[str, Any], committed_at: datetime) -> None:
    """Refuse a record that started before the protocol's first commit."""
    started = record.get("started_at")
    if not isinstance(started, str):
        raise ValueError("record has no started_at: it cannot show registration")
    if parse_timestamp(started) < committed_at:
        raise ValueError(
            f"record started_at {started} precedes the protocol commit {committed_at.isoformat()}"
        )


def _measured(record: Mapping[str, Any]) -> list[Any]:
    measured = record.get("measured")
    return list(measured) if isinstance(measured, list | tuple) else []


def _requests(record: Mapping[str, Any]) -> int:
    budget = record.get("budget")
    if isinstance(budget, Mapping):
        requests = budget.get("model_requests")
        if isinstance(requests, Mapping):
            used = requests.get("used")
            if type(used) is int:
                return used
    return 0


def _tokens(record: Mapping[str, Any]) -> int:
    usage = record.get("usage")
    if isinstance(usage, Mapping):
        total = usage.get("totalTokens")
        if type(total) is int:
            return total
    return 0


def _first_violation(measured: Sequence[Any]) -> int | None:
    for index, row in enumerate(measured, start=1):
        if isinstance(row, Mapping) and row.get("verdict") == "violated":
            return index
    return None


def agent_evaluations(record: Mapping[str, Any]) -> int:
    """The evaluations the agent requested, falling back to the measured rows."""
    comparison = record.get("comparison")
    if isinstance(comparison, Mapping):
        requested = comparison.get("agent_evaluations_requested")
        if type(requested) is int:
            return requested
    return len(_measured(record))


def tally(
    records: Sequence[Mapping[str, Any]], *, protocol_committed_at: datetime | None = None
) -> dict[str, Any]:
    """Raw counts for one cell. A not-scored record never counts as a miss."""
    rows = list(records)
    not_scored = {cause: 0 for cause in NOT_SCORED_CAUSES}
    scored = 0
    k = 0
    no_failure_found = 0
    model_analyses = 0
    requests = 0
    tokens = 0
    first_violations: list[int] = []
    for record in rows:
        if protocol_committed_at is not None:
            check_registration(record, protocol_committed_at)
        cause = not_scored_cause(record)
        if cause is not None:
            not_scored[cause] += 1
            continue
        scored += 1
        measured = _measured(record)
        if any(isinstance(row, Mapping) and row.get("verdict") == "violated" for row in measured):
            k += 1
        if record.get("outcome") == "no_failure_found":
            no_failure_found += 1
        if record.get("analysis") is not None:
            model_analyses += 1
        requests += _requests(record)
        tokens += _tokens(record)
        first = _first_violation(measured)
        if first is not None:
            first_violations.append(first)
    return {
        "records": len(rows),
        "scored": scored,
        "n": scored,
        "k": k,
        "no_failure_found": no_failure_found,
        "not_scored": not_scored,
        "not_scored_total": sum(not_scored.values()),
        "model_analyses": model_analyses,
        "model_analysis_share": model_analyses / scored if scored else None,
        "requests": requests,
        "tokens": tokens,
        "evaluations_to_first_violation": first_violations,
        "median_evaluations_to_first_violation": (
            statistics.median(first_violations) if first_violations else None
        ),
    }


def evaluation_cells() -> list[dict[str, Any]]:
    """The 12 registered cells: 8 at the default effort and 4 extra v3 cells."""
    cells = [
        {"rung": rung, "box": box, "effort": "low", "runs": RUNS_PER_CELL}
        for rung in RUNGS
        for box in BOXES
    ]
    for box in BOXES:
        for effort in ("none", "medium"):
            cells.append({"rung": "v3", "box": box, "effort": effort, "runs": RUNS_PER_CELL})
    return cells


def declared_grid(box: Sequence[float]) -> tuple[tuple[float, ...], tuple[float, ...]]:
    """Seven evenly spaced angles by the minimum, middle and maximum offset of ``box``."""
    angle_low, angle_high, offset_low, offset_high = box
    angles = tuple(angle_low + (angle_high - angle_low) * index / 6 for index in range(7))
    offsets = (
        offset_low,
        offset_low + (offset_high - offset_low) / 2,
        offset_high,
    )
    return angles, offsets


def grid_baseline(measure: Callable[[Any], Any], box: Sequence[float]) -> dict[str, Any]:
    """The declared 7 by 3 grid of the box, measured through the verifier."""
    from tolerance_arena import verify as v

    angles, offsets = declared_grid(box)
    sweep = v.sweep(angles, offsets, measure)
    return {
        "method": "declared 7 by 3 grid",
        "angles_deg": list(angles),
        "offsets_mm": list(offsets),
        "evaluations": sweep.points_evaluated,
        "violated": sweep.violated,
        "conclusion": sweep.campaign_conclusion,
        "smallest_gap_mm": sweep.minimum_measured_distance_mm,
        "found_violation": sweep.violated > 0,
    }


def random_baseline(
    measure: Callable[[Any], Any],
    box: Sequence[float],
    evaluations: int,
    seeds: Sequence[int] = BASELINE_SEEDS,
) -> dict[str, Any]:
    """Uniform random sampling with ``evaluations`` poses per seed, measured by the verifier."""
    from tolerance_arena import verify as v

    runs: list[dict[str, Any]] = []
    for seed in seeds:
        rng = random.Random(seed)
        poses = [
            (rng.uniform(box[0], box[1]), rng.uniform(box[2], box[3])) for _ in range(evaluations)
        ]
        results = [
            v.evaluate(v.Scenario(angle_deg=angle, offset_mm=offset), measure)
            for angle, offset in poses
        ]
        gaps = [result.minimum_distance_mm for result in results]
        known = [gap for gap in gaps if gap is not None]
        violated = sum(1 for result in results if result.requirement_verdict == "violated")
        runs.append(
            {
                "seed": seed,
                "evaluations": evaluations,
                "violated": violated,
                "found_violation": violated > 0,
                "smallest_gap_mm": min(known) if known else None,
            }
        )
    found = sum(1 for run in runs if run["found_violation"])
    return {
        "method": "uniform random sampling",
        "seeds": len(runs),
        "evaluations_per_seed": evaluations,
        "k": found,
        "n": len(runs),
        "wilson_95": wilson_95(found, len(runs)),
        "runs": runs,
    }


def median_agent_evaluations(records: Sequence[Mapping[str, Any]]) -> int:
    values = sorted(
        agent_evaluations(record) for record in records if not_scored_cause(record) is None
    )
    if not values:
        return 0
    return int(statistics.median(values))


def redact(text: str, secrets: Sequence[str]) -> str:
    for secret in secrets:
        if secret:
            text = text.replace(secret, REDACTED)
    return text


def _redact_json(value: Any, secrets: Sequence[str]) -> Any:
    if isinstance(value, str):
        return redact(value, secrets)
    if isinstance(value, Mapping):
        return {
            _redact_json(key, secrets): _redact_json(item, secrets) for key, item in value.items()
        }
    if isinstance(value, list | tuple):
        return [_redact_json(item, secrets) for item in value]
    return value


def export_tree(repo: Path, commit: str, destination: Path) -> str:
    """Export ``commit`` with ``git archive`` and return its full SHA."""
    repo = Path(repo)
    destination = Path(destination)
    sha = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", commit],
        check=True,
        text=True,
        capture_output=True,
        env=_clean_env(),
    ).stdout.strip()
    destination.mkdir(parents=True, exist_ok=True)
    archive = destination.parent / f"{destination.name}-{sha[:12]}.tar"
    subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "archive",
            "--format=tar",
            "--output",
            str(archive),
            sha,
        ],
        check=True,
        env=_clean_env(),
    )
    with tarfile.open(archive) as bundle:
        bundle.extractall(destination, filter="data")
    archive.unlink()
    return sha


def run_live_once(
    *,
    tree: Path,
    out_path: Path,
    box: Sequence[float],
    effort: str,
    python: Path,
    env: Mapping[str, str],
    secrets: Sequence[str],
) -> tuple[int, str]:
    """Run the live script once on an exported tree. The key never enters argv."""
    args = [
        str(python),
        "scripts/analyst_live_run.py",
        "--out",
        str(out_path),
        "--angle-range",
        str(box[0]),
        str(box[1]),
        "--offset-range",
        str(box[2]),
        str(box[3]),
    ]
    child_env = {key: value for key, value in env.items() if not key.startswith("GIT_")}
    child_env["TOLERANCE_ARENA_REASONING_EFFORT"] = effort
    child_env["PYTHONDONTWRITEBYTECODE"] = "1"
    # The venv's editable install points at the main checkout. Without this line every rung would
    # import main's code, and the four rungs would be one rung under four names.
    child_env["PYTHONPATH"] = str(tree / "src")
    completed = subprocess.run(
        args,
        cwd=tree,
        env=child_env,
        text=True,
        capture_output=True,
    )
    return completed.returncode, redact(completed.stdout + completed.stderr, secrets)


def run_cell(
    *,
    tree: Path,
    rung_sha: str,
    box_name: str,
    effort: str,
    runs: int,
    out_dir: Path,
    python: Path,
    env: Mapping[str, str],
    protocol_committed_at: datetime | None = None,
    run_once: Callable[..., tuple[int, str]] | None = None,
) -> dict[str, Any]:
    """Run one cell, replacing each not-scored run at most three times."""
    if box_name not in BOXES:
        raise ValueError(f"unknown box {box_name!r}")
    if effort not in EFFORTS:
        raise ValueError(f"unknown reasoning effort {effort!r}")
    box = BOXES[box_name]
    out_dir = Path(out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    secrets = [env[key] for key in ("GROQ_API_KEY",) if env.get(key)]
    records: list[dict[str, Any]] = []
    replacements = 0
    attempts = 0
    while True:
        scored = sum(1 for record in records if not_scored_cause(record) is None)
        if scored >= runs:
            break
        if attempts >= runs + MAX_REPLACEMENTS:
            break
        attempts += 1
        raw = out_dir / f".raw-{attempts:02d}.json"
        if run_once is None:
            _, output = run_live_once(
                tree=tree,
                out_path=raw,
                box=box,
                effort=effort,
                python=python,
                env=env,
                secrets=secrets,
            )
        else:
            _, output = run_once(attempt=attempts, out=raw)
        output = redact(output, secrets)
        if output:
            print(output, end="" if output.endswith("\n") else "\n")
        if not raw.is_file():
            raise RuntimeError(f"the live run wrote no record: {output[-300:]}")
        record = json.loads(raw.read_text(encoding="utf-8"))
        raw.unlink()
        if not isinstance(record, dict):
            raise ValueError("the live run wrote a record that is not a JSON object")
        if protocol_committed_at is not None:
            check_registration(record, protocol_committed_at)
        record["rung_sha"] = rung_sha
        record["evaluation_cell"] = {"box": box_name, "effort": effort}
        cleaned = _redact_json(record, secrets)
        final = out_dir / f"{rung_sha[:12]}-{box_name}-{effort}-{attempts:02d}.json"
        final.write_text(
            json.dumps(cleaned, indent=2, allow_nan=False) + "\n",
            encoding="utf-8",
        )
        records.append(record)
        if not_scored_cause(record) is not None:
            if replacements >= MAX_REPLACEMENTS:
                break
            replacements += 1
    return {
        "rung_sha": rung_sha,
        "box": box_name,
        "effort": effort,
        "runs": runs,
        "attempts": attempts,
        "replacements": replacements,
        "records": records,
        "scored": sum(1 for record in records if not_scored_cause(record) is None),
        "protocol_committed_at": protocol_committed_at,
    }


def format_report(
    *,
    cell: Mapping[str, Any],
    records: Sequence[Mapping[str, Any]],
    grid: Mapping[str, Any],
    random_result: Mapping[str, Any],
    protocol_committed_at: datetime,
) -> str:
    """Raw k of n, Wilson intervals, secondary metrics and the two baselines."""
    tallied = tally(records, protocol_committed_at=protocol_committed_at)
    scored = tallied["scored"]
    low, high = wilson_95(tallied["k"], scored) if scored else (0.0, 1.0)
    random_low, random_high = random_result.get("wilson_95", (0.0, 1.0))
    if scored and random_result.get("n"):
        overlap = not (high < random_low or random_high < low)
        comparison = "no difference detected" if overlap else "intervals do not overlap"
    else:
        comparison = "no difference detected"
    share = tallied["model_analysis_share"]
    share_text = "n/a" if share is None else f"{share:.3f}"
    median_first = tallied["median_evaluations_to_first_violation"]
    lines = [
        f"cell: rung={cell['rung']} box={cell['box']} effort={cell['effort']} "
        f"planned_runs={cell['runs']}",
        f"protocol first commit: {protocol_committed_at.isoformat()}",
        f"agent: {tallied['k']} of {scored} scored runs measured a violated pose "
        f"(Wilson 95% [{low:.3f}, {high:.3f}])",
        f"not scored: zero_model_calls={tallied['not_scored']['zero_model_calls']} "
        f"provider_error={tallied['not_scored']['provider_error']} "
        f"rate_limit={tallied['not_scored']['rate_limit']}; "
        f"replacements={cell.get('replacements', 0)}",
        f"secondary: median evaluations to first violation={median_first}; "
        f"model-written FailureAnalysis={tallied['model_analyses']} of {scored} "
        f"(share {share_text}); requests={tallied['requests']}; tokens={tallied['tokens']}",
        f"grid baseline: {grid.get('evaluations')} evaluations, "
        f"found_violation={grid.get('found_violation')}, "
        f"smallest_gap_mm={grid.get('smallest_gap_mm')}",
        f"random baseline: {random_result.get('k')} of {random_result.get('n')} seeds "
        f"found a violation, evaluations per seed={random_result.get('evaluations_per_seed')} "
        f"(Wilson 95% [{random_low:.3f}, {random_high:.3f}])",
        f"comparison: {comparison}",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--rung", required=True, help="commit of the rung to export and run")
    parser.add_argument("--box", choices=tuple(BOXES), default="full")
    parser.add_argument("--effort", choices=EFFORTS, default="low")
    parser.add_argument("--runs", type=int, default=RUNS_PER_CELL)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--repo", type=Path, default=ROOT)
    parser.add_argument("--python", type=Path, default=ROOT / ".venv" / "bin" / "python")
    parser.add_argument("--protocol", type=Path, default=PROTOCOL_PATH)
    args = parser.parse_args(argv)
    if args.runs < 1:
        print("!! --runs must be at least 1")
        return 2
    try:
        committed_at = protocol_commit_time(args.repo, args.protocol)
        args.out_dir.mkdir(parents=True, exist_ok=True)
        env = dict(os.environ)
        with tempfile.TemporaryDirectory(prefix=".analyst-eval-", dir=args.out_dir) as tmp:
            tree = Path(tmp) / "tree"
            rung_sha = export_tree(args.repo, args.rung, tree)
            result = run_cell(
                tree=tree,
                rung_sha=rung_sha,
                box_name=args.box,
                effort=args.effort,
                runs=args.runs,
                out_dir=args.out_dir,
                python=args.python.absolute(),
                env=env,
                protocol_committed_at=committed_at,
            )
        from tolerance_arena.worker import CadWorker

        median_evaluations = median_agent_evaluations(result["records"])
        with CadWorker() as worker:
            grid = grid_baseline(worker.measure, BOXES[args.box])
            random_result = (
                random_baseline(worker.measure, BOXES[args.box], median_evaluations)
                if median_evaluations
                else {
                    "k": 0,
                    "n": 0,
                    "evaluations_per_seed": 0,
                    "wilson_95": (0.0, 1.0),
                }
            )
        print(
            format_report(
                cell={**result, "rung": args.rung},
                records=result["records"],
                grid=grid,
                random_result=random_result,
                protocol_committed_at=committed_at,
            )
        )
    except Exception as exc:
        print(f"!! {type(exc).__name__}: {exc}")
        return 2
    return 0 if result["scored"] >= args.runs else 1


if __name__ == "__main__":
    sys.exit(main())
