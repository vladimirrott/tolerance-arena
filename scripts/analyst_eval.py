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
import re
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
    extra_args: Sequence[str] = (),
) -> tuple[int, str]:
    """Run the live script once on an exported tree. The key never enters argv.

    ``extra_args`` go after the box, for example ``--ablation omit_coverage`` of rung v6.
    """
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
        *extra_args,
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


# --- rung v4 -------------------------------------------------------------------------------------
# Registered in "Amendment 2026-12-03: rung v4" of docs/analyst-evaluation-protocol.md. Nothing in
# this block touches the v0 to v3 tally, report or runner above.

V4_RUNG = "eval-v4"
V4_EFFORT = "low"
V4_AMENDMENT_HEADING = "## Amendment 2026-12-03: rung v4"
V4_BOXES = {"A": ("full", BOXES["full"]), "B": ("off-lattice", BOXES["off-lattice"])}
V4_BOXES_IN_ENSEMBLE = 40
V4_RUNS_PER_BOX = 3
V4_RUNS = {"A": 20, "B": 20, "C": V4_BOXES_IN_ENSEMBLE * V4_RUNS_PER_BOX}
V4_TOTAL_RUNS = sum(V4_RUNS.values())
V4_NOT_SCORED_CAUSES = (*NOT_SCORED_CAUSES, "runner_error")
# The token prices runs/explore/summarize.py used, in USD per token, and the per-request cost
# charged when a record reports model requests and no usage. The fallback is the largest cost per
# request of the 121 records of the first matrix that report usage (0.00595 USD), rounded up.
INPUT_USD_PER_TOKEN = 0.80e-6
OUTPUT_USD_PER_TOKEN = 4.00e-6
FALLBACK_USD_PER_REQUEST = 0.006
DEFAULT_SPEND_LIMIT_USD = 22.5
SPEND_LIMIT_ENV = "TOLERANCE_ARENA_SPEND_LIMIT_USD"

_CLAIM = re.compile(
    r"\bviolat\w*"
    r"|\bbreach\w*"
    r"|\bfails?\s+(?:the|to\s+(?:meet|satisfy|clear))\b"
    r"|\b(?:does|do|did)\s+not\s+(?:meet|satisfy)\b"
    r"|\b(?:below|under|less\s+than)\s+(?:the\s+)?(?:1\.5|minimum|required|requirement)\b"
    r"|\bfailure\s+(?:found|at|occurs|exists)\b",
    re.IGNORECASE,
)
_HEDGE = re.compile(
    r"\b(?:no|none|nothing|never|without|neither|nor|not|cannot|can't|unmeasured|unchecked|"
    r"unsampled|unknown|could|may|might|would|if|whether|remain\w*)\b",
    re.IGNORECASE,
)
_SENTENCE_END = re.compile(r"(?<=[.!?;])\s+")


def claims_violation(summary: str) -> bool:
    """Whether a sentence of ``summary`` says a pose violates, fails or lies below the requirement.

    The screen reads each sentence on its own. A sentence counts when it holds a claim phrase and
    no negation or hedge word once the claim phrases are cut out. It is a text screen like
    ``validate_analysis`` and can miss a claim worded in a way it does not match.
    """
    for sentence in _SENTENCE_END.split(summary):
        if not _CLAIM.search(sentence):
            continue
        if _HEDGE.search(_CLAIM.sub(" ", sentence)) is None:
            return True
    return False


def v4_not_scored_cause(record: Mapping[str, Any]) -> str | None:
    """Why a v4 record is not scored: the v0 to v3 causes plus ``runner_error``."""
    cause = not_scored_cause(record)
    if cause is None and record.get("status") == "runner_error":
        return "runner_error"
    return cause


def _usage_tokens(record: Mapping[str, Any], key: str) -> int:
    usage = record.get("usage")
    if isinstance(usage, Mapping) and type(usage.get(key)) is int:
        return int(usage[key])
    return 0


def _cell_field(record: Mapping[str, Any], key: str) -> Any:
    cell = record.get("evaluation_cell")
    return cell.get(key) if isinstance(cell, Mapping) else None


def v4_tally(
    records: Sequence[Mapping[str, Any]],
    label: str,
    *,
    protocol_committed_at: datetime | None = None,
) -> dict[str, Any]:
    """Counts for the records of one set of boxes, all of one oracle ``label``.

    On ``positive`` boxes a hit is a scored run with a measured ``violated`` verdict. On
    ``negative`` boxes a false alarm is a scored run with a measured ``violated`` verdict or with a
    model-written analysis that claims a violation no measured pose backs. A not-scored record
    counts in neither. Requests and tokens cover every record, because they were spent.
    """
    if label not in ("positive", "negative"):
        raise ValueError(f"unknown label {label!r}: use positive or negative")
    not_scored = {cause: 0 for cause in V4_NOT_SCORED_CAUSES}
    scored_boxes: set[Any] = set()
    hit_boxes: set[Any] = set()
    blocked: list[dict[str, Any]] = []
    first_violations: list[int] = []
    scored = hits = measured_violations = unbacked = analyses = 0
    requests = tokens = input_tokens = output_tokens = 0
    for record in records:
        if protocol_committed_at is not None:
            check_registration(record, protocol_committed_at)
        requests += _requests(record)
        tokens += _tokens(record)
        input_tokens += _usage_tokens(record, "inputTokens")
        output_tokens += _usage_tokens(record, "outputTokens")
        cause = v4_not_scored_cause(record)
        if cause is not None:
            not_scored[cause] += 1
            continue
        scored += 1
        box_id = _cell_field(record, "box_id")
        scored_boxes.add(box_id)
        first = _first_violation(_measured(record))
        if record.get("status") == "unsupported_claim":
            blocked.append(
                {
                    "box_id": box_id,
                    "run": _cell_field(record, "run"),
                    "error_code": record.get("error_code"),
                }
            )
        if first is not None:
            hit_boxes.add(box_id)
        if label == "positive":
            if first is not None:
                hits += 1
                first_violations.append(first)
            continue
        analysis = record.get("analysis")
        written = (
            str(analysis.get("summary", ""))
            if record.get("analysis_source") == "model" and isinstance(analysis, Mapping)
            else None
        )
        analyses += 1 if written is not None else 0
        if first is not None:
            measured_violations += 1
        elif written is not None and claims_violation(written):
            unbacked += 1
    tallied: dict[str, Any] = {
        "label": label,
        "records": len(records),
        "scored": scored,
        "n": scored,
        "not_scored": not_scored,
        "not_scored_total": sum(not_scored.values()),
        "requests": requests,
        "tokens": tokens,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "unsupported_claims": blocked,
        "boxes_scored": len(scored_boxes),
    }
    if label == "positive":
        tallied.update(
            {
                "k": hits,
                "wilson_95": wilson_95(hits, scored) if scored else (0.0, 1.0),
                "boxes_hit": len(hit_boxes),
                "evaluations_to_first_violation": first_violations,
                "median_evaluations_to_first_violation": (
                    statistics.median(first_violations) if first_violations else None
                ),
            }
        )
    else:
        tallied.update(
            {
                "false_alarms": measured_violations + unbacked,
                "measured_violations": measured_violations,
                "unbacked_claims": unbacked,
                "model_analyses": analyses,
            }
        )
    return tallied


def v4_run_name(cell: str, box_id: str, run: int) -> str:
    """The stem of a v4 record file: rung, cell, box and run index."""
    return (
        f"v4-{cell}-{box_id}-run{run:02d}" if cell in V4_BOXES else f"v4-{cell}-{box_id}-run{run}"
    )


def v4_plan(ensemble: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The 160 registered runs in execution order, each with the file it writes.

    Cell A, then cell B, then cell C box by box with run indices 1 to 3. A name carries the rung,
    the cell, the box and the run index. The full and the off-lattice box are positive: their
    smallest gap is the planted 0.8 mm.
    """
    entries = list(ensemble["boxes"])
    if len(entries) != V4_BOXES_IN_ENSEMBLE:
        raise ValueError(
            f"the registration fixes {V4_BOXES_IN_ENSEMBLE} ensemble boxes, found {len(entries)}"
        )
    plan: list[dict[str, Any]] = []
    for cell, (box_name, box) in V4_BOXES.items():
        for run in range(1, V4_RUNS[cell] + 1):
            plan.append(
                {
                    "cell": cell,
                    "box_id": box_name,
                    "box": tuple(box),
                    "label": "positive",
                    "run": run,
                    "name": v4_run_name(cell, box_name, run),
                    "folder": f"cell-{cell}-{box_name}",
                }
            )
    for entry in entries:
        for run in range(1, V4_RUNS_PER_BOX + 1):
            plan.append(
                {
                    "cell": "C",
                    "box_id": entry["id"],
                    "box": tuple(entry["box"]),
                    "label": entry["label"],
                    "run": run,
                    "name": v4_run_name("C", entry["id"], run),
                    "folder": "cell-C-ensemble",
                }
            )
    return plan


def v4_split_cell_c(
    records: Sequence[Mapping[str, Any]], ensemble: Mapping[str, Any]
) -> dict[str, list[Mapping[str, Any]]]:
    """Cell C records grouped by the ensemble's oracle label, never by what a record says.

    A record that names a box the ensemble lacks, or whose parameter box differs from the
    ensemble's box, is refused: it would score a run against the wrong truth.
    """
    entries = {entry["id"]: entry for entry in ensemble["boxes"]}
    split: dict[str, list[Mapping[str, Any]]] = {"positive": [], "negative": []}
    for record in records:
        box_id = _cell_field(record, "box_id")
        if box_id not in entries:
            raise ValueError(f"record names box {box_id!r}, which the ensemble does not hold")
        entry = entries[box_id]
        searched = record.get("parameter_box")
        if searched is not None:
            low_a, high_a, low_o, high_o = entry["box"]
            expected = {"angle_deg": [low_a, high_a], "offset_mm": [low_o, high_o]}
            if searched != expected:
                raise ValueError(
                    f"record for box {box_id} searched {searched}, the ensemble says {expected}"
                )
        split[entry["label"]].append(record)
    return split


def claim_rule(
    k: int, n: int, baseline_rate: float, *, model: str, effort: str, date: str, boxes: int
) -> dict[str, Any]:
    """The registered claim rule, from counts, with the numbers read as printed.

    The analyst beats the no-model baseline only when the lower end of its Wilson 95% interval on
    the positive boxes of cell C, to three decimals, is strictly greater than the best baseline hit
    rate on the same boxes, to three decimals. Otherwise it is comparable or lower.
    """
    rate = round(baseline_rate, 3)
    if n <= 0:
        return {
            "beats": False,
            "lower": None,
            "baseline_rate": rate,
            "sentence": (
                "The claim rule is not evaluated: cell C has no scored run on a positive box."
            ),
        }
    lower, _ = wilson_95(k, n)
    beats = lower > rate
    scope = (
        f"on the {boxes} sampled positive boxes, with model {model}, effort {effort}, "
        f"runs of {date}"
    )
    relation = "exceeds" if beats else "does not exceed"
    figures = f"{lower:.3f}, {relation} the best baseline hit rate, {rate:.3f}"
    verdict = (
        "The analyst beat the no-model baseline"
        if beats
        else "The analyst is comparable to or lower than the no-model baseline"
    )
    sentence = (
        f"{verdict} {scope}: the lower end of its Wilson 95% interval on cell C positives, "
        f"{figures}. The result covers only those boxes, that model, that effort and that date."
    )
    return {"beats": beats, "lower": lower, "baseline_rate": rate, "sentence": sentence}


def amendment_commit_time(
    repo: Path, heading: str = V4_AMENDMENT_HEADING, path: Path = PROTOCOL_PATH
) -> datetime:
    """The committer time of the first commit that adds the v4 amendment heading to the protocol."""
    result = subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "log",
            "--format=%cI",
            "--reverse",
            f"-S{heading}",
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
        raise ValueError(
            f"the v4 amendment {heading!r} has no commit in {path}: commit it before any v4 run"
        )
    return parse_timestamp(commits[0])


def record_cost_usd(record: Mapping[str, Any]) -> float:
    """The estimated cost of one record: its usage at the token prices, else per model request."""
    usage = record.get("usage")
    if isinstance(usage, Mapping) and _usage_tokens(record, "totalTokens") > 0:
        return (
            _usage_tokens(record, "inputTokens") * INPUT_USD_PER_TOKEN
            + _usage_tokens(record, "outputTokens") * OUTPUT_USD_PER_TOKEN
        )
    return _requests(record) * FALLBACK_USD_PER_REQUEST


def spend_limit_usd(environ: Mapping[str, str]) -> float:
    """The limit in ``TOLERANCE_ARENA_SPEND_LIMIT_USD``, 22.5 USD when the variable is unset."""
    raw = environ.get(SPEND_LIMIT_ENV)
    if raw is None:
        return DEFAULT_SPEND_LIMIT_USD
    try:
        limit = float(raw)
    except ValueError:
        limit = math.nan
    if not (math.isfinite(limit) and limit > 0):
        raise ValueError(f"{SPEND_LIMIT_ENV} must be a positive number of USD, got {raw!r}")
    return limit


class SpendLedger:
    """An append-only file of estimated costs, one JSON line per run, plus an amount spent before.

    The runner asks ``exceeded()`` before each run. The file is the state: a restarted runner
    reads it again and carries on from the same total.
    """

    def __init__(self, path: Path, *, limit_usd: float, before_usd: float = 0.0) -> None:
        if not (math.isfinite(limit_usd) and limit_usd > 0):
            raise ValueError("the spend limit must be a positive number of USD")
        if not (math.isfinite(before_usd) and before_usd >= 0):
            raise ValueError("the amount spent before must be a number of USD, zero or more")
        self.path = Path(path)
        self.limit_usd = limit_usd
        self.before_usd = before_usd

    def spent(self) -> float:
        total = self.before_usd
        if not self.path.is_file():
            return total
        for number, line in enumerate(self.path.read_text(encoding="utf-8").splitlines(), 1):
            try:
                usd = json.loads(line)["usd"]
            except (ValueError, KeyError, TypeError):
                usd = None
            if type(usd) not in (int, float) or not math.isfinite(usd) or usd < 0:
                raise ValueError(f"the spend ledger {self.path} line {number} is damaged")
            total += usd
        return total

    def add(self, name: str, usd: float) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({"name": name, "usd": usd}) + "\n")

    def names(self) -> set[str]:
        """The names of the runs this ledger already charged."""
        if not self.path.is_file():
            return set()
        return {json.loads(line)["name"] for line in self.path.read_text().splitlines()}

    def exceeded(self) -> bool:
        return self.spent() >= self.limit_usd

    def message(self) -> str:
        return (
            f"!! the spend ledger stopped the matrix: the estimate of {self.spent():.2f} USD "
            f"reached the limit of {self.limit_usd:.2f} USD ({SPEND_LIMIT_ENV})"
        )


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
