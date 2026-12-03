# SPDX-License-Identifier: EUPL-1.2
"""Declared offset bindings, the closed contributor vocabulary and realized fixtures.

The fixture parameters and the three contributors are explicit values. A binding names a
parameter and a unit, converts a value once to the canonical unit and enforces its bounds. A
variation holds the three contributors the omission analyst may propose. Neither clamps: a value
outside a cap is refused before geometry is built.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from tolerance_arena import motion
from tolerance_arena.oracle import (
    ANGLE_RANGE_DEG,
    ANGULAR_PLAY_RANGE_DEG,
    COATING_RANGE_MM,
    OFFSET_RANGE_MM,
    ORBIT_GROWTH_RANGE_MM,
    RADIUS_RANGE_MM,
)
from tolerance_arena.units import UnitError, canonical_unit, parse_quantity

CONTRIBUTOR_BOUNDS: dict[str, tuple[float, float]] = {
    "coating_mm": COATING_RANGE_MM,
    "orbit_growth_mm": ORBIT_GROWTH_RANGE_MM,
    "angular_play_deg": ANGULAR_PLAY_RANGE_DEG,
}
ANGULAR_SAMPLE_SPACING_DEG = 0.25
PARAMETER_DIMENSIONS: dict[str, Literal["length", "angle"]] = {
    "pin_orbit_radius_mm": "length",
    "pin_radius_mm": "length",
    "obstacle_radius_mm": "length",
    "cylinder_height_mm": "length",
    "obstacle_placement_radius_mm": "length",
    "obstacle_placement_angle_deg": "angle",
    "arm_hinge_angle_deg": "angle",
    "coating_mm": "length",
    "orbit_growth_mm": "length",
    "angular_play_deg": "angle",
}


class BindingError(ValueError):
    """A binding or contributor is unknown, inconsistent or out of its declared bounds."""


Finite = Annotated[float, Field(strict=True, allow_inf_nan=False)]


class Variation(BaseModel):
    """The closed manufacturing-contributor vocabulary. Zero means the nominal fixture."""

    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    coating_mm: Finite = 0.0
    orbit_growth_mm: Finite = 0.0
    angular_play_deg: Finite = 0.0

    @model_validator(mode="after")
    def _within_the_declared_caps(self) -> Variation:
        for name, (low, high) in CONTRIBUTOR_BOUNDS.items():
            value = getattr(self, name)
            if not low <= value <= high:
                raise ValueError(f"{name} {value} is outside its cap [{low}, {high}]")
        return self

    @classmethod
    def from_mapping(cls, values: object) -> Variation:
        if not isinstance(values, Mapping):
            raise BindingError(f"contributors must be a mapping, got {values!r}")
        unknown = sorted(set(values) - set(CONTRIBUTOR_BOUNDS))
        if unknown:
            raise BindingError(f"unknown contributor(s) {unknown}: the vocabulary is closed")
        try:
            return cls(**dict(values))
        except ValidationError as exc:
            raise BindingError(f"invalid contributors: {exc}") from exc


def _finite_bound(value: object, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        raise BindingError(f"{label} must be a finite number, got {value!r}")
    return float(value)


@dataclass(frozen=True)
class OffsetBinding:
    """One declared offset: parameter, unit and inclusive canonical bounds."""

    id: str
    parameter: str
    unit: str
    bounds: tuple[float, float]

    def __post_init__(self) -> None:
        if not isinstance(self.id, str) or not self.id:
            raise BindingError("binding id must be a non-empty string")
        dimension = PARAMETER_DIMENSIONS.get(self.parameter)
        if dimension is None:
            raise BindingError(f"binding {self.id!r} names unknown parameter {self.parameter!r}")
        try:
            canonical_unit(self.unit, dimension)
        except UnitError as exc:
            raise BindingError(
                f"binding {self.id!r} unit {self.unit!r} is inconsistent with "
                f"{self.parameter!r}: {exc}"
            ) from exc
        raw_bounds = self.bounds
        if isinstance(raw_bounds, str) or not isinstance(raw_bounds, tuple | list):
            raise BindingError(f"binding {self.id!r} bounds must be two numbers")
        if len(raw_bounds) != 2:
            raise BindingError(f"binding {self.id!r} bounds must be two numbers")
        low = _finite_bound(raw_bounds[0], f"binding {self.id!r} lower bound")
        high = _finite_bound(raw_bounds[1], f"binding {self.id!r} upper bound")
        if low > high:
            raise BindingError(f"binding {self.id!r} bounds are reversed: {low} > {high}")
        object.__setattr__(self, "bounds", (low, high))

    @property
    def dimension(self) -> Literal["length", "angle"]:
        return PARAMETER_DIMENSIONS[self.parameter]

    def value(self, raw: object) -> float:
        """``raw`` in the declared unit as a canonical mm/deg value inside the bounds."""
        try:
            value = parse_quantity(raw, self.dimension, unit=self.unit)
        except UnitError as exc:
            raise BindingError(f"binding {self.id!r}: {exc}") from exc
        low, high = self.bounds
        if not low <= value <= high:
            raise BindingError(
                f"binding {self.id!r} value {value} is outside its bounds [{low}, {high}]"
            )
        return value


FIXTURE_BINDINGS: tuple[OffsetBinding, ...] = (
    OffsetBinding("placement_error", "obstacle_placement_radius_mm", "mm", OFFSET_RANGE_MM),
    OffsetBinding("coating", "coating_mm", "mm", COATING_RANGE_MM),
    OffsetBinding("orbit_growth", "orbit_growth_mm", "mm", ORBIT_GROWTH_RANGE_MM),
    OffsetBinding("angular_play", "angular_play_deg", "deg", ANGULAR_PLAY_RANGE_DEG),
)


@dataclass(frozen=True)
class RealizedFixture:
    """The values and local transforms that the kernel and the oracle both use."""

    angle_deg: float
    offset_mm: float
    variation: Variation
    pin_angle_deg: float
    pin_orbit_radius_mm: float
    pin_radius_mm: float
    obstacle_radius_mm: float
    obstacle_placement_radius_mm: float
    obstacle_angle_deg: float
    cylinder_height_mm: float
    pin_transform: motion.Transform
    obstacle_transform: motion.Transform
    nominal_obstacle_radius_mm: float = 46.0


def _scenario_value(value: object, label: str, bounds: tuple[float, float]) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        raise BindingError(f"{label} must be a finite number, got {value!r}")
    result = float(value)
    low, high = bounds
    if not low <= result <= high:
        raise BindingError(f"{label} {result} is outside [{low}, {high}]")
    return result


def realize(
    angle_deg: object,
    offset_mm: object,
    variation: Variation | None = None,
    *,
    nominal_radius_mm: object = 46.0,
) -> RealizedFixture:
    """The realized geometry inputs for one scenario, after every cap has been checked.

    ``nominal_radius_mm`` is the design revision's obstacle placement radius. The realized
    obstacle centre uses ``nominal_radius_mm + offset_mm``; the offset remains relative to the
    selected design. The default is the original 46.0 mm design.
    """
    variation = variation if variation is not None else Variation()
    if not isinstance(variation, Variation):
        raise BindingError(f"variation must be a Variation, got {type(variation).__name__}")
    angle = _scenario_value(angle_deg, "angle", ANGLE_RANGE_DEG)
    offset = _scenario_value(offset_mm, "offset", OFFSET_RANGE_MM)
    nominal_radius = _scenario_value(nominal_radius_mm, "nominal obstacle radius", RADIUS_RANGE_MM)
    pin_angle = angle + variation.angular_play_deg
    if not ANGLE_RANGE_DEG[0] <= pin_angle <= ANGLE_RANGE_DEG[1]:
        raise BindingError(
            f"realized pin angle {pin_angle} is outside [{ANGLE_RANGE_DEG[0]}, "
            f"{ANGLE_RANGE_DEG[1]}]"
        )
    orbit = 40.0 + variation.orbit_growth_mm
    radius = 2.0 + variation.coating_mm
    placement = nominal_radius + offset
    obstacle_angle = 45.0
    pin_transform = motion.rotation_about_axis((0.0, 0.0, 1.0), pin_angle).compose(
        motion.translation(orbit, 0.0, 0.0)
    )
    obstacle_angle_rad = math.radians(obstacle_angle)
    obstacle_transform = motion.translation(
        placement * math.cos(obstacle_angle_rad),
        placement * math.sin(obstacle_angle_rad),
        0.0,
    )
    return RealizedFixture(
        angle_deg=angle,
        offset_mm=offset,
        variation=variation,
        pin_angle_deg=pin_angle,
        pin_orbit_radius_mm=orbit,
        pin_radius_mm=radius,
        obstacle_radius_mm=radius,
        obstacle_placement_radius_mm=placement,
        obstacle_angle_deg=obstacle_angle,
        cylinder_height_mm=8.0,
        pin_transform=pin_transform,
        obstacle_transform=obstacle_transform,
        nominal_obstacle_radius_mm=nominal_radius,
    )


def angular_play_samples(
    angles_deg: Iterable[object], angular_play_deg: object
) -> tuple[float, ...]:
    """The nominal angles plus a fixed-spacing grid inside the symmetric play interval.

    A signed play is the realized offset of one scenario. In a sampled range its absolute value
    is the half-width. Samples sit at ``ANGULAR_SAMPLE_SPACING_DEG`` steps from the nominal angle
    and never exceed that half-width, so a wider play only adds samples. Samples outside the
    fixture limits are refused, never clipped.
    """
    play = _scenario_value(angular_play_deg, "angular play", ANGULAR_PLAY_RANGE_DEG)
    angles = tuple(angles_deg)
    if not angles:
        raise BindingError("angular samples need at least one angle")
    half_width = abs(play)
    steps = int(half_width / ANGULAR_SAMPLE_SPACING_DEG)
    samples: set[float] = set()
    for raw in angles:
        angle = _scenario_value(raw, "angle", ANGLE_RANGE_DEG)
        offsets = [0.0]
        for step in range(1, steps + 1):
            offsets.extend((-step * ANGULAR_SAMPLE_SPACING_DEG, step * ANGULAR_SAMPLE_SPACING_DEG))
        for relative in offsets:
            candidate = angle + relative
            if not ANGLE_RANGE_DEG[0] <= candidate <= ANGLE_RANGE_DEG[1]:
                raise BindingError(
                    f"angular play sample {candidate} is outside [{ANGLE_RANGE_DEG[0]}, "
                    f"{ANGLE_RANGE_DEG[1]}]"
                )
            samples.add(candidate)
    return tuple(sorted(samples))
