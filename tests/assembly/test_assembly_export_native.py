# SPDX-License-Identifier: EUPL-1.2
"""Real exports of a family pose and of a STEP sidecar pose (issue 54).

Each export has to pass the checks the pin export passes in ``tests/test_meshes_native.py``: the
file hashes, one conversion matrix, a mesh whose box converts back to the placed solid, and a
witness point that lies on the written mesh. The meshes are read back by ``assembly_glb``, which
shares no code with the exporter.
"""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

import pytest
from assembly_glb import bbox, distance_to_mesh, world_points, world_triangles

from tolerance_arena import cli as arena_cli
from tolerance_arena import meshes
from tolerance_arena.assembly import cli as acli
from tolerance_arena.assembly import export, families, pose, sidecar, step_import
from tolerance_arena.fixture import location_of

pytestmark = pytest.mark.native

TOLERANCE_MM = 0.01
GLB_PRECISION_MM = 1e-4  # a glTF vertex is a 32-bit float in metres
ROOT = Path(__file__).resolve().parents[2]
SIDECAR = ROOT / "fixtures" / "assembly" / "hinge.assembly.yaml"
MATRIX = [list(row) for row in meshes.CAD_TO_VIEW_MATRIX]


def planted_pose(family_id: str):
    planted = families.planted(family_id)
    return planted, planted.interior_q, planted.adverse_delta_mm


def check_export(assembly, manifest, out: Path, q: float, delta: float) -> None:
    """The manifest checks of the pin export, for every part of ``assembly``."""
    assert json.loads((out / meshes.MANIFEST_NAME).read_text()) == manifest
    assert [piece["name"] for piece in manifest["pieces"]] == list(assembly.parts)
    assert manifest["cad_to_view"] == MATRIX
    for piece in manifest["pieces"]:
        assert piece["file_name"] == f"{piece['name']}.glb"
        assert piece["cad_to_view"] == MATRIX
        data = (out / piece["file_name"]).read_bytes()
        assert piece["sha256"] == hashlib.sha256(data).hexdigest()

    placements = pose.placements(assembly, q, delta)
    for name, solid in assembly.parts.items():
        box = solid.moved(location_of(placements[name])).bounding_box()
        want_min = (box.min.X, box.min.Y, box.min.Z)
        want_max = (box.max.X, box.max.Y, box.max.Z)
        back = [meshes.view_to_cad(p) for p in world_points(out / f"{name}.glb")]
        got_min, got_max = bbox(back)
        for got, want in zip(got_min, want_min, strict=True):
            assert got == pytest.approx(want, abs=TOLERANCE_MM + 1e-6), name
        for got, want in zip(got_max, want_max, strict=True):
            assert got == pytest.approx(want, abs=TOLERANCE_MM + 1e-6), name

    block = manifest["pose"]
    assert block["kind"] == "assembly"
    assert block["joint"]["q"] == q and block["deviation"]["delta_mm"] == delta
    measurement = block["measurement"]
    first, second = block["requirement"]["parts"]
    if measurement["overlap"]:
        assert measurement["distance_mm"] == 0.0
        assert measurement["witness_points_mm"] is None
        return
    witnesses = measurement["witness_points_mm"]
    assert math.dist(witnesses["first"], witnesses["second"]) == pytest.approx(
        measurement["distance_mm"], abs=1e-9
    )
    for part, witness in ((first, witnesses["first"]), (second, witnesses["second"])):
        point = meshes.cad_to_view(tuple(witness))
        distance_m = distance_to_mesh(point, world_triangles(out / f"{part}.glb"))
        assert distance_m <= TOLERANCE_MM * 0.001 + 1e-9, (part, distance_m)


@pytest.mark.parametrize("family_id", list(families.family_ids()))
def test_a_family_pose_exports_and_passes_the_manifest_checks(tmp_path, family_id):
    planted, q, delta = planted_pose(family_id)
    assembly = families.build(family_id, planted.params)
    manifest = export.export_pose(
        assembly, q, delta, tmp_path, tessellation_tolerance_mm=TOLERANCE_MM
    )
    check_export(assembly, manifest, tmp_path, q, delta)
    reference = families.reference_distance(family_id, planted.params, q, delta)
    assert manifest["pose"]["measurement"]["distance_mm"] == pytest.approx(reference, abs=1e-6)
    assert reference < planted.minimum_mm, "the planted pose is the one that violates"
    assert manifest["pose"]["source"] == f"family {family_id} version 1"
    assert manifest["pose"]["requirement"]["minimum_mm"] == planted.minimum_mm


def test_the_flap_mesh_is_turned_by_the_joint_coordinate(tmp_path):
    """The exported flap sits where a hand computation puts its four corners."""
    planted, q, delta = planted_pose("hinged-flap-post")
    assembly = families.build("hinged-flap-post", planted.params)
    export.export_pose(assembly, q, delta, tmp_path, tessellation_tolerance_mm=TOLERANCE_MM)
    length = planted.params["flap_length_mm"]
    half = planted.params["flap_thickness_mm"] / 2.0
    height = planted.params["flap_width_mm"]
    angle = math.radians(q)
    corners = [
        (x * math.cos(angle) - y * math.sin(angle), x * math.sin(angle) + y * math.cos(angle))
        for x in (0.0, length)
        for y in (-half, half)
    ]
    back = [meshes.view_to_cad(p) for p in world_points(tmp_path / "flap.glb")]
    got_min, got_max = bbox(back)
    for axis in (0, 1):
        assert got_min[axis] == pytest.approx(min(c[axis] for c in corners), abs=GLB_PRECISION_MM)
        assert got_max[axis] == pytest.approx(max(c[axis] for c in corners), abs=GLB_PRECISION_MM)
    assert (got_min[2], got_max[2]) == pytest.approx((0.0, height), abs=GLB_PRECISION_MM)


def test_the_post_mesh_carries_the_deviation(tmp_path):
    planted, q, delta = planted_pose("hinged-flap-post")
    assembly = families.build("hinged-flap-post", planted.params)
    export.export_pose(assembly, q, delta, tmp_path, tessellation_tolerance_mm=TOLERANCE_MM)
    back = [meshes.view_to_cad(p) for p in world_points(tmp_path / "post.glb")]
    got_min, got_max = bbox(back)
    centre_x = planted.params["post_x_mm"] + delta
    radius = planted.params["post_radius_mm"]
    assert (got_min[0] + got_max[0]) / 2.0 == pytest.approx(centre_x, abs=TOLERANCE_MM)
    assert (got_max[0] - got_min[0]) / 2.0 == pytest.approx(radius, abs=TOLERANCE_MM)


@pytest.mark.parametrize(("q", "delta"), [(30.0, -0.5), (0.0, 0.0), (90.0, 0.5)])
def test_a_step_sidecar_pose_exports_and_passes_the_manifest_checks(tmp_path, q, delta):
    assembly = sidecar.load_assembly(SIDECAR)
    manifest = export.export_pose(
        assembly, q, delta, tmp_path, tessellation_tolerance_mm=TOLERANCE_MM
    )
    check_export(assembly, manifest, tmp_path, q, delta)
    assert [piece["name"] for piece in manifest["pieces"]] == ["pin", "block"]
    assert manifest["pose"]["assembly_id"] == "hinge.assembly"
    assert manifest["pose"]["source"].startswith("sidecar hinge.assembly.yaml sha256 ")


def test_an_overlapping_pose_exports_its_meshes_and_no_gap_marker(tmp_path):
    planted = families.planted("sliding-block-post")
    params = {**planted.params, "post_y_mm": 3.0}
    assembly = families.build("sliding-block-post", params)
    manifest = export.export_pose(assembly, 60.0, 0.0, tmp_path)
    check_export(assembly, manifest, tmp_path, 60.0, 0.0)
    assert manifest["pose"]["measurement"]["overlap"] is True


def test_the_same_pose_writes_byte_identical_files(tmp_path):
    planted, q, delta = planted_pose("lever-stop")
    assembly = families.build("lever-stop", planted.params)
    first = export.export_pose(assembly, q, delta, tmp_path / "first")
    second = export.export_pose(assembly, q, delta, tmp_path / "second")
    assert first == second
    for name in ("lever.glb", "stop.glb", meshes.MANIFEST_NAME):
        one = (tmp_path / "first" / name).read_bytes()
        two = (tmp_path / "second" / name).read_bytes()
        assert one == two


def test_a_pose_outside_the_range_writes_no_file(tmp_path):
    planted = families.planted("hinged-flap-post")
    assembly = families.build("hinged-flap-post", planted.params)
    with pytest.raises(pose.PoseError):
        export.export_pose(assembly, 91.0, 0.0, tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_the_command_exports_a_family_pose_through_the_arena_command(tmp_path, capsys):
    out = tmp_path / "out"
    code = arena_cli.main(
        [
            "assembly",
            "export-meshes",
            "--family",
            "hinged-flap-post",
            "--q",
            "45",
            "--delta-mm=-1.2",
            "--output",
            str(out),
            "--json",
        ]
    )
    document = json.loads(capsys.readouterr().out)
    assert code == 0
    assert [piece["name"] for piece in document["pieces"]] == ["flap", "post"]
    assert document["pose"]["joint"]["q"] == 45.0
    assert document["pose"]["deviation"]["delta_mm"] == -1.2
    assert json.loads((out / meshes.MANIFEST_NAME).read_text()) == document
    reference = families.reference_distance(
        "hinged-flap-post", families.planted("hinged-flap-post").params, 45.0, -1.2
    )
    assert document["pose"]["measurement"]["distance_mm"] == pytest.approx(reference, abs=1e-6)


def test_a_parameter_given_to_the_command_changes_the_exported_family(tmp_path, capsys):
    out = tmp_path / "out"
    argv = ["export-meshes", "--family", "hinged-flap-post", "--q", "45", "--delta-mm", "0"]
    code = acli.main([*argv, "--param", "flap_length_mm=30", "--output", str(out), "--json"])
    document = json.loads(capsys.readouterr().out)
    params = {**families.planted("hinged-flap-post").params, "flap_length_mm": 30.0}
    assert code == 0
    assert document["pose"]["measurement"]["distance_mm"] == pytest.approx(
        families.reference_distance("hinged-flap-post", params, 45.0, 0.0), abs=1e-6
    )


def test_the_command_exports_a_sidecar_pose(tmp_path, capsys):
    out = tmp_path / "out"
    code = acli.main(
        ["export-meshes", "--sidecar", str(SIDECAR), "--q", "30", "--delta-mm", "0"]
        + ["--output", str(out)]
    )
    text = capsys.readouterr().out
    assert code == 0
    assert "assembly: hinge.assembly" in text and "measured_gap_mm: " in text
    assert (out / "pin.glb").is_file() and (out / "block.glb").is_file()


def test_the_command_refuses_a_pose_outside_the_range_and_writes_nothing(tmp_path, capsys):
    out = tmp_path / "out"
    argv = ["export-meshes", "--family", "lever-stop", "--q", "400", "--delta-mm", "0"]
    code = acli.main([*argv, "--output", str(out)])
    err = capsys.readouterr().err
    assert code == 2 and err.startswith("refused: ") and "q 400" in err
    assert not out.exists()


def test_a_solid_read_from_a_step_file_exports_a_mesh(tmp_path):
    """A solid from STEP hangs under its file's compound; the writer must still mesh it."""
    content = step_import.read_step(ROOT / "fixtures" / "assembly" / "pin.step")
    (solid,) = content.solids
    assert solid.parent is not None, "the premise: a STEP solid has a parent"
    meshes.export_meshes(
        [meshes.NamedSolid("pin", solid)], tmp_path, tessellation_tolerance_mm=TOLERANCE_MM
    )
    back = [meshes.view_to_cad(p) for p in world_points(tmp_path / "pin.glb")]
    assert back, "the exported file holds no vertex"
    got_min, got_max = bbox(back)
    for got, want in zip(got_min, (27.0, -3.0, -10.0), strict=True):
        assert got == pytest.approx(want, abs=TOLERANCE_MM + GLB_PRECISION_MM)
    for got, want in zip(got_max, (33.0, 3.0, 10.0), strict=True):
        assert got == pytest.approx(want, abs=TOLERANCE_MM + GLB_PRECISION_MM)
    assert solid.parent is not None, "the export must not detach the caller's solid"
