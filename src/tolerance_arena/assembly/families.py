# SPDX-License-Identifier: EUPL-1.2
"""Three mechanism families built from named, bounded parameters, each with a closed-form reference.

``hinged-flap-post`` (revolute), ``sliding-block-post`` (prismatic) and ``lever-stop`` (revolute)
extend the rotating pin. Every family is planar: its solids are extruded to one common height, so
the kernel distance between two of them is the planar distance that ``assembly.references``
computes without the kernel. The placement rule is the one in ``assembly.types``: the deviation
moves the fixed part along its direction, the moving part gets the joint motion, and the joint
origin is the world origin.

``build`` returns an ``Assembly`` of nominal solids. ``reference_distance`` gives the gap the
kernel must reproduce at a pose. ``planted`` names a configuration whose violation falls between
the points of a four-point grid over the joint range and shows at an interior pose.

Every input is checked before a solid exists. An unknown family, an unknown or missing parameter,
a value that is not a finite number and a value outside its closed bounds are refused with a
message that names the field. Nothing is clamped or repaired.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from types import MappingProxyType

from build123d import Axis, Location, Plane, Solid

from tolerance_arena.assembly import references
from tolerance_arena.assembly.types import (
    Assembly,
    AssemblyError,
    DeviationSpec,
    JointSpec,
    RequirementSpec,
    Vector3,
)

__all__ = [
    "Family",
    "FamilyError",
    "Parameter",
    "Planted",
    "build",
    "deviation_range",
    "family",
    "family_ids",
    "joint_range",
    "planted",
    "reference_distance",
    "validate_params",
]

GRID_POINTS = 4


class FamilyError(AssemblyError):
    """A family id, a parameter or a pose is unknown, missing, malformed or out of its bounds."""


@dataclass(frozen=True)
class Parameter:
    """One named parameter with closed bounds; its unit, ``mm`` or ``deg``, ends the name."""

    name: str
    low: float
    high: float
    description: str

    @property
    def unit(self) -> str:
        return self.name.rsplit("_", 1)[1]


@dataclass(frozen=True)
class Family:
    """A family id, its version, its joint and every parameter it accepts.

    ``joint_limit`` names the parameter that ends the joint range, which starts at 0.
    """

    id: str
    version: str
    summary: str
    joint_kind: str
    joint_limit: str
    parameters: tuple[Parameter, ...]


@dataclass(frozen=True)
class Planted:
    """A configuration that hides a violation from the grid and shows it at ``interior_q``.

    At ``adverse_delta_mm`` the reference distance is at or above ``minimum_mm`` on every point of
    ``grid_q`` and below it at ``interior_q``.
    """

    family_id: str
    params: Mapping[str, float]
    minimum_mm: float
    adverse_delta_mm: float
    grid_q: tuple[float, ...]
    interior_q: float


def _shared(joint_limit: Parameter) -> tuple[Parameter, ...]:
    return (
        joint_limit,
        Parameter(
            "max_deviation_mm",
            0.1,
            5.0,
            "The deviation delta ranges from minus this value to plus this value.",
        ),
        Parameter("minimum_mm", 0.1, 10.0, "The requirement: the smallest allowed gap."),
    )


_FLAP = Family(
    id="hinged-flap-post",
    version="1",
    summary="A flap hinged along one edge swings toward a post; the post moves along x.",
    joint_kind="revolute",
    joint_limit="swing_deg",
    parameters=(
        Parameter("flap_length_mm", 5.0, 100.0, "Flap extent along x, from the hinge to its tip."),
        Parameter(
            "flap_thickness_mm", 0.5, 20.0, "Flap extent along y, centred on the hinge line."
        ),
        Parameter(
            "flap_width_mm",
            1.0,
            50.0,
            "Flap extent along the hinge axis z; every solid of the family has this height.",
        ),
        Parameter("post_x_mm", -100.0, 100.0, "Nominal x of the post axis, before the deviation."),
        Parameter("post_y_mm", -100.0, 100.0, "Nominal y of the post axis."),
        Parameter("post_radius_mm", 0.5, 20.0, "Radius of the cylindrical post."),
        *_shared(Parameter("swing_deg", 5.0, 180.0, "The joint range is 0 to this angle.")),
    ),
)

_BLOCK = Family(
    id="sliding-block-post",
    version="1",
    summary="A block slides along x toward a post; the post moves along y.",
    joint_kind="prismatic",
    joint_limit="travel_mm",
    parameters=(
        Parameter("block_length_mm", 1.0, 100.0, "Block extent along x, the direction it slides."),
        Parameter("block_width_mm", 1.0, 50.0, "Block extent along y, centred on the slide line."),
        Parameter("height_mm", 1.0, 50.0, "Extent along z of the block and the post."),
        Parameter("post_x_mm", -100.0, 300.0, "Nominal x of the post axis."),
        Parameter("post_y_mm", -100.0, 100.0, "Nominal y of the post axis, before the deviation."),
        Parameter("post_radius_mm", 0.5, 20.0, "Radius of the cylindrical post."),
        *_shared(Parameter("travel_mm", 5.0, 300.0, "The joint range is 0 to this distance.")),
    ),
)

_LEVER = Family(
    id="lever-stop",
    version="1",
    summary="A lever bar pivots about a point next to a stop; the stop moves along its normal.",
    joint_kind="revolute",
    joint_limit="swing_deg",
    parameters=(
        Parameter("lever_length_mm", 5.0, 150.0, "Lever extent from the pivot to its tip."),
        Parameter("lever_tail_mm", 0.0, 50.0, "Lever extent from the pivot to its other end."),
        Parameter("lever_width_mm", 0.5, 30.0, "Lever extent across its length, centred on it."),
        Parameter("height_mm", 1.0, 50.0, "Extent along z of the lever and the stop."),
        Parameter("stop_radius_mm", 5.0, 200.0, "Distance from the pivot to the stop centre."),
        Parameter("stop_depth_mm", 0.5, 50.0, "Stop extent along its normal."),
        Parameter("stop_width_mm", 0.5, 100.0, "Stop extent across its normal."),
        Parameter(
            "stop_angle_deg",
            -180.0,
            180.0,
            "Direction of the stop from the pivot, also the direction of its normal.",
        ),
        *_shared(Parameter("swing_deg", 5.0, 180.0, "The joint range is 0 to this angle.")),
    ),
)

_FAMILIES: Mapping[str, Family] = MappingProxyType({fam.id: fam for fam in (_FLAP, _BLOCK, _LEVER)})

# The planted configurations. The numbers they give are in docs/assembly-families.md.
_PLANTED: Mapping[str, tuple[Mapping[str, float], float]] = MappingProxyType(
    {
        "hinged-flap-post": (
            {
                "flap_length_mm": 41.5,
                "flap_thickness_mm": 2.0,
                "flap_width_mm": 10.0,
                "post_x_mm": 32.0,
                "post_y_mm": 32.0,
                "post_radius_mm": 2.0,
                "swing_deg": 90.0,
                "max_deviation_mm": 1.2,
                "minimum_mm": 1.5,
            },
            45.0,
        ),
        "sliding-block-post": (
            {
                "block_length_mm": 12.0,
                "block_width_mm": 8.0,
                "height_mm": 10.0,
                "post_x_mm": 66.0,
                "post_y_mm": 8.4,
                "post_radius_mm": 2.0,
                "travel_mm": 120.0,
                "max_deviation_mm": 1.2,
                "minimum_mm": 1.5,
            },
            60.0,
        ),
        "lever-stop": (
            {
                "lever_length_mm": 40.0,
                "lever_tail_mm": 5.0,
                "lever_width_mm": 4.0,
                "height_mm": 10.0,
                "stop_radius_mm": 45.5,
                "stop_depth_mm": 6.0,
                "stop_width_mm": 10.0,
                "stop_angle_deg": 45.0,
                "swing_deg": 90.0,
                "max_deviation_mm": 1.2,
                "minimum_mm": 1.5,
            },
            45.0,
        ),
    }
)


def family_ids() -> tuple[str, ...]:
    """The ids of every family, in a fixed order."""
    return tuple(_FAMILIES)


def family(family_id: object) -> Family:
    """The family named ``family_id``, or ``FamilyError`` for an id that is not exactly one."""
    if not isinstance(family_id, str) or family_id not in _FAMILIES:
        raise FamilyError(f"unknown family {family_id!r}; known families are {family_ids()}")
    return _FAMILIES[family_id]


def _finite_number(label: str, value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise FamilyError(f"{label} must be a number, got {value!r}")
    number = float(value)
    if not math.isfinite(number):
        raise FamilyError(f"{label} must be finite, got {value!r}")
    return number


def _bounded(label: str, value: object, low: float, high: float, unit: str) -> float:
    number = _finite_number(label, value)
    if number < low or number > high:
        raise FamilyError(f"{label} must lie between {low:g} and {high:g} {unit}, got {value!r}")
    return number


def validate_params(family_id: object, params: object) -> dict[str, float]:
    """A copy of ``params`` as floats, or ``FamilyError``.

    Every parameter must be given once, none may be unknown, and each must lie in its bounds.
    """
    chosen = family(family_id)
    if not isinstance(params, Mapping):
        raise FamilyError(f"{chosen.id} parameters must be a mapping of names to numbers")
    names = [parameter.name for parameter in chosen.parameters]
    unknown = sorted(str(name) for name in params if name not in names)
    if unknown:
        raise FamilyError(f"{chosen.id} has no parameters {unknown}; its parameters are {names}")
    missing = [name for name in names if name not in params]
    if missing:
        raise FamilyError(f"{chosen.id} is missing parameters {missing}")
    return {
        parameter.name: _bounded(
            parameter.name, params[parameter.name], parameter.low, parameter.high, parameter.unit
        )
        for parameter in chosen.parameters
    }


def joint_range(family_id: object, params: object) -> tuple[float, float]:
    """The joint range of the family at ``params``: 0 to the family's limit parameter."""
    values = validate_params(family_id, params)
    return (0.0, values[family(family_id).joint_limit])


def deviation_range(family_id: object, params: object) -> tuple[float, float]:
    """The range of the deviation at ``params``: minus to plus ``max_deviation_mm``."""
    values = validate_params(family_id, params)
    return (-values["max_deviation_mm"], values["max_deviation_mm"])


def reference_distance(family_id: object, params: object, q: object, delta: object) -> float:
    """The gap in mm between the two parts at joint position ``q`` and deviation ``delta``.

    ``q`` is degrees for a revolute joint and millimetres for a prismatic one. The value is 0 when
    the parts touch, overlap or contain one another, and it never uses the kernel. A pose outside
    the joint range or the deviation range is refused.
    """
    chosen = family(family_id)
    values = validate_params(family_id, params)
    q_low, q_high = (0.0, values[chosen.joint_limit])
    unit = "deg" if chosen.joint_kind == "revolute" else "mm"
    joint = _bounded("q", q, q_low, q_high, unit)
    shift = _bounded("delta", delta, -values["max_deviation_mm"], values["max_deviation_mm"], "mm")
    return _REFERENCES[chosen.id](values, joint, shift)


_REFERENCES: Mapping[str, Callable[[Mapping[str, float], float, float], float]] = MappingProxyType(
    {
        "hinged-flap-post": references.hinged_flap_post_distance_mm,
        "sliding-block-post": references.sliding_block_post_distance_mm,
        "lever-stop": references.lever_stop_distance_mm,
    }
)


def planted(family_id: object) -> Planted:
    """The planted configuration of a family: parameters, requirement, grid and interior pose."""
    chosen = family(family_id)
    table, interior_q = _PLANTED[chosen.id]
    values = validate_params(chosen.id, table)
    _, high = joint_range(chosen.id, values)
    step = high / (GRID_POINTS - 1)
    grid = (0.0, step, 2.0 * step, high)
    return Planted(
        family_id=chosen.id,
        params=MappingProxyType(values),
        minimum_mm=values["minimum_mm"],
        adverse_delta_mm=-values["max_deviation_mm"],
        grid_q=grid,
        interior_q=interior_q,
    )


def _box(x_range: tuple[float, float], y_range: tuple[float, float], height: float) -> Solid:
    """A box over the given x and y ranges, standing on z = 0."""
    solid = Solid.make_box(x_range[1] - x_range[0], y_range[1] - y_range[0], height, Plane.XY)
    return solid.moved(Location((x_range[0], y_range[0], 0.0)))


def _post(x_mm: float, y_mm: float, radius_mm: float, height: float) -> Solid:
    return Solid.make_cylinder(radius_mm, height, Plane.XY).moved(Location((x_mm, y_mm, 0.0)))


def _assemble(
    chosen: Family,
    values: Mapping[str, float],
    *,
    moving: tuple[str, Solid],
    fixed: tuple[str, Solid],
    joint_id: str,
    axis: Vector3,
    deviation_id: str,
    direction: Vector3,
) -> Assembly:
    """The assembly of two parts: the deviation moves the fixed part, the joint the moving one."""
    (moving_name, moving_solid), (fixed_name, fixed_solid) = moving, fixed
    deviation_limit = values["max_deviation_mm"]
    return Assembly(
        id=chosen.id,
        parts={moving_name: moving_solid, fixed_name: fixed_solid},
        joint=JointSpec(
            id=joint_id,
            kind=chosen.joint_kind,
            fixed_part=fixed_name,
            moving_part=moving_name,
            axis=axis,
            origin_mm=(0.0, 0.0, 0.0),
            range=(0.0, values[chosen.joint_limit]),
        ),
        deviation=DeviationSpec(
            id=deviation_id,
            part=fixed_name,
            direction=direction,
            range_mm=(-deviation_limit, deviation_limit),
        ),
        requirement=RequirementSpec(
            id="minimum_gap",
            type="minimum_clearance",
            parts=(moving_name, fixed_name),
            minimum_mm=values["minimum_mm"],
        ),
        source=f"family {chosen.id} version {chosen.version}",
    )


def _build_hinged_flap_post(chosen: Family, values: Mapping[str, float]) -> Assembly:
    thickness = values["flap_thickness_mm"]
    height = values["flap_width_mm"]
    flap = _box((0.0, values["flap_length_mm"]), (-thickness / 2.0, thickness / 2.0), height)
    post = _post(values["post_x_mm"], values["post_y_mm"], values["post_radius_mm"], height)
    return _assemble(
        chosen,
        values,
        moving=("flap", flap),
        fixed=("post", post),
        joint_id="hinge",
        axis=(0.0, 0.0, 1.0),
        deviation_id="post_shift_x",
        direction=(1.0, 0.0, 0.0),
    )


def _build_sliding_block_post(chosen: Family, values: Mapping[str, float]) -> Assembly:
    width = values["block_width_mm"]
    height = values["height_mm"]
    block = _box((0.0, values["block_length_mm"]), (-width / 2.0, width / 2.0), height)
    post = _post(values["post_x_mm"], values["post_y_mm"], values["post_radius_mm"], height)
    return _assemble(
        chosen,
        values,
        moving=("block", block),
        fixed=("post", post),
        joint_id="slide",
        axis=(1.0, 0.0, 0.0),
        deviation_id="post_shift_y",
        direction=(0.0, 1.0, 0.0),
    )


def _build_lever_stop(chosen: Family, values: Mapping[str, float]) -> Assembly:
    width = values["lever_width_mm"]
    height = values["height_mm"]
    depth = values["stop_depth_mm"]
    across = values["stop_width_mm"]
    angle = values["stop_angle_deg"]
    normal = (math.cos(math.radians(angle)), math.sin(math.radians(angle)))
    lever = _box(
        (-values["lever_tail_mm"], values["lever_length_mm"]), (-width / 2.0, width / 2.0), height
    )
    stop = _box((-depth / 2.0, depth / 2.0), (-across / 2.0, across / 2.0), height)
    centre = (values["stop_radius_mm"] * normal[0], values["stop_radius_mm"] * normal[1], 0.0)
    stop = stop.rotate(Axis.Z, angle).moved(Location(centre))
    return _assemble(
        chosen,
        values,
        moving=("lever", lever),
        fixed=("stop", stop),
        joint_id="pivot",
        axis=(0.0, 0.0, 1.0),
        deviation_id="stop_shift_normal",
        direction=(normal[0], normal[1], 0.0),
    )


_BUILDERS: dict[str, Callable[[Family, Mapping[str, float]], Assembly]] = {
    "hinged-flap-post": _build_hinged_flap_post,
    "sliding-block-post": _build_sliding_block_post,
    "lever-stop": _build_lever_stop,
}


def build(family_id: object, params: object) -> Assembly:
    """The nominal assembly of a family at ``params``, or ``FamilyError`` before a solid exists."""
    chosen = family(family_id)
    values = validate_params(family_id, params)
    return _BUILDERS[chosen.id](chosen, values)
