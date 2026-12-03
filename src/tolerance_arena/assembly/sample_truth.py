# SPDX-License-Identifier: EUPL-1.2
"""Reference gap between two posed meshes by dense surface sampling, with no kernel query.

The module places two triangle meshes with its own numpy rigid transforms, samples every triangle
on rows parallel to its longest edge (corners and face interiors) and takes the nearest pair of
samples with a KD-tree. It imports no CAD library and never asks OCCT for a distance. Whoever
tessellates the solids owns the tessellation tolerance and states it in ``SamplingSettings``.

Error bound. Let ``d`` be the true gap between the two solids, ``tol`` the linear deviation of each
tessellation (every mesh point lies within ``tol`` of the true surface and every true surface point
within ``tol`` of the mesh) and ``h`` the sampling spacing. The row sampler of ``sample_surface``
leaves every point of a triangle within ``h / sqrt(3)`` of a sample. Write ``r = h / sqrt(3)``.
The samples are a subset of the mesh surfaces, so the sampled gap ``g`` is at least the gap between
the meshes, which is at least ``d - 2 tol``. The nearest points of the two meshes each have a
sample within ``r``, so ``g`` is at most the mesh gap plus ``2 r``, which is at most
``d + 2 tol + 2 r``. Hence ``-2 tol <= g - d <= 2 tol + 2 r``, and ``|g - d| <= 2 tol + 2 r`` is
the bound this module reports as ``error_bound_mm``. The bound is a worst case: where the nearest
points are mesh vertices the sampling error is zero.

Placement follows ``assembly.types``: the deviation moves its part by ``delta`` along ``direction``
in the world frame of the nominal assembly, the fixed part is placed with its deviation only, and
the moving part is placed with its deviation first and the joint motion second. A joint value or a
deviation outside its declared range is refused and never clamped.

Every constructor refuses what the rest cannot use, so a value that exists is usable. The gap is a
surface to surface distance: two solids that interpenetrate are not detected here.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from itertools import chain
from typing import Any

import numpy as np
from numpy.typing import NDArray
from scipy.spatial import cKDTree

from tolerance_arena.assembly.types import UNIT_AXIS_TOLERANCE, DeviationSpec, JointSpec

Array = NDArray[np.float64]
IndexArray = NDArray[np.int64]
ROTATION_TOLERANCE = 1e-9
SQRT3 = math.sqrt(3.0)
MAX_TESSELLATION_TOLERANCE_MM = 0.05
MAX_SPACING_MM = 0.25
MAX_SAMPLES = 12_000_000
CHUNK_SAMPLES = 2_000_000
LEVEL_SPACINGS_MM = (2.0, 0.5)
QUERY_WORKERS = 1
BOUND_SLACK_MM = 1e-9
PILOT_COARSE_SAMPLES = 64


class SampleTruthError(ValueError):
    """An input of the sampled reference is malformed, out of range or unusable."""


def _finite(label: str, value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise SampleTruthError(f"{label} must be a number, got {value!r}")
    number = float(value)
    if not math.isfinite(number):
        raise SampleTruthError(f"{label} must be finite, got {value!r}")
    return number


def _triple(label: str, value: object) -> tuple[float, float, float]:
    if isinstance(value, str) or not isinstance(value, tuple | list) or len(value) != 3:
        raise SampleTruthError(f"{label} must be three numbers, got {value!r}")
    return (_finite(label, value[0]), _finite(label, value[1]), _finite(label, value[2]))


def _float_array(label: str, value: object, shape: tuple[int | None, ...]) -> Array:
    try:
        raw = np.asarray(value)
    except (TypeError, ValueError) as error:
        raise SampleTruthError(f"{label} is not an array: {error}") from error
    if raw.dtype.kind not in "fiu":
        raise SampleTruthError(f"{label} must hold numbers, got dtype {raw.dtype}")
    array: Array = np.array(raw, dtype=np.float64)
    if array.ndim != len(shape) or any(
        want is not None and got != want for got, want in zip(array.shape, shape, strict=True)
    ):
        raise SampleTruthError(f"{label} must have shape {shape}, got {array.shape}")
    if not np.all(np.isfinite(array)):
        raise SampleTruthError(f"{label} must be finite")
    return array


@dataclass(frozen=True, eq=False)
class Mesh:
    """A triangle mesh in its own frame, in millimetres. The arrays are copied and read-only."""

    vertices: Array
    triangles: IndexArray

    def __post_init__(self) -> None:
        raw_vertices = np.asarray(self.vertices)
        if raw_vertices.dtype.kind not in "fiu":
            raise SampleTruthError("mesh vertices must hold numbers")
        if raw_vertices.ndim != 2 or raw_vertices.shape[1] != 3 or raw_vertices.shape[0] == 0:
            raise SampleTruthError(
                f"mesh vertices must have shape (n, 3) with n >= 1, got {raw_vertices.shape}"
            )
        vertices: Array = np.array(raw_vertices, dtype=np.float64)
        if not np.all(np.isfinite(vertices)):
            raise SampleTruthError("mesh vertices must be finite")
        raw_triangles = np.asarray(self.triangles)
        if raw_triangles.dtype.kind not in "iu":
            raise SampleTruthError(
                f"mesh triangles must be integer indices, got dtype {raw_triangles.dtype}"
            )
        if raw_triangles.ndim != 2 or raw_triangles.shape[1] != 3 or raw_triangles.shape[0] == 0:
            raise SampleTruthError(
                f"mesh triangles must have shape (m, 3) with m >= 1, got {raw_triangles.shape}"
            )
        triangles: IndexArray = np.array(raw_triangles, dtype=np.int64)
        if triangles.min() < 0 or triangles.max() >= vertices.shape[0]:
            raise SampleTruthError(
                f"mesh triangles index outside the {vertices.shape[0]} vertices: "
                f"{triangles.min()} to {triangles.max()}"
            )
        vertices.flags.writeable = False
        triangles.flags.writeable = False
        object.__setattr__(self, "vertices", vertices)
        object.__setattr__(self, "triangles", triangles)
        if not self.area() > 0.0:
            raise SampleTruthError("mesh has zero surface area")

    def corners(self) -> Array:
        """The triangle corners as an array of shape (m, 3, 3)."""
        corners: Array = self.vertices[self.triangles]
        return corners

    def area(self) -> float:
        corners = self.corners()
        cross = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
        return float(0.5 * np.linalg.norm(cross, axis=1).sum())


@dataclass(frozen=True, eq=False)
class Rigid:
    """A rigid transform ``p -> rotation @ p + translation`` in millimetres."""

    rotation: Array
    translation: Array

    def __post_init__(self) -> None:
        rotation = _float_array("rotation", self.rotation, (3, 3))
        translation = _float_array("translation", self.translation, (3,))
        if not np.allclose(rotation.T @ rotation, np.eye(3), rtol=0.0, atol=ROTATION_TOLERANCE):
            raise SampleTruthError("rotation must be orthonormal")
        if np.linalg.det(rotation) <= 0.0:
            raise SampleTruthError("rotation must be a proper rotation, not a reflection")
        rotation.flags.writeable = False
        translation.flags.writeable = False
        object.__setattr__(self, "rotation", rotation)
        object.__setattr__(self, "translation", translation)

    def apply(self, points: Any) -> Array:
        array = _float_array("points", points, (None, 3))
        placed: Array = array @ self.rotation.T + self.translation
        return placed

    def then(self, other: Rigid) -> Rigid:
        """The transform that applies ``self`` first and ``other`` second."""
        return Rigid(
            other.rotation @ self.rotation, other.rotation @ self.translation + other.translation
        )

    def inverse(self) -> Rigid:
        return Rigid(self.rotation.T, -(self.rotation.T @ self.translation))


IDENTITY = Rigid(np.eye(3), np.zeros(3))


def translation_by(vector: object) -> Rigid:
    shift = _triple("translation", vector)
    return Rigid(np.eye(3), np.array(shift))


def rotation_about(axis: object, origin: object, angle_deg: object) -> Rigid:
    """Rotation by ``angle_deg`` about the line through ``origin`` along the unit ``axis``."""
    direction = _triple("rotation axis", axis)
    point = _triple("rotation origin", origin)
    angle = math.radians(_finite("rotation angle", angle_deg))
    norm = math.sqrt(sum(component * component for component in direction))
    if not math.isclose(norm, 1.0, rel_tol=0.0, abs_tol=UNIT_AXIS_TOLERANCE):
        raise SampleTruthError(f"rotation axis must be a unit vector, norm {norm}")
    k = np.array(direction)
    cross = np.array([[0.0, -k[2], k[1]], [k[2], 0.0, -k[0]], [-k[1], k[0], 0.0]])
    rotation = math.cos(angle) * np.eye(3) + math.sin(angle) * cross
    rotation = rotation + (1.0 - math.cos(angle)) * np.outer(k, k)
    return Rigid(rotation, np.array(point) - rotation @ np.array(point))


def place(joint: JointSpec, deviation: DeviationSpec, part: str, q: object, delta: object) -> Rigid:
    """Where ``part`` stands at joint value ``q`` and deviation ``delta``, in the world frame."""
    joint_value = _finite("joint value q", q)
    low, high = joint.range
    if not low <= joint_value <= high:
        raise SampleTruthError(
            f"joint value q {joint_value} lies outside the joint range ({low}, {high})"
        )
    shift = _finite("deviation delta", delta)
    low, high = deviation.range_mm
    if not low <= shift <= high:
        raise SampleTruthError(f"deviation delta {shift} lies outside range_mm ({low}, {high})")
    if part not in (joint.fixed_part, joint.moving_part):
        raise SampleTruthError(
            f"part {part!r} is neither the fixed part {joint.fixed_part!r} "
            f"nor the moving part {joint.moving_part!r} of joint {joint.id!r}"
        )
    offset = IDENTITY
    if part == deviation.part:
        offset = translation_by(tuple(shift * component for component in deviation.direction))
    if part == joint.fixed_part:
        return offset
    if joint.kind == "revolute":
        return offset.then(rotation_about(joint.axis, joint.origin_mm, joint_value))
    return offset.then(translation_by(tuple(joint_value * component for component in joint.axis)))


@dataclass(frozen=True)
class SamplingSettings:
    """The two numbers that decide how far the sampled gap can be from the true gap.

    ``tessellation_tolerance_mm`` is the linear deviation the caller used to tessellate both
    solids. ``spacing_mm`` is ``h``: no point of a triangle lies farther than ``h / sqrt(3)`` from
    a sample.
    """

    tessellation_tolerance_mm: float
    spacing_mm: float

    def __post_init__(self) -> None:
        tolerance = _finite("tessellation_tolerance_mm", self.tessellation_tolerance_mm)
        if not 0.0 < tolerance <= MAX_TESSELLATION_TOLERANCE_MM:
            raise SampleTruthError(
                f"tessellation_tolerance_mm must lie in (0, {MAX_TESSELLATION_TOLERANCE_MM}], "
                f"got {tolerance}"
            )
        spacing = _finite("spacing_mm", self.spacing_mm)
        if not 0.0 < spacing <= MAX_SPACING_MM:
            raise SampleTruthError(f"spacing_mm must lie in (0, {MAX_SPACING_MM}], got {spacing}")
        object.__setattr__(self, "tessellation_tolerance_mm", tolerance)
        object.__setattr__(self, "spacing_mm", spacing)

    @property
    def covering_radius_mm(self) -> float:
        """How far a point of a triangle can be from its nearest lattice sample."""
        return self.spacing_mm / SQRT3

    @property
    def error_bound_mm(self) -> float:
        """Bound on the distance between the sampled gap and the true gap."""
        return 2.0 * self.tessellation_tolerance_mm + 2.0 * self.covering_radius_mm


def sample_surface(mesh: Mesh, spacing_mm: object) -> Array:
    """Samples on every triangle so that no point of the surface is farther than ``h / sqrt(3)``.

    ``h`` is ``spacing_mm``; ``r = h / sqrt(3)`` is the covering radius, the radius of the
    circumscribed circle of an equilateral lattice of step ``h``. Each triangle is cut into rows
    parallel to its longest edge ``AB``, with the third vertex ``C`` at height ``H``. There are
    ``ceil(H / s)`` rows with ``s = r / sqrt(2)``; row ``j`` runs between the points
    ``A + j/m (C - A)`` and ``B + j/m (C - B)`` and carries ``ceil(width / u) + 1`` evenly spaced
    samples with ``u = r * sqrt(2)``. The apex ``C`` is a sample too.

    Why every point is within ``r``. Because ``AB`` is the longest edge, the angles at ``A`` and
    ``B`` are not obtuse, so each cross-section of the triangle parallel to ``AB`` lies inside the
    row below it. A point ``P`` between row ``j`` and row ``j + 1`` is therefore inside the span of
    row ``j``; the nearest sample of that row is at most ``u / 2`` away along the row and ``P`` is
    at most ``s`` above it, so the distance is at most ``sqrt(s^2 + u^2 / 4) = r``. A sliver with
    width ``w`` and length ``L`` costs about ``L / u`` samples per row and only ``ceil(w / s)``
    rows, where a lattice cut by its longest edge would cost ``(L / h) ** 2 / 2``.
    """
    spacing = _finite("spacing_mm", spacing_mm)
    if spacing <= 0.0:
        raise SampleTruthError(f"spacing_mm must be positive, got {spacing}")
    radius = spacing / SQRT3
    row_gap, step = radius / math.sqrt(2.0), radius * math.sqrt(2.0)
    corners = mesh.corners()
    count = len(corners)
    lengths = np.linalg.norm(corners - np.roll(corners, -1, axis=1), axis=2)
    longest = lengths.argmax(axis=1)
    index = np.arange(count)
    a = corners[index, longest]
    b = corners[index, (longest + 1) % 3]
    c = corners[index, (longest + 2) % 3]
    length = lengths[index, longest]
    height = np.linalg.norm(np.cross(c - a, b - a), axis=1) / np.where(length > 0.0, length, 1.0)
    rows = np.maximum(1.0, np.ceil(height / row_gap))
    if rows.sum() > MAX_SAMPLES:
        raise SampleTruthError(f"more than {MAX_SAMPLES} samples would be needed")
    rows_per_triangle = rows.astype(np.int64)
    owner_triangle = np.repeat(index, rows_per_triangle)
    first_row = np.cumsum(rows_per_triangle) - rows_per_triangle
    fraction = (np.arange(len(owner_triangle)) - first_row[owner_triangle]) / rows_per_triangle[
        owner_triangle
    ]
    divisions = np.maximum(1.0, np.ceil(length[owner_triangle] * (1.0 - fraction) / step))
    per_row = divisions.astype(np.int64) + 1
    ends = np.cumsum(per_row)
    total = int(ends[-1]) + count
    if total > MAX_SAMPLES:
        raise SampleTruthError(f"{total} samples exceed the limit of {MAX_SAMPLES} samples")
    left = a[owner_triangle] + fraction[:, None] * (c - a)[owner_triangle]
    right = b[owner_triangle] + fraction[:, None] * (c - b)[owner_triangle]
    samples: Array = np.empty((total, 3), dtype=np.float64)
    samples[:count] = c
    filled, lo = count, 0
    while lo < len(per_row):
        before = int(ends[lo - 1]) if lo else 0
        hi = max(lo + 1, int(np.searchsorted(ends, before + CHUNK_SAMPLES, side="right")))
        owner = np.repeat(np.arange(lo, hi), per_row[lo:hi])
        start = np.cumsum(per_row[lo:hi]) - per_row[lo:hi]
        along = (np.arange(len(owner)) - np.repeat(start, per_row[lo:hi])) / divisions[owner]
        samples[filled : filled + len(owner)] = left[owner] + along[:, None] * (right - left)[owner]
        filled += len(owner)
        lo = hi
    return samples


class _Level:
    """One mesh sampled at one spacing, with its KD-tree and its covering radius."""

    def __init__(self, mesh: Mesh, spacing_mm: float) -> None:
        self.points = sample_surface(mesh, spacing_mm)
        self.tree = cKDTree(self.points)
        self.radius_mm = spacing_mm / SQRT3


class PartSurface:
    """One mesh sampled once in its own frame: the fine samples and a few coarser sample levels.

    The coarse levels bound and narrow the search through the fine samples; the gap itself always
    comes from a pair of fine samples, exactly as a search of every fine pair would return it.
    """

    def __init__(self, mesh: Mesh, settings: SamplingSettings) -> None:
        if not isinstance(mesh, Mesh):
            raise SampleTruthError(f"a part surface needs a Mesh, got {type(mesh).__name__}")
        if not isinstance(settings, SamplingSettings):
            raise SampleTruthError(f"settings must be SamplingSettings, got {settings!r}")
        self.settings = settings
        self.fine = sample_surface(mesh, settings.spacing_mm)
        self.tree = cKDTree(self.fine)
        self.levels = tuple(_Level(mesh, spacing) for spacing in LEVEL_SPACINGS_MM)


@dataclass(frozen=True)
class GapResult:
    """The sampled gap and the world-frame sample pair that realises it."""

    gap_mm: float
    point_on_fixed_mm: tuple[float, float, float]
    point_on_moving_mm: tuple[float, float, float]


def _nearest_pair(tree: Any, points: Array, upper_bound_mm: float) -> tuple[float, int, int]:
    """The closest (point, tree sample) pair within the bound, as (distance, point, sample)."""
    if len(points) == 0:
        raise SampleTruthError(f"no sample lies within the search bound {upper_bound_mm} mm")
    distances, indices = tree.query(
        points, k=1, distance_upper_bound=upper_bound_mm, workers=QUERY_WORKERS
    )
    best = int(np.argmin(distances))
    if not math.isfinite(float(distances[best])):
        raise SampleTruthError(f"no sample pair lies within the search bound {upper_bound_mm} mm")
    return float(distances[best]), best, int(indices[best])


def reference_gap(
    fixed: PartSurface, moving: PartSurface, fixed_pose: Rigid, moving_pose: Rigid
) -> GapResult:
    """The sampled gap between ``fixed`` placed by ``fixed_pose`` and ``moving`` by ``moving_pose``.

    The moving samples are carried into the frame of the fixed part, where one KD-tree serves
    every pose. A rigid motion of both parts leaves the distance unchanged.
    """
    if fixed.settings != moving.settings:
        raise SampleTruthError(
            f"the two parts were sampled with different settings: {fixed.settings} "
            f"and {moving.settings}"
        )
    relative = moving_pose.then(fixed_pose.inverse())
    # Every sample pair is at least the surface gap apart, so the closest pair found so far plus
    # twice the covering radius bounds the fine gap: both surface points nearest to each other
    # have a fine sample within the covering radius.
    bound = math.inf
    selected: IndexArray = np.arange(len(moving.levels[0].points))
    kept = selected
    for index, (fixed_level, moving_level) in enumerate(
        zip(fixed.levels, moving.levels, strict=True)
    ):
        if index:
            # The nearest fine pair has a sample of every level within that level's covering
            # radius of its moving point, so the samples of this level around the survivors of
            # the previous level include it.
            above = moving.levels[index - 1]
            balls = moving_level.tree.query_ball_point(
                above.points[kept],
                above.radius_mm + moving_level.radius_mm + BOUND_SLACK_MM,
                workers=QUERY_WORKERS,
            )
            selected = np.unique(np.fromiter(chain.from_iterable(balls), dtype=np.int64))
        distances, _ = fixed_level.tree.query(
            relative.apply(moving_level.points[selected]), k=1, workers=QUERY_WORKERS
        )
        bound = min(
            bound, float(distances.min()) + 2.0 * fixed.settings.covering_radius_mm + BOUND_SLACK_MM
        )
        # The covering sample of the moving point of the nearest fine pair is within the bound plus
        # two covering radii of the samples of the same level on the fixed part. Closest first.
        reach = bound + 2.0 * moving_level.radius_mm
        near = np.flatnonzero(distances <= reach)
        kept = selected[near[np.argsort(distances[near], kind="stable")]]
    last = moving.levels[-1]
    balls = moving.tree.query_ball_point(
        last.points[kept], last.radius_mm + BOUND_SLACK_MM, workers=QUERY_WORKERS
    )
    candidates = np.unique(np.fromiter(chain.from_iterable(balls), dtype=np.int64))
    # A pilot search around the closest survivors yields a real fine pair. Its distance is an
    # upper bound on the fine gap, so searching every candidate within it loses nothing and
    # keeps the KD-tree from visiting the whole neighbourhood of a loose bound.
    pilot = np.unique(
        np.fromiter(chain.from_iterable(balls[:PILOT_COARSE_SAMPLES]), dtype=np.int64)
    )
    pilot_gap, _, _ = _nearest_pair(fixed.tree, relative.apply(moving.fine[pilot]), bound)
    gap, candidate_index, fixed_index = _nearest_pair(
        fixed.tree, relative.apply(moving.fine[candidates]), pilot_gap + BOUND_SLACK_MM
    )
    moving_index = int(candidates[candidate_index])
    on_fixed = fixed_pose.apply(fixed.fine[fixed_index : fixed_index + 1])[0]
    on_moving = moving_pose.apply(moving.fine[moving_index : moving_index + 1])[0]
    return GapResult(
        gap_mm=gap,
        point_on_fixed_mm=(float(on_fixed[0]), float(on_fixed[1]), float(on_fixed[2])),
        point_on_moving_mm=(float(on_moving[0]), float(on_moving[1]), float(on_moving[2])),
    )


def reference_pose_gap(
    fixed: PartSurface,
    moving: PartSurface,
    joint: JointSpec,
    deviation: DeviationSpec,
    q: object,
    delta: object,
) -> GapResult:
    """The sampled gap at joint value ``q`` and deviation ``delta``, placed by the contract."""
    return reference_gap(
        fixed,
        moving,
        place(joint, deviation, joint.fixed_part, q, delta),
        place(joint, deviation, joint.moving_part, q, delta),
    )
