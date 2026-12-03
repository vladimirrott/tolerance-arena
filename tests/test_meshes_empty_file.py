# SPDX-License-Identifier: EUPL-1.2
"""The export refuses a glTF file that holds no mesh (issue 54).

The OCCT glTF writer returns success and writes a valid container with no mesh for a shape it
cannot place in its document (a root shape that has a parent, for one). The viewer would show an
empty scene for that piece, so the exporter reads the file back and counts a vertex.
"""

from __future__ import annotations

import json
import struct
from pathlib import Path
from types import SimpleNamespace

import pytest
from build123d import Location

from tolerance_arena import meshes

JSON_CHUNK = 0x4E4F534A
BIN_CHUNK = 0x004E4942


def glb(document: dict, binary: bytes = b"\x00" * 36) -> bytes:
    """A binary glTF with a JSON chunk and a binary chunk, padded to four bytes."""
    text = json.dumps(document).encode()
    text += b" " * (-len(text) % 4)
    binary += b"\x00" * (-len(binary) % 4)
    chunks = struct.pack("<II", len(text), JSON_CHUNK) + text
    chunks += struct.pack("<II", len(binary), BIN_CHUNK) + binary
    return b"glTF" + struct.pack("<II", 2, 12 + len(chunks)) + chunks


def mesh_document(count: int = 3, attribute: str = "POSITION", index: int = 0) -> dict:
    return {
        "asset": {"version": "2.0"},
        "meshes": [{"primitives": [{"attributes": {attribute: index}}]}],
        "accessors": [{"bufferView": 0, "componentType": 5126, "count": count, "type": "VEC3"}],
    }


class Piece:
    def __init__(self) -> None:
        self.location = Location()

    def __bool__(self) -> bool:
        return True

    def bounding_box(self) -> object:
        low = SimpleNamespace(X=0.0, Y=0.0, Z=0.0)
        high = SimpleNamespace(X=1.0, Y=1.0, Z=1.0)
        return SimpleNamespace(min=low, max=high)

    def located(self, location: Location) -> Piece:
        self.location = location
        return self


def export_with(tmp_path: Path, monkeypatch, payload: bytes):
    def write(to_export, file_path, **kwargs):
        Path(file_path).write_bytes(payload)
        return True

    monkeypatch.setattr(meshes, "export_gltf", write)
    return meshes.export_meshes([meshes.NamedSolid("part", Piece())], tmp_path)


def test_a_glb_with_a_vertex_is_accepted(tmp_path, monkeypatch):
    manifest = export_with(tmp_path, monkeypatch, glb(mesh_document()))
    assert manifest["pieces"][0]["name"] == "part"


@pytest.mark.parametrize(
    ("document", "why"),
    [
        ({"asset": {"version": "2.0"}}, "no meshes key"),
        ({"asset": {"version": "2.0"}, "meshes": []}, "no mesh"),
        ({"meshes": [{"primitives": []}], "accessors": []}, "a mesh with no primitive"),
        (mesh_document(count=0), "a position accessor with no vertex"),
        (mesh_document(attribute="NORMAL"), "a primitive with no position"),
        ({**mesh_document(), "accessors": []}, "a position index past the accessors"),
        (mesh_document(index=-1), "a negative position index"),
        ({**mesh_document(), "accessors": 5}, "accessors that are not a list"),
    ],
    ids=[
        "no-key",
        "empty-list",
        "no-primitive",
        "zero-count",
        "no-position",
        "dangling-index",
        "negative-index",
        "accessors-not-a-list",
    ],
)
def test_a_glb_without_a_vertex_is_an_export_failure(tmp_path, monkeypatch, document, why):
    with pytest.raises(meshes.MeshExportError) as raised:
        export_with(tmp_path, monkeypatch, glb(document))
    assert raised.value.reason_code == "export_failed", why
    assert "no mesh" in raised.value.detail
    assert "part" in raised.value.detail


def chunk(kind: int, body: bytes) -> bytes:
    return (
        b"glTF" + struct.pack("<II", 2, 20 + len(body)) + struct.pack("<II", len(body), kind) + body
    )


@pytest.mark.parametrize(
    "payload",
    [
        b"glTF",
        b"glTF" + b"\x00" * 8,
        chunk(BIN_CHUNK, json.dumps(mesh_document()).encode()),
        chunk(JSON_CHUNK, b"nope"),
        chunk(JSON_CHUNK, b"[]"),
        chunk(JSON_CHUNK, b'{"meshes": [5], "accessors": []}'),
    ],
    ids=[
        "bare-magic",
        "short-header",
        "mesh-json-in-a-binary-chunk",
        "json-not-parsable",
        "json-is-a-list",
        "mesh-is-a-number",
    ],
)
def test_a_glb_whose_json_chunk_cannot_be_read_is_an_export_failure(tmp_path, monkeypatch, payload):
    with pytest.raises(meshes.MeshExportError) as raised:
        export_with(tmp_path, monkeypatch, payload)
    assert raised.value.reason_code == "export_failed"
    assert "no mesh" in raised.value.detail
