# SPDX-License-Identifier: EUPL-1.2
"""Every part of an assembly at one pose as glTF meshes, with the measured gap in the manifest.

``export_pose`` places each part of an :class:`Assembly` with ``pose.placements`` (the rule in
``assembly/types.py``), measures the requirement pair at that pose with ``measure.measure`` and
hands the placed solids to ``meshes.export_meshes``. The meshes, the one CAD-to-view matrix, the
hashes and the file names are therefore the ones the pin export writes; only the piece names (the
part ids) and the ``pose`` block differ.

The ``pose`` block has ``"kind": "assembly"`` so a reader can tell it from the pin pose, which has
``fixture``, ``angle_deg`` and ``offset_mm``. It names the joint and its coordinate, the deviation,
the requirement and the measured gap. The witness points are CAD-frame millimetres in the world
frame of the placed assembly, so a reader converts them with the manifest matrix, once. When the
parts touch or overlap the kernel witnesses are not a gap, and the block holds ``null`` for them.

The pose is checked and the gap is measured before any file is written, so a refused pose, a
failed query or a part the viewer cannot name leaves the output directory as it was.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from tolerance_arena import meshes
from tolerance_arena.assembly import measure as measure_module
from tolerance_arena.assembly import pose
from tolerance_arena.assembly.measure import PoseMeasurement
from tolerance_arena.assembly.types import Assembly, AssemblyError
from tolerance_arena.fixture import location_of

__all__ = ["ExportError", "MeasureFn", "export_pose"]

MeasureFn = Callable[[Assembly, float, float], PoseMeasurement]


class ExportError(AssemblyError):
    """A part cannot be exported, with the part named in the message."""


def _check_parts(assembly: Assembly) -> None:
    for part_id, solid in assembly.parts.items():
        if ".." in part_id:
            raise ExportError(
                f"part {part_id!r} has two dots in its id, and the viewer refuses a file "
                f"name with two dots; rename the part"
            )
        if not callable(getattr(solid, "moved", None)):
            raise ExportError(f"part {part_id!r} is not a CAD shape: {type(solid).__name__}")


def _pose_block(
    assembly: Assembly, q: float, delta: float, measurement: PoseMeasurement
) -> dict[str, Any]:
    joint, deviation, requirement = assembly.joint, assembly.deviation, assembly.requirement
    witnesses = (
        None
        if measurement.overlap
        else {
            "first": list(measurement.point_on_first_mm),
            "second": list(measurement.point_on_second_mm),
        }
    )
    return {
        "kind": "assembly",
        "assembly_id": assembly.id,
        "source": assembly.source,
        "joint": {
            "id": joint.id,
            "type": joint.kind,
            "q": q,
            "unit": "deg" if joint.kind == "revolute" else "mm",
            "range": list(joint.range),
            "fixed_part": joint.fixed_part,
            "moving_part": joint.moving_part,
            "axis": list(joint.axis),
            "origin_mm": list(joint.origin_mm),
        },
        "deviation": {
            "id": deviation.id,
            "part": deviation.part,
            "delta_mm": delta,
            "range_mm": list(deviation.range_mm),
            "direction": list(deviation.direction),
        },
        "requirement": {
            "id": requirement.id,
            "type": requirement.type,
            "parts": list(requirement.parts),
            "minimum_mm": requirement.minimum_mm,
        },
        "measurement": {
            "distance_mm": measurement.distance_mm,
            "overlap": measurement.overlap,
            "witness_points_mm": witnesses,
        },
    }


def export_pose(
    assembly: Assembly,
    q: float,
    delta: float,
    output_dir: str | Path,
    *,
    tessellation_tolerance_mm: float = meshes.DEFAULT_TESSELLATION_TOLERANCE_MM,
    measure_fn: MeasureFn | None = None,
) -> dict[str, Any]:
    """Write one glTF per part of ``assembly`` at ``(q, delta)`` and ``manifest.json``.

    ``q`` is degrees for a revolute joint and millimetres for a prismatic one, ``delta`` is
    millimetres. A pose outside the declared ranges raises ``pose.PoseError``, a failed gap query
    raises ``NativeQueryError`` and a part that cannot be exported raises ``ExportError``; all
    three happen before a file is written. ``measure_fn`` replaces the supervised kernel query in
    tests. The returned manifest is the document that was written.
    """
    placements = pose.placements(assembly, q, delta)
    _check_parts(assembly)
    measure_pose = measure_fn if measure_fn is not None else measure_module.measure
    measurement = measure_pose(assembly, q, delta)
    pieces = [
        meshes.NamedSolid(part_id, solid.moved(location_of(placements[part_id])))
        for part_id, solid in assembly.parts.items()
    ]
    return meshes.export_meshes(
        pieces,
        output_dir,
        tessellation_tolerance_mm=tessellation_tolerance_mm,
        pose=_pose_block(assembly, float(q), float(delta), measurement),
    )
