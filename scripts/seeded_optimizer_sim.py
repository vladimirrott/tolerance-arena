# SPDX-License-Identifier: EUPL-1.2
"""Simulate an optimiser that starts from the first call of the analyst, offline.

The analyst makes its first call before any result exists: 8 poses. This module takes those 8
recorded poses and their stored gaps, lets a sequential Bayesian optimiser or a Nelder-Mead search
spend 16 more evaluations on what the 8 results show, and counts the attempts that reach a violated
pose within the 24 evaluations. The registration is the protocol section of
``docs/analyst-seeded-optimizer.md``, committed before this file existed.

Every pose after the first call is measured by the analytic oracle through
``make_eval_ensemble.gap_mm``. The module reuses the Gaussian process, the acquisition, the pose log
and the Nelder-Mead step of ``scripts/eval_baselines_adaptive.py`` and changes none of their
settings. It imports no CAD kernel and no model and makes no network call.

Controls: the same two optimisers seeded with 8 random poses and with 8 Sobol poses on every
positive box (300 seeds each). The sequential optimiser seeded with 8 Sobol poses is the sequential
optimiser alone, so it must reproduce the stored counts of ``bo_seq``.

    .venv/bin/python scripts/seeded_optimizer_sim.py --out assets/evaluation/seeded/results.json
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import math
import os
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

# One BLAS thread: see scripts/eval_baselines_adaptive.py. Effective only before numpy loads.
for _name in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_name, "1")

import numpy as np  # noqa: E402
from numpy.typing import NDArray  # noqa: E402

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parent


def _sibling(name: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


AD = _sibling("eval_baselines_adaptive")
GEN = AD.GEN
ADAPT = _sibling("make_adaptive_baselines_report")
REPORT_V5 = _sibling("make_evaluation_report_v5")
V5 = REPORT_V5.V5
EV = V5.EV

Box = Sequence[float]
Oracle = Callable[[float, float], float]
Point = NDArray[np.float64]

SCHEMA = 1
SEED_POSES = 8
BUDGET = AD.BUDGET
ADAPTIVE_POSES = BUDGET - SEED_POSES
SEEDS_PER_BOX = AD.SEEDS
# The kernel-versus-oracle comparison tolerance of src/tolerance_arena/verify.py (a test pins it).
ORACLE_TOLERANCE_MM = 1e-5
# A random stream of its own: 0 to 3 belong to the adaptive baselines.
STREAM_RANDOM = 4
OPTIMISERS = ("bo", "nm")
SEEDINGS = ("random", "sobol")
SETS = AD.SETS
RECORD_DIRS = {
    "n1": "assets/evaluation/v5/n1",
    "e1": "assets/evaluation/v5/e1",
    "v4": "assets/evaluation/v4/cell-C-ensemble",
}
ARMS = {"n1": ("S", "U"), "e1": ("S", "U"), "v4": ("C",)}
RUNS_PER_BOX = {"n1": V5.V5_RUNS_PER_BOX, "e1": V5.V5_RUNS_PER_BOX, "v4": EV.V4_RUNS_PER_BOX}
# Candidate seeds per scored run, so that the attempts on one box carry the seeds 0 to 299.
SEEDS_PER_RUN = {set_id: SEEDS_PER_BOX // RUNS_PER_BOX[set_id] for set_id in SETS}
CALL_KEYS = ("result_id", "angle_deg", "offset_mm", "gap_mm", "verdict")


class FirstCallError(ValueError):
    """A record has no usable first call: no trace, fewer than 8 evaluated poses, or a mismatch."""


class OracleMismatch(RuntimeError):
    """A stored first-call gap or verdict disagrees with the analytic oracle."""


class ReproductionError(RuntimeError):
    """A count that must equal a committed count does not."""


def config(seeds: int = SEEDS_PER_BOX) -> dict[str, Any]:
    """Every setting that decides a number of the results, as plain data."""
    return {
        "budget": BUDGET,
        "seed_poses": SEED_POSES,
        "seeds_per_box": seeds,
        "seeds_per_run": dict(SEEDS_PER_RUN),
        "random_stream": STREAM_RANDOM,
        "oracle_tolerance_mm": ORACLE_TOLERANCE_MM,
        "adaptive_config_sha256": AD.config_sha256(AD.SEEDS),
        "nelder_mead": {"step": AD.NM_STEP, "budget": ADAPTIVE_POSES},
        "optimisers": list(OPTIMISERS),
        "seedings": list(SEEDINGS),
        "sets": {
            set_id: {"records": RECORD_DIRS[set_id], "arms": list(ARMS[set_id])} for set_id in SETS
        },
    }


def config_sha256(seeds: int = SEEDS_PER_BOX) -> str:
    """The SHA-256 of the settings, so a stored result can say which settings produced it."""
    text = json.dumps(config(seeds), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# --- the first call of a record ---


def _tool_results(record: Mapping[str, Any]) -> list[list[dict[str, Any]]]:
    """The result rows of each ``evaluate_scenarios`` tool result, in call order."""
    trace = record.get("trace")
    if not isinstance(trace, list):
        raise FirstCallError("the record has no trace: its first call is unknown")
    calls: list[list[dict[str, Any]]] = []
    for message in trace:
        content = message.get("content") if isinstance(message, Mapping) else None
        for row in content if isinstance(content, list) else []:
            if not isinstance(row, Mapping) or row.get("kind") != "tool_result":
                continue
            text = row.get("text")
            if row.get("status") == "success" and isinstance(text, str):
                if text.startswith('{"results":'):
                    calls.append(list(json.loads(text)["results"]))
    return calls


def first_call(record: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The 8 evaluated results of the first ``evaluate_scenarios`` call, in call order.

    Each row keeps the result id, the angle, the offset, the gap and the verdict the verifier
    returned. The call must hold exactly 8 evaluated poses, and each must appear in the
    ``measured`` list of the record with the same gap, so a record that changed after the call is
    refused.
    """
    calls = _tool_results(record)
    if not calls:
        raise FirstCallError("the record holds no evaluate_scenarios result")
    evaluated = [row for row in calls[0] if row.get("status") == "evaluated"]
    if len(evaluated) != SEED_POSES:
        raise FirstCallError(
            f"the first call holds {len(evaluated)} evaluated poses, the analysis needs "
            f"{SEED_POSES}"
        )
    measured = {row["result_id"]: row for row in EV._measured(record) if isinstance(row, Mapping)}
    rows: list[dict[str, Any]] = []
    for row in evaluated:
        kept = {
            "result_id": row["result_id"],
            "angle_deg": float(row["angle_deg"]),
            "offset_mm": float(row["offset_mm"]),
            "gap_mm": float(row["gap_mm"]),
            "verdict": row["verdict"],
        }
        stored = measured.get(kept["result_id"])
        if stored is None or stored.get("gap_mm") != kept["gap_mm"]:
            raise FirstCallError(
                f"result {kept['result_id']} of the first call is not in the measured list of "
                "the record with the same gap"
            )
        rows.append(kept)
    return rows


def compare_with_oracle(results: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Recompute each stored gap with the oracle and refuse a disagreement.

    A gap that differs from the oracle by more than the tolerance stops the run, and so does a
    pose where the stored verdict, the stored gap and the oracle gap disagree on the hit rule (a
    gap within the ambiguity band of the requirement has the verdict ``indeterminate`` and is no
    hit). The returned counts say how many poses were checked, how many differ at all (in the last
    digits), how many are ``indeterminate`` and the largest difference.
    """
    differ = in_band = 0
    largest = 0.0
    for row in results:
        oracle = GEN.gap_mm(row["angle_deg"], row["offset_mm"])
        difference = abs(oracle - row["gap_mm"])
        if difference > ORACLE_TOLERANCE_MM:
            raise OracleMismatch(
                f"result {row['result_id']}: the stored gap {row['gap_mm']} differs from the "
                f"oracle gap {oracle} by {difference}, more than the tolerance "
                f"{ORACLE_TOLERANCE_MM}"
            )
        verdict_hit = row["verdict"] == "violated"
        if not (verdict_hit == AD.is_hit(row["gap_mm"]) == AD.is_hit(oracle)):
            raise OracleMismatch(
                f"result {row['result_id']}: the stored verdict {row['verdict']!r}, the stored "
                f"gap {row['gap_mm']} and the oracle gap {oracle} disagree on the hit rule"
            )
        differ += 1 if difference > 0.0 else 0
        in_band += 1 if row["verdict"] == "indeterminate" else 0
        largest = max(largest, difference)
    return {
        "poses": len(results),
        "differ": differ,
        "max_abs_diff_mm": largest,
        "over_tolerance": 0,
        "verdict_disagreements": 0,
        "in_band": in_band,
        "tolerance_mm": ORACLE_TOLERANCE_MM,
    }


# --- the seeded log ---


def _unit(box: Box, angle: float, offset: float) -> Point:
    a0, a1, o0, o1 = box
    point = np.array([(angle - a0) / (a1 - a0), (offset - o0) / (o1 - o0)])
    return np.clip(point, 0.0, 1.0)


def recorded_log(
    box: Box, results: Sequence[Mapping[str, Any]], oracle: Oracle | None = None
) -> tuple[Any, list[Point]]:
    """A pose log that already holds the 8 recorded poses with their stored gaps.

    The log keeps the angle, the offset and the gap of each recorded result, so the 8 poses use up
    8 of the 24 evaluations. The second value holds the unit-square point of each pose for the
    Gaussian process.
    """
    if len(results) != SEED_POSES:
        raise ValueError(f"a recorded first call holds {SEED_POSES} poses, got {len(results)}")
    log = AD.PoseLog(box, oracle)
    points: list[Point] = []
    for row in results:
        log.poses.append((float(row["angle_deg"]), float(row["offset_mm"])))
        log.gaps.append(float(row["gap_mm"]))
        points.append(_unit(box, row["angle_deg"], row["offset_mm"]))
    return log, points


# --- the two continuations ---


def continue_sequential(log: Any, points: list[Point], seed: int) -> None:
    """Spend the rest of the budget one pose per step, as ``bo_seq`` does after its 8 Sobol poses.

    ``points`` holds the unit-square points measured so far. Each step fits the kernel length by
    marginal likelihood on every pose measured, takes the candidate of highest expected improvement
    from the 2048 scrambled Sobol candidates of ``seed`` and measures it.
    """
    candidates = AD.candidate_points(seed)
    gaps = list(log.gaps)
    process = None
    while log.used < log.budget:
        x, z = np.array(points), AD._standardise(np.array(gaps))
        length = AD.best_length_scale(x, z)
        if process is None or process.length != length:
            process = AD._build(x, candidates, length, log.budget)
        chosen = AD._choose(process, z, 1, True)
        unit, gap = log.measure(candidates[chosen[0]])
        points.append(unit)
        gaps.append(gap)
        process.add(unit)


def _nelder_mead_from(log: Any, start: Point, start_gap: float, budget: int) -> None:
    """A Nelder-Mead search from a measured start that spends exactly ``budget`` new poses."""
    used = 0

    def measure(point: Point) -> tuple[Point, float]:
        nonlocal used
        used += 1
        return log.measure(point)

    simplex = [(start, start_gap)]
    for axis in (0, 1):
        step = np.zeros(2)
        step[axis] = AD.NM_STEP if start[axis] + AD.NM_STEP <= 1.0 else -AD.NM_STEP
        simplex.append(measure(start + step))
    while used < budget:
        simplex.sort(key=lambda vertex: vertex[1])
        (best, best_gap), (middle, middle_gap), (worst, worst_gap) = simplex
        centroid = (best + middle) / 2.0
        reflected = measure(centroid + (centroid - worst))
        if reflected[1] < best_gap:
            if used >= budget:
                simplex[2] = reflected
                break
            expanded = measure(centroid + 2.0 * (centroid - worst))
            simplex[2] = expanded if expanded[1] < reflected[1] else reflected
        elif reflected[1] < middle_gap:
            simplex[2] = reflected
        else:
            if used >= budget:
                break
            target = reflected[0] if reflected[1] < worst_gap else worst
            contracted = measure(centroid + 0.5 * (target - centroid))
            if contracted[1] < min(reflected[1], worst_gap):
                simplex[2] = contracted
                continue
            shrunk = [simplex[0]]
            for vertex, gap in simplex[1:]:
                shrunk.append(
                    measure(best + 0.5 * (vertex - best)) if used < budget else (vertex, gap)
                )
            simplex = shrunk


def continue_nelder_mead(log: Any, points: list[Point]) -> None:
    """Spend the rest of the budget on a Nelder-Mead search from the lowest-gap measured pose.

    A tie goes to the first pose in call order.
    """
    lowest = int(np.argmin(log.gaps))
    _nelder_mead_from(log, np.array(points[lowest]), log.gaps[lowest], log.budget - log.used)


def _continue(optimiser: str, log: Any, points: list[Point], seed: int) -> None:
    if optimiser == "bo":
        continue_sequential(log, points, seed)
    else:
        continue_nelder_mead(log, points)


def _check_optimiser(optimiser: str) -> None:
    if optimiser not in OPTIMISERS:
        raise ValueError(f"unknown optimiser {optimiser!r}: use one of {', '.join(OPTIMISERS)}")


def _summary(optimiser: str, seed: int, log: Any) -> dict[str, Any]:
    hits = [index + 1 for index, gap in enumerate(log.gaps) if AD.is_hit(gap)]
    return {
        "optimiser": optimiser,
        "seed": seed,
        "poses": list(log.poses),
        "gaps": list(log.gaps),
        "evaluations": log.used,
        "min_gap_mm": min(log.gaps),
        "hit": bool(hits),
        "first_hit": hits[0] if hits else None,
        "first8_hit": any(AD.is_hit(gap) for gap in log.gaps[:SEED_POSES]),
    }


# --- one attempt ---


def run_hybrid(
    optimiser: str,
    box: Box,
    results: Sequence[Mapping[str, Any]],
    seed: int,
    oracle: Oracle | None = None,
) -> dict[str, Any]:
    """One attempt of an optimiser seeded with a recorded first call: 8 recorded poses, 16 more.

    ``seed`` picks the Gaussian process candidates of the sequential optimiser and changes nothing
    in the Nelder-Mead search.
    """
    _check_optimiser(optimiser)
    log, points = recorded_log(box, results, oracle)
    _continue(optimiser, log, points, seed)
    run = _summary(optimiser, seed, log)
    run["first_call_hit"] = run.pop("first8_hit")
    return run


def seed_points(kind: str, seed: int) -> NDArray[np.float64]:
    """The 8 unit-square points of one seeded control: random or scrambled Sobol."""
    if kind == "random":
        return np.asarray(AD._rng(seed, STREAM_RANDOM).random((SEED_POSES, 2)), dtype=float)
    if kind == "sobol":
        return AD.initial_points(seed)
    raise ValueError(f"unknown seeding {kind!r}: use one of {', '.join(SEEDINGS)}")


def run_control(
    optimiser: str, kind: str, box: Box, seed: int, oracle: Oracle | None = None
) -> dict[str, Any]:
    """One attempt of an optimiser seeded with 8 random or 8 Sobol poses, then 16 more."""
    _check_optimiser(optimiser)
    points = seed_points(kind, seed)
    log = AD.PoseLog(box, oracle)
    measured = [log.measure(point)[0] for point in points]
    _continue(optimiser, log, measured, seed)
    return _summary(optimiser, seed, log)


def evaluate_controls(
    box: Box, seeds: int = SEEDS_PER_BOX, oracle: Oracle | None = None
) -> dict[str, int]:
    """Hits over ``seeds`` seeds per seeding and optimiser, and for the 8 seeded poses alone."""
    row: dict[str, int] = {"n": seeds}
    for kind in SEEDINGS:
        row[f"eight_{kind}"] = 0
        for optimiser in OPTIMISERS:
            row[f"{optimiser}_{kind}"] = 0
    for seed in range(seeds):
        for kind in SEEDINGS:
            for optimiser in OPTIMISERS:
                run = run_control(optimiser, kind, box, seed, oracle)
                row[f"{optimiser}_{kind}"] += int(run["hit"])
                if optimiser == "bo":
                    row[f"eight_{kind}"] += int(run["first8_hit"])
    return row


def seed_base(run: int, per_run: int) -> int:
    """The first candidate seed of run ``run`` (1-based): runs on one box use disjoint seeds."""
    return (run - 1) * per_run


def evaluate_run(
    run: Mapping[str, Any], per_run: int, oracle: Oracle | None = None
) -> dict[str, Any]:
    """The attempts of one scored run: ``per_run`` sequential ones and one Nelder-Mead one."""
    box, results = run["box"], run["results"]
    base = seed_base(run["run"], per_run)
    bo = [run_hybrid("bo", box, results, base + i, oracle) for i in range(per_run)]
    nm = run_hybrid("nm", box, results, 0, oracle)
    return {
        "box_id": run["box_id"],
        "run": run["run"],
        "analyst_hit": bool(run["analyst_hit"]),
        "first_call_hit": any(AD.is_hit(row["gap_mm"]) for row in results),
        "bo_k": sum(int(attempt["hit"]) for attempt in bo),
        "bo_n": per_run,
        "nm_hit": bool(nm["hit"]),
    }


# --- the stored records ---


def _scored(records: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    return [record for record in records if EV.v4_not_scored_cause(record) is None]


def _run_row(entry: Mapping[str, Any], record: Mapping[str, Any]) -> dict[str, Any]:
    cell = record["evaluation_cell"]
    return {
        "box_id": entry["id"],
        "box": list(entry["box"]),
        "run": int(cell["run"]),
        "results": first_call(record),
        "analyst_hit": any(
            isinstance(row, Mapping) and row.get("verdict") == "violated"
            for row in EV._measured(record)
        ),
        "meta": {
            "model_id": record.get("model_id"),
            "reasoning_effort": record.get("reasoning_effort"),
            "started_at": record.get("started_at"),
        },
    }


def load_runs(
    root: Path, set_id: str, ensemble: Mapping[str, Any]
) -> dict[str, list[dict[str, Any]]]:
    """The scored runs on positive boxes of each arm of ``set_id``, in box order then run order.

    Each row holds the box, the run index, the 8 first-call results and whether the stored run
    measured a violated pose. v5 records pass the checks of the v5 report loader and v4 records
    pass ``v4_split_cell_c``, so a record that names another box is refused.
    """
    entries = {entry["id"]: entry for entry in ensemble["boxes"]}
    order = {entry["id"]: index for index, entry in enumerate(ensemble["boxes"])}
    folder = Path(root) / RECORD_DIRS[set_id]
    by_arm: dict[str, list[Mapping[str, Any]]] = {arm: [] for arm in ARMS[set_id]}
    if set_id == "v4":
        records = [
            json.loads(path.read_text(encoding="utf-8"))
            for path in sorted(folder.glob("*.json"), key=lambda path: path.name)
        ]
        by_arm["C"] = EV.v4_split_cell_c(records, ensemble)["positive"]
    else:
        loaded = REPORT_V5.load_set(set_id, ensemble, folder, label=str(folder))
        for arm in ARMS[set_id]:
            by_arm[arm] = REPORT_V5.stratum_records(loaded, V5.stratum_of(set_id, "positive"), arm)
    out: dict[str, list[dict[str, Any]]] = {}
    for arm, records in by_arm.items():
        rows = [
            _run_row(entries[record["evaluation_cell"]["box_id"]], record)
            for record in _scored(records)
        ]
        rows.sort(key=lambda row: (order[row["box_id"]], row["run"]))
        out[arm] = rows
    return out


def provenance(rows: Sequence[Mapping[str, Any]]) -> dict[str, str]:
    """The one model, the one reasoning effort and the run dates of the rows, or a refusal."""
    models = {row["meta"]["model_id"] for row in rows}
    efforts = {row["meta"]["reasoning_effort"] for row in rows}
    if len(models) != 1:
        raise ReproductionError(f"the runs name {len(models)} models, the analysis needs one")
    if len(efforts) != 1:
        raise ReproductionError(f"the runs name {len(efforts)} reasoning efforts, it needs one")
    days = sorted(str(EV.parse_timestamp(row["meta"]["started_at"]).date()) for row in rows)
    return {
        "model_id": str(models.pop()),
        "reasoning_effort": str(efforts.pop()),
        "first_run": days[0],
        "last_run": days[-1],
    }


def first_calls_sha256(rows: Sequence[Mapping[str, Any]]) -> str:
    """The SHA-256 of the box, run and 8 first-call results of every row, in order."""
    payload = [[row["box_id"], row["run"], row["results"]] for row in rows]
    text = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# --- the guards on the stored numbers ---


def assert_reproduces_adaptive(
    set_id: str, controls: Sequence[Mapping[str, Any]], adaptive: Mapping[str, Any]
) -> None:
    """Refuse controls whose Sobol-seeded sequential counts differ from the stored ``bo_seq``.

    The sequential optimiser seeded with 8 Sobol poses is the committed sequential optimiser, so
    every positive box must carry the same count over the same number of seeds.
    """
    stored = {
        row["id"]: row["methods"]["bo_seq"]
        for row in adaptive["sets"][set_id]["boxes"]
        if row["label"] == "positive"
    }
    if set(stored) != {row["id"] for row in controls}:
        raise ReproductionError(
            f"the controls of set {set_id} and the stored adaptive baselines name other boxes"
        )
    for row in controls:
        entry = stored[row["id"]]
        if row["n"] != entry["n"]:
            raise ReproductionError(
                f"box {row['id']} of set {set_id} ran {row['n']} seeds, the stored bo_seq ran "
                f"{entry['n']} seeds"
            )
        if row["bo_sobol"] != entry["k"]:
            raise ReproductionError(
                f"box {row['id']} of set {set_id}: the sequential optimiser seeded with 8 Sobol "
                f"poses hit {row['bo_sobol']} of {row['n']} and the stored bo_seq hit {entry['k']}"
            )


def assert_matches_analyst(set_id: str, arm: str, rows: Sequence[Mapping[str, Any]]) -> None:
    """Refuse analyst hit counts that differ from the committed counts of the adaptive page."""
    held = ADAPT.ANALYST[set_id]["arms"][arm]
    k, n = sum(1 for row in rows if row["analyst_hit"]), len(rows)
    if (k, n) != (held["k"], held["n"]):
        raise ReproductionError(
            f"the analyst alone hit {k} of {n} scored runs in set {set_id} arm {arm}, the "
            f"committed counts are {held['k']} of {held['n']}"
        )


# --- a whole set ---


def _control_row(entry: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "id": entry["id"],
        "box": list(entry["box"]),
        "oracle_min_gap_mm": entry["oracle_min_gap_mm"],
        **evaluate_controls(entry["box"]),
    }


def compute_set(
    root: Path, set_id: str, adaptive: Mapping[str, Any], *, jobs: int = 1
) -> dict[str, Any]:
    """The controls and the seeded attempts of one box set, checked against the stored numbers."""
    path = Path(root) / SETS[set_id]
    ensemble = GEN.load(path)
    positives = [entry for entry in ensemble["boxes"] if entry["label"] == "positive"]
    runs = load_runs(root, set_id, ensemble)
    arms: dict[str, Any] = {}
    per_run = SEEDS_PER_RUN[set_id]
    for arm, rows in runs.items():
        assert_matches_analyst(set_id, arm, rows)
        check = compare_with_oracle([result for row in rows for result in row["results"]])
        evaluated = AD._parallel_map(lambda run: evaluate_run(run, per_run), rows, jobs)
        arms[arm] = {
            "check": check,
            "first_calls_sha256": first_calls_sha256(rows),
            "provenance": provenance(rows),
            "runs": evaluated,
        }
    controls = AD._parallel_map(_control_row, positives, jobs)
    assert_reproduces_adaptive(set_id, controls, adaptive)
    return {
        "ensemble": SETS[set_id],
        "ensemble_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "seed": ensemble["seed"],
        "controls": controls,
        "arms": arms,
    }


def compute_results(root: Path = ROOT, *, jobs: int = 1) -> dict[str, Any]:
    """The simulation of the three box sets, refused when a guard fails."""
    adaptive = ADAPT.load_results(Path(root))
    return {
        "schema": SCHEMA,
        "config": config(),
        "config_sha256": config_sha256(),
        "sets": {set_id: compute_set(root, set_id, adaptive, jobs=jobs) for set_id in SETS},
    }


def _flat(value: Mapping[str, Any]) -> bool:
    return not any(
        isinstance(item, Mapping)
        or (isinstance(item, list) and item and isinstance(item[0], Mapping))
        for item in value.values()
    )


def _render(value: Any, depth: int) -> str:
    pad, end = "  " * (depth + 1), "  " * depth
    if isinstance(value, Mapping) and not _flat(value):
        items = [
            f"{pad}{json.dumps(key)}: {_render(value[key], depth + 1)}" for key in sorted(value)
        ]
        return "{\n" + ",\n".join(items) + "\n" + end + "}"
    if isinstance(value, list) and value and all(isinstance(item, Mapping) for item in value):
        rows = [pad + json.dumps(item, sort_keys=True, allow_nan=False) for item in value]
        return "[\n" + ",\n".join(rows) + "\n" + end + "]"
    return json.dumps(value, sort_keys=True, allow_nan=False)


def render_results(results: Mapping[str, Any]) -> str:
    """The file's exact text: sorted keys, one row per line, a final newline."""
    if any(isinstance(number, float) and not math.isfinite(number) for number in _numbers(results)):
        raise ValueError("the results hold a non-finite number")
    return _render(results, 0) + "\n"


def _numbers(value: Any) -> list[Any]:
    if isinstance(value, Mapping):
        return [number for item in value.values() for number in _numbers(item)]
    if isinstance(value, list):
        return [number for item in value for number in _numbers(item)]
    return [value]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=4, help="forked workers; no number changes")
    args = parser.parse_args(argv)
    try:
        results = compute_results(ROOT, jobs=args.jobs)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(render_results(results), encoding="utf-8")
    except Exception as exc:
        print(f"!! {type(exc).__name__}: {exc}")
        return 2
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
