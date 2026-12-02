# SPDX-License-Identifier: EUPL-1.2
"""The shared contract of an assembly: parts, one joint, one deviation and one requirement.

Placement rule, the same for every producer and consumer. The deviation moves the named part by
``delta`` along ``direction`` in the world frame of the nominal assembly. The fixed part is placed
with its deviation only. The moving part is placed with its deviation first and the joint motion
second: a revolute joint rotates it by ``q`` degrees about the axis through ``origin_mm``, a
prismatic joint translates it by ``q`` mm along the axis. A ``q`` or a ``delta`` outside its
declared range is refused by the code that places the parts and is never clamped.

Every constructor refuses what the rest of the pipeline cannot use, so a value that exists is
usable. Solids are held as opaque objects here; the code that measures them owns their type.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Literal

Vector3 = tuple[float, float, float]
JointKind = Literal["revolute", "prismatic"]

JOINT_KINDS: tuple[str, ...] = ("revolute", "prismatic")
REQUIREMENT_TYPES: tuple[str, ...] = ("minimum_clearance",)
MAX_REVOLUTE_DEG = 360.0
MAX_PRISMATIC_MM = 10000.0
MAX_DEVIATION_MM = 100.0
UNIT_AXIS_TOLERANCE = 1e-9


class AssemblyError(ValueError):
    """A value of the assembly contract is malformed, inconsistent or out of its bounds."""


def _name(label: str, value: object) -> str:
    if not isinstance(value, str) or not value:
        raise AssemblyError(f"{label} must be non-empty text, got {value!r}")
    return value


def _number(label: str, value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise AssemblyError(f"{label} must be a number, got {value!r}")
    number = float(value)
    if not math.isfinite(number):
        raise AssemblyError(f"{label} must be finite, got {value!r}")
    return number


def _vector(label: str, value: object) -> Vector3:
    if isinstance(value, str) or not isinstance(value, tuple | list) or len(value) != 3:
        raise AssemblyError(f"{label} must be three numbers, got {value!r}")
    return (_number(label, value[0]), _number(label, value[1]), _number(label, value[2]))


def _unit_vector(label: str, value: object) -> Vector3:
    vector = _vector(label, value)
    norm = math.sqrt(sum(component * component for component in vector))
    if not math.isclose(norm, 1.0, rel_tol=0.0, abs_tol=UNIT_AXIS_TOLERANCE):
        raise AssemblyError(f"{label} must be a unit vector, norm {norm}")
    return vector


def _range(label: str, value: object) -> tuple[float, float]:
    if isinstance(value, str) or not isinstance(value, tuple | list) or len(value) != 2:
        raise AssemblyError(f"{label} must be a lower and an upper bound, got {value!r}")
    low, high = _number(label, value[0]), _number(label, value[1])
    if low > high:
        raise AssemblyError(f"{label} is reversed: {low} > {high}")
    return low, high


@dataclass(frozen=True)
class JointSpec:
    """One joint between a fixed part and a moving part. ``range`` is degrees or millimetres."""

    id: str
    kind: str
    fixed_part: str
    moving_part: str
    axis: Vector3
    origin_mm: Vector3
    range: tuple[float, float]

    def __post_init__(self) -> None:
        _name("joint id", self.id)
        if self.kind not in JOINT_KINDS:
            raise AssemblyError(f"joint kind must be one of {JOINT_KINDS}, got {self.kind!r}")
        _name("joint fixed_part", self.fixed_part)
        _name("joint moving_part", self.moving_part)
        if self.fixed_part == self.moving_part:
            raise AssemblyError(f"joint {self.id!r} joins part {self.fixed_part!r} to itself")
        object.__setattr__(self, "axis", _unit_vector("joint axis", self.axis))
        object.__setattr__(self, "origin_mm", _vector("joint origin_mm", self.origin_mm))
        low, high = _range("joint range", self.range)
        limit, unit = (
            (MAX_REVOLUTE_DEG, "degrees") if self.kind == "revolute" else (MAX_PRISMATIC_MM, "mm")
        )
        if low < -limit or high > limit:
            raise AssemblyError(
                f"joint range ({low}, {high}) lies outside plus or minus {limit:g} {unit}"
            )
        object.__setattr__(self, "range", (low, high))


@dataclass(frozen=True)
class DeviationSpec:
    """One scalar offset: the part moves by ``delta`` mm along ``direction``."""

    id: str
    part: str
    direction: Vector3
    range_mm: tuple[float, float]

    def __post_init__(self) -> None:
        _name("deviation id", self.id)
        _name("deviation part", self.part)
        object.__setattr__(self, "direction", _unit_vector("deviation direction", self.direction))
        low, high = _range("deviation range_mm", self.range_mm)
        if low < -MAX_DEVIATION_MM or high > MAX_DEVIATION_MM:
            raise AssemblyError(
                f"deviation range_mm ({low}, {high}) lies outside plus or minus "
                f"{MAX_DEVIATION_MM:g} mm"
            )
        object.__setattr__(self, "range_mm", (low, high))


@dataclass(frozen=True)
class RequirementSpec:
    """The requirement the assembly is checked against: a minimum gap between two parts."""

    id: str
    type: str
    parts: tuple[str, str]
    minimum_mm: float

    def __post_init__(self) -> None:
        _name("requirement id", self.id)
        if self.type not in REQUIREMENT_TYPES:
            raise AssemblyError(
                f"requirement type must be one of {REQUIREMENT_TYPES}, got {self.type!r}"
            )
        if isinstance(self.parts, str) or not isinstance(self.parts, tuple | list):
            raise AssemblyError(f"requirement parts must name two parts, got {self.parts!r}")
        if len(self.parts) != 2:
            raise AssemblyError(f"requirement parts must name two parts, got {self.parts!r}")
        first, second = (
            _name("requirement part", self.parts[0]),
            _name("requirement part", self.parts[1]),
        )
        if first == second:
            raise AssemblyError(f"requirement parts must be distinct, got {first!r} twice")
        object.__setattr__(self, "parts", (first, second))
        minimum = _number("requirement minimum_mm", self.minimum_mm)
        if minimum <= 0.0:
            raise AssemblyError(f"requirement minimum_mm must be positive, got {minimum}")
        object.__setattr__(self, "minimum_mm", minimum)


@dataclass(frozen=True)
class Assembly:
    """Named solids, one joint, one deviation and one requirement, with where they came from."""

    id: str
    parts: Mapping[str, Any]
    joint: JointSpec
    deviation: DeviationSpec
    requirement: RequirementSpec
    source: str

    def __post_init__(self) -> None:
        _name("assembly id", self.id)
        _name("assembly source", self.source)
        if not isinstance(self.parts, Mapping) or len(self.parts) < 2:
            raise AssemblyError("an assembly needs at least two parts")
        copied: dict[str, Any] = {}
        for part_id, solid in self.parts.items():
            copied[_name("part id", part_id)] = solid
        for label, name in (
            ("joint fixed_part", self.joint.fixed_part),
            ("joint moving_part", self.joint.moving_part),
            ("deviation part", self.deviation.part),
            ("requirement part", self.requirement.parts[0]),
            ("requirement part", self.requirement.parts[1]),
        ):
            if name not in copied:
                raise AssemblyError(f"{label} {name!r} is not a part of assembly {self.id!r}")
        object.__setattr__(self, "parts", MappingProxyType(copied))
