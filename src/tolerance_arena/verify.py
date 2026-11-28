# SPDX-License-Identifier: EUPL-1.2
"""Scenario validation, verdict rules, fail-closed evaluation and the finite sweep.

Only a completed kernel query that agrees with the oracle can produce ``satisfied``. A failed
query, a kernel/oracle mismatch, an ambiguous gap or an unclassified relation is
``indeterminate``, and none of them is ever replaced by the oracle value.

The three numerical settings are kept apart on purpose (spec section 4.4): the engineering
requirement, the kernel-versus-oracle comparison tolerance, and the decision ambiguity band.
"""

from __future__ import annotations

import platform
from collections.abc import Callable, Iterable, Sequence
from importlib import metadata
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from tolerance_arena.fixture import FixtureError, build_obstacle, build_pin
from tolerance_arena.native import NativeMeasurement, NativeQueryError, measure_distance
from tolerance_arena.oracle import ANGLE_RANGE_DEG, OFFSET_RANGE_MM, reference_clearance_mm

MINIMUM_CLEARANCE_MM = 1.5
ORACLE_TOLERANCE_MM = 1e-5
AMBIGUITY_BAND_MM = 1e-5
CHECKED_PAIR = ("pin", "obstacle")

Verdict = Literal["satisfied", "violated", "indeterminate"]
Relation = Literal["separated", "unknown"]
Conclusion = Literal["failure_found", "no_failure_found", "inconclusive"]
Point = tuple[float, float, float]

Angle = Annotated[
    float,
    Field(strict=True, ge=ANGLE_RANGE_DEG[0], le=ANGLE_RANGE_DEG[1], allow_inf_nan=False),
]
Offset = Annotated[
    float,
    Field(strict=True, ge=OFFSET_RANGE_MM[0], le=OFFSET_RANGE_MM[1], allow_inf_nan=False),
]


class InvalidScenario(ValueError):
    """Input outside the fixture domain, or not a plain finite number."""


class Scenario(BaseModel):
    """One pose and one obstacle offset. Degrees and millimetres. Never coerced."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    angle_deg: Angle
    offset_mm: Offset


class Settings(BaseModel):
    model_config = ConfigDict(frozen=True)

    minimum_clearance_mm: float = MINIMUM_CLEARANCE_MM
    oracle_tolerance_mm: float = ORACLE_TOLERANCE_MM
    ambiguity_band_mm: float = AMBIGUITY_BAND_MM


class ClearanceResult(BaseModel):
    """The measured gap for one scenario and what it means for the 1.5 mm requirement."""

    model_config = ConfigDict(frozen=True)

    scenario: Scenario
    checked_pair: tuple[str, str]
    minimum_clearance_mm: float
    minimum_distance_mm: float | None
    reference_distance_mm: float
    abs_difference_mm: float | None
    relation: Relation
    requirement_verdict: Verdict
    reason_codes: tuple[str, ...]
    witness_points_mm: tuple[Point, Point] | None
    native_error: str | None
    settings: Settings


class SweepResult(BaseModel):
    """A finite sampled campaign. It describes the grid and nothing outside it."""

    model_config = ConfigDict(frozen=True)

    checked_pair: tuple[str, str]
    sampled: bool
    angles_deg: tuple[float, ...]
    offsets_mm: tuple[float, ...]
    points_evaluated: int
    violated: int
    indeterminate: int
    satisfied: int
    minimum_measured_distance_mm: float | None
    campaign_conclusion: Conclusion
    scope_statement: str
    results: tuple[ClearanceResult, ...]
    settings: Settings


MeasureFn = Callable[[Scenario], NativeMeasurement]


def validate_scenario(angle_deg: object, offset_mm: object) -> Scenario:
    """Build a ``Scenario`` or raise ``InvalidScenario``. Booleans and strings are rejected."""
    try:
        return Scenario(angle_deg=angle_deg, offset_mm=offset_mm)  # type: ignore[arg-type]
    except ValidationError as exc:
        problems = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())
        raise InvalidScenario(problems) from exc


def classify_clearance(
    distance_mm: float, *, agrees: bool, relation: Relation
) -> tuple[Verdict, tuple[str, ...]]:
    """The frozen decision rule. ``agrees`` means kernel and oracle match within tolerance."""
    if not agrees:
        return "indeterminate", ("native_reference_mismatch",)
    if distance_mm < MINIMUM_CLEARANCE_MM - AMBIGUITY_BAND_MM:
        reasons = ("clearance_below_minimum",)
        if relation != "separated":
            reasons += ("relation_unclassified",)
        return "violated", reasons
    if distance_mm <= MINIMUM_CLEARANCE_MM + AMBIGUITY_BAND_MM:
        return "indeterminate", ("within_ambiguity_band",)
    if relation == "separated":
        return "satisfied", ()
    return "indeterminate", ("relation_unclassified",)


def measure_scenario(scenario: Scenario) -> NativeMeasurement:
    """Build the two solids for ``scenario`` and measure them with the real kernel."""
    return measure_distance(build_pin(scenario.angle_deg), build_obstacle(scenario.offset_mm))


def evaluate(scenario: Scenario, measure: MeasureFn = measure_scenario) -> ClearanceResult:
    """Measure ``scenario`` and judge it. ``measure`` is the injection seam for failure tests."""
    reference = reference_clearance_mm(scenario.angle_deg, scenario.offset_mm)
    common = {
        "scenario": scenario,
        "checked_pair": CHECKED_PAIR,
        "minimum_clearance_mm": MINIMUM_CLEARANCE_MM,
        "reference_distance_mm": reference,
        "settings": Settings(),
    }
    failed = {
        "minimum_distance_mm": None,
        "abs_difference_mm": None,
        "relation": "unknown",
        "requirement_verdict": "indeterminate",
        "witness_points_mm": None,
    }
    try:
        measurement = measure(scenario)
    except NativeQueryError as exc:
        return ClearanceResult(
            **common, **failed, reason_codes=("kernel_query_failed",), native_error=exc.reason_code
        )
    except FixtureError as exc:
        return ClearanceResult(
            **common,
            **failed,
            reason_codes=("fixture_check_failed",),
            native_error=f"fixture: {exc}",
        )
    distance = measurement.distance_mm
    difference = abs(distance - reference)
    agrees = difference <= ORACLE_TOLERANCE_MM  # a NaN difference compares false: mismatch
    relation: Relation = (
        "separated"
        if distance > ORACLE_TOLERANCE_MM and not measurement.inner_solution
        else "unknown"
    )
    verdict, reasons = classify_clearance(distance, agrees=agrees, relation=relation)
    return ClearanceResult(
        **common,
        minimum_distance_mm=distance,
        abs_difference_mm=difference,
        relation=relation,
        requirement_verdict=verdict,
        reason_codes=reasons,
        witness_points_mm=(measurement.point_on_first_mm, measurement.point_on_second_mm),
        native_error=None,
    )


def aggregate_conclusion(verdicts: Iterable[str]) -> Conclusion:
    """Campaign rule: a confirmed violation wins, then any open case, else a scoped clean run."""
    verdict_list = list(verdicts)
    if not verdict_list:
        raise ValueError("no completed evaluation: an empty campaign cannot report a conclusion")
    if not set(verdict_list) <= {"satisfied", "violated", "indeterminate"}:
        raise ValueError(f"unknown verdict in {sorted(set(verdict_list))}")
    if "violated" in verdict_list:
        return "failure_found"
    if "indeterminate" in verdict_list:
        return "inconclusive"
    return "no_failure_found"


def sweep(
    angles_deg: Sequence[object],
    offsets_mm: Sequence[object],
    measure: MeasureFn = measure_scenario,
) -> SweepResult:
    """Evaluate every angle and offset pair. The whole grid is validated before any CAD work."""
    angles, offsets = tuple(angles_deg), tuple(offsets_mm)
    if not angles or not offsets:
        raise InvalidScenario("the grid is empty: give at least one angle and one offset")
    scenarios = [validate_scenario(a, o) for a in angles for o in offsets]
    results = tuple(evaluate(s, measure) for s in scenarios)
    verdicts = [r.requirement_verdict for r in results]
    distances = [r.minimum_distance_mm for r in results if r.minimum_distance_mm is not None]
    angle_values = tuple(s.angle_deg for s in scenarios[:: len(offsets)])
    offset_values = tuple(s.offset_mm for s in scenarios[: len(offsets)])
    statement = (
        f"Sampled grid only: {len(results)} points ({len(angle_values)} angles x "
        f"{len(offset_values)} offsets) for the pair pin/obstacle. This says nothing about "
        "angles or offsets between grid points, other occurrence pairs, or any assembly."
    )
    return SweepResult(
        checked_pair=CHECKED_PAIR,
        sampled=True,
        angles_deg=angle_values,
        offsets_mm=offset_values,
        points_evaluated=len(results),
        violated=verdicts.count("violated"),
        indeterminate=verdicts.count("indeterminate"),
        satisfied=verdicts.count("satisfied"),
        minimum_measured_distance_mm=min(distances) if distances else None,
        campaign_conclusion=aggregate_conclusion(verdicts),
        scope_statement=statement,
        results=results,
        settings=Settings(),
    )


def environment() -> dict[str, str]:
    """Versions that a result depends on (REQ-03)."""

    def version(distribution: str) -> str:
        try:
            return metadata.version(distribution)
        except metadata.PackageNotFoundError:
            return "not installed"

    return {
        "python": platform.python_version(),
        "build123d": version("build123d"),
        "cadquery-ocp-novtk": version("cadquery-ocp-novtk"),
        "tolerance-arena": version("tolerance-arena"),
    }
