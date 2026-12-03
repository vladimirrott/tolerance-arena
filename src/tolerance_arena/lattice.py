# SPDX-License-Identifier: EUPL-1.2
"""One JSON lattice of kernel-measured clearances and pin transforms for a server-free viewer.

The grid is the declared fixture box: angle 0 to 90 degrees and offset -1.2 to 1.2 mm, with a
1 degree and 0.05 mm default step (91 by 49 cells). Every cell goes through
:func:`tolerance_arena.verify.evaluate`, the same path as ``arena verify``, so a failed query is an
``indeterminate`` cell with no number and a measured cell carries the kernel's own gap.

A cell holds the angle and offset, the verdict, the gap in millimetres or ``null``, the reason
codes, a result ID, the two witness points in the glTF view frame of :mod:`tolerance_arena.meshes`
(or ``null``) and ``pin_transform``. ``pin_transform`` is the 4 by 4 view-frame matrix that maps
the nominal pin mesh of issue 46, exported at angle 0 and offset 0, to this pose:

``pin_transform = CAD_TO_VIEW * L_pose * L_nominal^-1 * VIEW_TO_CAD``

The nominal mesh already carries ``CAD_TO_VIEW * L_nominal``, so the product places it at
``CAD_TO_VIEW * L_pose``. The viewer applies the matrix and computes no verdict.

The header names the axes, steps, requirement, kernel and library versions, the CAD-to-view matrix,
an input hash and the scope sentence. The file is deterministic: the same arguments write the same
bytes, and no cell is written before every cell has been measured.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tolerance_arena import bindings, hashing, meshes, motion, verify
from tolerance_arena.kernel_types import NativeMeasurement
from tolerance_arena.oracle import ANGLE_RANGE_DEG, OFFSET_RANGE_MM

SCHEMA_VERSION = "1"
SCOPE_SENTENCE = "Measured on this grid only. Nothing between the grid points was checked."
DEFAULT_ANGLE_STEP_DEG = 1.0
DEFAULT_OFFSET_STEP_MM = 0.05


class LatticeError(ValueError):
    """A grid, a cell or an output path is unusable, with a machine-readable reason code."""

    def __init__(self, reason_code: str, detail: str = "") -> None:
        super().__init__(f"{reason_code}: {detail}" if detail else reason_code)
        self.reason_code = reason_code
        self.detail = detail


@dataclass(frozen=True)
class LatticeGrid:
    """The validated axes of one export, in degrees and millimetres."""

    angles_deg: tuple[float, ...]
    offsets_mm: tuple[float, ...]
    angle_step_deg: float
    offset_step_mm: float
    angle_bounds_deg: tuple[float, float]
    offset_bounds_mm: tuple[float, float]

    @property
    def cell_count(self) -> int:
        return len(self.angles_deg) * len(self.offsets_mm)


MeasureFn = Callable[[verify.Scenario], NativeMeasurement]


def _finite_axis(value: object, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        raise LatticeError("non_finite_axis", f"{label} must be a finite number, got {value!r}")
    return float(value)


def _positive_step(value: object, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise LatticeError(
            "invalid_step", f"{label} step must be a finite number > 0, got {value!r}"
        )
    try:
        finite = math.isfinite(value)
    except OverflowError:
        finite = False
    if not finite:
        raise LatticeError(
            "invalid_step", f"{label} step must be a finite number > 0, got {value!r}"
        )
    if value <= 0.0:
        raise LatticeError(
            "invalid_step", f"{label} step must be a finite number > 0, got {value!r}"
        )
    return float(value)


def _clean(value: float) -> float:
    """One grid value as a short decimal, so 0.05 steps do not accumulate binary noise."""
    rounded = round(value, 12)
    return 0.0 if rounded == 0 else rounded


def axis_values(
    low: object,
    high: object,
    step: object,
    *,
    bounds: tuple[float, float],
    label: str,
) -> tuple[float, ...]:
    """``low`` to ``high`` in positive finite ``step`` increments, inside the fixture ``bounds``.

    The first value is ``low``. A final partial step is not taken, so every value stays inside the
    declared range. An exact multiple reaches ``high`` even when binary division lands just below
    it. A reversed range is ``empty_axis`` and a range outside ``bounds`` is
    ``outside_fixture_bounds``.
    """
    low_f = _finite_axis(low, f"{label} lower bound")
    high_f = _finite_axis(high, f"{label} upper bound")
    step_f = _positive_step(step, label)
    if low_f > high_f:
        raise LatticeError("empty_axis", f"{label} axis [{low_f}, {high_f}] has no values")
    if low_f < bounds[0] or high_f > bounds[1]:
        raise LatticeError(
            "outside_fixture_bounds",
            f"{label} axis [{low_f}, {high_f}] leaves the fixture bounds "
            f"[{bounds[0]}, {bounds[1]}]",
        )
    span = high_f - low_f
    intervals = int(math.floor(span / step_f))
    if math.isclose(low_f + (intervals + 1) * step_f, high_f, rel_tol=0.0, abs_tol=1e-12):
        intervals += 1
    values = []
    for index in range(intervals + 1):
        value = _clean(low_f + index * step_f)
        if math.isclose(value, high_f, rel_tol=0.0, abs_tol=1e-12):
            value = high_f
        values.append(value)
    return tuple(values)


def build_grid(
    *,
    angle_step_deg: object = DEFAULT_ANGLE_STEP_DEG,
    offset_step_mm: object = DEFAULT_OFFSET_STEP_MM,
    angle_bounds_deg: tuple[object, object] = ANGLE_RANGE_DEG,
    offset_bounds_mm: tuple[object, object] = OFFSET_RANGE_MM,
) -> LatticeGrid:
    """The declared fixture box with validated steps and bounds."""
    angle_low = _finite_axis(angle_bounds_deg[0], "angle lower bound")
    angle_high = _finite_axis(angle_bounds_deg[1], "angle upper bound")
    offset_low = _finite_axis(offset_bounds_mm[0], "offset lower bound")
    offset_high = _finite_axis(offset_bounds_mm[1], "offset upper bound")
    angle_step = _positive_step(angle_step_deg, "angle")
    offset_step = _positive_step(offset_step_mm, "offset")
    angles = axis_values(
        angle_low,
        angle_high,
        angle_step,
        bounds=ANGLE_RANGE_DEG,
        label="angle",
    )
    offsets = axis_values(
        offset_low,
        offset_high,
        offset_step,
        bounds=OFFSET_RANGE_MM,
        label="offset",
    )
    return LatticeGrid(
        angles_deg=angles,
        offsets_mm=offsets,
        angle_step_deg=angle_step,
        offset_step_mm=offset_step,
        angle_bounds_deg=(angle_low, angle_high),
        offset_bounds_mm=(offset_low, offset_high),
    )


def validate_grid(grid: LatticeGrid) -> LatticeGrid:
    """Refuse a hand-built grid that did not come through :func:`build_grid`.

    The CLI validates its arguments before a worker starts. The export API takes a ``LatticeGrid``
    directly, so it checks the same invariants before measuring or writing: non-empty finite axes
    inside the fixture, positive finite steps, and axes that match the declared bounds and steps.
    """
    if not isinstance(grid, LatticeGrid):
        raise LatticeError("invalid_grid", f"expected a LatticeGrid, got {type(grid).__name__}")
    if not isinstance(grid.angles_deg, tuple) or not isinstance(grid.offsets_mm, tuple):
        raise LatticeError("invalid_grid", "grid axes must be tuples")
    if not grid.angles_deg or not grid.offsets_mm:
        raise LatticeError("empty_axis", "an export needs at least one angle and one offset")
    for label, values, bounds in (
        ("angle", grid.angles_deg, ANGLE_RANGE_DEG),
        ("offset", grid.offsets_mm, OFFSET_RANGE_MM),
    ):
        for value in values:
            checked = _finite_axis(value, f"{label} grid value")
            if checked < bounds[0] or checked > bounds[1]:
                raise LatticeError(
                    "outside_fixture_bounds",
                    f"{label} grid value {checked} leaves [{bounds[0]}, {bounds[1]}]",
                )
    expected = build_grid(
        angle_step_deg=grid.angle_step_deg,
        offset_step_mm=grid.offset_step_mm,
        angle_bounds_deg=grid.angle_bounds_deg,
        offset_bounds_mm=grid.offset_bounds_mm,
    )
    if grid.angles_deg != expected.angles_deg or grid.offsets_mm != expected.offsets_mm:
        raise LatticeError(
            "invalid_grid",
            "grid axes do not match the declared bounds and steps",
        )
    return grid


def _matmul4(
    left: Sequence[Sequence[float]], right: Sequence[Sequence[float]]
) -> list[list[float]]:
    return [
        [sum(left[row][inner] * right[inner][column] for inner in range(4)) for column in range(4)]
        for row in range(4)
    ]


def _matrix4(transform: motion.Transform) -> list[list[float]]:
    rotation = transform.rotation_matrix()
    tx, ty, tz = transform.translation_mm
    return [
        [rotation[0][0], rotation[0][1], rotation[0][2], tx],
        [rotation[1][0], rotation[1][1], rotation[1][2], ty],
        [rotation[2][0], rotation[2][1], rotation[2][2], tz],
        [0.0, 0.0, 0.0, 1.0],
    ]


def pin_transform_view(
    angle_deg: float,
    offset_mm: float,
    variation: bindings.Variation | None = None,
) -> list[list[float]]:
    """The view-frame matrix that moves the nominal pin mesh of issue 46 to this pose."""
    realized = bindings.realize(angle_deg, offset_mm, variation)
    nominal = bindings.realize(0.0, 0.0, variation)
    relative = realized.pin_transform.compose(nominal.pin_transform.inverse())
    return _matmul4(
        _matmul4(meshes.CAD_TO_VIEW_MATRIX, _matrix4(relative)),
        meshes.VIEW_TO_CAD_MATRIX,
    )


def cell_result_id(cell: Mapping[str, object]) -> str:
    """The canonical SHA-256 of a cell's content, excluding any existing ``result_id``."""
    return hashing.canonical_sha256(
        {key: value for key, value in cell.items() if key != "result_id"}
    )


def input_hash(document: Mapping[str, object]) -> str:
    """The canonical SHA-256 of the export inputs: the header without cells or its own hash."""
    return hashing.canonical_sha256(
        {key: value for key, value in document.items() if key not in {"input_sha256", "cells"}}
    )


def build_cell(
    scenario: verify.Scenario,
    result: verify.ClearanceResult,
) -> dict[str, Any]:
    """One measured cell. A failed query keeps ``null`` measurements and its reason code."""
    if result.native_error is None:
        gap = result.minimum_distance_mm
        witness = result.witness_points_mm
        if gap is None or witness is None:
            raise LatticeError(
                "incomplete_result",
                f"{scenario.angle_deg} deg, {scenario.offset_mm} mm has no measurement",
            )
        witness_view: list[list[float]] | None = [
            list(meshes.cad_to_view(point)) for point in witness
        ]
    else:
        gap = None
        witness_view = None
    cell: dict[str, Any] = {
        "angle_deg": scenario.angle_deg,
        "offset_mm": scenario.offset_mm,
        "requirement_verdict": result.requirement_verdict,
        "minimum_distance_mm": gap,
        "reason_codes": list(result.reason_codes),
        "witness_points_view_m": witness_view,
        "pin_transform": pin_transform_view(
            scenario.angle_deg, scenario.offset_mm, result.variation
        ),
    }
    cell["result_id"] = cell_result_id(cell)
    return cell


def _header(grid: LatticeGrid, settings: verify.Settings) -> dict[str, Any]:
    header: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "fixture": verify.FIXTURE_NAME,
        "checked_pair": list(verify.CHECKED_PAIR),
        "scope_statement": SCOPE_SENTENCE,
        "axes": {
            "angle_deg": {
                "bounds": list(grid.angle_bounds_deg),
                "step": grid.angle_step_deg,
                "count": len(grid.angles_deg),
                "values": list(grid.angles_deg),
            },
            "offset_mm": {
                "bounds": list(grid.offset_bounds_mm),
                "step": grid.offset_step_mm,
                "count": len(grid.offsets_mm),
                "values": list(grid.offsets_mm),
            },
        },
        "steps": {
            "angle_deg": grid.angle_step_deg,
            "offset_mm": grid.offset_step_mm,
        },
        "requirement": {
            "text": verify.requirement_text(settings.minimum_clearance_mm),
            "minimum_clearance_mm": settings.minimum_clearance_mm,
            "oracle_tolerance_mm": settings.oracle_tolerance_mm,
            "ambiguity_band_mm": settings.ambiguity_band_mm,
        },
        "environment": verify.environment(),
        "cad_to_view": [list(row) for row in meshes.CAD_TO_VIEW_MATRIX],
    }
    header["input_sha256"] = input_hash(header)
    return header


def export_lattice(
    output: str | Path,
    *,
    grid: LatticeGrid | None = None,
    measure: MeasureFn | None = None,
    settings: verify.Settings | None = None,
) -> dict[str, Any]:
    """Measure every cell of ``grid`` and write one deterministic JSON file to ``output``.

    The output path is checked and every cell is measured before the first byte is written, so an
    invalid output or a failing export leaves no partial file. The returned document is the one
    that was written.
    """
    grid = build_grid() if grid is None else validate_grid(grid)
    path = Path(output)
    if path.exists() and path.is_dir():
        raise LatticeError("invalid_output", f"{path} is a directory, not a JSON file")
    measure = measure if measure is not None else verify.measure_scenario
    settings = settings if settings is not None else verify.Settings()
    document = _header(grid, settings)
    cells: list[dict[str, Any]] = []
    for angle_deg in grid.angles_deg:
        for offset_mm in grid.offsets_mm:
            scenario = verify.validate_scenario(angle_deg, offset_mm)
            result = verify.evaluate(scenario, measure, settings)
            cells.append(build_cell(scenario, result))
    document["cells"] = cells
    payload = (json.dumps(document, indent=2, sort_keys=True, allow_nan=False) + "\n").encode(
        "utf-8"
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    return document
