# SPDX-License-Identifier: EUPL-1.2
"""Real glTF exports of the fixture pieces and their tie to the measured pose (issue 46).

The mesh is the artifact the viewer loads, so these tests read the GLB bytes back: the bounding box
after the manifest conversion, the witness point on the tessellated surface, and the bytes of two
exports of the same input.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import socket
import struct
from pathlib import Path

import pytest

from tolerance_arena import bindings, cli, fixture, meshes, verify

pytestmark = pytest.mark.native

TOLERANCE_MM = 0.01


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


def _world_triangles(path: Path) -> list[tuple[tuple, tuple, tuple]]:
    document, binary = _glb_chunks(path)
    triangles: list[tuple[tuple, tuple, tuple]] = []
    for node in document["nodes"]:
        if "mesh" not in node:
            continue
        rotation = _rotation(node.get("rotation", [0.0, 0.0, 0.0, 1.0]))
        tx, ty, tz = node.get("translation", [0.0, 0.0, 0.0])
        for primitive in document["meshes"][node["mesh"]]["primitives"]:
            positions = _accessor(document, binary, primitive["attributes"]["POSITION"])
            world = [
                (
                    rotation[0][0] * x + rotation[0][1] * y + rotation[0][2] * z + tx,
                    rotation[1][0] * x + rotation[1][1] * y + rotation[1][2] * z + ty,
                    rotation[2][0] * x + rotation[2][1] * y + rotation[2][2] * z + tz,
                )
                for x, y, z in positions
            ]
            indices = (
                [int(v[0]) for v in _accessor(document, binary, primitive["indices"])]
                if "indices" in primitive
                else list(range(len(world)))
            )
            triangles.extend(
                (world[indices[i]], world[indices[i + 1]], world[indices[i + 2]])
                for i in range(0, len(indices), 3)
            )
    return triangles


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _add(a, b):
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _scale(factor, a):
    return (factor * a[0], factor * a[1], factor * a[2])


def _closest_on_triangle(p, a, b, c):
    """The closest point of triangle ``abc`` to ``p`` (Ericson, real-time collision detection)."""
    ab, ac, ap = _sub(b, a), _sub(c, a), _sub(p, a)
    d1, d2 = _dot(ab, ap), _dot(ac, ap)
    if d1 <= 0.0 and d2 <= 0.0:
        return a
    bp = _sub(p, b)
    d3, d4 = _dot(ab, bp), _dot(ac, bp)
    if d3 >= 0.0 and d4 <= d3:
        return b
    vc = d1 * d4 - d3 * d2
    if vc <= 0.0 and d1 >= 0.0 and d3 <= 0.0:
        return _add(a, _scale(d1 / (d1 - d3), ab))
    cp = _sub(p, c)
    d5, d6 = _dot(ab, cp), _dot(ac, cp)
    if d6 >= 0.0 and d5 <= d6:
        return c
    vb = d5 * d2 - d1 * d6
    if vb <= 0.0 and d2 >= 0.0 and d6 <= 0.0:
        return _add(a, _scale(d2 / (d2 - d6), ac))
    va = d3 * d6 - d5 * d4
    if va <= 0.0 and d4 - d3 >= 0.0 and d5 - d6 >= 0.0:
        return _add(b, _scale((d4 - d3) / ((d4 - d3) + (d5 - d6)), _sub(c, b)))
    denominator = 1.0 / (va + vb + vc)
    return _add(a, _add(_scale(vb * denominator, ab), _scale(vc * denominator, ac)))


def _distance_to_mesh(point, triangles) -> float:
    return min(math.dist(point, _closest_on_triangle(point, a, b, c)) for a, b, c in triangles)


def _bbox(points) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    return (
        tuple(min(p[axis] for p in points) for axis in range(3)),
        tuple(max(p[axis] for p in points) for axis in range(3)),
    )


def test_a_cylinder_at_a_known_pose_exports_with_a_bbox_that_converts_back(tmp_path):
    pin = fixture.build_pin(30.0)
    box = pin.bounding_box()
    cad_min = (box.min.X, box.min.Y, box.min.Z)
    cad_max = (box.max.X, box.max.Y, box.max.Z)
    original_location = pin.location

    manifest = meshes.export_meshes(
        [meshes.NamedSolid("pin", pin)], tmp_path, tessellation_tolerance_mm=TOLERANCE_MM
    )

    piece = manifest["pieces"][0]
    assert piece["name"] == "pin"
    assert piece["file_name"] == "pin.glb"
    assert piece["unit"] == "mm"
    assert piece["tessellation_tolerance_mm"] == TOLERANCE_MM
    assert piece["cad_to_view"] == [list(row) for row in meshes.CAD_TO_VIEW_MATRIX]
    assert piece["sha256"] == hashlib.sha256((tmp_path / "pin.glb").read_bytes()).hexdigest()
    assert json.loads((tmp_path / meshes.MANIFEST_NAME).read_text()) == manifest
    assert pin.location == original_location, "the export must not move the caller's solid"

    view_points = _world_points(tmp_path / "pin.glb")
    back = [meshes.view_to_cad(point) for point in view_points]
    mesh_min, mesh_max = _bbox(back)
    for got, want in zip(mesh_min, cad_min, strict=True):
        assert got == pytest.approx(want, abs=TOLERANCE_MM + 1e-6)
    for got, want in zip(mesh_max, cad_max, strict=True):
        assert got == pytest.approx(want, abs=TOLERANCE_MM + 1e-6)


def test_a_witness_of_a_failing_pose_lies_on_the_exported_mesh(tmp_path, capsys):
    scenario = verify.validate_scenario(45.0, -1.2)
    result = verify.evaluate(scenario)
    assert result.requirement_verdict == "violated"
    assert result.witness_points_mm is not None

    realized = bindings.realize(scenario.angle_deg, scenario.offset_mm)
    pin, obstacle = fixture.build_realized(realized)
    meshes.export_meshes(
        [meshes.NamedSolid("pin", pin), meshes.NamedSolid("obstacle", obstacle)],
        tmp_path,
        tessellation_tolerance_mm=TOLERANCE_MM,
        pose={"fixture": "rotating_pin_v1", "angle_deg": 45.0, "offset_mm": -1.2},
    )

    distances = {}
    for name, witness in zip(("pin", "obstacle"), result.witness_points_mm, strict=True):
        point = meshes.cad_to_view(witness)
        distance_m = _distance_to_mesh(point, _world_triangles(tmp_path / f"{name}.glb"))
        assert distance_m <= TOLERANCE_MM * 0.001 + 1e-9
        distances[name] = distance_m
    print(
        "witness distances on the exported meshes: "
        + ", ".join(f"{name} {distance:.3e} m" for name, distance in distances.items())
    )


def test_the_same_input_writes_byte_identical_files(tmp_path):
    pieces = [
        meshes.NamedSolid("pin", fixture.build_pin(45.0)),
        meshes.NamedSolid("obstacle", fixture.build_obstacle(-1.2)),
    ]
    pose = {"fixture": "rotating_pin_v1", "angle_deg": 45.0, "offset_mm": -1.2}
    first = meshes.export_meshes(
        pieces, tmp_path / "first", tessellation_tolerance_mm=TOLERANCE_MM, pose=pose
    )
    second = meshes.export_meshes(
        pieces, tmp_path / "second", tessellation_tolerance_mm=TOLERANCE_MM, pose=pose
    )
    assert first == second
    for name in ("pin.glb", "obstacle.glb", meshes.MANIFEST_NAME):
        one = (tmp_path / "first" / name).read_bytes()
        two = (tmp_path / "second" / name).read_bytes()
        assert hashlib.sha256(one).hexdigest() == hashlib.sha256(two).hexdigest()
        assert one == two


def test_the_export_makes_no_network_call_and_reads_no_environment(tmp_path, monkeypatch):
    pin = fixture.build_pin(45.0)
    out = tmp_path / "out"
    out.mkdir()

    class NoEnvironment:
        def __getitem__(self, key):
            raise AssertionError(f"environment read: {key}")

        def get(self, key, default=None):
            raise AssertionError(f"environment read: {key}")

        def __contains__(self, key):
            raise AssertionError(f"environment read: {key}")

        def __iter__(self):
            raise AssertionError("environment iterated")

        def __len__(self):
            return 0

        def keys(self):
            raise AssertionError("environment keys")

        def items(self):
            raise AssertionError("environment items")

        def values(self):
            raise AssertionError("environment values")

        def copy(self):
            return {}

    def no_network(self, address, *args, **kwargs):
        raise AssertionError(f"network call to {address!r}")

    with monkeypatch.context() as scoped:
        scoped.setattr(os, "environ", NoEnvironment())
        scoped.setattr(socket.socket, "connect", no_network)
        manifest = meshes.export_meshes(
            [meshes.NamedSolid("pin", pin)], out, tessellation_tolerance_mm=TOLERANCE_MM
        )
    assert (out / "pin.glb").is_file()
    assert manifest["pieces"][0]["sha256"]


def test_the_cli_exports_the_pieces_of_a_failing_pose(tmp_path, capsys):
    out = tmp_path / "out"
    code = cli.main(
        [
            "export-meshes",
            "--angle-deg",
            "45",
            "--offset-mm=-1.2",
            "--output",
            str(out),
            "--json",
        ]
    )
    assert code == 0
    document = json.loads(capsys.readouterr().out)
    assert [piece["name"] for piece in document["pieces"]] == ["pin", "obstacle"]
    assert document["pose"] == {
        "fixture": "rotating_pin_v1",
        "angle_deg": 45.0,
        "offset_mm": -1.2,
    }
    assert json.loads((out / meshes.MANIFEST_NAME).read_text()) == document


def test_fixture_export_records_realized_obstacle_radius(tmp_path):
    realized = bindings.realize(45.0, -1.2, bindings.Variation(coating_mm=0.05))
    pin, obstacle = fixture.build_realized(realized)
    manifest = meshes.export_meshes(
        [meshes.NamedSolid("pin", pin), meshes.NamedSolid("obstacle", obstacle)],
        tmp_path,
        pose={"fixture": "rotating_pin_v1", "angle_deg": 45.0, "offset_mm": -1.2},
    )
    assert manifest["obstacle_radius_mm"] == pytest.approx(realized.obstacle_radius_mm)
