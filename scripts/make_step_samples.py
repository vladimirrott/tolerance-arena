# SPDX-License-Identifier: EUPL-1.2
"""Write the STEP sample mechanisms and their sampled truth files.

    .venv/bin/python scripts/make_step_samples.py

Writes ``assets/step-samples/<mechanism>.step`` (two labelled solids each) and
``assets/step-samples/<mechanism>.truth.json``. The truth file lists, for a documented grid of
poses, the minimum gap between the two parts computed by ``tolerance_arena.assembly.sample_truth``
(dense surface sampling and a KD-tree, no kernel distance query), the joint, deviation and
requirement of ``tolerance_arena.assembly.types``, the sampling settings and the error bound, and
one planted interior pose that a four-point grid over the joint range misses.

``docs/assembly-step-samples.md`` describes the mechanisms and the method. The numbers in the
truth files are what the document quotes; ``tests/assembly/test_assembly_step_samples.py`` checks
them against the STEP files and against the kernel.
"""

from __future__ import annotations

import argparse
import json
import math
import multiprocessing
import sys
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np
from build123d import (
    Axis,
    Box,
    Compound,
    GeomType,
    Polygon,
    Pos,
    Rot,
    SlotOverall,
    Solid,
    export_step,
    extrude,
    import_step,
)

from tolerance_arena.assembly import sample_truth
from tolerance_arena.assembly.types import DeviationSpec, JointSpec, RequirementSpec

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "assets" / "step-samples"

# --- the latch hook: a revolute joint -----------------------------------------------------------
# Frame: +Z up, millimetres. The arm turns about the Z axis through the origin. The striker pin
# stands at radius PIN_RADIUS_MM from that axis, at PIN_ANGLE_DEG in the world frame. At the end of
# travel (ARM_TRAVEL_DEG) the pin sits at the centre of the hook's throat.
ARM_THICKNESS_MM = 8.0
PIN_ORBIT_MM = 50.0
PIN_ANGLE_DEG = 40.0
ARM_TRAVEL_DEG = 30.0
PIN_RADIUS_MM = 3.0
THROAT_RADIUS_MM = 5.6
HEAD_RADIUS_MM = 10.5
CHORD_HEIGHT_MM = 3.1
BOSS_RADIUS_MM = 9.0
PIVOT_BORE_RADIUS_MM = 3.0
SLOT_LENGTH_MM = 20.0
SLOT_WIDTH_MM = 5.0
MOUTH_FILLET_MM = 0.4
TOP_CHAMFER_MM = 0.3

PLATE_SIZE_MM = (22.0, 16.0)
PLATE_THICKNESS_MM = 4.0
PLATE_TOP_Z_MM = -5.0
PLATE_CORNER_RADIUS_MM = 2.5
PLATE_BORE_RADIUS_MM = 1.5
PLATE_BORE_OFFSET_MM = 7.0
PIN_TOP_Z_MM = 12.0
PIN_TIP_CHAMFER_MM = 1.0
PIN_BASE_FILLET_MM = 1.5


def _throat_frame() -> tuple[tuple[float, float], float]:
    """The throat centre in the arm frame at the end of travel, and the mouth angle (radians)."""
    angle = math.radians(PIN_ANGLE_DEG - ARM_TRAVEL_DEG)
    return (PIN_ORBIT_MM * math.cos(angle), PIN_ORBIT_MM * math.sin(angle)), angle


def _external_tangents(
    c1: tuple[float, float], r1: float, c2: tuple[float, float], r2: float
) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    """Both outer tangent segments of two circles, as pairs of tangent points."""
    dx, dy = c2[0] - c1[0], c2[1] - c1[1]
    distance = math.hypot(dx, dy)
    along = (dx / distance, dy / distance)
    across = (-along[1], along[0])
    cos_b = (r1 - r2) / distance
    sin_b = math.sqrt(1.0 - cos_b * cos_b)
    segments = []
    for sign in (1.0, -1.0):
        n = (
            cos_b * along[0] + sign * sin_b * across[0],
            cos_b * along[1] + sign * sin_b * across[1],
        )
        segments.append(
            (
                (c1[0] + r1 * n[0], c1[1] + r1 * n[1]),
                (c2[0] + r2 * n[0], c2[1] + r2 * n[1]),
            )
        )
    return segments


def build_latch_arm() -> Solid:
    """The latch arm: a link between a pivot boss and a C-shaped hook head, 8 mm thick.

    The boss and the head are joined by their outer tangents. The head's throat is a bore whose
    mouth is cut by a chord, so the mouth is narrower than the bore and its two corners are the
    closest features to the striker pin when it passes.
    """
    center, angle = _throat_frame()
    first, second = _external_tangents((0.0, 0.0), BOSS_RADIUS_MM, center, HEAD_RADIUS_MM)
    corners = [first[0], first[1], second[1], second[0]]
    twice_area = sum(
        corners[i][0] * corners[(i + 1) % 4][1] - corners[(i + 1) % 4][0] * corners[i][1]
        for i in range(4)
    )
    if twice_area < 0.0:
        corners.reverse()
    link = extrude(Polygon(*corners, align=None), amount=ARM_THICKNESS_MM)
    boss = Solid.make_cylinder(BOSS_RADIUS_MM, ARM_THICKNESS_MM)
    head = Pos(center[0], center[1], 0.0) * Solid.make_cylinder(HEAD_RADIUS_MM, ARM_THICKNESS_MM)
    arm = boss + link + head
    arm = arm - Solid.make_cylinder(PIVOT_BORE_RADIUS_MM, ARM_THICKNESS_MM)
    slot = extrude(SlotOverall(SLOT_LENGTH_MM, SLOT_WIDTH_MM), amount=ARM_THICKNESS_MM)
    slot_angle = math.degrees(math.atan2(center[1], center[0]))
    arm = arm - Pos(center[0] / 2.0, center[1] / 2.0, 0.0) * Rot(0, 0, slot_angle) * slot
    local = Pos(center[0], center[1], 0.0) * Rot(0, 0, math.degrees(angle))
    bore = local * Solid.make_cylinder(THROAT_RADIUS_MM, ARM_THICKNESS_MM)
    above_chord = (
        local
        * Pos(0.0, CHORD_HEIGHT_MM + 15.0, ARM_THICKNESS_MM / 2.0)
        * Box(2.0 * HEAD_RADIUS_MM + 4.0, 30.0, ARM_THICKNESS_MM)
    )
    arm = arm - bore - above_chord
    half_mouth = math.sqrt(THROAT_RADIUS_MM**2 - CHORD_HEIGHT_MM**2)
    mouth_corners = []
    for side in (-1.0, 1.0):
        x, y = side * half_mouth, CHORD_HEIGHT_MM
        mouth_corners.append(
            (
                center[0] + x * math.cos(angle) - y * math.sin(angle),
                center[1] + x * math.sin(angle) + y * math.cos(angle),
            )
        )
    chosen = [
        edge
        for edge in arm.edges().filter_by(Axis.Z)
        if any(
            math.hypot(edge.center().X - corner[0], edge.center().Y - corner[1]) < 0.3
            for corner in mouth_corners
        )
    ]
    if len(chosen) != 2:
        raise RuntimeError(f"expected two mouth corner edges, found {len(chosen)}")
    arm = arm.fillet(MOUTH_FILLET_MM, chosen)
    top = arm.faces().sort_by(Axis.Z)[-1]
    arm = arm.chamfer(TOP_CHAMFER_MM, None, top.outer_wire().edges())
    return arm


def build_striker() -> Solid:
    """A mounting plate with two bores and a pin with a chamfered tip and a filleted base."""
    plate = Pos(0.0, 0.0, PLATE_TOP_Z_MM - PLATE_THICKNESS_MM / 2.0) * Box(
        PLATE_SIZE_MM[0], PLATE_SIZE_MM[1], PLATE_THICKNESS_MM
    )
    plate = plate.fillet(PLATE_CORNER_RADIUS_MM, plate.edges().filter_by(Axis.Z))
    for side in (-1.0, 1.0):
        plate = plate - Pos(
            side * PLATE_BORE_OFFSET_MM, 0.0, PLATE_TOP_Z_MM - PLATE_THICKNESS_MM
        ) * (Solid.make_cylinder(PLATE_BORE_RADIUS_MM, PLATE_THICKNESS_MM))
    pin_height = PIN_TOP_Z_MM - PLATE_TOP_Z_MM
    pin = Pos(0.0, 0.0, PLATE_TOP_Z_MM) * Solid.make_cylinder(PIN_RADIUS_MM, pin_height)
    tip = [
        e for e in pin.edges().filter_by(GeomType.CIRCLE) if abs(e.center().Z - PIN_TOP_Z_MM) < 1e-6
    ]
    pin = pin.chamfer(PIN_TIP_CHAMFER_MM, None, tip)
    striker = plate + pin
    full_circle = 2.0 * math.pi * PIN_RADIUS_MM
    base = [
        e
        for e in striker.edges().filter_by(GeomType.CIRCLE)
        if abs(e.center().Z - PLATE_TOP_Z_MM) < 1e-6 and abs(e.length - full_circle) < 1e-6
    ]
    if len(base) != 1:
        raise RuntimeError(f"expected one pin base edge, found {len(base)}")
    striker = striker.fillet(PIN_BASE_FILLET_MM, base)
    x = PIN_ORBIT_MM * math.cos(math.radians(PIN_ANGLE_DEG))
    y = PIN_ORBIT_MM * math.sin(math.radians(PIN_ANGLE_DEG))
    return Pos(x, y, 0.0) * Rot(0, 0, PIN_ANGLE_DEG) * striker


# --- the drawer carriage: a prismatic joint -----------------------------------------------------
# The carriage slides along +X. Its finger on the +Y side passes a guide post of the bracket at the
# end of the stroke; the stop block of the bracket ends the stroke.
CARRIAGE_LENGTH_MM = 40.0
CARRIAGE_HALF_WIDTH_MM = 12.0
CARRIAGE_HEIGHT_MM = 10.0
CARRIAGE_CORNER_RADIUS_MM = 2.0
CARRIAGE_TOP_CHAMFER_MM = 0.6
T_NECK_HALF_WIDTH_MM = 2.5
T_HEAD_HALF_WIDTH_MM = 5.0
T_NECK_HEIGHT_MM = 3.0
T_HEAD_TOP_MM = 7.0
SCREW_BORE_RADIUS_MM = 1.5
SCREW_BORE_POSITIONS_MM = ((10.0, 8.5), (10.0, -8.5), (30.0, 8.5), (30.0, -8.5))
HANDLE_SLOT_LENGTH_MM = 14.0
HANDLE_SLOT_WIDTH_MM = 4.0
HANDLE_SLOT_DEPTH_MM = 2.0
FINGER_X_MM = (30.0, 36.0)
FINGER_Y_MM = (12.0, 18.0)
FINGER_Z_MM = (2.5, 7.5)
FINGER_CHAMFER_MM = 2.0

STROKE_MM = 30.0
PLATE_X_MM = (38.0, 86.0)
PLATE_Y_MM = (-16.0, 30.0)
PLATE_Z_MM = (-10.0, -6.0)
PLATE_FILLET_MM = 3.0
MOUNT_BORE_RADIUS_MM = 2.0
MOUNT_BORE_POSITIONS_MM = ((60.0, 24.0), (78.0, 24.0), (60.0, -11.0), (84.0, -11.0))
STOP_X_MM = (72.0, 80.0)
STOP_HALF_WIDTH_MM = 14.0
STOP_TOP_Z_MM = 14.0
STOP_CHAMFER_MM = 2.5
STOP_EDGE_FILLET_MM = 1.5
STOP_BASE_FILLET_MM = 1.5
POST_X_MM = 48.0
POST_NOMINAL_GAP_MM = 1.7
POST_RADIUS_MM = 3.5
POST_TOP_Z_MM = 12.0
POST_BORE_RADIUS_MM = 1.2
POST_BORE_DEPTH_MM = 6.0
POST_TOP_CHAMFER_MM = 0.6
POST_BASE_FILLET_MM = 1.0


def _box(x: tuple[float, float], y: tuple[float, float], z: tuple[float, float]) -> Solid:
    return Pos((x[0] + x[1]) / 2.0, (y[0] + y[1]) / 2.0, (z[0] + z[1]) / 2.0) * Box(
        x[1] - x[0], y[1] - y[0], z[1] - z[0]
    )


def build_carriage() -> Solid:
    """A block with a T-slot underneath, screw bores, a handle slot and a chamfered side finger."""
    half = CARRIAGE_HALF_WIDTH_MM
    body = _box((0.0, CARRIAGE_LENGTH_MM), (-half, half), (0.0, CARRIAGE_HEIGHT_MM))
    body = body.fillet(CARRIAGE_CORNER_RADIUS_MM, body.edges().filter_by(Axis.Z))
    finger = _box(FINGER_X_MM, FINGER_Y_MM, FINGER_Z_MM)
    outer = [
        e for e in finger.edges().filter_by(Axis.Z) if abs(e.center().Y - FINGER_Y_MM[1]) < 1e-6
    ]
    finger = finger.chamfer(FINGER_CHAMFER_MM, None, outer)
    carriage = body + finger
    neck = _box(
        (-1.0, CARRIAGE_LENGTH_MM + 1.0),
        (-T_NECK_HALF_WIDTH_MM, T_NECK_HALF_WIDTH_MM),
        (-1.0, T_NECK_HEIGHT_MM),
    )
    head = _box(
        (-1.0, CARRIAGE_LENGTH_MM + 1.0),
        (-T_HEAD_HALF_WIDTH_MM, T_HEAD_HALF_WIDTH_MM),
        (T_NECK_HEIGHT_MM, T_HEAD_TOP_MM),
    )
    carriage = carriage - neck - head
    for x, y in SCREW_BORE_POSITIONS_MM:
        carriage = carriage - Pos(x, y, 0.0) * Solid.make_cylinder(
            SCREW_BORE_RADIUS_MM, CARRIAGE_HEIGHT_MM
        )
    handle = extrude(
        SlotOverall(HANDLE_SLOT_LENGTH_MM, HANDLE_SLOT_WIDTH_MM), amount=HANDLE_SLOT_DEPTH_MM
    )
    carriage = (
        carriage
        - Pos(CARRIAGE_LENGTH_MM / 2.0, 0.0, CARRIAGE_HEIGHT_MM - HANDLE_SLOT_DEPTH_MM) * handle
    )
    top = carriage.faces().sort_by(Axis.Z)[-1]
    carriage = carriage.chamfer(CARRIAGE_TOP_CHAMFER_MM, None, top.outer_wire().edges())
    return carriage


def build_bracket() -> Solid:
    """A base plate with a chamfered stop block and a guide post, bored for screws."""
    plate = _box(PLATE_X_MM, PLATE_Y_MM, PLATE_Z_MM)
    plate = plate.fillet(PLATE_FILLET_MM, plate.edges().filter_by(Axis.Z))
    for x, y in MOUNT_BORE_POSITIONS_MM:
        plate = plate - Pos(x, y, PLATE_Z_MM[0]) * Solid.make_cylinder(
            MOUNT_BORE_RADIUS_MM, PLATE_Z_MM[1] - PLATE_Z_MM[0]
        )
    stop = _box(
        STOP_X_MM, (-STOP_HALF_WIDTH_MM, STOP_HALF_WIDTH_MM), (PLATE_Z_MM[1], STOP_TOP_Z_MM)
    )
    leading_top = [
        e
        for e in stop.edges().filter_by(Axis.Y)
        if abs(e.center().X - STOP_X_MM[0]) < 1e-6 and abs(e.center().Z - STOP_TOP_Z_MM) < 1e-6
    ]
    stop = stop.chamfer(STOP_CHAMFER_MM, None, leading_top)
    leading_vertical = [
        e for e in stop.edges().filter_by(Axis.Z) if abs(e.center().X - STOP_X_MM[0]) < 1e-6
    ]
    stop = stop.fillet(STOP_EDGE_FILLET_MM, leading_vertical)
    post_y = FINGER_Y_MM[1] + POST_NOMINAL_GAP_MM + POST_RADIUS_MM
    post = Pos(POST_X_MM, post_y, PLATE_Z_MM[1]) * Solid.make_cylinder(
        POST_RADIUS_MM, POST_TOP_Z_MM - PLATE_Z_MM[1]
    )
    post = post - Pos(POST_X_MM, post_y, POST_TOP_Z_MM - POST_BORE_DEPTH_MM) * Solid.make_cylinder(
        POST_BORE_RADIUS_MM, POST_BORE_DEPTH_MM
    )
    full_circle = 2.0 * math.pi * POST_RADIUS_MM
    rim = [
        e
        for e in post.edges().filter_by(GeomType.CIRCLE)
        if abs(e.center().Z - POST_TOP_Z_MM) < 1e-6 and abs(e.length - full_circle) < 1e-6
    ]
    post = post.chamfer(POST_TOP_CHAMFER_MM, None, rim)
    bracket = plate + stop + post
    foot = [
        e
        for e in bracket.edges().filter_by(Axis.Y)
        if abs(e.center().Z - PLATE_Z_MM[1]) < 1e-6 and abs(e.center().X - STOP_X_MM[0]) < 1e-6
    ]
    root = [
        e
        for e in bracket.edges().filter_by(GeomType.CIRCLE)
        if abs(e.center().Z - PLATE_Z_MM[1]) < 1e-6 and abs(e.length - full_circle) < 1e-6
    ]
    if len(foot) != 1 or len(root) != 1:
        raise RuntimeError(
            f"expected one stop foot and one post root edge, found {len(foot)} and {len(root)}"
        )
    bracket = bracket.fillet(STOP_BASE_FILLET_MM, foot)
    bracket = bracket.fillet(POST_BASE_FILLET_MM, root)
    return bracket


# --- the tessellation ---------------------------------------------------------------------------


def tessellate(solid: Solid, linear_mm: float, angular_rad: float) -> sample_truth.Mesh:
    """Mesh a solid with an absolute linear deflection of ``linear_mm`` and return the triangles.

    build123d's ``Shape.tessellate`` asks OCCT for a deflection relative to the edge length, so
    this function meshes directly and states the absolute deflection that the error bound uses.
    """
    from OCP.BRep import BRep_Tool
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.BRepTools import BRepTools
    from OCP.TopAbs import TopAbs_Orientation
    from OCP.TopLoc import TopLoc_Location

    shape = solid.wrapped
    BRepTools.Clean_s(shape)
    mesher = BRepMesh_IncrementalMesh(shape, linear_mm, False, angular_rad, False)
    if not mesher.IsDone():
        raise RuntimeError("the mesher did not finish")
    vertices: list[tuple[float, float, float]] = []
    triangles: list[tuple[int, int, int]] = []
    for face in solid.faces():
        location = TopLoc_Location()
        triangulation = BRep_Tool.Triangulation_s(face.wrapped, location)
        if triangulation is None:
            raise RuntimeError("a face has no triangulation")
        placement = location.Transformation()
        offset = len(vertices)
        for index in range(1, triangulation.NbNodes() + 1):
            node = triangulation.Node(index).Transformed(placement)
            vertices.append((node.X(), node.Y(), node.Z()))
        flipped = face.wrapped.Orientation() == TopAbs_Orientation.TopAbs_REVERSED
        for triangle in triangulation.Triangles():
            a, b, c = (triangle.Value(k) + offset - 1 for k in (1, 2, 3))
            triangles.append((a, c, b) if flipped else (a, b, c))
    return sample_truth.Mesh(np.array(vertices), np.array(triangles))


# --- the mechanisms -----------------------------------------------------------------------------

TESSELLATION_TOLERANCE_MM = 0.005
TESSELLATION_ANGULAR_RAD = 0.1
SAMPLING_SPACING_MM = 0.1
STEP_TIMESTAMP = "2026-12-02T00:00:00"
SCHEMA_VERSION = 1
VOLUME_RELATIVE_TOLERANCE = 1e-6
BOX_TOLERANCE_MM = 1e-6
FOUR_POINT_COUNT = 4
PLANTED_SCAN_HALF_WIDTH_STEPS = 3  # the scan reaches this many joint steps either side
PLANTED_SCAN_INTERVALS = 60


@dataclass(frozen=True)
class Mechanism:
    """Two solids, the joint between them, one deviation, one requirement and the pose grid."""

    name: str
    description: str
    build: Callable[[], dict[str, Solid]]
    joint: JointSpec
    deviation: DeviationSpec
    requirement: RequirementSpec
    joint_step: float
    deviation_step: float


def latch_hook() -> Mechanism:
    return Mechanism(
        name="latch-hook",
        description=(
            "A latch arm with a C-shaped hook swings about a pivot towards a striker pin. The "
            "mouth of the hook is narrower than its throat, so the pin passes the two mouth "
            "corners just before it seats."
        ),
        build=lambda: {"arm": build_latch_arm(), "striker": build_striker()},
        joint=JointSpec(
            id="pivot",
            kind="revolute",
            fixed_part="striker",
            moving_part="arm",
            axis=(0.0, 0.0, 1.0),
            origin_mm=(0.0, 0.0, 0.0),
            range=(0.0, ARM_TRAVEL_DEG),
        ),
        deviation=DeviationSpec(
            id="arm_offset",
            part="arm",
            direction=(1.0, 0.0, 0.0),
            range_mm=(-0.6, 0.6),
        ),
        requirement=RequirementSpec(
            id="hook_clearance",
            type="minimum_clearance",
            parts=("arm", "striker"),
            minimum_mm=1.5,
        ),
        joint_step=1.5,
        deviation_step=0.12,
    )


def drawer_carriage() -> Mechanism:
    return Mechanism(
        name="drawer-carriage",
        description=(
            "A carriage with a T-slot slides along +X towards a bracket with a chamfered stop. "
            "A finger on the side of the carriage passes a guide post of the bracket half way "
            "along the stroke."
        ),
        build=lambda: {"carriage": build_carriage(), "bracket": build_bracket()},
        joint=JointSpec(
            id="slide",
            kind="prismatic",
            fixed_part="bracket",
            moving_part="carriage",
            axis=(1.0, 0.0, 0.0),
            origin_mm=(0.0, 0.0, 0.0),
            range=(0.0, STROKE_MM),
        ),
        deviation=DeviationSpec(
            id="bracket_offset",
            part="bracket",
            direction=(0.0, 1.0, 0.0),
            range_mm=(-0.5, 0.5),
        ),
        requirement=RequirementSpec(
            id="post_clearance",
            type="minimum_clearance",
            parts=("carriage", "bracket"),
            minimum_mm=1.5,
        ),
        joint_step=1.5,
        deviation_step=0.1,
    )


MECHANISMS: tuple[Callable[[], Mechanism], ...] = (latch_hook, drawer_carriage)


def grid(low: float, high: float, step: float) -> list[float]:
    """The values ``low, low + step, ...`` up to ``high``; the last one must land on ``high``."""
    count = round((high - low) / step)
    values = [round(low + index * step, 9) for index in range(count + 1)]
    if values[0] != low or abs(values[-1] - high) > 1e-9:
        raise ValueError(f"step {step} does not divide the range ({low}, {high})")
    values[-1] = high
    return values


def four_point_grid(low: float, high: float) -> list[float]:
    return [
        low + (high - low) * index / (FOUR_POINT_COUNT - 1) for index in range(FOUR_POINT_COUNT)
    ]


def write_step(path: Path, name: str, parts: dict[str, Solid]) -> None:
    for label, solid in parts.items():
        solid.label = label
    compound = Compound(children=list(parts.values()), label=name)
    export_step(compound, path, timestamp=STEP_TIMESTAMP)


def read_step(path: Path) -> dict[str, Solid]:
    """The labelled solids of a STEP file, in file order."""
    compound = import_step(path)
    solids: dict[str, Solid] = {}
    for child in compound.children:
        if not isinstance(child, Solid) or not child.label or child.label in solids:
            raise RuntimeError(f"{path.name}: unusable child {child!r}")
        solids[child.label] = child
    return solids


def describe_solid(label: str, index: int, solid: Solid) -> dict[str, object]:
    box = solid.bounding_box()
    return {
        "id": label,
        "step_label": label,
        "step_index": index,
        "volume_mm3": solid.volume,
        "bounding_box_mm": {
            "min": [box.min.X, box.min.Y, box.min.Z],
            "max": [box.max.X, box.max.Y, box.max.Z],
        },
    }


def check_roundtrip(built: dict[str, Solid], loaded: dict[str, Solid]) -> None:
    if list(built) != list(loaded):
        raise RuntimeError(f"STEP parts {list(loaded)} differ from {list(built)}")
    for label, solid in loaded.items():
        if not solid.is_valid:
            raise RuntimeError(f"{label} is not a valid solid after the STEP round trip")
        if not math.isclose(solid.volume, built[label].volume, rel_tol=VOLUME_RELATIVE_TOLERANCE):
            raise RuntimeError(f"{label} changed volume in the STEP round trip")
        before, after = built[label].bounding_box(), solid.bounding_box()
        for one, two in ((before.min, after.min), (before.max, after.max)):
            if max(abs(one.X - two.X), abs(one.Y - two.Y), abs(one.Z - two.Z)) > BOX_TOLERANCE_MM:
                raise RuntimeError(f"{label} changed its bounding box in the STEP round trip")


# --- the sampled truth --------------------------------------------------------------------------


def sampled_gaps(
    mechanism: Mechanism, loaded: dict[str, Solid]
) -> tuple[Callable[[float, float], float], dict[str, int]]:
    """A function of (joint value, deviation) giving the sampled gap, and the sample counts."""
    settings = sample_truth.SamplingSettings(
        tessellation_tolerance_mm=TESSELLATION_TOLERANCE_MM, spacing_mm=SAMPLING_SPACING_MM
    )
    surfaces = {
        label: sample_truth.PartSurface(
            tessellate(loaded[label], TESSELLATION_TOLERANCE_MM, TESSELLATION_ANGULAR_RAD),
            settings,
        )
        for label in (mechanism.joint.fixed_part, mechanism.joint.moving_part)
    }

    def gap(q: float, delta: float) -> float:
        return sample_truth.reference_pose_gap(
            surfaces[mechanism.joint.fixed_part],
            surfaces[mechanism.joint.moving_part],
            mechanism.joint,
            mechanism.deviation,
            q,
            delta,
        ).gap_mm

    counts = {label: len(surface.fine) for label, surface in surfaces.items()}
    return gap, counts


_POSE_GAP: Callable[[float, float], float] | None = None


def _worker_gap(pair: tuple[float, float]) -> float:
    if _POSE_GAP is None:
        raise RuntimeError("no gap function is set for this worker")
    return _POSE_GAP(*pair)


def run_poses(
    gap: Callable[[float, float], float],
    pairs: list[tuple[float, float]],
    *,
    jobs: int = 1,
    report: Callable[[int], None] | None = None,
) -> list[float]:
    """The gap at every (joint value, deviation) pair, in order, using ``jobs`` forked processes.

    The workers are forked after the surfaces exist, so they share them without copying. An error
    in a worker is raised here.
    """
    global _POSE_GAP
    if jobs < 1:
        raise ValueError(f"jobs must be at least 1, got {jobs}")
    values: list[float] = []
    if jobs == 1:
        for q, delta in pairs:
            values.append(gap(q, delta))
            if report is not None:
                report(len(values))
        return values
    _POSE_GAP = gap
    try:
        with multiprocessing.get_context("fork").Pool(jobs) as pool:
            for value in pool.imap(_worker_gap, pairs, chunksize=1):
                values.append(value)
                if report is not None:
                    report(len(values))
    finally:
        _POSE_GAP = None
    return values


def planted_pose(
    mechanism: Mechanism,
    gap: Callable[[float, float], float],
    poses: list[dict[str, Any]],
) -> dict[str, object]:
    """The four-point grid at the adverse deviation, and an interior pose below the requirement.

    The adverse deviation is the grid deviation whose lowest gap over the joint grid is smallest.
    The interior pose is the middle of the joint interval where a fine scan around that lowest
    gap reads below the requirement; the dip must end inside the scan. The pose is refused unless
    it lies strictly between the four-point values, below the requirement, while every
    four-point value is at or above it.
    """
    low, high = mechanism.joint.range
    minimum = mechanism.requirement.minimum_mm
    adverse = min(poses, key=lambda pose: pose["gap_mm"])
    delta = adverse["delta_mm"]
    step = mechanism.joint_step
    reach = PLANTED_SCAN_HALF_WIDTH_STEPS * step
    scan_values = [
        adverse["q"] - reach + 2.0 * reach * index / PLANTED_SCAN_INTERVALS
        for index in range(PLANTED_SCAN_INTERVALS + 1)
    ]
    scan = [
        {"q": round(q, 6), "gap_mm": round(gap(q, delta), 6)}
        for q in scan_values
        if low <= q <= high
    ]
    below = [row["q"] for row in scan if row["gap_mm"] < minimum]
    if not below:
        raise RuntimeError(
            f"{mechanism.name}: the scan around {adverse} never drops below {minimum}"
        )
    window = (min(below), max(below))
    if window[0] == scan[0]["q"] or window[1] == scan[-1]["q"]:
        raise RuntimeError(f"{mechanism.name}: the dip below {minimum} runs past the scan {window}")
    planted_q = round((window[0] + window[1]) / 2.0, 1)
    planted_gap = gap(planted_q, delta)
    four_q = four_point_grid(low, high)
    four_gaps = [gap(q, delta) for q in four_q]
    if not planted_gap < minimum:
        raise RuntimeError(f"{mechanism.name}: the planted pose reads {planted_gap}")
    if not all(value >= minimum for value in four_gaps):
        raise RuntimeError(f"{mechanism.name}: the four-point grid reads {four_gaps}")
    if not low < planted_q < high or any(abs(planted_q - q) < 1e-6 for q in four_q):
        raise RuntimeError(f"{mechanism.name}: the planted joint value {planted_q} is not interior")
    return {
        "joint_value": planted_q,
        "delta_mm": delta,
        "gap_mm": round(planted_gap, 6),
        "requirement_mm": minimum,
        "below_requirement": True,
        "below_requirement_window": {"from": window[0], "to": window[1]},
        "scan": scan,
        "four_point_grid": {
            "joint_values": [round(q, 6) for q in four_q],
            "delta_mm": delta,
            "gaps_mm": [round(value, 6) for value in four_gaps],
            "minimum_gap_mm": round(min(four_gaps), 6),
            "reads_at_or_above_requirement": True,
        },
    }


def build_truth(
    mechanism: Mechanism, loaded: dict[str, Solid], step_name: str, *, jobs: int = 1
) -> dict[str, object]:
    settings = sample_truth.SamplingSettings(
        tessellation_tolerance_mm=TESSELLATION_TOLERANCE_MM, spacing_mm=SAMPLING_SPACING_MM
    )
    gap, counts = sampled_gaps(mechanism, loaded)
    joint_values = grid(mechanism.joint.range[0], mechanism.joint.range[1], mechanism.joint_step)
    deviations = grid(
        mechanism.deviation.range_mm[0], mechanism.deviation.range_mm[1], mechanism.deviation_step
    )
    minimum = mechanism.requirement.minimum_mm
    pairs = [(q, delta) for q in joint_values for delta in deviations]

    def report(done: int) -> None:
        if done % len(deviations) == 0:
            print(f"{mechanism.name}: {done} of {len(pairs)} poses", flush=True)

    values = run_poses(gap, pairs, jobs=jobs, report=report)
    poses = [
        {
            "q": q,
            "delta_mm": delta,
            "gap_mm": round(value, 6),
            "below_requirement": value < minimum,
        }
        for (q, delta), value in zip(pairs, values, strict=True)
    ]
    return {
        "schema_version": SCHEMA_VERSION,
        "mechanism": mechanism.name,
        "description": mechanism.description,
        "step_file": step_name,
        "parts": [
            describe_solid(label, index, solid)
            for index, (label, solid) in enumerate(loaded.items())
        ],
        "joint": asdict(mechanism.joint),
        "deviation": asdict(mechanism.deviation),
        "requirement": asdict(mechanism.requirement),
        "placement": (
            "The deviation moves its part by delta along direction in the world frame. The fixed "
            "part is placed with its deviation only. The moving part is placed with its deviation "
            "first and the joint motion second."
        ),
        "reference": {
            "method": (
                "Both parts are tessellated with an absolute linear deflection, placed with a "
                "numpy rigid transform, sampled on a dense row lattice over every triangle "
                "(corners and face interiors), and the gap is the nearest pair of samples found "
                "with a KD-tree. No kernel distance query is used."
            ),
            "module": "tolerance_arena.assembly.sample_truth",
            "kernel_distance_used": False,
            "tessellation": {
                "linear_deflection_mm": TESSELLATION_TOLERANCE_MM,
                "angular_deflection_rad": TESSELLATION_ANGULAR_RAD,
                "deflection_is_relative": False,
            },
            "sampling": {
                "spacing_mm": settings.spacing_mm,
                "covering_radius_mm": settings.covering_radius_mm,
                "samples_per_part": counts,
            },
            "error_bound_mm": settings.error_bound_mm,
            "error_bound_formula": "2 * linear_deflection_mm + 2 * covering_radius_mm",
        },
        "grid": {
            "joint_values": joint_values,
            "deviation_values_mm": deviations,
            "pose_count": len(poses),
        },
        "poses": poses,
        "planted": planted_pose(mechanism, gap, poses),
    }


def generate(output: Path, *, truth: bool, only: str | None = None, jobs: int = 1) -> None:
    output.mkdir(parents=True, exist_ok=True)
    for factory in MECHANISMS:
        mechanism = factory()
        if only is not None and mechanism.name != only:
            continue
        built = mechanism.build()
        step_path = output / f"{mechanism.name}.step"
        write_step(step_path, mechanism.name, built)
        loaded = read_step(step_path)
        check_roundtrip(built, loaded)
        print(f"{step_path}: {step_path.stat().st_size} bytes", flush=True)
        if truth:
            document = build_truth(mechanism, loaded, step_path.name, jobs=jobs)
            target = output / f"{mechanism.name}.truth.json"
            target.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
            print(f"{target}: {len(document['poses'])} poses", flush=True)  # type: ignore[arg-type]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--out", type=Path, default=OUTPUT, help="output directory")
    parser.add_argument("--step-only", action="store_true", help="write the STEP files only")
    parser.add_argument(
        "--mechanism",
        choices=[factory().name for factory in MECHANISMS],
        help="generate this mechanism only",
    )
    parser.add_argument(
        "--jobs", type=int, default=1, help="forked processes for the pose grid (default 1)"
    )
    args = parser.parse_args(argv)
    generate(args.out, truth=not args.step_only, only=args.mechanism, jobs=args.jobs)
    return 0


if __name__ == "__main__":
    sys.exit(main())
