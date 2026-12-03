# SPDX-License-Identifier: EUPL-1.2
"""Bounded, seeded search over the declared motion and variation domain (issue 9).

One evaluator charges the ledger, calls the verifier and counts the native query. Deterministic
diagnostics run first, then a seeded random, Sobol or SciPy differential evolution strategy.
A candidate violation is confirmed by a fresh query that bypasses the cache before it becomes a
finding. The objective is only a search aid; ``verify.evaluate`` remains the verdict rule.
"""

from __future__ import annotations

import math
import random
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import ValidationError

from tolerance_arena import hashing, verify
from tolerance_arena import ledger as lg
from tolerance_arena.bindings import Variation
from tolerance_arena.oracle import ANGLE_RANGE_DEG, OFFSET_RANGE_MM

Strategy = Literal["seeded", "sobol", "differential-evolution"]
STRATEGIES: tuple[Strategy, ...] = ("seeded", "sobol", "differential-evolution")
SearchStatus = Literal["completed", "exhausted", "cancelled"]
Execution = Literal["completed", "cancelled"]
Phase = Literal["search", "polish"]

MAX_RETRIES = 3
FAILED_QUERY_SCORE = 1e6


class _Cancelled(Exception):
    """Internal: the caller asked the search to stop."""


class _WallTimeExhausted(Exception):
    """Internal: the wall-time budget ran out."""


def _is_int(value: object) -> bool:
    return not isinstance(value, bool) and isinstance(value, int)


@dataclass(frozen=True)
class SearchBudget:
    """Evaluation, seed and stopping limits for one search."""

    max_evaluations: int
    seed: int
    strategy: Strategy = "seeded"
    max_wall_time_s: float | None = None
    retries: int = 1
    polish: bool = True

    def __post_init__(self) -> None:
        if not _is_int(self.max_evaluations) or self.max_evaluations < 1:
            raise ValueError(
                f"max_evaluations must be a positive integer, got {self.max_evaluations!r}"
            )
        if not _is_int(self.seed) or not 0 <= self.seed <= 0xFFFFFFFF:
            raise ValueError(f"seed must be an integer in [0, 2^32-1], got {self.seed!r}")
        if self.strategy not in STRATEGIES:
            raise ValueError(f"unknown strategy {self.strategy!r}: choose from {STRATEGIES}")
        if self.max_wall_time_s is not None:
            seconds = self.max_wall_time_s
            if isinstance(seconds, bool) or not isinstance(seconds, (int, float)):
                raise ValueError(f"max_wall_time_s must be a number, got {seconds!r}")
            if not math.isfinite(seconds) or seconds <= 0:
                raise ValueError(f"max_wall_time_s must be positive and finite, got {seconds!r}")
        if not _is_int(self.retries) or not 0 <= self.retries <= MAX_RETRIES:
            raise ValueError(f"retries must be an integer in [0, {MAX_RETRIES}]")
        if not isinstance(self.polish, bool):
            raise ValueError("polish must be a boolean")


@dataclass(frozen=True)
class SearchSpace:
    """The declared angle and offset bounds. Nothing is clamped."""

    angle_min_deg: float = ANGLE_RANGE_DEG[0]
    angle_max_deg: float = ANGLE_RANGE_DEG[1]
    offset_min_mm: float = OFFSET_RANGE_MM[0]
    offset_max_mm: float = OFFSET_RANGE_MM[1]
    # An assembly passes its own outer limits and a domain object that validates a candidate
    # (``scenario(q, delta)``) and answers ``contains(scenario)``. The defaults are the fixture.
    limits: tuple[tuple[float, float], tuple[float, float]] = (ANGLE_RANGE_DEG, OFFSET_RANGE_MM)
    domain: Any = None

    def __post_init__(self) -> None:
        values = (
            self.angle_min_deg,
            self.angle_max_deg,
            self.offset_min_mm,
            self.offset_max_mm,
        )
        if any(isinstance(value, bool) or not isinstance(value, (int, float)) for value in values):
            raise ValueError("search bounds must be numbers")
        if not all(math.isfinite(value) for value in values):
            raise ValueError("search bounds must be finite")
        if self.angle_min_deg > self.angle_max_deg or self.offset_min_mm > self.offset_max_mm:
            raise ValueError("search bounds are reversed")
        angle_limits, offset_limits = self.limits
        if not (
            angle_limits[0] <= self.angle_min_deg <= angle_limits[1]
            and angle_limits[0] <= self.angle_max_deg <= angle_limits[1]
            and offset_limits[0] <= self.offset_min_mm <= offset_limits[1]
            and offset_limits[0] <= self.offset_max_mm <= offset_limits[1]
        ):
            raise ValueError("search bounds leave the fixture domain")

    @classmethod
    def from_spec(cls, spec: object) -> SearchSpace:
        """Read the single joint and single uncertainty of a verifiable specification."""
        from tolerance_arena import models as m

        if not isinstance(spec, m.MechanismSpec):
            raise ValueError(f"expected a MechanismSpec, got {type(spec).__name__}")
        if len(spec.joints) != 1 or len(spec.uncertainties) != 1:
            raise ValueError("search supports exactly one joint and one uncertainty")
        low_angle, high_angle = spec.joints[0].limits_deg
        low_offset, high_offset = spec.uncertainties[0].bounds
        return cls(
            angle_min_deg=low_angle,
            angle_max_deg=high_angle,
            offset_min_mm=low_offset,
            offset_max_mm=high_offset,
        )

    def scenario(self, angle_deg: float, offset_mm: float) -> Any:
        if self.domain is not None:
            scenario = self.domain.scenario(angle_deg, offset_mm)
            if not self.contains(scenario):
                raise verify.InvalidScenario(
                    f"scenario ({angle_deg}, {offset_mm}) is outside the search bounds"
                )
            return scenario
        scenario = verify.validate_scenario(angle_deg, offset_mm)
        if not self.contains(scenario):
            raise verify.InvalidScenario(
                f"scenario ({scenario.angle_deg}, {scenario.offset_mm}) is outside the "
                f"search bounds [{self.angle_min_deg}, {self.angle_max_deg}] deg and "
                f"[{self.offset_min_mm}, {self.offset_max_mm}] mm"
            )
        return scenario

    def contains(self, scenario: object) -> bool:
        if self.domain is not None:
            return bool(self.domain.contains(scenario))
        try:
            if not isinstance(scenario, verify.Scenario):
                return False
            checked = verify.Scenario.model_validate(scenario)
        except (ValidationError, verify.InvalidScenario):
            return False
        return (
            self.angle_min_deg <= checked.angle_deg <= self.angle_max_deg
            and self.offset_min_mm <= checked.offset_mm <= self.offset_max_mm
        )


def scenario_key(scenario: Any) -> str:
    """The stable identity of one candidate scenario."""
    return hashing.canonical_sha256(scenario)


class SearchEvaluator:
    """The only path from a search strategy to a native query.

    It validates, checks the cache, reserves the credit, calls the measure function once per
    native entry, retries a failed query up to the declared limit, and confirms a violation with
    a fresh cache-bypassing query. ``native_calls`` is the number of calls it actually made.
    """

    def __init__(
        self,
        ledger: lg.SearchLedger,
        measure: verify.MeasureFn,
        *,
        variation: Variation | None = None,
        retries: int = 0,
        settings: verify.Settings | None = None,
        check: Callable[[object], Any] | None = None,
        evaluate: Callable[..., Any] | None = None,
        result_type: Any = None,
    ) -> None:
        if not callable(measure):
            raise ValueError("measure must be callable")
        if not _is_int(retries) or not 0 <= retries <= MAX_RETRIES:
            raise ValueError(f"retries must be an integer in [0, {MAX_RETRIES}]")
        self._ledger = ledger
        self._measure = measure
        self._variation = variation if variation is not None else Variation()
        self._settings = settings if settings is not None else verify.Settings()
        self._check = check if check is not None else verify.Scenario.model_validate
        self._evaluate = evaluate if evaluate is not None else verify.evaluate
        self._result_type = result_type if result_type is not None else verify.ClearanceResult
        self._retries = retries
        self._native_calls = 0

    @property
    def native_calls(self) -> int:
        return self._native_calls

    def _checked(self, scenario: object) -> Any:
        try:
            return self._check(scenario)
        except (ValidationError, verify.InvalidScenario) as exc:
            self._ledger.reject(None, "invalid scenario")
            raise verify.InvalidScenario(str(exc)) from exc

    def _evaluate_once(
        self,
        scenario: Any,
        *,
        phase: Phase,
        use_cache: bool,
        retry: bool,
        confirmation: bool,
    ) -> Any:
        key = scenario_key(scenario)
        polishing = phase == "polish"
        if use_cache:
            cached = self._ledger.cached_result(key)
            if cached is not None:
                seq = self._ledger.reserve_evaluation(
                    key, native=False, cache_hit=True, polishing=polishing
                )
                self._ledger.complete(seq, cached)
                return self._result_type.model_validate(cached)
        seq = self._ledger.reserve_evaluation(
            key,
            native=True,
            retry=retry,
            confirmation=confirmation,
            polishing=polishing,
        )
        self._native_calls += 1
        result = self._evaluate(scenario, self._measure, self._settings, self._variation)
        self._ledger.complete(seq, result.model_dump(mode="json"))
        return result

    def evaluate(self, scenario: Any, *, phase: Phase = "search", use_cache: bool = True) -> Any:
        if phase not in {"search", "polish"}:
            raise ValueError(f"unknown evaluation phase {phase!r}")
        checked = self._checked(scenario)
        result = self._evaluate_once(
            checked, phase=phase, use_cache=use_cache, retry=False, confirmation=False
        )
        for _ in range(self._retries):
            if result.native_error is None:
                break
            result = self._evaluate_once(
                checked, phase=phase, use_cache=False, retry=True, confirmation=False
            )
        return result

    def confirm(self, scenario: Any) -> Any:
        """A fresh, cache-bypassing measurement of a candidate violation."""
        checked = self._checked(scenario)
        return self._evaluate_once(
            checked, phase="search", use_cache=False, retry=False, confirmation=True
        )


@dataclass(frozen=True)
class SearchFinding:
    """A violation and the independent measurement that confirmed it."""

    scenario: Any
    result: Any
    confirmation: Any


@dataclass(frozen=True)
class SearchOutcome:
    """What the search did, what it found and the scope it can speak for."""

    strategy: Strategy
    seed: int
    budget: int
    status: SearchStatus
    stop_reason: str
    execution: Execution
    conclusion: verify.Conclusion
    evaluations: int
    credits_spent: int
    native_queries: int
    rejected_requests: int
    retries: int
    cache_hits: int
    confirmation_queries: int
    polishing_evaluations: int
    findings: tuple[SearchFinding, ...]
    scenarios: tuple[tuple[float, float], ...]
    latency_s: float
    scope_statement: str
    sequence: Mapping[str, object]
    events: tuple[dict[str, object], ...]
    unconfirmed_violations: int


def _diagnostic_points(space: SearchSpace) -> tuple[tuple[float, float], ...]:
    """Nominal, each bound with the other at its midpoint, and the four corners."""
    angle_mid = (space.angle_min_deg + space.angle_max_deg) / 2.0
    offset_mid = (space.offset_min_mm + space.offset_max_mm) / 2.0
    points = [
        (angle_mid, offset_mid),
        (space.angle_min_deg, offset_mid),
        (space.angle_max_deg, offset_mid),
        (angle_mid, space.offset_min_mm),
        (angle_mid, space.offset_max_mm),
        (space.angle_min_deg, space.offset_min_mm),
        (space.angle_min_deg, space.offset_max_mm),
        (space.angle_max_deg, space.offset_min_mm),
        (space.angle_max_deg, space.offset_max_mm),
    ]
    unique: list[tuple[float, float]] = []
    for point in points:
        if point not in unique:
            unique.append(point)
    return tuple(unique)


def _score(result: Any) -> float:
    """A search aid in millimetres. A failed query is never rewarded."""
    if result.minimum_distance_mm is None:
        return FAILED_QUERY_SCORE
    return float(result.minimum_distance_mm - result.minimum_clearance_mm)


def _scipy_stop(exc: RuntimeError) -> str | None:
    """The stop reason SciPy wrapped while it evaluated the initial population.

    SciPy catches ``TypeError`` and ``ValueError`` from the objective and re-raises a
    ``RuntimeError``. ``BudgetExhausted`` is a ``ValueError``; cancellation and wall-time
    exceptions derive from ``Exception`` and reach their own handlers unwrapped.
    """
    cause: BaseException | None = exc.__cause__
    while cause is not None:
        if isinstance(cause, lg.BudgetExhausted):
            return "evaluation_budget"
        cause = cause.__cause__
    return None


def run_search(
    budget: SearchBudget,
    space: SearchSpace,
    ledger: lg.SearchLedger,
    measure: verify.MeasureFn,
    *,
    should_stop: Callable[[], bool] | None = None,
    clock: Callable[[], float] | None = None,
    settings: verify.Settings | None = None,
    check: Callable[[object], Any] | None = None,
    evaluate: Callable[..., Any] | None = None,
    result_type: Any = None,
    pair_label: str = "pin/obstacle",
) -> SearchOutcome:
    """Run diagnostics and the selected strategy, then return the scoped outcome."""
    if ledger.budget != budget.max_evaluations:
        raise ValueError(
            f"ledger budget {ledger.budget} does not match the search budget "
            f"{budget.max_evaluations}"
        )
    if ledger.status != "running":
        raise lg.SearchStopped(f"ledger is {ledger.status}")
    if ledger.status != "running":
        raise lg.SearchStopped(f"ledger is {ledger.status}")
    if not callable(measure):
        raise ValueError("measure must be callable")
    now = clock or time.monotonic
    started = now()
    evaluator = SearchEvaluator(
        ledger,
        measure,
        retries=budget.retries,
        settings=settings,
        check=check,
        evaluate=evaluate,
        result_type=result_type,
    )
    diagnostics = _diagnostic_points(space)
    proposed: list[tuple[float, float]] = []
    proposed_keys: set[str] = set()
    results: list[Any] = []
    findings: list[SearchFinding] = []
    finding_keys: set[str] = set()
    confirmation_attempted: set[str] = set()
    events: list[dict[str, object]] = [
        {
            "event": "search_started",
            "strategy": budget.strategy,
            "seed": budget.seed,
            "budget": budget.max_evaluations,
        }
    ]
    unconfirmed = 0
    status: SearchStatus = "completed"
    stop_reason = "completed"
    sequence: dict[str, object] = {"kind": "python_random", "seed": budget.seed}

    def check_stop() -> None:
        if should_stop is not None and should_stop():
            raise _Cancelled
        if budget.max_wall_time_s is not None and now() - started > budget.max_wall_time_s:
            raise _WallTimeExhausted

    def consider(angle_deg: float, offset_mm: float, phase: Phase) -> Any:
        nonlocal unconfirmed
        scenario = space.scenario(angle_deg, offset_mm)
        key = scenario_key(scenario)
        if key not in proposed_keys:
            proposed_keys.add(key)
            proposed.append((scenario.angle_deg, scenario.offset_mm))
        result = evaluator.evaluate(scenario, phase=phase)
        results.append(result)
        if result.requirement_verdict != "violated" or key in finding_keys:
            return result
        if key in confirmation_attempted:
            return result
        confirmation_attempted.add(key)
        try:
            confirmation = evaluator.confirm(scenario)
        except lg.BudgetExhausted:
            unconfirmed += 1
            raise
        results.append(confirmation)
        if confirmation.requirement_verdict == "violated":
            finding = SearchFinding(scenario=scenario, result=result, confirmation=confirmation)
            findings.append(finding)
            finding_keys.add(key)
            ledger.record_finding(
                {
                    "scenario_key": key,
                    "scenario": scenario.model_dump(mode="json"),
                    "result": result.model_dump(mode="json"),
                    "confirmation": confirmation.model_dump(mode="json"),
                }
            )
            events.append(
                {
                    "event": "finding_confirmed",
                    "scenario_key": key,
                    "angle_deg": scenario.angle_deg,
                    "offset_mm": scenario.offset_mm,
                    "distance_mm": confirmation.minimum_distance_mm,
                }
            )
        else:
            unconfirmed += 1
            events.append(
                {
                    "event": "confirmation_conflict",
                    "scenario_key": key,
                    "first": result.requirement_verdict,
                    "confirmation": confirmation.requirement_verdict,
                }
            )
        return result

    try:
        for angle_deg, offset_mm in diagnostics:
            check_stop()
            consider(angle_deg, offset_mm, "search")
        if budget.strategy == "seeded":
            planned = max(0, budget.max_evaluations - len(diagnostics))
            sequence = {"kind": "python_random", "seed": budget.seed}
            generator = random.Random(budget.seed)
            for _ in range(planned):
                check_stop()
                consider(
                    generator.uniform(space.angle_min_deg, space.angle_max_deg),
                    generator.uniform(space.offset_min_mm, space.offset_max_mm),
                    "search",
                )
        elif budget.strategy == "sobol":
            planned = max(0, budget.max_evaluations - len(diagnostics))
            base2 = max(0, math.ceil(math.log2(planned))) if planned else 0
            from scipy.stats import qmc

            engine = qmc.Sobol(d=2, scramble=True, seed=budget.seed)
            points = engine.random_base2(base2)
            sequence = {
                "kind": "sobol",
                "seed": budget.seed,
                "scramble": True,
                "base2": base2,
                "drawn": len(points),
                "used": 0,
            }
            for index in range(min(planned, len(points))):
                check_stop()
                sequence["used"] = index + 1
                unit = points[index]
                consider(
                    space.angle_min_deg
                    + float(unit[0]) * (space.angle_max_deg - space.angle_min_deg),
                    space.offset_min_mm
                    + float(unit[1]) * (space.offset_max_mm - space.offset_min_mm),
                    "search",
                )
        else:
            remaining = max(0, budget.max_evaluations - len(diagnostics))
            if remaining and ledger.remaining() > 0:
                from scipy.optimize import differential_evolution, minimize

                # Keep roughly half the remaining budget for the polishing phase.
                de_allowance = max(1, remaining // 2)
                popsize = max(1, min(5, de_allowance // 2))
                maxiter = max(1, de_allowance // (2 * popsize))
                sequence = {
                    "kind": "scipy_differential_evolution",
                    "seed": budget.seed,
                    "init": "latinhypercube",
                    "popsize": popsize,
                    "maxiter": maxiter,
                    "polish": "none",
                }
                polishing = {"active": False}

                def objective(unit: Sequence[float]) -> float:
                    check_stop()
                    values = tuple(float(value) for value in unit)
                    result = consider(
                        space.angle_min_deg
                        + values[0] * (space.angle_max_deg - space.angle_min_deg),
                        space.offset_min_mm
                        + values[1] * (space.offset_max_mm - space.offset_min_mm),
                        "polish" if polishing["active"] else "search",
                    )
                    return _score(result)

                de_result = differential_evolution(
                    objective,
                    [(0.0, 1.0), (0.0, 1.0)],
                    seed=budget.seed,
                    maxiter=maxiter,
                    popsize=popsize,
                    polish=False,
                    init="latinhypercube",
                    updating="immediate",
                    workers=1,
                    tol=1e-9,
                    atol=0.0,
                )
                if budget.polish and ledger.remaining() > 0:
                    polishing["active"] = True
                    maxfev = min(20, ledger.remaining())
                    sequence["polish"] = f"nelder-mead:{maxfev}"
                    minimize(
                        objective,
                        de_result.x,
                        method="Nelder-Mead",
                        bounds=[(0.0, 1.0), (0.0, 1.0)],
                        options={"maxfev": maxfev},
                    )
    except lg.BudgetExhausted:
        status = "exhausted"
        stop_reason = "evaluation_budget"
    except _Cancelled:
        status = "cancelled"
        stop_reason = "cancelled"
    except _WallTimeExhausted:
        status = "exhausted"
        stop_reason = "wall_time"
    except RuntimeError as exc:
        stop = _scipy_stop(exc)
        if stop is None:
            raise
        status = "cancelled" if stop == "cancelled" else "exhausted"
        stop_reason = stop

    if status == "cancelled":
        if ledger.status == "running":
            ledger.set_status("cancelled")
    elif status == "exhausted":
        if ledger.status == "running":
            ledger.set_status("exhausted")
    elif ledger.status == "running":
        ledger.set_status("completed")

    counters = ledger.counters()
    if findings:
        conclusion: verify.Conclusion = "failure_found"
    elif unconfirmed or status == "cancelled" or not results:
        conclusion = "inconclusive"
    else:
        conclusion = verify.aggregate_conclusion(result.requirement_verdict for result in results)
    scope = (
        f"Bounded search only: {len(proposed)} candidate scenarios proposed by "
        f"{budget.strategy} (seed {budget.seed}) with {counters.evaluation_credits} of "
        f"{budget.max_evaluations} evaluation credits for the pair {pair_label}. This says "
        "nothing about scenarios between or beyond the evaluated points, other occurrence "
        "pairs, or any assembly."
    )
    events.append(
        {
            "event": "search_finished",
            "status": status,
            "stop_reason": stop_reason,
            "conclusion": conclusion,
            "credits": counters.evaluation_credits,
            "native_queries": counters.native_queries,
        }
    )
    return SearchOutcome(
        strategy=budget.strategy,
        seed=budget.seed,
        budget=budget.max_evaluations,
        status=status,
        stop_reason=stop_reason,
        execution="cancelled" if status == "cancelled" else "completed",
        conclusion=conclusion,
        evaluations=counters.evaluations,
        credits_spent=counters.evaluation_credits,
        native_queries=counters.native_queries,
        rejected_requests=counters.rejected_requests,
        retries=counters.retries,
        cache_hits=counters.cache_hits,
        confirmation_queries=counters.confirmation_queries,
        polishing_evaluations=counters.polishing_evaluations,
        findings=tuple(findings),
        scenarios=tuple(proposed),
        latency_s=max(0.0, now() - started),
        scope_statement=scope,
        sequence=sequence,
        events=tuple(events),
        unconfirmed_violations=unconfirmed,
    )
