# SPDX-License-Identifier: EUPL-1.2
"""Verdicts and the sampled sweep for an assembly (AP-02, AP-04, AP-05).

``verify.ClearanceResult`` and ``verify.SweepResult`` check the oracle of the rotating pin and fix
the fixture name and the pair, so an assembly has its own twins here. They share the decision rule
(``verify.classify_clearance``), the three numerical settings (``verify.Settings``), the
aggregation (``verify.aggregate_conclusion``) and the grid helpers with the pin. A completed
measurement is judged ``satisfied`` only when it agrees with a reference: the analytic gap of a
family, or an independent second measurement. A failed query, a mismatch, a missing reference and
a non-finite value are ``indeterminate`` and never take a value from the reference.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from tolerance_arena import verify
from tolerance_arena.assembly.context import AssemblyContext, AssemblyScenario
from tolerance_arena.assembly.types import AssemblyError
from tolerance_arena.kernel_types import FixtureError, NativeQueryError, Point

ReferenceSource = Literal["analytic", "remeasure", "none"]
Finite = Annotated[float, Field(allow_inf_nan=False)]
NonNegativeFinite = Annotated[float, Field(ge=0.0, allow_inf_nan=False)]
SCOPE_PREFIX = verify.SCOPE_PREFIX
MAX_DETAIL_CHARS = verify.MAX_DETAIL_CHARS
_ABS_TOL = 1e-12


def _finite_point(label: str, value: object) -> Point:
    if (
        not isinstance(value, tuple)
        or len(value) != 3
        or not all(type(c) is float and math.isfinite(c) for c in value)
    ):
        raise ValueError(f"{label} must be a tuple of three finite floats, got {value!r}")
    return (value[0], value[1], value[2])


@dataclass(frozen=True)
class AssemblyMeasurement:
    """One completed query at one pose, as the shared evaluation reads it.

    ``repeat_distance_mm`` is the independent second measurement of the same pose, present when the
    assembly has no analytic reference. ``overlap`` is true exactly when the distance is 0.
    """

    distance_mm: float
    point_on_first_mm: Point
    point_on_second_mm: Point
    overlap: bool
    repeat_distance_mm: float | None = None

    def __post_init__(self) -> None:
        for name in ("distance_mm",):
            value = getattr(self, name)
            if type(value) is not float or not math.isfinite(value) or value < 0.0:
                raise ValueError(f"{name} must be a finite float, not negative, got {value!r}")
        _finite_point("point_on_first_mm", self.point_on_first_mm)
        _finite_point("point_on_second_mm", self.point_on_second_mm)
        if type(self.overlap) is not bool or self.overlap != (self.distance_mm == 0.0):
            raise ValueError("overlap must be true exactly when distance_mm is 0")
        again = self.repeat_distance_mm
        if again is not None and (
            type(again) is not float or not math.isfinite(again) or again < 0.0
        ):
            raise ValueError(f"repeat_distance_mm must be a finite float >= 0, got {again!r}")


MeasureFn = Callable[[AssemblyScenario], AssemblyMeasurement]
ReferenceFn = Callable[[AssemblyScenario], float]


def scope_text(pair_label: str) -> str:
    return (
        f"Checked the pair {pair_label} at this one pose only. Nothing else was checked: "
        "no other pairs, poses, deviations or assemblies."
    )


class AssemblyClearanceResult(BaseModel):
    """The measured gap for one scenario and what it means for the requirement.

    The validator recomputes the verdict, the reason codes, the relation and the difference from
    the stored fields, so a result that was edited or built by hand cannot disagree with itself.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    scenario: AssemblyScenario
    assembly_id: str = Field(min_length=1)
    requirement: str
    checked_pair: tuple[str, str]
    joint_unit: Literal["deg", "mm"]
    minimum_clearance_mm: Finite
    minimum_distance_mm: NonNegativeFinite | None
    reference_distance_mm: NonNegativeFinite | None
    reference_source: ReferenceSource
    abs_difference_mm: NonNegativeFinite | None
    relation: verify.Relation
    requirement_verdict: verify.Verdict
    reason_codes: tuple[verify.ReasonCode, ...]
    witness_points_mm: tuple[Point, Point] | None
    native_error: str | None
    native_detail: str | None = None
    settings: verify.Settings

    @model_validator(mode="after")
    def _fields_agree_with_each_other(self) -> AssemblyClearanceResult:
        settings = self.settings
        if self.minimum_clearance_mm != settings.minimum_clearance_mm:
            raise ValueError("minimum_clearance_mm differs from settings.minimum_clearance_mm")
        first, second = self.checked_pair
        if first == second or not first or not second:
            raise ValueError("checked_pair must be two distinct part names")
        if self.requirement != f"{first}-{second} gap >= {settings.minimum_clearance_mm:g} mm":
            raise ValueError("requirement does not describe minimum_clearance_mm")
        if (self.reference_source == "none") != (self.reference_distance_mm is None):
            raise ValueError("reference_source is none exactly when there is no reference")
        if self.native_error is not None:
            self._check_failed_query()
        else:
            self._check_completed_query(settings)
        return self

    def _check_failed_query(self) -> None:
        if (
            self.minimum_distance_mm is not None
            or self.abs_difference_mm is not None
            or self.witness_points_mm is not None
        ):
            raise ValueError("a failed query cannot carry a measurement")
        if self.reference_source == "remeasure":
            raise ValueError("a failed query has no second measurement to use as a reference")
        if self.relation != "unknown" or self.requirement_verdict != "indeterminate":
            raise ValueError("a failed query is indeterminate with an unknown relation")
        if self.reason_codes not in (("kernel_query_failed",), ("fixture_check_failed",)):
            raise ValueError(
                "a failed query has the reason code kernel_query_failed or fixture_check_failed"
            )
        if self.reason_codes == ("fixture_check_failed",) and (
            self.native_error != "fixture_check_failed"
        ):
            raise ValueError("a fixture failure has the native_error fixture_check_failed")

    def _check_completed_query(self, settings: verify.Settings) -> None:
        distance, difference = self.minimum_distance_mm, self.abs_difference_mm
        if distance is None or self.witness_points_mm is None:
            raise ValueError("a completed query has a distance and witness points")
        if self.native_detail is not None:
            raise ValueError("native_detail belongs to a failed query")
        reference = self.reference_distance_mm
        if reference is None:
            if difference is not None:
                raise ValueError("without a reference there is no difference")
        else:
            expected = abs(distance - reference)
            if difference is None or not math.isclose(difference, expected, abs_tol=_ABS_TOL):
                raise ValueError("abs_difference_mm is not |minimum_distance_mm - reference|")
        if self.relation == "separated" and not distance > settings.oracle_tolerance_mm:
            raise ValueError("a separated relation needs a gap above the oracle tolerance")
        agrees = difference is not None and difference <= settings.oracle_tolerance_mm
        expected_verdict = verify.classify_clearance(
            distance, agrees=agrees, relation=self.relation, settings=settings
        )
        if (self.requirement_verdict, self.reason_codes) != expected_verdict:
            raise ValueError(
                f"verdict {self.requirement_verdict} and reasons {self.reason_codes} do not "
                f"follow from the measurement: expected {expected_verdict}"
            )


def evaluate(
    context: AssemblyContext,
    scenario: AssemblyScenario,
    measure: MeasureFn,
    settings: verify.Settings | None = None,
    reference: ReferenceFn | None = None,
) -> AssemblyClearanceResult:
    """Measure ``scenario`` and judge it. A failed query is a result, never an exception."""
    checked = context.check(scenario)
    settings = settings or context.settings()
    analytic = None if reference is None else reference(checked)
    common: dict[str, Any] = {
        "scenario": checked,
        "assembly_id": context.assembly_id,
        "requirement": context.requirement_text(),
        "checked_pair": context.pair,
        "joint_unit": context.joint_unit,
        "minimum_clearance_mm": settings.minimum_clearance_mm,
        "settings": settings,
    }

    def failure(code: verify.ReasonCode, native_error: str, detail: str) -> AssemblyClearanceResult:
        return AssemblyClearanceResult(
            **common,
            minimum_distance_mm=None,
            reference_distance_mm=analytic,
            reference_source="none" if analytic is None else "analytic",
            abs_difference_mm=None,
            relation="unknown",
            requirement_verdict="indeterminate",
            reason_codes=(code,),
            witness_points_mm=None,
            native_error=native_error,
            native_detail=verify.printable_ascii(detail, limit=MAX_DETAIL_CHARS),
        )

    try:
        measured = measure(checked)
    except NativeQueryError as exc:
        return failure("kernel_query_failed", exc.reason_code, exc.detail)
    except (FixtureError, AssemblyError) as exc:
        return failure("fixture_check_failed", "fixture_check_failed", str(exc))
    distance = measured.distance_mm
    if analytic is not None:
        value: float | None = analytic
        source: ReferenceSource = "analytic"
    elif measured.repeat_distance_mm is not None:
        value, source = measured.repeat_distance_mm, "remeasure"
    else:
        value, source = None, "none"
    difference = None if value is None else abs(distance - value)
    agrees = difference is not None and difference <= settings.oracle_tolerance_mm
    relation: verify.Relation = (
        "separated"
        if distance > settings.oracle_tolerance_mm and not measured.overlap
        else "unknown"
    )
    verdict, reasons = verify.classify_clearance(
        distance, agrees=agrees, relation=relation, settings=settings
    )
    return AssemblyClearanceResult(
        **common,
        minimum_distance_mm=distance,
        reference_distance_mm=value,
        reference_source=source,
        abs_difference_mm=difference,
        relation=relation,
        requirement_verdict=verdict,
        reason_codes=reasons,
        witness_points_mm=(measured.point_on_first_mm, measured.point_on_second_mm),
        native_error=None,
    )


def evaluator_for(
    context: AssemblyContext, reference: ReferenceFn | None
) -> Callable[..., AssemblyClearanceResult]:
    """The ``evaluate`` hook of ``search.SearchEvaluator`` for this assembly."""

    def hook(
        scenario: AssemblyScenario,
        measure: MeasureFn,
        settings: verify.Settings,
        _variation: object,
    ) -> AssemblyClearanceResult:
        return evaluate(context, scenario, measure, settings, reference)

    return hook


class AssemblySweepResult(BaseModel):
    """A finite sampled campaign over a grid. It describes the grid and nothing outside it."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    assembly_id: str = Field(min_length=1)
    checked_pair: tuple[str, str]
    joint_unit: Literal["deg", "mm"]
    sampled: Literal[True]
    q_values: tuple[float, ...]
    delta_values_mm: tuple[float, ...]
    q_spacing: tuple[float, ...]
    delta_spacing_mm: tuple[float, ...]
    points_evaluated: int
    violated: int
    indeterminate: int
    satisfied: int
    minimum_measured_distance_mm: NonNegativeFinite | None
    campaign_conclusion: verify.Conclusion
    scope_statement: str
    results: tuple[AssemblyClearanceResult, ...]
    settings: verify.Settings

    @model_validator(mode="after")
    def _summary_matches_the_results(self) -> AssemblySweepResult:
        verdicts = [r.requirement_verdict for r in self.results]
        if self.campaign_conclusion != verify.aggregate_conclusion(verdicts):
            raise ValueError("campaign_conclusion does not follow from the results")
        counts = (verdicts.count("violated"), verdicts.count("indeterminate"))
        if (self.violated, self.indeterminate) != counts or self.satisfied != verdicts.count(
            "satisfied"
        ):
            raise ValueError("the verdict counts differ from the results")
        if self.points_evaluated != len(self.results):
            raise ValueError("points_evaluated differs from the number of results")
        grid = [(q, d) for q in self.q_values for d in self.delta_values_mm]
        if grid != [(r.scenario.q, r.scenario.delta_mm) for r in self.results]:
            raise ValueError("the results are not the q x deviation grid, in order")
        if self.q_spacing != verify.adjacent_spacing(self.q_values):
            raise ValueError("q_spacing is not the adjacent spacing of q_values")
        if self.delta_spacing_mm != verify.adjacent_spacing(self.delta_values_mm):
            raise ValueError("delta_spacing_mm is not the adjacent spacing of delta_values_mm")
        if any(r.checked_pair != self.checked_pair for r in self.results):
            raise ValueError("the results do not share the sweep pair")
        distances = [
            r.minimum_distance_mm for r in self.results if r.minimum_distance_mm is not None
        ]
        if self.minimum_measured_distance_mm != (min(distances) if distances else None):
            raise ValueError("minimum_measured_distance_mm is not the minimum of the results")
        if not self.scope_statement.startswith(SCOPE_PREFIX):
            raise ValueError(f"scope_statement must start with {SCOPE_PREFIX!r}")
        if "spacing" not in self.scope_statement:
            raise ValueError("scope_statement must state the sample spacing")
        return self


def sweep(
    context: AssemblyContext,
    q_values: Sequence[object],
    delta_values: Sequence[object],
    measure: MeasureFn,
    settings: verify.Settings | None = None,
    reference: ReferenceFn | None = None,
) -> AssemblySweepResult:
    """Evaluate every joint value and deviation combination. The grid is checked first."""
    settings = settings or context.settings()
    qs, ds = tuple(q_values), tuple(delta_values)
    if not qs or not ds:
        raise verify.InvalidScenario(
            "the grid is empty: give at least one joint value and one deviation"
        )
    scenarios = [context.scenario(q, d) for q in qs for d in ds]
    results = tuple(evaluate(context, s, measure, settings, reference) for s in scenarios)
    verdicts = [r.requirement_verdict for r in results]
    distances = [r.minimum_distance_mm for r in results if r.minimum_distance_mm is not None]
    q_axis = tuple(s.q for s in scenarios[:: len(ds)])
    d_axis = tuple(s.delta_mm for s in scenarios[: len(ds)])
    statement = (
        f"{SCOPE_PREFIX}: {len(results)} points ({len(q_axis)} q values x {len(d_axis)} "
        f"deviations), joint spacing "
        f"{verify.spacing_text(q_axis, 'joint value', context.joint_unit)}, "
        f"deviation spacing {verify.spacing_text(d_axis, 'deviation', 'mm')} for the pair "
        f"{context.pair_label()}. This says nothing about joint values or deviations between grid "
        "points, other pairs or any other assembly."
    )
    return AssemblySweepResult(
        assembly_id=context.assembly_id,
        checked_pair=context.pair,
        joint_unit=context.joint_unit,
        sampled=True,
        q_values=q_axis,
        delta_values_mm=d_axis,
        q_spacing=verify.adjacent_spacing(q_axis),
        delta_spacing_mm=verify.adjacent_spacing(d_axis),
        points_evaluated=len(results),
        violated=verdicts.count("violated"),
        indeterminate=verdicts.count("indeterminate"),
        satisfied=verdicts.count("satisfied"),
        minimum_measured_distance_mm=min(distances) if distances else None,
        campaign_conclusion=verify.aggregate_conclusion(verdicts),
        scope_statement=statement,
        results=results,
        settings=settings,
    )
