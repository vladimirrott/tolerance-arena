# SPDX-License-Identifier: EUPL-1.2
"""The lattice against the real kernel: pin transforms, exact gaps and the swept count (issue 48).

The pin mesh is the issue 46 artifact. Its world points are read back from the GLB, moved by the
cell's ``pin_transform`` and compared with the bounding box of the pin that ``build_realized``
builds for the same pose. The stored gaps are compared with ``arena verify`` at five poses.
"""

from __future__ import annotations

import hashlib
import json
import struct
from pathlib import Path

import pytest

from tolerance_arena import bindings, cli, fixture, lattice, meshes, verify

pytestmark = pytest.mark.native

SAMPLES = ((0.0, -1.2), (0.0, 0.6), (45.0, -1.2), (90.0, -0.6), (90.0, 1.2))


def _glb_chunks(path: Path) -> tuple[dict, bytes]:
    data = path.read_bytes()
    assert data[:4] == b"glTF"
    offset = 12
    document: dict = {}
    binary = b""
    while offset < len(data):
        length, kind = struct.unpack_from("<II", data, offset)
        chunk = data[offset + 8 : offset + 8 + length]
        if kind == 0x4E4F534A:
            document = json.loads(chunk)
        elif kind == 0x004E4942:
            binary = chunk
        offset += 8 + length
    return document, binary


def _accessor(document: dict, binary: bytes, index: int) -> list[tuple[float, ...]]:
    accessor = document["accessors"][index]
    view = document["bufferViews"][accessor["bufferView"]]
    start = view.get("byteOffset", 0) + accessor.get("byteOffset", 0)
    components = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}[accessor["type"]]
    fmt = {5121: "B", 5123: "H", 5125: "I", 5126: "f"}[accessor["componentType"]]
    size = struct.calcsize("<" + fmt)
    stride = view.get("byteStride", size * components)
    return [
        struct.unpack_from("<" + fmt * components, binary, start + i * stride)
        for i in range(accessor["count"])
    ]


def _rotation(quaternion: list[float]) -> list[list[float]]:
    x, y, z, w = quaternion
    return [
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
    ]


def _world_points(path: Path) -> list[tuple[float, float, float]]:
    """Every POSITION of ``path`` in glTF world coordinates, one node per file."""
    document, binary = _glb_chunks(path)
    points: list[tuple[float, float, float]] = []
    for node in document["nodes"]:
        if "mesh" not in node:
            continue
        rotation = _rotation(node.get("rotation", [0.0, 0.0, 0.0, 1.0]))
        tx, ty, tz = node.get("translation", [0.0, 0.0, 0.0])
        for primitive in document["meshes"][node["mesh"]]["primitives"]:
            for x, y, z in _accessor(document, binary, primitive["attributes"]["POSITION"]):
                points.append(
                    (
                        rotation[0][0] * x + rotation[0][1] * y + rotation[0][2] * z + tx,
                        rotation[1][0] * x + rotation[1][1] * y + rotation[1][2] * z + ty,
                        rotation[2][0] * x + rotation[2][1] * y + rotation[2][2] * z + tz,
                    )
                )
    return points


def _bbox(points) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    return (
        tuple(min(point[axis] for point in points) for axis in range(3)),
        tuple(max(point[axis] for point in points) for axis in range(3)),
    )


def _cell_at(angle_deg: float, offset_mm: float) -> dict:
    scenario = verify.validate_scenario(angle_deg, offset_mm)
    return lattice.build_cell(scenario, verify.evaluate(scenario, verify.measure_scenario))


def test_pin_transform_places_the_nominal_mesh_at_the_realized_pose_for_5_cells(tmp_path):
    nominal_pin, _ = fixture.build_realized(bindings.realize(0.0, 0.0))
    meshes.export_meshes(
        [meshes.NamedSolid("pin", nominal_pin)],
        tmp_path / "nominal",
        tessellation_tolerance_mm=meshes.DEFAULT_TESSELLATION_TOLERANCE_MM,
    )
    nominal_points = _world_points(tmp_path / "nominal" / "pin.glb")
    tolerance_m = meshes.DEFAULT_TESSELLATION_TOLERANCE_MM * 0.001

    for angle_deg, offset_mm in SAMPLES:
        cell = _cell_at(angle_deg, offset_mm)
        moved = [meshes.transform_point(cell["pin_transform"], point) for point in nominal_points]
        mesh_min, mesh_max = _bbox(moved)

        realized_pin, _ = fixture.build_realized(bindings.realize(angle_deg, offset_mm))
        box = realized_pin.bounding_box()
        corners = [
            meshes.cad_to_view((x, y, z))
            for x in (box.min.X, box.max.X)
            for y in (box.min.Y, box.max.Y)
            for z in (box.min.Z, box.max.Z)
        ]
        expected_min, expected_max = _bbox(corners)
        for got, want in zip(mesh_min, expected_min, strict=True):
            assert got == pytest.approx(want, abs=tolerance_m + 1e-9)
        for got, want in zip(mesh_max, expected_max, strict=True):
            assert got == pytest.approx(want, abs=tolerance_m + 1e-9)


def test_the_stored_gap_equals_arena_verify_exactly_for_5_cells(tmp_path, capsys):
    grid = lattice.build_grid(angle_step_deg=45.0, offset_step_mm=0.6)
    document = lattice.export_lattice(
        tmp_path / "lattice.json", grid=grid, measure=verify.measure_scenario
    )
    cells = {(cell["angle_deg"], cell["offset_mm"]): cell for cell in document["cells"]}
    for angle_deg, offset_mm in SAMPLES:
        code = cli.main(
            [
                "verify",
                "--angle-deg",
                str(angle_deg),
                f"--offset-mm={offset_mm}",
                "--in-process",
                "--json",
            ]
        )
        verified = json.loads(capsys.readouterr().out)
        cell = cells[(angle_deg, offset_mm)]
        assert code in (0, 1, 2)
        assert cell["minimum_distance_mm"] == verified["minimum_distance_mm"]
        assert cell["requirement_verdict"] == verified["requirement_verdict"]
        assert cell["reason_codes"] == verified["reason_codes"]


def test_the_planted_failure_and_the_violated_count_match_an_independent_sweep(tmp_path, capsys):
    grid = lattice.build_grid(angle_step_deg=15.0, offset_step_mm=0.4)
    document = lattice.export_lattice(
        tmp_path / "lattice.json", grid=grid, measure=verify.measure_scenario
    )
    planted = [
        cell
        for cell in document["cells"]
        if cell["angle_deg"] == 45.0 and cell["offset_mm"] == -1.2
    ]
    assert len(planted) == 1
    assert planted[0]["requirement_verdict"] == "violated"
    assert planted[0]["minimum_distance_mm"] == pytest.approx(0.8, abs=1e-12)

    angles = ",".join(str(value) for value in grid.angles_deg)
    offsets = ",".join(str(value) for value in grid.offsets_mm)
    code = cli.main(
        [
            "sweep",
            "--angles-deg",
            angles,
            f"--offsets-mm={offsets}",
            "--in-process",
            "--json",
        ]
    )
    swept = json.loads(capsys.readouterr().out)
    violated = sum(cell["requirement_verdict"] == "violated" for cell in document["cells"])
    assert code == 1
    assert swept["points_evaluated"] == len(document["cells"])
    assert violated == swept["violated"]
    assert violated > 0


def test_the_same_arguments_write_byte_identical_files_on_the_real_kernel(tmp_path):
    grid = lattice.build_grid(angle_step_deg=45.0, offset_step_mm=1.2)
    first = tmp_path / "first.json"
    second = tmp_path / "second.json"
    lattice.export_lattice(first, grid=grid, measure=verify.measure_scenario)
    lattice.export_lattice(second, grid=grid, measure=verify.measure_scenario)

    assert first.read_bytes() == second.read_bytes()
    assert (
        hashlib.sha256(first.read_bytes()).hexdigest()
        == hashlib.sha256(second.read_bytes()).hexdigest()
    )
