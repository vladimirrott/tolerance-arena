# SPDX-License-Identifier: EUPL-1.2
"""The CAD-to-view conversion and the export guards that need no kernel (issue 46).

The native half of the contract (real glTF files, the witness point on the mesh, byte-identical
exports) lives in ``tests/test_meshes_native.py``.
"""

from __future__ import annotations

import math
from pathlib import Path
from types import SimpleNamespace

import pytest
from build123d import Location

from tolerance_arena import cli, meshes


class _Empty:
    """A named piece with no geometry."""

    def __bool__(self) -> bool:
        return False


class _NonFinite:
    """A present piece whose bounding box carries a NaN."""

    def __bool__(self) -> bool:
        return True

    def bounding_box(self) -> object:
        low = SimpleNamespace(X=0.0, Y=0.0, Z=0.0)
        high = SimpleNamespace(X=1.0, Y=math.nan, Z=1.0)
        return SimpleNamespace(min=low, max=high)


class _Unbounded:
    """A present piece whose bounding box raises, so no finite bound is available."""

    def __bool__(self) -> bool:
        return True

    def bounding_box(self) -> object:
        raise RuntimeError("no bounds")


class _Exportable:
    """A finite fake solid that a monkeypatched writer can accept."""

    def __init__(self) -> None:
        self.location = Location()

    def __bool__(self) -> bool:
        return True

    def bounding_box(self) -> object:
        low = SimpleNamespace(X=0.0, Y=0.0, Z=0.0)
        high = SimpleNamespace(X=1.0, Y=1.0, Z=1.0)
        return SimpleNamespace(min=low, max=high)

    def located(self, location: Location) -> _Exportable:
        self.location = location
        return self


def test_the_conversion_is_one_matrix_from_mm_z_up_to_m_y_up():
    matrix = meshes.CAD_TO_VIEW_MATRIX
    assert len(matrix) == 4
    assert all(len(row) == 4 for row in matrix)
    # The three axes are tested together: scale, the +Y-up rotation and the handedness.
    assert meshes.cad_to_view((10.0, 20.0, 30.0)) == pytest.approx((0.01, 0.03, -0.02))
    assert meshes.cad_to_view((1.0, 0.0, 0.0)) == pytest.approx((0.001, 0.0, 0.0))
    assert meshes.cad_to_view((0.0, 1.0, 0.0)) == pytest.approx((0.0, 0.0, -0.001))
    assert meshes.cad_to_view((0.0, 0.0, 1.0)) == pytest.approx((0.0, 0.001, 0.0))
    # The manifest matrix is the one the exporter applies, and it round-trips.
    point = (12.5, -7.25, 3.0)
    assert meshes.view_to_cad(meshes.cad_to_view(point)) == pytest.approx(point)


def test_the_export_refuses_a_missing_solid_before_it_writes(tmp_path):
    with pytest.raises(meshes.MeshExportError) as raised:
        meshes.export_meshes([meshes.NamedSolid("pin", None)], tmp_path)
    assert raised.value.reason_code == "missing_solid"
    assert list(tmp_path.iterdir()) == []


def test_the_export_refuses_an_empty_solid_before_it_writes(tmp_path):
    with pytest.raises(meshes.MeshExportError) as raised:
        meshes.export_meshes([meshes.NamedSolid("pin", _Empty())], tmp_path)
    assert raised.value.reason_code == "empty_solid"
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("solid", [_NonFinite(), _Unbounded()], ids=["nan_bound", "no_bounds"])
def test_the_export_refuses_a_solid_without_a_finite_bounding_box(tmp_path, solid):
    with pytest.raises(meshes.MeshExportError) as raised:
        meshes.export_meshes([meshes.NamedSolid("pin", solid)], tmp_path)
    assert raised.value.reason_code == "non_finite_solid"
    assert list(tmp_path.iterdir()) == []


def test_the_export_refuses_an_unsafe_piece_name(tmp_path):
    with pytest.raises(meshes.MeshExportError) as raised:
        meshes.export_meshes([meshes.NamedSolid("../escape", _Empty())], tmp_path)
    assert raised.value.reason_code == "invalid_name"
    assert list(tmp_path.iterdir()) == []


def test_the_export_refuses_duplicate_piece_names(tmp_path):
    pieces = [meshes.NamedSolid("pin", None), meshes.NamedSolid("pin", None)]
    with pytest.raises(meshes.MeshExportError) as raised:
        meshes.export_meshes(pieces, tmp_path)
    assert raised.value.reason_code == "duplicate_piece_name"
    assert list(tmp_path.iterdir()) == []


def test_the_export_refuses_an_empty_piece_list(tmp_path):
    with pytest.raises(meshes.MeshExportError) as raised:
        meshes.export_meshes([], tmp_path)
    assert raised.value.reason_code == "no_pieces"
    assert list(tmp_path.iterdir()) == []


def test_the_export_refuses_a_piece_that_is_not_a_named_solid(tmp_path):
    with pytest.raises(meshes.MeshExportError) as raised:
        meshes.export_meshes([("pin", _Exportable())], tmp_path)  # type: ignore[list-item]
    assert raised.value.reason_code == "invalid_piece"
    assert list(tmp_path.iterdir()) == []


def test_the_export_refuses_a_non_iterable_piece_list(tmp_path):
    with pytest.raises(meshes.MeshExportError) as raised:
        meshes.export_meshes(None, tmp_path)  # type: ignore[arg-type]
    assert raised.value.reason_code == "no_pieces"
    assert list(tmp_path.iterdir()) == []


def test_the_export_refuses_an_output_path_that_is_a_file(tmp_path):
    target = tmp_path / "out"
    target.write_text("not a directory", encoding="utf-8")
    with pytest.raises(meshes.MeshExportError) as raised:
        meshes.export_meshes([meshes.NamedSolid("pin", _Exportable())], target)
    assert raised.value.reason_code == "invalid_output"


def test_a_writer_that_raises_is_an_export_failure(tmp_path, monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("writer exploded")

    monkeypatch.setattr(meshes, "export_gltf", boom)
    with pytest.raises(meshes.MeshExportError) as raised:
        meshes.export_meshes([meshes.NamedSolid("pin", _Exportable())], tmp_path)
    assert raised.value.reason_code == "export_failed"
    assert "writer exploded" in raised.value.detail


def test_a_writer_that_reports_failure_is_an_export_failure(tmp_path, monkeypatch):
    def refuse(to_export, file_path, **kwargs):
        Path(file_path).write_bytes(b"glTF" + b"\x00" * 32)
        return False

    monkeypatch.setattr(meshes, "export_gltf", refuse)
    with pytest.raises(meshes.MeshExportError) as raised:
        meshes.export_meshes([meshes.NamedSolid("pin", _Exportable())], tmp_path)
    assert raised.value.reason_code == "export_failed"
    assert "reported failure" in raised.value.detail


def test_a_writer_that_writes_nothing_is_an_export_failure(tmp_path, monkeypatch):
    def empty(to_export, file_path, **kwargs):
        return True

    monkeypatch.setattr(meshes, "export_gltf", empty)
    with pytest.raises(meshes.MeshExportError) as raised:
        meshes.export_meshes([meshes.NamedSolid("pin", _Exportable())], tmp_path)
    assert raised.value.reason_code == "export_failed"


def test_a_writer_that_writes_a_non_gltf_file_is_an_export_failure(tmp_path, monkeypatch):
    def wrong(to_export, file_path, **kwargs):
        Path(file_path).write_bytes(b"not a glTF")
        return True

    monkeypatch.setattr(meshes, "export_gltf", wrong)
    with pytest.raises(meshes.MeshExportError) as raised:
        meshes.export_meshes([meshes.NamedSolid("pin", _Exportable())], tmp_path)
    assert raised.value.reason_code == "export_failed"
    assert "not a binary glTF" in raised.value.detail


@pytest.mark.parametrize("bad", [0.0, -0.01, math.nan, math.inf, True, "0.01"])
def test_the_tessellation_tolerance_must_be_a_positive_finite_number(tmp_path, bad):
    with pytest.raises(meshes.MeshExportError) as raised:
        meshes.export_meshes([], tmp_path, tessellation_tolerance_mm=bad)
    assert raised.value.reason_code == "invalid_tessellation"
    assert list(tmp_path.iterdir()) == []


def test_the_cli_refuses_an_out_of_domain_export_pose(tmp_path, capsys):
    code = cli.main(
        [
            "export-meshes",
            "--angle-deg",
            "120",
            "--offset-mm",
            "0",
            "--output",
            str(tmp_path / "out"),
        ]
    )
    assert code == 2
    assert "invalid input" in capsys.readouterr().err
