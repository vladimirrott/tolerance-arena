# SPDX-License-Identifier: EUPL-1.2
"""Read a binary glTF back, so a test can check what the exporter wrote.

``world_points`` and ``world_triangles`` give vertices in glTF world coordinates (metres, +Y up)
with each node's translation and rotation applied. ``distance_to_mesh`` is the exact distance from
a point to the triangles. The file is parsed here and never through the exporter that wrote it.
"""

from __future__ import annotations

import json
import math
import struct
from pathlib import Path


def glb_chunks(path: Path) -> tuple[dict, bytes]:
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


def read_accessor(document: dict, binary: bytes, index: int) -> list[tuple[float, ...]]:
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


def rotation_matrix(quaternion: list[float]) -> list[list[float]]:
    x, y, z, w = quaternion
    return [
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
    ]


def world_points(path: Path) -> list[tuple[float, float, float]]:
    """Every POSITION of ``path`` in glTF world coordinates, one node per file."""
    document, binary = glb_chunks(path)
    points: list[tuple[float, float, float]] = []
    for node in document["nodes"]:
        if "mesh" not in node:
            continue
        rotation = rotation_matrix(node.get("rotation", [0.0, 0.0, 0.0, 1.0]))
        tx, ty, tz = node.get("translation", [0.0, 0.0, 0.0])
        for primitive in document["meshes"][node["mesh"]]["primitives"]:
            for x, y, z in read_accessor(document, binary, primitive["attributes"]["POSITION"]):
                points.append(
                    (
                        rotation[0][0] * x + rotation[0][1] * y + rotation[0][2] * z + tx,
                        rotation[1][0] * x + rotation[1][1] * y + rotation[1][2] * z + ty,
                        rotation[2][0] * x + rotation[2][1] * y + rotation[2][2] * z + tz,
                    )
                )
    return points


def world_triangles(path: Path) -> list[tuple[tuple, tuple, tuple]]:
    document, binary = glb_chunks(path)
    triangles: list[tuple[tuple, tuple, tuple]] = []
    for node in document["nodes"]:
        if "mesh" not in node:
            continue
        rotation = rotation_matrix(node.get("rotation", [0.0, 0.0, 0.0, 1.0]))
        tx, ty, tz = node.get("translation", [0.0, 0.0, 0.0])
        for primitive in document["meshes"][node["mesh"]]["primitives"]:
            positions = read_accessor(document, binary, primitive["attributes"]["POSITION"])
            world = [
                (
                    rotation[0][0] * x + rotation[0][1] * y + rotation[0][2] * z + tx,
                    rotation[1][0] * x + rotation[1][1] * y + rotation[1][2] * z + ty,
                    rotation[2][0] * x + rotation[2][1] * y + rotation[2][2] * z + tz,
                )
                for x, y, z in positions
            ]
            indices = (
                [int(v[0]) for v in read_accessor(document, binary, primitive["indices"])]
                if "indices" in primitive
                else list(range(len(world)))
            )
            triangles.extend(
                (world[indices[i]], world[indices[i + 1]], world[indices[i + 2]])
                for i in range(0, len(indices), 3)
            )
    return triangles


def sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def add(a, b):
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def scale(factor, a):
    return (factor * a[0], factor * a[1], factor * a[2])


def closest_on_triangle(p, a, b, c):
    """The closest point of triangle ``abc`` to ``p`` (Ericson, real-time collision detection)."""
    ab, ac, ap = sub(b, a), sub(c, a), sub(p, a)
    d1, d2 = dot(ab, ap), dot(ac, ap)
    if d1 <= 0.0 and d2 <= 0.0:
        return a
    bp = sub(p, b)
    d3, d4 = dot(ab, bp), dot(ac, bp)
    if d3 >= 0.0 and d4 <= d3:
        return b
    vc = d1 * d4 - d3 * d2
    if vc <= 0.0 and d1 >= 0.0 and d3 <= 0.0:
        return add(a, scale(d1 / (d1 - d3), ab))
    cp = sub(p, c)
    d5, d6 = dot(ab, cp), dot(ac, cp)
    if d6 >= 0.0 and d5 <= d6:
        return c
    vb = d5 * d2 - d1 * d6
    if vb <= 0.0 and d2 >= 0.0 and d6 <= 0.0:
        return add(a, scale(d2 / (d2 - d6), ac))
    va = d3 * d6 - d5 * d4
    if va <= 0.0 and d4 - d3 >= 0.0 and d5 - d6 >= 0.0:
        return add(b, scale((d4 - d3) / ((d4 - d3) + (d5 - d6)), sub(c, b)))
    denominator = 1.0 / (va + vb + vc)
    return add(a, add(scale(vb * denominator, ab), scale(vc * denominator, ac)))


def distance_to_mesh(point, triangles) -> float:
    return min(math.dist(point, closest_on_triangle(point, a, b, c)) for a, b, c in triangles)


def bbox(points) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    return (
        tuple(min(p[axis] for p in points) for axis in range(3)),
        tuple(max(p[axis] for p in points) for axis in range(3)),
    )
