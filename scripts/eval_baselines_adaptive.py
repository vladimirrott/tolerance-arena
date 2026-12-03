# SPDX-License-Identifier: EUPL-1.2
"""Adaptive no-model baselines for the analyst evaluation, measured offline.

The analyst gets at most 24 poses per box in three calls of 8 and sees each result before the
next call. The baselines of ``scripts/eval_baselines.py`` ignore their own results (grid, random,
Sobol) or spend them in a fixed pattern (the scripted procedure, differential evolution). This
module adds four methods that read the gap of every pose they have measured and choose the next
poses from it. Each gets the same 24 poses per box and sees the gaps of its own run only:

- ``de24``: differential evolution, population 8, three generations of 8, so 24 poses.
- ``bo_batch``: batch Bayesian optimisation, 8 Sobol poses, then two batches of 8 chosen by
  expected improvement from a Gaussian process, with the constant-liar rule inside a batch.
- ``bo_seq``: the same Gaussian process and acquisition, one pose per step after 8 Sobol poses.
  It sees more than the analyst does and serves as an upper bound for adaptivity.
- ``local_multistart``: four Nelder-Mead starts of 6 poses each, from Sobol points.

A hit is a smallest measured gap below the 1.5 mm requirement by more than the 1e-5 mm ambiguity
band, as in ``scripts/eval_baselines.py``. Every pose is measured by the analytic oracle through
``make_eval_ensemble.gap_mm``. The module imports no CAD kernel and no model and makes no network
call. It uses numpy, the Sobol generator of ``scipy.stats.qmc`` and ``scipy.special.ndtr``, which
the repository already pins.

    .venv/bin/python scripts/eval_baselines_adaptive.py \
        --out assets/evaluation/adaptive/results.json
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

# One BLAS thread: a shared machine runs these small problems faster on one. Effective only when
# nothing has loaded numpy yet, so the Gaussian process below also avoids threaded routines.
for _name in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_name, "1")

import numpy as np  # noqa: E402
from numpy.typing import NDArray  # noqa: E402
from scipy.special import ndtr  # noqa: E402
from scipy.stats import qmc  # noqa: E402

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parent


def _sibling(name: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


GEN = _sibling("make_eval_ensemble")
BASE = _sibling("eval_baselines")

Box = Sequence[float]
Oracle = Callable[[float, float], float]
Point = NDArray[np.float64]

BUDGET = 24
BATCH = 8
SEEDS = 300
N_CANDIDATES = 2048
# Candidate lengths of the radial basis kernel, in box units. A run picks the one with the highest
# marginal likelihood on the poses it has measured, and only that: nothing else is fitted.
LENGTH_SCALES = (0.15, 0.3, 0.6, 1.2)
JITTER = 1e-6
VARIANCE_FLOOR = 1e-12
DE_POPULATION = 8
DE_GENERATIONS = 3
DE_CROSSOVER = 0.7
DE_MUTATION = (0.5, 1.0)
NM_STARTS = 4
NM_START_BUDGET = 6
NM_STEP = 0.25
# One independent random stream per use, so two methods never share draws for the same seed.
STREAMS = {"initial": 0, "candidates": 1, "de24": 2, "local_multistart": 3}
SHAPE = {
    "de24": "batches of 8",
    "bo_batch": "batches of 8",
    "bo_seq": "sequential",
    "local_multistart": "sequential",
}
METHODS = tuple(SHAPE)
SETS = {
    "n1": "assets/evaluation/v5/needle-ensemble.json",
    "e1": "assets/evaluation/v5/ensemble.json",
    "v4": "assets/evaluation/v4/ensemble.json",
}
REFERENCE_METHODS = ("random", "sobol", "de_repo")
SCHEMA = 1


class NegativeBoxHit(RuntimeError):
    """A method reported a violated pose on a box that the oracle labels negative."""


def is_hit(gap_mm: float) -> bool:
    """True for a gap below the requirement by more than the band: ``violated``."""
    return bool(gap_mm < GEN.REQUIREMENT_MM - GEN.AMBIGUITY_BAND_MM)


def config(seeds: int = SEEDS) -> dict[str, Any]:
    """Every setting that decides a number of the results, as plain data."""
    return {
        "budget": BUDGET,
        "batch": BATCH,
        "seeds": seeds,
        "candidates": N_CANDIDATES,
        "length_scales": list(LENGTH_SCALES),
        "jitter": JITTER,
        "variance_floor": VARIANCE_FLOOR,
        "lie": "smallest observed gap",
        "de": {
            "population": DE_POPULATION,
            "generations": DE_GENERATIONS,
            "crossover": DE_CROSSOVER,
            "mutation": list(DE_MUTATION),
        },
        "nelder_mead": {"starts": NM_STARTS, "start_budget": NM_START_BUDGET, "step": NM_STEP},
        "streams": dict(STREAMS),
        "methods": list(METHODS),
        "reference_methods": list(REFERENCE_METHODS),
        "requirement_mm": GEN.REQUIREMENT_MM,
        "ambiguity_band_mm": GEN.AMBIGUITY_BAND_MM,
    }


def config_sha256(seeds: int = SEEDS) -> str:
    """The SHA-256 of the settings, so a stored result can say which settings produced it."""
    text = json.dumps(config(seeds), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# --- seeded points ---


def _rng(seed: int, stream: int) -> np.random.Generator:
    return np.random.default_rng(np.random.SeedSequence([seed, stream]))


def sobol_points(seed: int, stream: int, exponent: int) -> NDArray[np.float64]:
    """``2 ** exponent`` scrambled Sobol points in the unit square for one seed and stream."""
    engine = qmc.Sobol(d=2, scramble=True, seed=_rng(seed, stream))
    return np.asarray(engine.random_base2(m=exponent), dtype=float)


def initial_points(seed: int) -> NDArray[np.float64]:
    """The 8 Sobol poses that open both Bayesian runs of one seed."""
    return sobol_points(seed, STREAMS["initial"], 3)


def candidate_points(seed: int) -> NDArray[np.float64]:
    """The 2048 Sobol candidates the acquisition chooses from, for one seed."""
    return sobol_points(seed, STREAMS["candidates"], 11)


# --- the pose log: the budget and the clip live here and nowhere else ---


class PoseLog:
    """Measures poses of one box under the budget and keeps them in order.

    A method hands over a point of the unit square. The log clips it into the square, maps it onto
    the box, asks the oracle and returns the clipped point with the gap. The 25th call raises.
    """

    def __init__(self, box: Box, oracle: Oracle | None = None, budget: int = BUDGET) -> None:
        self.box = tuple(float(value) for value in box)
        self.oracle: Oracle = oracle or GEN.gap_mm
        self.budget = budget
        self.poses: list[tuple[float, float]] = []
        self.gaps: list[float] = []

    @property
    def used(self) -> int:
        return len(self.poses)

    def measure(self, point: Sequence[float] | Point) -> tuple[Point, float]:
        if len(self.poses) >= self.budget:
            raise RuntimeError(f"pose budget of {self.budget} exhausted")
        unit = np.asarray(point, dtype=float)
        if unit.shape != (2,) or not np.all(np.isfinite(unit)):
            raise ValueError(f"a pose needs two finite numbers, got {point!r}")
        unit = np.clip(unit, 0.0, 1.0)
        a0, a1, o0, o1 = self.box
        pose = (
            float((1.0 - unit[0]) * a0 + unit[0] * a1),
            float((1.0 - unit[1]) * o0 + unit[1] * o1),
        )
        gap = float(self.oracle(*pose))
        self.poses.append(pose)
        self.gaps.append(gap)
        return unit, gap


# --- Gaussian process and expected improvement ---


def _rbf_to(points: NDArray[np.float64], target: Point, length: float) -> NDArray[np.float64]:
    """The radial basis kernel between each row of ``points`` and one ``target`` point."""
    squared = (points[:, 0] - target[0]) ** 2 + (points[:, 1] - target[1]) ** 2
    return np.asarray(np.exp(-0.5 * squared / length**2))


def best_length_scale(x: NDArray[np.float64], z: NDArray[np.float64]) -> float:
    """The candidate length with the highest log marginal likelihood of the standardised gaps."""
    squared = ((x[:, None, :] - x[None, :, :]) ** 2).sum(axis=2)
    best_length, best_score = LENGTH_SCALES[0], -math.inf
    for length in LENGTH_SCALES:
        kernel = np.exp(-0.5 * squared / length**2) + JITTER * np.eye(len(x))
        factor = np.linalg.cholesky(kernel)
        score = -0.5 * float(np.dot(z, np.linalg.solve(kernel, z)))
        score -= float(np.log(np.diag(factor)).sum())
        if score > best_score:
            best_length, best_score = length, score
    return best_length


class _Process:
    """A zero-mean, unit-variance Gaussian process with a radial basis kernel.

    It tracks the posterior at fixed candidates and grows by one measured point at a time: the
    Cholesky factor of the kernel matrix gains a row, and so does ``reduced``, the factor solved
    against the kernel between every candidate and every point. Adding a point costs one pass over
    the candidates, which keeps the constant-liar picks and the sequential steps cheap. No call
    goes to a threaded BLAS routine: on a shared machine those spin up every core for a 24 by
    2048 problem and run slower than one thread.
    """

    def __init__(self, candidates: NDArray[np.float64], length: float, capacity: int) -> None:
        self.candidates = candidates
        self.length = length
        self.size = 0
        self.points = np.empty((capacity, 2))
        self.factor = np.zeros((capacity, capacity))
        self.reduced = np.empty((capacity, len(candidates)))
        self.variance = np.ones(len(candidates))

    def add(self, point: Point) -> None:
        n = self.size
        near = _rbf_to(self.points[:n], point, self.length)
        row_to_factor = np.linalg.solve(self.factor[:n, :n], near) if n else near
        pivot = math.sqrt(1.0 + JITTER - float(np.dot(row_to_factor, row_to_factor)))
        cross = _rbf_to(self.candidates, point, self.length)
        row = (cross - np.einsum("i,im->m", row_to_factor, self.reduced[:n])) / pivot
        self.factor[n, :n] = row_to_factor
        self.factor[n, n] = pivot
        self.reduced[n] = row
        self.variance -= row * row
        self.points[n] = point
        self.size += 1

    def moments(self, z: NDArray[np.float64]) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
        """Posterior mean and deviation at the candidates, given the gaps ``z`` of the points."""
        n = self.size
        weights = np.linalg.solve(self.factor[:n, :n], z)
        mean = np.einsum("i,im->m", weights, self.reduced[:n])
        return mean, np.sqrt(np.maximum(self.variance, VARIANCE_FLOOR))


def _expected_improvement(
    mean: NDArray[np.float64], deviation: NDArray[np.float64], best: float
) -> NDArray[np.float64]:
    """Expected improvement below ``best`` for a minimisation, from a normal posterior."""
    gain = best - mean
    ratio = gain / deviation
    density = np.exp(-0.5 * ratio * ratio) / math.sqrt(2.0 * math.pi)
    return np.asarray(gain * ndtr(ratio) + deviation * density)


def _standardise(gaps: NDArray[np.float64]) -> NDArray[np.float64]:
    spread = float(gaps.std())
    return np.asarray((gaps - gaps.mean()) / (spread if spread > 1e-12 else 1.0))


def _build(
    x: NDArray[np.float64], candidates: NDArray[np.float64], length: float, capacity: int
) -> _Process:
    """A process that has taken in every point of ``x``, with room for ``capacity`` points."""
    process = _Process(candidates, length, capacity)
    for point in x:
        process.add(point)
    return process


def _choose(process: _Process, z: NDArray[np.float64], size: int, constant_liar: bool) -> list[int]:
    """Pick ``size`` candidates in turn by expected improvement over the best gap in ``z``.

    Each pick is the candidate of highest expected improvement that no earlier pick took. With the
    constant liar, a pick joins the process with the smallest gap so far as its pretended result.
    """
    best = float(z.min())
    chosen: list[int] = []
    for index in range(size):
        mean, deviation = process.moments(z)
        improvement = _expected_improvement(mean, deviation, best)
        improvement[chosen] = -np.inf
        pick = int(np.argmax(improvement))
        chosen.append(pick)
        if constant_liar and index < size - 1:
            process.add(process.candidates[pick])
            z = np.append(z, best)
    return chosen


def select_batch(
    x_obs: NDArray[np.float64],
    y_obs: NDArray[np.float64],
    candidates: NDArray[np.float64],
    size: int,
    *,
    constant_liar: bool = True,
) -> list[int]:
    """Indices of ``size`` candidates, chosen one by one by expected improvement.

    ``y_obs`` holds the measured gaps at the unit-square points ``x_obs``. The gaps are
    standardised, the length of the kernel comes from the measured poses alone, and each pick is
    the candidate of highest expected improvement that no earlier pick has taken. With the
    constant liar, each pick joins the data with the smallest gap seen so far as its pretended
    result, which lowers the variance around it and spreads the next picks out.
    """
    x = np.asarray(x_obs, dtype=float)
    z = _standardise(np.asarray(y_obs, dtype=float))
    process = _build(x, candidates, best_length_scale(x, z), len(x) + size)
    return _choose(process, z, size, constant_liar)


# --- the four methods ---


def _bayesian(log: PoseLog, seed: int, *, batch: bool) -> None:
    candidates = candidate_points(seed)
    points: list[Point] = []
    gaps: list[float] = []
    process: _Process | None = None

    def measure(point: Point) -> None:
        unit, gap = log.measure(point)
        points.append(unit)
        gaps.append(gap)
        if process is not None:
            process.add(unit)

    for point in initial_points(seed):
        measure(point)
    sizes = [BATCH] * ((BUDGET - BATCH) // BATCH) if batch else [1] * (BUDGET - BATCH)
    for size in sizes:
        x, z = np.array(points), _standardise(np.array(gaps))
        length = best_length_scale(x, z)
        if batch:
            chosen = _choose(_build(x, candidates, length, len(x) + size), z, size, True)
        else:
            if process is None or process.length != length:
                process = _build(x, candidates, length, BUDGET)
            chosen = _choose(process, z, 1, True)
        for index in chosen:
            measure(candidates[index])


def _differential_evolution(log: PoseLog, seed: int) -> None:
    rng = _rng(seed, STREAMS["de24"])
    size = DE_POPULATION
    population = np.column_stack(
        [(rng.permutation(size) + rng.random(size)) / size for _ in (0, 1)]
    )
    fitness = np.empty(size)
    for index in range(size):
        population[index], fitness[index] = log.measure(population[index])
    for _ in range(DE_GENERATIONS - 1):
        scale = rng.uniform(*DE_MUTATION)
        best = int(np.argmin(fitness))
        trials = []
        for index in range(size):
            others = [other for other in range(size) if other != index]
            first, second = rng.choice(others, size=2, replace=False)
            mutant = population[best] + scale * (population[first] - population[second])
            cross = rng.random(2) < DE_CROSSOVER
            cross[rng.integers(2)] = True
            trials.append(np.where(cross, mutant, population[index]))
        results = [log.measure(trial) for trial in trials]
        for index, (point, gap) in enumerate(results):
            if gap <= fitness[index]:
                population[index], fitness[index] = point, gap


def _nelder_mead(log: PoseLog, start: Point, budget: int) -> None:
    """A Nelder-Mead search that stops after exactly ``budget`` poses, a shrink included."""
    used = 0

    def measure(point: Point) -> tuple[Point, float]:
        nonlocal used
        used += 1
        return log.measure(point)

    simplex = [measure(start)]
    for axis in (0, 1):
        step = np.zeros(2)
        step[axis] = NM_STEP if start[axis] + NM_STEP <= 1.0 else -NM_STEP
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


def _local_multistart(log: PoseLog, seed: int) -> None:
    for start in sobol_points(seed, STREAMS["local_multistart"], 2):
        _nelder_mead(log, start, NM_START_BUDGET)


def run_method(method: str, box: Box, seed: int, oracle: Oracle | None = None) -> dict[str, Any]:
    """One seeded run of ``method`` on ``box``: its poses, their gaps and the first hit.

    The run sees the gap of its own earlier poses and nothing else, and it can measure at most 24
    poses. ``oracle`` stands in for the analytic oracle in tests.
    """
    if method not in METHODS:
        raise ValueError(f"unknown method {method!r}: use one of {', '.join(METHODS)}")
    log = PoseLog(box, oracle)
    if method == "de24":
        _differential_evolution(log, seed)
    elif method == "bo_batch":
        _bayesian(log, seed, batch=True)
    elif method == "bo_seq":
        _bayesian(log, seed, batch=False)
    else:
        _local_multistart(log, seed)
    hits = [index + 1 for index, gap in enumerate(log.gaps) if is_hit(gap)]
    return {
        "method": method,
        "seed": seed,
        "poses": list(log.poses),
        "gaps": list(log.gaps),
        "evaluations": log.used,
        "min_gap_mm": min(log.gaps),
        "hit": bool(hits),
        "first_hit": hits[0] if hits else None,
    }


# --- one box, many seeds ---


def _mean(values: Sequence[float]) -> float:
    return math.fsum(values) / len(values)


def evaluate_box(
    box: Box,
    *,
    seeds: int = SEEDS,
    methods: Sequence[str] = METHODS,
    oracle: Oracle | None = None,
) -> dict[str, dict[str, Any]]:
    """Per method: hits over seeds, closest gap, first-hit histogram and poses used."""
    summary: dict[str, dict[str, Any]] = {}
    for method in methods:
        runs = [run_method(method, box, seed, oracle) for seed in range(seeds)]
        first = [0] * BUDGET
        for run in runs:
            if run["first_hit"] is not None:
                first[run["first_hit"] - 1] += 1
        best = [run["min_gap_mm"] for run in runs]
        summary[method] = {
            "k": sum(1 for run in runs if run["hit"]),
            "n": len(runs),
            "min_gap_mm": round(min(best), 9),
            "mean_best_gap_mm": round(_mean(best), 9),
            "poses_min": min(run["evaluations"] for run in runs),
            "poses_max": max(run["evaluations"] for run in runs),
            "first_hit_counts": first,
        }
    return summary


def reference_box(box: Box, *, seeds: int = SEEDS) -> dict[str, dict[str, Any]]:
    """The non-adaptive seeded baselines of ``scripts/eval_baselines.py`` on the same seeds.

    Random, Sobol and the repository's differential evolution (population 6, four rounds) are
    kept as a check that this harness reads the same boxes and seeds as the published reports.
    """
    best = {
        "random": [BASE.random_min_gap(box, BUDGET, seed) for seed in range(seeds)],
        "sobol": [BASE.sobol_run(box, seed)["min_gap_mm"] for seed in range(seeds)],
        "de_repo": [
            BASE.differential_evolution_run(box, seed)["min_gap_mm"] for seed in range(seeds)
        ],
    }
    return {
        name: {
            "k": sum(1 for gap in gaps if is_hit(gap)),
            "n": len(gaps),
            "min_gap_mm": round(min(gaps), 9),
            "mean_best_gap_mm": round(_mean(gaps), 9),
        }
        for name, gaps in best.items()
    }


def assert_no_negative_hit(row: Mapping[str, Any]) -> None:
    """Refuse a row in which any method hit a box that the oracle labels negative."""
    if row["label"] != "negative":
        return
    hits = {
        name: entry["k"]
        for group in ("methods", "reference")
        for name, entry in row.get(group, {}).items()
        if entry["k"] > 0
    }
    if hits:
        named = ", ".join(f"{name}={count}" for name, count in sorted(hits.items()))
        raise NegativeBoxHit(
            f"box {row['id']} is negative by the oracle, yet a baseline found a violated "
            f"pose: {named}"
        )


def _parallel_map(function: Callable[[Any], Any], items: Sequence[Any], jobs: int) -> list[Any]:
    """``[function(item) for item in items]`` over ``jobs`` forked workers, in item order.

    A worker takes every ``jobs``-th item and sends its results back through a pipe as JSON, so no
    function is pickled and the answer never depends on the number of workers.
    """
    if jobs <= 1 or len(items) <= 1:
        return [function(item) for item in items]
    workers = []
    for worker in range(min(jobs, len(items))):
        read_end, write_end = os.pipe()
        pid = os.fork()
        if pid == 0:
            status = 1
            try:
                os.close(read_end)
                chunk = [(i, function(items[i])) for i in range(worker, len(items), jobs)]
                with os.fdopen(write_end, "w", encoding="utf-8") as pipe:
                    json.dump(chunk, pipe, allow_nan=False)
                status = 0
            finally:
                os._exit(status)
        os.close(write_end)
        workers.append((pid, read_end))
    done: dict[int, Any] = {}
    failed = 0
    for pid, read_end in workers:
        with os.fdopen(read_end, "r", encoding="utf-8") as pipe:
            text = pipe.read()
        failed += os.waitpid(pid, 0)[1] != 0 or not text
        if text:
            done.update({index: value for index, value in json.loads(text)})
    if failed or len(done) != len(items):
        raise RuntimeError(f"{failed} of {len(workers)} workers failed: no result is complete")
    return [done[index] for index in range(len(items))]


def _row(entry: Mapping[str, Any], seeds: int, oracle: Oracle | None) -> dict[str, Any]:
    row: dict[str, Any] = {"id": entry["id"], "label": entry["label"]}
    if "kind" in entry:
        row["kind"] = entry["kind"]
    row |= {
        "box": list(entry["box"]),
        "oracle_min_gap_mm": entry["oracle_min_gap_mm"],
        "methods": evaluate_box(entry["box"], seeds=seeds, oracle=oracle),
    }
    if entry["label"] == "positive":
        row["reference"] = reference_box(entry["box"], seeds=seeds)
    return row


def evaluate_ensemble(
    ensemble: Mapping[str, Any],
    *,
    seeds: int = SEEDS,
    oracle: Oracle | None = None,
    jobs: int = 1,
) -> list[dict[str, Any]]:
    """One row per box in ensemble order. Positive boxes also carry the reference baselines.

    A hit on a negative box stops the run: the oracle and the baseline disagree. ``jobs`` workers
    share the boxes and change no number. ``oracle`` stands in for the analytic oracle of the
    four adaptive methods in tests; the reference baselines always use the analytic oracle.
    """
    rows = _parallel_map(lambda entry: _row(entry, seeds, oracle), list(ensemble["boxes"]), jobs)
    for row in rows:
        assert_no_negative_hit(row)
    return rows


def compute_results(root: Path = ROOT, *, seeds: int = SEEDS, jobs: int = 1) -> dict[str, Any]:
    """The adaptive and reference baselines on the three ensembles of the comparison."""
    sets: dict[str, Any] = {}
    for name, relative in SETS.items():
        path = root / relative
        ensemble = GEN.load(path)
        sets[name] = {
            "ensemble": relative,
            "ensemble_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "seed": ensemble["seed"],
            "boxes": evaluate_ensemble(ensemble, seeds=seeds, jobs=jobs),
        }
    return {
        "schema": SCHEMA,
        "config": config(seeds),
        "config_sha256": config_sha256(seeds),
        "sets": sets,
    }


def render_results(results: Mapping[str, Any]) -> str:
    """The file's exact text: sorted keys, one box per line, a final newline."""

    def line(value: Any) -> str:
        return json.dumps(value, sort_keys=True, allow_nan=False)

    entries = [f" {line(key)}: {line(results[key])}" for key in sorted(results) if key != "sets"]
    sets = []
    for name in sorted(results["sets"]):
        item = results["sets"][name]
        parts = []
        for key in sorted(item):
            if key == "boxes":
                rows = ",\n".join(f"    {line(row)}" for row in item["boxes"])
                parts.append(f'   "boxes": [\n{rows}\n   ]')
            else:
                parts.append(f"   {line(key)}: {line(item[key])}")
        sets.append(f"  {line(name)}: {{\n" + ",\n".join(parts) + "\n  }")
    entries.append(' "sets": {\n' + ",\n".join(sets) + "\n }")
    return "{\n" + ",\n".join(entries) + "\n}\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--seeds", type=int, default=SEEDS)
    parser.add_argument("--jobs", type=int, default=4, help="forked workers; no number changes")
    args = parser.parse_args(argv)
    try:
        results = compute_results(seeds=args.seeds, jobs=args.jobs)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(render_results(results), encoding="utf-8")
    except Exception as exc:
        print(f"!! {type(exc).__name__}: {exc}")
        return 2
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
