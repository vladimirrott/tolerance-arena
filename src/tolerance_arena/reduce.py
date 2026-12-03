# SPDX-License-Identifier: EUPL-1.2
"""Counterexample reduction to the smallest failing offset (issue 13, spec section 6.4).

The stored angle stays fixed. The reducer measures offset magnitudes from zero toward the stored
offset on a declared step grid, stops at the first violation, and writes the reduced case with its
measured steps. Every step reserves one credit in the search ledger and makes one native query
through ``verify.evaluate``. There is no model, no optimizer and no interpolation in this step.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

from tolerance_arena import evidence, replay, verify
from tolerance_arena import ledger as lg
from tolerance_arena import models as m
from tolerance_arena import search as search_mod


class ReductionError(ValueError):
    """A reduction cannot start, cannot finish, or leaves no confirmed reduced case."""

    def __init__(
        self,
        message: str,
        *,
        steps: tuple[evidence.ReductionStep, ...] = (),
        ledger: lg.SearchLedger | None = None,
    ) -> None:
        super().__init__(message)
        self.steps = steps
        self.ledger = ledger


@dataclass(frozen=True)
class ReductionBudget:
    """The declared step and the maximum number of measured steps."""

    step_mm: float = 0.1
    max_steps: int = 12

    def __post_init__(self) -> None:
        step = self.step_mm
        if isinstance(step, bool) or not isinstance(step, (int, float)):
            raise ValueError(f"step_mm must be a number, got {step!r}")
        if not math.isfinite(step) or step <= 0:
            raise ValueError(f"step_mm must be positive and finite, got {step!r}")
        budget = self.max_steps
        if isinstance(budget, bool) or not isinstance(budget, int):
            raise ValueError(f"max_steps must be an integer, got {budget!r}")
        if budget < 1:
            raise ValueError(f"max_steps must be positive, got {budget!r}")


@dataclass(frozen=True)
class ReductionOutcome:
    """The written reduced bundle and the measured path to it."""

    bundle: evidence.WrittenBundle
    record: evidence.ReductionRecord
    reduced_clearance: verify.ClearanceResult
    original_scenario: verify.Scenario
    reduced_scenario: verify.Scenario
    steps: tuple[evidence.ReductionStep, ...]
    already_minimal: bool
    credits_spent: int
    native_queries: int


def magnitudes(original_mm: float, step_mm: float) -> tuple[float, ...]:
    """The grid from zero to ``original_mm``: step multiples, then the original exactly once."""
    if isinstance(original_mm, bool) or not isinstance(original_mm, (int, float)):
        raise ValueError(f"original_mm must be a number, got {original_mm!r}")
    if isinstance(step_mm, bool) or not isinstance(step_mm, (int, float)):
        raise ValueError(f"step_mm must be a number, got {step_mm!r}")
    if not math.isfinite(original_mm) or original_mm < 0:
        raise ValueError(f"original_mm must be finite and non-negative, got {original_mm!r}")
    if not math.isfinite(step_mm) or step_mm <= 0:
        raise ValueError(f"step_mm must be positive and finite, got {step_mm!r}")
    if original_mm == 0:
        return (0.0,)
    intervals = math.ceil(original_mm / step_mm)
    values: list[float] = []
    for index in range(intervals + 1):
        raw = index * step_mm
        value = min(raw, original_mm)
        if value != original_mm:
            value = float(f"{value:.12g}")
        if not values or value > values[-1]:
            values.append(value)
    return tuple(values)


def _signed_offset(magnitude: float, original_offset_mm: float) -> float:
    if magnitude == 0:
        return 0.0
    return math.copysign(magnitude, original_offset_mm)


def _typed_scenario(spec: m.MechanismSpec, scenario: verify.Scenario) -> m.Scenario:
    return m.parse_scenario_document(spec, evidence.scenario_document_for(spec, scenario))


def _step(
    index: int,
    scenario: verify.Scenario,
    typed: m.Scenario,
    result: verify.ClearanceResult,
) -> evidence.ReductionStep:
    return evidence.ReductionStep(
        index=index,
        angle_deg=scenario.angle_deg,
        offset_mm=scenario.offset_mm,
        measured_distance_mm=result.minimum_distance_mm,
        verdict=result.requirement_verdict,
        reason_codes=result.reason_codes,
        scenario_id=typed.scenario_id,
    )


def reduce_bundle(
    directory: str | Path,
    measure: verify.MeasureFn,
    *,
    step_mm: float = 0.1,
    max_steps: int = 12,
    command: str = "arena reduce",
) -> ReductionOutcome:
    """Reduce the stored counterexample at its failing angle, or fail closed."""
    budget = ReductionBudget(step_mm=step_mm, max_steps=max_steps)
    if not callable(measure):
        raise ValueError("measure must be callable")
    loaded = replay.load_bundle(directory)
    root = loaded.directory
    if (root / evidence.REDUCTION_FILE).exists() or (
        root / evidence.REDUCTION_LEDGER_FILE
    ).exists():
        raise ReductionError("the bundle already contains a counterexample reduction")
    try:
        spec = m.parse_spec_document(loaded.specification)
        m.require_verifiable(spec, loaded.design, loaded.scenario)
        space = search_mod.SearchSpace.from_spec(spec)
    except (m.SpecError, ValueError) as exc:
        raise ReductionError(f"the bundle cannot be reduced: {exc}") from exc

    original_scenario = verify.validate_scenario(
        loaded.scenario.angle_deg,
        loaded.scenario.offset_mm,
    )
    original_offset = original_scenario.offset_mm
    grid = magnitudes(abs(original_offset), budget.step_mm)
    book = lg.SearchLedger.in_memory(budget.max_steps)
    evaluator = search_mod.SearchEvaluator(book, measure, retries=0)
    steps: list[evidence.ReductionStep] = []
    results: list[verify.ClearanceResult] = []
    first_violating: int | None = None

    try:
        for index, magnitude in enumerate(grid):
            offset = _signed_offset(magnitude, original_offset)
            scenario = space.scenario(original_scenario.angle_deg, offset)
            typed = _typed_scenario(spec, scenario)
            result = evaluator.evaluate(scenario, use_cache=False)
            if result.native_error is not None or result.minimum_distance_mm is None:
                raise ReductionError(
                    f"kernel query failed at offset {offset!r} mm: "
                    f"{result.native_error or 'no measurement'}",
                    steps=tuple(steps),
                    ledger=book,
                )
            steps.append(_step(index, scenario, typed, result))
            results.append(result)
            if result.requirement_verdict == "violated":
                first_violating = index
                break
    except lg.BudgetExhausted as exc:
        raise ReductionError(
            f"step budget {budget.max_steps} exhausted after {len(steps)} measurements: "
            "no violating offset was measured",
            steps=tuple(steps),
            ledger=book,
        ) from exc

    if first_violating is None:
        raise ReductionError(
            f"the stored counterexample does not reproduce as violated at offset "
            f"{original_offset!r} mm: no reduced case was written",
            steps=tuple(steps),
            ledger=book,
        )
    reduced_index = first_violating
    reduced_result = results[reduced_index]
    reduced_step = steps[reduced_index]
    previous = steps[reduced_index - 1] if reduced_index > 0 else None
    already_minimal = reduced_index == len(grid) - 1
    reduced_scenario = verify.validate_scenario(
        reduced_step.angle_deg,
        reduced_step.offset_mm,
    )
    reduced_document = evidence.scenario_document_for(spec, reduced_scenario)
    counters = book.counters()
    record = evidence.ReductionRecord(
        angle_deg=reduced_step.angle_deg,
        original_scenario=loaded.scenario_document,
        original_scenario_id=loaded.scenario.scenario_id,
        original_result=loaded.result.model_dump(mode="json"),
        original_offset_mm=original_offset,
        original_distance_mm=loaded.result.constraints[0].measured_distance_mm,
        reduced_scenario=reduced_document,
        reduced_scenario_id=_typed_scenario(spec, reduced_scenario).scenario_id,
        reduced_offset_mm=reduced_step.offset_mm,
        reduced_distance_mm=reduced_result.minimum_distance_mm,
        step_mm=budget.step_mm,
        step_budget=budget.max_steps,
        steps=tuple(steps),
        next_smaller_offset_mm=previous.offset_mm if previous is not None else None,
        next_smaller_distance_mm=(previous.measured_distance_mm if previous is not None else None),
        next_smaller_verdict=previous.verdict if previous is not None else None,
        already_minimal=already_minimal,
        credits_spent=counters.evaluation_credits,
        native_queries=counters.native_queries,
        ledger_file=evidence.REDUCTION_LEDGER_FILE,
    )
    stop_reason = "already_minimal" if already_minimal else "reduced"
    provenance = evidence.BundleProvenance(
        algorithm={
            "strategy": "counterexample-reduction",
            "method": evidence.REDUCTION_METHOD,
            "angle_deg": reduced_step.angle_deg,
            "step_mm": budget.step_mm,
            "status": "completed",
            "stop_reason": stop_reason,
            "source_algorithm": dict(loaded.manifest.algorithm),
        },
        budget={
            "max_evaluations": budget.max_steps,
            "credits_spent": counters.evaluation_credits,
            "native_queries": counters.native_queries,
            "evaluations": counters.evaluations,
            "rejected_requests": counters.rejected_requests,
            "retries": counters.retries,
            "cache_hits": counters.cache_hits,
            "confirmation_queries": counters.confirmation_queries,
            "polishing_evaluations": counters.polishing_evaluations,
            "findings": 1,
        },
        completion_reason=stop_reason,
    )
    written = evidence.write_bundle(
        root,
        spec=spec,
        scenario_document=reduced_document,
        clearance=reduced_result,
        command=command,
        provenance=provenance,
        reduction=record,
        extra_documents={evidence.REDUCTION_LEDGER_FILE: book.document()},
        replace=True,
    )
    return ReductionOutcome(
        bundle=written,
        record=record,
        reduced_clearance=reduced_result,
        original_scenario=original_scenario,
        reduced_scenario=reduced_scenario,
        steps=tuple(steps),
        already_minimal=already_minimal,
        credits_spent=counters.evaluation_credits,
        native_queries=counters.native_queries,
    )


def reduction_document(outcome: ReductionOutcome) -> dict[str, object]:
    """The JSON summary printed by ``arena reduce --json``."""
    record = outcome.record
    return {
        "reduction": "already_minimal" if outcome.already_minimal else "reduced",
        "bundle": str(outcome.bundle.directory),
        "reduction_id": record.reduction_id,
        "angle_deg": record.angle_deg,
        "original_offset_mm": record.original_offset_mm,
        "original_distance_mm": record.original_distance_mm,
        "reduced_offset_mm": record.reduced_offset_mm,
        "reduced_distance_mm": record.reduced_distance_mm,
        "step_mm": record.step_mm,
        "step_budget": record.step_budget,
        "steps": [step.model_dump(mode="json") for step in record.steps],
        "next_smaller_offset_mm": record.next_smaller_offset_mm,
        "next_smaller_distance_mm": record.next_smaller_distance_mm,
        "next_smaller_verdict": record.next_smaller_verdict,
        "already_minimal": record.already_minimal,
        "credits_spent": record.credits_spent,
        "native_queries": record.native_queries,
        "ledger_file": record.ledger_file,
    }
