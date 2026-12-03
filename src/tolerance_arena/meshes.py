# SPDX-License-Identifier: EUPL-1.2
"""Export the pieces of a measured pose as glTF 2.0 binary meshes and one manifest.

CAD frame: right-handed, +Z up, millimetres. View frame: the glTF 2.0 convention, right-handed,
+Y up, metres. The one CAD-to-view conversion is ``p_view = 0.001 * C * p_cad`` with ``C`` mapping
``(x, y, z)`` to ``(x, z, -y)``, a rotation of -90 degrees about +X. Rotations change basis as
``R_view = C * R_cad * C^-1``. The matrix lives in :data:`CAD_TO_VIEW_MATRIX`, in the manifest and
in ``docs/KIRO_USAGE.md``; no second conversion exists.

``build123d.export_gltf`` already right-multiplies the shape location by that same -90 degree
rotation and, with ``unit=Unit.MM``, writes metres. To make that internal behaviour equal the
documented conversion exactly once, each piece is exported from a copy whose location is
``C * L_cad * C^-1``. The writer then computes ``C * L_cad * C^-1 * C = C * L_cad`` and scales it
to metres, which is :data:`CAD_TO_VIEW_MATRIX` applied to the CAD placement. The input solid is
never moved.

The exporter takes any list of named solids. It refuses a missing, empty or non-finite solid before
it writes anything, so a refused piece never becomes an empty mesh. After each file is written it
reads the glTF header back and refuses a file with no vertex: the OCCT writer reports success and
writes an empty container for a root shape that has a parent, which is what a solid read from a
STEP file is. The exporter re-wraps such a shape without the parent before it writes.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import struct
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from build123d import GeomType, Location, Shape, Unit, export_gltf

CAD_UNIT = "mm"
VIEW_UNIT = "m"
DEFAULT_TESSELLATION_TOLERANCE_MM = 0.01
ANGULAR_DEFLECTION_RAD = 0.1
MANIFEST_NAME = "manifest.json"
SCHEMA_VERSION = "1"
CONVERSION_REASON = (
    "glTF 2.0 uses metres and +Y up (Khronos); the CAD frame uses millimetres and +Z up. "
    "(x, y, z) maps to 0.001 * (x, z, -y), a -90 degree rotation about +X and one scale, so "
    "the map is right-handed and is applied exactly once."
)

# p_view = CAD_TO_VIEW_MATRIX * p_cad, homogeneous, millimetres to metres.
CAD_TO_VIEW_MATRIX: tuple[tuple[float, float, float, float], ...] = (
    (0.001, 0.0, 0.0, 0.0),
    (0.0, 0.0, 0.001, 0.0),
    (0.0, -0.001, 0.0, 0.0),
    (0.0, 0.0, 0.0, 1.0),
)
VIEW_TO_CAD_MATRIX: tuple[tuple[float, float, float, float], ...] = (
    (1000.0, 0.0, 0.0, 0.0),
    (0.0, 0.0, -1000.0, 0.0),
    (0.0, 1000.0, 0.0, 0.0),
    (0.0, 0.0, 0.0, 1.0),
)
_CAD_TO_VIEW_ROTATION = Location((0, 0, 0), (1, 0, 0), -90)
_VIEW_TO_CAD_ROTATION = Location((0, 0, 0), (1, 0, 0), 90)
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")
_GLB_MAGIC = b"glTF"
_GLB_JSON_CHUNK = 0x4E4F534A
_GLB_FIRST_CHUNK_OFFSET = 12


class MeshExportError(ValueError):
    """A piece or an export setting is unusable, with a machine-readable reason code."""

    def __init__(self, reason_code: str, detail: str = "") -> None:
        super().__init__(f"{reason_code}: {detail}" if detail else reason_code)
        self.reason_code = reason_code
        self.detail = detail


@dataclass(frozen=True)
class NamedSolid:
    """One piece name and its CAD solid. The exporter does not assume fixture-specific names."""

    name: str
    solid: Any


def transform_point(
    matrix: tuple[tuple[float, float, float, float], ...], point: tuple[float, float, float]
) -> tuple[float, float, float]:
    """Apply a homogeneous 4 by 4 ``matrix`` to one 3-D ``point``."""
    if len(point) != 3:
        raise ValueError(f"point must have three coordinates, got {point!r}")
    x, y, z = (float(value) for value in point)
    return (
        matrix[0][0] * x + matrix[0][1] * y + matrix[0][2] * z + matrix[0][3],
        matrix[1][0] * x + matrix[1][1] * y + matrix[1][2] * z + matrix[1][3],
        matrix[2][0] * x + matrix[2][1] * y + matrix[2][2] * z + matrix[2][3],
    )


def cad_to_view(point_mm: tuple[float, float, float]) -> tuple[float, float, float]:
    """One CAD point in millimetres as a glTF view point in metres."""
    return transform_point(CAD_TO_VIEW_MATRIX, point_mm)


def view_to_cad(point_m: tuple[float, float, float]) -> tuple[float, float, float]:
    """One glTF view point in metres as a CAD point in millimetres."""
    return transform_point(VIEW_TO_CAD_MATRIX, point_m)


def _validate_tolerance(value: object) -> float:
    if (
        isinstance(value, bool)
        or not isinstance(value, int | float)
        or not math.isfinite(value)
        or value <= 0.0
    ):
        raise MeshExportError(
            "invalid_tessellation",
            f"tessellation tolerance must be a finite number > 0 mm, got {value!r}",
        )
    return float(value)


def _validate_name(name: object) -> str:
    if not isinstance(name, str) or not _NAME.fullmatch(name):
        raise MeshExportError(
            "invalid_name",
            f"piece name must match {_NAME.pattern!r} and stay inside the output directory, "
            f"got {name!r}",
        )
    return name


def _validate_solid(name: str, solid: object) -> None:
    if solid is None:
        raise MeshExportError("missing_solid", f"{name}: no solid was supplied")
    try:
        present = bool(solid)
    except Exception as exc:  # a broken shape wrapper is not an exportable solid
        raise MeshExportError(
            "empty_solid", f"{name}: the solid cannot be read: {type(exc).__name__}: {exc}"
        ) from exc
    if not present:
        raise MeshExportError("empty_solid", f"{name}: the solid is empty")
    try:
        box = solid.bounding_box()  # type: ignore[attr-defined]
        bounds = (
            box.min.X,
            box.min.Y,
            box.min.Z,
            box.max.X,
            box.max.Y,
            box.max.Z,
        )
    except Exception as exc:
        raise MeshExportError(
            "non_finite_solid",
            f"{name}: no finite bounding box: {type(exc).__name__}: {exc}",
        ) from exc
    if any(
        isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value)
        for value in bounds
    ):
        raise MeshExportError("non_finite_solid", f"{name}: bounding box {bounds!r} is not finite")


def _holds_a_vertex(payload: bytes) -> bool:
    """True when the binary glTF in ``payload`` has a mesh primitive with a position vertex."""
    try:
        length, kind = struct.unpack_from("<II", payload, _GLB_FIRST_CHUNK_OFFSET)
        if kind != _GLB_JSON_CHUNK:
            return False
        start = _GLB_FIRST_CHUNK_OFFSET + 8
        document = json.loads(payload[start : start + length])
        accessors = document.get("accessors", [])
        for mesh in document.get("meshes", []):
            for primitive in mesh.get("primitives", []):
                index = primitive.get("attributes", {}).get("POSITION")
                if isinstance(index, int) and 0 <= index < len(accessors):
                    if accessors[index].get("count", 0) > 0:
                        return True
    except (struct.error, ValueError, AttributeError, TypeError):
        return False
    return False


def _matrix_document() -> list[list[float]]:
    return [list(row) for row in CAD_TO_VIEW_MATRIX]


def _write_manifest(directory: Path, manifest: Mapping[str, Any]) -> None:
    payload = (json.dumps(manifest, indent=2, sort_keys=True, allow_nan=False) + "\n").encode(
        "utf-8"
    )
    (directory / MANIFEST_NAME).write_bytes(payload)


def export_meshes(
    pieces: Iterable[NamedSolid],
    output_dir: str | Path,
    *,
    tessellation_tolerance_mm: float = DEFAULT_TESSELLATION_TOLERANCE_MM,
    pose: Mapping[str, object] | None = None,
) -> dict[str, Any]:
    """Write one binary glTF per named solid and ``manifest.json`` into ``output_dir``.

    Every piece is validated before the first file is written. The returned manifest is the same
    document that was written, so a caller can hash or inspect it without reading the directory.
    """
    tolerance = _validate_tolerance(tessellation_tolerance_mm)
    try:
        items = list(pieces)
    except TypeError as exc:
        raise MeshExportError("no_pieces", f"pieces must be an iterable: {exc}") from exc
    if not items:
        raise MeshExportError("no_pieces", "no pieces were supplied")

    names: list[str] = []
    for item in items:
        if not isinstance(item, NamedSolid):
            raise MeshExportError(
                "invalid_piece", f"expected a NamedSolid, got {type(item).__name__}"
            )
        names.append(_validate_name(item.name))
    duplicates = sorted({name for name in names if names.count(name) > 1})
    if duplicates:
        raise MeshExportError(
            "duplicate_piece_name", f"piece names must be unique, repeated: {duplicates}"
        )
    for item in items:
        _validate_solid(item.name, item.solid)

    directory = Path(output_dir)
    if directory.exists() and not directory.is_dir():
        raise MeshExportError("invalid_output", f"output {directory} exists and is not a directory")
    directory.mkdir(parents=True, exist_ok=True)

    exported: list[dict[str, Any]] = []
    for item in items:
        name = item.name
        file_name = f"{name}.glb"
        target = directory / file_name
        export_location = _CAD_TO_VIEW_ROTATION * item.solid.location * _VIEW_TO_CAD_ROTATION
        placed = item.solid.located(export_location)
        if getattr(placed, "parent", None) is not None:
            # The glTF writer skips a root shape that has a parent. A new wrapper around the same
            # located shape has none, and the caller's solid keeps its own.
            placed = Shape.cast(placed.wrapped)
        try:
            written = export_gltf(
                placed,
                target,
                unit=Unit.MM,
                binary=True,
                linear_deflection=tolerance,
                angular_deflection=ANGULAR_DEFLECTION_RAD,
            )
        except Exception as exc:
            raise MeshExportError("export_failed", f"{name}: {type(exc).__name__}: {exc}") from exc
        if not written:
            raise MeshExportError("export_failed", f"{name}: the glTF writer reported failure")
        if not target.is_file() or target.stat().st_size == 0:
            raise MeshExportError("export_failed", f"{name}: the glTF writer wrote no file")
        payload = target.read_bytes()
        if not payload.startswith(_GLB_MAGIC):
            raise MeshExportError("export_failed", f"{name}: the file is not a binary glTF")
        if not _holds_a_vertex(payload):
            raise MeshExportError("export_failed", f"{name}: the glTF file holds no mesh")
        exported.append(
            {
                "name": name,
                "file_name": file_name,
                "sha256": hashlib.sha256(payload).hexdigest(),
                "unit": CAD_UNIT,
                "tessellation_tolerance_mm": tolerance,
                "cad_to_view": _matrix_document(),
            }
        )

    manifest: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "unit": CAD_UNIT,
        "view_frame": {"unit": VIEW_UNIT, "up_axis": "+Y", "handedness": "right"},
        "cad_to_view": _matrix_document(),
        "conversion_reason": CONVERSION_REASON,
        "tessellation": {
            "linear_tolerance_mm": tolerance,
            "angular_deflection_rad": ANGULAR_DEFLECTION_RAD,
        },
        "pieces": exported,
    }
    if pose is not None:
        manifest["pose"] = dict(pose)
        if pose.get("fixture") == "rotating_pin_v1":
            obstacle = next((item.solid for item in items if item.name == "obstacle"), None)
            if obstacle is not None:
                cylindrical_faces = [
                    face for face in obstacle.faces() if face.geom_type == GeomType.CYLINDER
                ]
                if len(cylindrical_faces) != 1:
                    raise MeshExportError("invalid_obstacle", "expected one cylindrical face")
                manifest["obstacle_radius_mm"] = cylindrical_faces[0].radius
    _write_manifest(directory, manifest)
    return manifest
