# SPDX-License-Identifier: EUPL-1.2
"""Scenario validation, verdict rules, fail-closed evaluation and the finite sweep.

Only a completed kernel query that agrees with the oracle can produce ``satisfied``. A failed
query, a kernel/oracle mismatch, an ambiguous gap or an unclassified relation is
``indeterminate``, and none of them is ever replaced by the oracle value.

The three numerical settings are kept apart on purpose (spec section 4.4): the engineering
requirement, the kernel-versus-oracle comparison tolerance, and the decision ambiguity band.
"""

from __future__ import annotations

import math
import platform
from collections.abc import Callable, Iterable, Sequence
from importlib import metadata
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from tolerance_arena.bindings import Variation, realize
from tolerance_arena.fixture import build_realized
from tolerance_arena.kernel_types import FixtureError, NativeMeasurement, NativeQueryError, Point
from tolerance_arena.native import measure_distance
from tolerance_arena.oracle import (
    ANGLE_RANGE_DEG,
    OFFSET_RANGE_MM,
    RADIUS_RANGE_MM,
    reference_clearance_mm,
)

MINIMUM_CLEARANCE_MM = 1.5
ORACLE_TOLERANCE_MM = 1e-5
AMBIGUITY_BAND_MM = 1e-5
FIXTURE_NAME: Literal["rotating_pin_v1"] = "rotating_pin_v1"
SCOPE_PREFIX = "Sampled grid only"
MAX_DETAIL_CHARS = 200
_CONSISTENCY_ABS_TOL = 1e-12


def adjacent_spacing(values: Sequence[float]) -> tuple[float, ...]:
    """The differences between neighbouring grid values, in order."""
    return tuple(later - earlier for earlier, later in zip(values, values[1:], strict=False))


def spacing_text(values: Sequence[float], singular: str, unit: str) -> str:
    """``30, 30 deg`` for a grid, or ``single angle`` when there is no adjacent pair."""
    if len(values) < 2:
        return f"single {singular}"
    return f"{', '.join(format(step, '.12g') for step in adjacent_spacing(values))} {unit}"


Verdict = Literal["satisfied", "violated", "indeterminate"]
Relation = Literal["separated", "unknown"]
Conclusion = Literal["failure_found", "no_failure_found", "inconclusive"]
ReasonCode = Literal[
    "kernel_query_failed",
    "fixture_check_failed",
    "native_reference_mismatch",
    "implausible_distance",
    "clearance_below_minimum",
    "within_ambiguity_band",
    "relation_unclassified",
]
CheckedPair = tuple[Literal["pin"], Literal["obstacle"]]
CHECKED_PAIR: CheckedPair = ("pin", "obstacle")
Finite = Annotated[float, Field(allow_inf_nan=False)]
NonNegativeFinite = Annotated[float, Field(ge=0.0, allow_inf_nan=False)]
PositiveFinite = Annotated[float, Field(gt=0.0, allow_inf_nan=False)]

Angle = Annotated[
    float,
    Field(ge=ANGLE_RANGE_DEG[0], le=ANGLE_RANGE_DEG[1], allow_inf_nan=False),
]
Offset = Annotated[
    float,
    Field(ge=OFFSET_RANGE_MM[0], le=OFFSET_RANGE_MM[1], allow_inf_nan=False),
]


class InvalidScenario(ValueError):
    """Input outside the fixture domain, or not a plain finite number."""


class Scenario(BaseModel):
    """One pose and one obstacle offset. Degrees and millimetres. Never coerced.

    An instance is validated again whenever it is used as a model input, so a ``model_construct``
    or ``model_copy(update=...)`` instance with an out-of-domain value does not pass as valid.
    """

    model_config = ConfigDict(
        frozen=True, extra="forbid", revalidate_instances="always", strict=True
    )

    angle_deg: Angle
    offset_mm: Offset


def requirement_text(minimum_clearance_mm: float) -> str:
    """The requirement a result judged, in words (REQ-03)."""
    return f"{CHECKED_PAIR[0]}-{CHECKED_PAIR[1]} gap >= {minimum_clearance_mm:g} mm"


def printable_ascii(text: str, *, limit: int | None = None) -> str:
    """``text`` with every character outside printable ASCII replaced by ``?``, cut to ``limit``.

    Error text can come from another process or from the kernel. It is shown on a terminal and
    stored in a result, so a control character or an escape sequence must not survive.
    """
    cleaned = "".join(c if 0x20 <= ord(c) < 0x7F else "?" for c in text)
    return cleaned if limit is None else cleaned[:limit]


class Settings(BaseModel):
    """The three numbers ``classify_clearance`` and ``evaluate`` read (spec section 4.4).

    ``minimum_clearance_mm`` is the engineering requirement. ``oracle_tolerance_mm`` is how far the
    kernel may differ from the analytic reference before the result is a mismatch.
    ``ambiguity_band_mm`` is the half-width around the requirement where no verdict is given.
    They come from the spec: the 1.5 mm requirement, the 1e-5 mm comparison tolerance and the 1e-5
    mm band. The band must be narrower than the requirement.
    """

    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    minimum_clearance_mm: PositiveFinite = MINIMUM_CLEARANCE_MM
    oracle_tolerance_mm: PositiveFinite = ORACLE_TOLERANCE_MM
    ambiguity_band_mm: PositiveFinite = AMBIGUITY_BAND_MM

    @model_validator(mode="after")
    def _band_is_narrower_than_the_requirement(self) -> Settings:
        if not self.ambiguity_band_mm < self.minimum_clearance_mm:
            raise ValueError("ambiguity_band_mm must be smaller than minimum_clearance_mm")
        return self


class ClearanceResult(BaseModel):
    """The measured gap for one scenario and what it means for the 1.5 mm requirement.

    The validator recomputes the verdict, the reason codes, the relation and the difference from
    the stored fields, so a result that was edited or built by hand cannot disagree with itself.
    """

    model_config = ConfigDict(frozen=True)

    scenario: Scenario
    fixture: Literal["rotating_pin_v1"] = FIXTURE_NAME
    requirement: str
    checked_pair: CheckedPair
    minimum_clearance_mm: Finite
    minimum_distance_mm: NonNegativeFinite | None
    reference_distance_mm: Finite
    abs_difference_mm: NonNegativeFinite | None
    relation: Relation
    requirement_verdict: Verdict
    reason_codes: tuple[ReasonCode, ...]
    witness_points_mm: tuple[Point, Point] | None
    native_error: str | None
    native_detail: str | None = None
    settings: Settings
    variation: Variation = Field(default_factory=Variation)
    nominal_radius_mm: Finite = 46.0

    @model_validator(mode="after")
    def _fields_agree_with_each_other(self) -> ClearanceResult:
        settings = self.settings
        if self.minimum_clearance_mm != settings.minimum_clearance_mm:
            raise ValueError("minimum_clearance_mm differs from settings.minimum_clearance_mm")
        if self.requirement != requirement_text(settings.minimum_clearance_mm):
            raise ValueError("requirement does not describe minimum_clearance_mm")
        reference = reference_clearance_mm(
            self.scenario.angle_deg,
            self.scenario.offset_mm,
            nominal_radius_mm=self.nominal_radius_mm,
            coating_mm=self.variation.coating_mm,
            orbit_growth_mm=self.variation.orbit_growth_mm,
            angular_play_deg=self.variation.angular_play_deg,
        )
        if not math.isclose(self.reference_distance_mm, reference, abs_tol=_CONSISTENCY_ABS_TOL):
            raise ValueError("reference_distance_mm is not the oracle value for this scenario")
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

    def _check_completed_query(self, settings: Settings) -> None:
        distance, difference = self.minimum_distance_mm, self.abs_difference_mm
        if distance is None or difference is None or self.witness_points_mm is None:
            raise ValueError("a completed query has a distance, a difference and witness points")
        if self.native_detail is not None:
            raise ValueError("native_detail belongs to a failed query")
        expected_difference = abs(distance - self.reference_distance_mm)
        if not math.isclose(difference, expected_difference, abs_tol=_CONSISTENCY_ABS_TOL):
            raise ValueError(
                "abs_difference_mm is not |minimum_distance_mm - reference_distance_mm|"
            )
        if self.relation == "separated" and not distance > settings.oracle_tolerance_mm:
            raise ValueError("a separated relation needs a gap above the oracle tolerance")
        expected = classify_clearance(
            distance,
            agrees=difference <= settings.oracle_tolerance_mm,
            relation=self.relation,
            settings=settings,
        )
        if (self.requirement_verdict, self.reason_codes) != expected:
            raise ValueError(
                f"verdict {self.requirement_verdict} and reasons {self.reason_codes} do not follow "
                f"from the measurement: expected {expected}"
            )


class SweepResult(BaseModel):
    """A finite sampled campaign. It describes the grid and nothing outside it."""

    model_config = ConfigDict(frozen=True)

    checked_pair: CheckedPair
    sampled: Literal[True]
    angles_deg: tuple[float, ...]
    offsets_mm: tuple[float, ...]
    angle_spacing_deg: tuple[float, ...]
    offset_spacing_mm: tuple[float, ...]
    points_evaluated: int
    violated: int
    indeterminate: int
    satisfied: int
    minimum_measured_distance_mm: NonNegativeFinite | None
    campaign_conclusion: Conclusion
    scope_statement: str
    results: tuple[ClearanceResult, ...]
    settings: Settings
    variation: Variation = Field(default_factory=Variation)

    @model_validator(mode="after")
    def _summary_matches_the_results(self) -> SweepResult:
        verdicts = [r.requirement_verdict for r in self.results]
        if self.campaign_conclusion != aggregate_conclusion(verdicts):  # raises when empty
            raise ValueError("campaign_conclusion does not follow from the results")
        counts = (verdicts.count("violated"), verdicts.count("indeterminate"))
        if (self.violated, self.indeterminate) != counts or self.satisfied != verdicts.count(
            "satisfied"
        ):
            raise ValueError("the verdict counts differ from the results")
        if self.points_evaluated != len(self.results):
            raise ValueError("points_evaluated differs from the number of results")
        grid = [(a, o) for a in self.angles_deg for o in self.offsets_mm]
        if grid != [(r.scenario.angle_deg, r.scenario.offset_mm) for r in self.results]:
            raise ValueError("the results are not the angles x offsets grid, in order")
        if self.angle_spacing_deg != adjacent_spacing(self.angles_deg):
            raise ValueError("angle_spacing_deg is not the adjacent spacing of angles_deg")
        if self.offset_spacing_mm != adjacent_spacing(self.offsets_mm):
            raise ValueError("offset_spacing_mm is not the adjacent spacing of offsets_mm")
        if any(result.variation != self.variation for result in self.results):
            raise ValueError("the results do not share the sweep variation")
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


MeasureFn = Callable[[Scenario], NativeMeasurement]


def validate_scenario(angle_deg: object, offset_mm: object) -> Scenario:
    """Build a ``Scenario`` or raise ``InvalidScenario``. Booleans and strings are rejected."""
    try:
        return Scenario(angle_deg=angle_deg, offset_mm=offset_mm)  # type: ignore[arg-type]
    except ValidationError as exc:
        problems = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())
        raise InvalidScenario(problems) from exc


def classify_clearance(
    distance_mm: float,
    *,
    agrees: bool,
    relation: Relation,
    settings: Settings | None = None,
) -> tuple[Verdict, tuple[ReasonCode, ...]]:
    """The frozen decision rule. ``agrees`` means kernel and oracle match within tolerance.

    A distance that is not a finite number is never judged: NaN compares false with everything and
    would read as ``satisfied``, and an infinity would read as ``satisfied`` or ``violated``.
    """
    if not math.isfinite(distance_mm):
        return "indeterminate", ("implausible_distance",)
    settings = settings or Settings()
    if not agrees:
        return "indeterminate", ("native_reference_mismatch",)
    if distance_mm < settings.minimum_clearance_mm - settings.ambiguity_band_mm:
        reasons: tuple[ReasonCode, ...] = ("clearance_below_minimum",)
        if relation != "separated":
            reasons += ("relation_unclassified",)
        return "violated", reasons
    if distance_mm <= settings.minimum_clearance_mm + settings.ambiguity_band_mm:
        return "indeterminate", ("within_ambiguity_band",)
    if relation == "separated":
        return "satisfied", ()
    return "indeterminate", ("relation_unclassified",)


def validate_nominal_radius(value: object) -> float:
    """A finite design radius in the fixture's [46, 47] mm interval, or ``InvalidScenario``."""
    if (
        isinstance(value, bool)
        or not isinstance(value, int | float)
        or not math.isfinite(value)
        or not RADIUS_RANGE_MM[0] <= value <= RADIUS_RANGE_MM[1]
    ):
        raise InvalidScenario(
            f"nominal radius must be a finite number from {RADIUS_RANGE_MM[0]} to "
            f"{RADIUS_RANGE_MM[1]}, got {value!r}"
        )
    return float(value)


def measure_scenario(
    scenario: Scenario,
    variation: Variation | None = None,
    nominal_radius_mm: float = 46.0,
) -> NativeMeasurement:
    """Build the two realized solids for ``scenario`` and measure them with the real kernel."""
    radius = validate_nominal_radius(nominal_radius_mm)
    realized = realize(
        scenario.angle_deg,
        scenario.offset_mm,
        variation,
        nominal_radius_mm=radius,
    )
    pin, obstacle = build_realized(realized)
    return measure_distance(pin, obstacle)


def _revalidated(scenario: object) -> Scenario:
    """``scenario`` checked again against the fixture domain, or ``InvalidScenario``."""
    if not isinstance(scenario, Scenario):
        raise InvalidScenario(f"expected a Scenario, got {type(scenario).__name__}")
    try:
        return Scenario.model_validate(scenario)
    except ValidationError as exc:
        problems = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())
        raise InvalidScenario(problems) from exc


def evaluate(
    scenario: Scenario,
    measure: MeasureFn | None = None,
    settings: Settings | None = None,
    variation: Variation | None = None,
    *,
    nominal_radius_mm: float = 46.0,
) -> ClearanceResult:
    """Measure ``scenario`` and judge it. ``measure`` is the injection seam for failure tests.

    A ``Scenario`` that was built around validation is refused with ``InvalidScenario``. A failed
    query (``NativeQueryError``, which includes a failed reap, or ``FixtureError``) is an
    ``indeterminate`` result, never an exception and never a value taken from the oracle. The
    optional ``variation`` is part of the scenario inputs: it reaches the reference and, for the
    default measure, the realized geometry. ``nominal_radius_mm`` selects the design revision;
    the default is the original 46.0 mm design.
    """
    scenario = _revalidated(scenario)
    settings = settings or Settings()
    variation = variation if variation is not None else Variation()
    nominal_radius = validate_nominal_radius(nominal_radius_mm)
    if not isinstance(variation, Variation):
        raise InvalidScenario(f"variation must be a Variation, got {type(variation).__name__}")
    reference = reference_clearance_mm(
        scenario.angle_deg,
        scenario.offset_mm,
        nominal_radius_mm=nominal_radius,
        coating_mm=variation.coating_mm,
        orbit_growth_mm=variation.orbit_growth_mm,
        angular_play_deg=variation.angular_play_deg,
    )
    common: dict[str, Any] = {
        "scenario": scenario,
        "requirement": requirement_text(settings.minimum_clearance_mm),
        "checked_pair": CHECKED_PAIR,
        "minimum_clearance_mm": settings.minimum_clearance_mm,
        "reference_distance_mm": reference,
        "settings": settings,
        "variation": variation,
        "nominal_radius_mm": nominal_radius,
    }
    failed: dict[str, Any] = {
        "minimum_distance_mm": None,
        "abs_difference_mm": None,
        "relation": "unknown",
        "requirement_verdict": "indeterminate",
        "witness_points_mm": None,
    }

    def failure(reason_code: ReasonCode, native_error: str, detail: str) -> ClearanceResult:
        return ClearanceResult(
            **common,
            **failed,
            reason_codes=(reason_code,),
            native_error=native_error,
            native_detail=printable_ascii(detail, limit=MAX_DETAIL_CHARS),
        )

    try:
        measurement = (
            measure_scenario(scenario, variation, nominal_radius)
            if measure is None
            else measure(scenario)
        )
    except NativeQueryError as exc:
        return failure("kernel_query_failed", exc.reason_code, exc.detail)
    except FixtureError as exc:
        return failure("fixture_check_failed", "fixture_check_failed", str(exc))
    distance = measurement.distance_mm
    difference = abs(distance - reference)
    agrees = difference <= settings.oracle_tolerance_mm  # a NaN difference compares false: mismatch
    relation: Relation = (
        "separated"
        if distance > settings.oracle_tolerance_mm and not measurement.inner_solution
        else "unknown"
    )
    verdict, reasons = classify_clearance(
        distance, agrees=agrees, relation=relation, settings=settings
    )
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


def aggregate_conclusion(verdicts: Iterable[Verdict]) -> Conclusion:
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
    measure: MeasureFn | None = None,
    settings: Settings | None = None,
    variation: Variation | None = None,
) -> SweepResult:
    """Evaluate every angle and offset combination. The grid is validated before any CAD work."""
    settings = settings or Settings()
    variation = variation if variation is not None else Variation()
    if not isinstance(variation, Variation):
        raise InvalidScenario(f"variation must be a Variation, got {type(variation).__name__}")
    angles, offsets = tuple(angles_deg), tuple(offsets_mm)
    if not angles or not offsets:
        raise InvalidScenario("the grid is empty: give at least one angle and one offset")
    scenarios = [validate_scenario(a, o) for a in angles for o in offsets]
    results = tuple(evaluate(s, measure, settings, variation) for s in scenarios)
    verdicts = [r.requirement_verdict for r in results]
    distances = [r.minimum_distance_mm for r in results if r.minimum_distance_mm is not None]
    angle_values = tuple(s.angle_deg for s in scenarios[:: len(offsets)])
    offset_values = tuple(s.offset_mm for s in scenarios[: len(offsets)])
    statement = (
        f"{SCOPE_PREFIX}: {len(results)} points ({len(angle_values)} angles x "
        f"{len(offset_values)} offsets), angle spacing "
        f"{spacing_text(angle_values, 'angle', 'deg')}, offset spacing "
        f"{spacing_text(offset_values, 'offset', 'mm')} for the pair pin/obstacle. This says "
        "nothing about angles or offsets between grid points, other occurrence pairs, or any "
        "assembly."
    )
    return SweepResult(
        checked_pair=CHECKED_PAIR,
        sampled=True,
        angles_deg=angle_values,
        offsets_mm=offset_values,
        angle_spacing_deg=adjacent_spacing(angle_values),
        offset_spacing_mm=adjacent_spacing(offset_values),
        points_evaluated=len(results),
        violated=verdicts.count("violated"),
        indeterminate=verdicts.count("indeterminate"),
        satisfied=verdicts.count("satisfied"),
        minimum_measured_distance_mm=min(distances) if distances else None,
        campaign_conclusion=aggregate_conclusion(verdicts),
        scope_statement=statement,
        results=results,
        settings=settings,
        variation=variation,
    )


def distribution_version(distribution: str) -> str:
    """The installed version of ``distribution``, or ``not installed``."""
    try:
        return metadata.version(distribution)
    except metadata.PackageNotFoundError:
        return "not installed"


def environment() -> dict[str, str]:
    """Versions that a result depends on (REQ-03)."""
    return {
        "python": platform.python_version(),
        "build123d": distribution_version("build123d"),
        "cadquery-ocp-novtk": distribution_version("cadquery-ocp-novtk"),
        "tolerance-arena": distribution_version("tolerance-arena"),
    }
