# SPDX-License-Identifier: EUPL-1.2
"""Export of an assembly pose to glTF meshes and one manifest (issue 54), without the kernel.

The solids here are stand-ins that record where they were moved, the measurement is injected and
the mesh writer is replaced by a recorder. The real kernel, the real writer and the witness points
on the written meshes are checked in ``test_assembly_export_native.py``.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest
from assembly_world import FakeReader, good_document, named_solids, write_world

from tolerance_arena import meshes
from tolerance_arena.assembly import cli as acli
from tolerance_arena.assembly import export, families, pose
from tolerance_arena.assembly import types as t
from tolerance_arena.assembly.measure import PoseMeasurement
from tolerance_arena.kernel_types import NativeQueryError


class Solid:
    """A stand-in part that remembers the location it was moved by."""

    def __init__(self, name: str, placed: object = None) -> None:
        self.name = name
        self.placed = placed

    def moved(self, location: object) -> Solid:
        return Solid(self.name, location)


def assembly(
    *, kind: str = "revolute", parts: dict[str, object] | None = None, minimum: float = 1.5
) -> t.Assembly:
    solids = parts if parts is not None else {n: Solid(n) for n in ("fixed", "moving", "cover")}
    return t.Assembly(
        id="demo",
        parts=solids,
        joint=t.JointSpec(
            id="hinge",
            kind=kind,
            fixed_part="fixed",
            moving_part="moving",
            axis=(0.0, 0.0, 1.0) if kind == "revolute" else (1.0, 0.0, 0.0),
            origin_mm=(0.0, 0.0, 0.0),
            range=(0.0, 90.0),
        ),
        deviation=t.DeviationSpec(
            id="shift", part="fixed", direction=(0.0, 1.0, 0.0), range_mm=(-1.0, 1.0)
        ),
        requirement=t.RequirementSpec(
            id="gap", type="minimum_clearance", parts=("moving", "fixed"), minimum_mm=minimum
        ),
        source="family demo version 1",
    )


def measured(q: float, delta: float, distance: float = 2.5, overlap: bool = False):
    return PoseMeasurement(
        parts=("moving", "fixed"),
        q=float(q),
        delta_mm=float(delta),
        distance_mm=0.0 if overlap else distance,
        point_on_first_mm=(1.0, 2.0, 3.0),
        point_on_second_mm=(4.0, 5.0, 6.0),
        overlap=overlap,
    )


class Recorder:
    """Stands in for ``meshes.export_meshes`` and keeps what it was given."""

    def __init__(self) -> None:
        self.calls: list[dict] = []

    def __call__(self, pieces, output_dir, *, tessellation_tolerance_mm, pose):
        pieces = list(pieces)
        self.calls.append(
            {
                "pieces": pieces,
                "output_dir": output_dir,
                "tolerance": tessellation_tolerance_mm,
                "pose": pose,
            }
        )
        return {"pieces": [{"name": piece.name} for piece in pieces], "pose": dict(pose)}


@pytest.fixture
def recorder(monkeypatch):
    fake = Recorder()
    monkeypatch.setattr(meshes, "export_meshes", fake)
    return fake


def run_export(tmp_path, built=None, q=30.0, delta=0.5, measure=None, **options):
    calls: list[tuple] = []

    def default_measure(candidate, q_value, delta_value):
        calls.append((candidate, q_value, delta_value))
        return measured(q_value, delta_value)

    manifest = export.export_pose(
        built or assembly(),
        q,
        delta,
        tmp_path / "out",
        measure_fn=measure or default_measure,
        **options,
    )
    return manifest, calls


def test_every_part_is_exported_once_in_assembly_order_at_its_placed_pose(tmp_path, recorder):
    run_export(tmp_path)
    (call,) = recorder.calls
    assert [piece.name for piece in call["pieces"]] == ["fixed", "moving", "cover"]
    fixed, moving, cover = (piece.solid for piece in call["pieces"])
    assert tuple(fixed.placed.position) == pytest.approx((0.0, 0.5, 0.0), abs=1e-12)
    assert tuple(moving.placed.position) == pytest.approx((0.0, 0.0, 0.0), abs=1e-12)
    assert moving.placed.orientation.Z == pytest.approx(30.0, abs=1e-9)
    assert tuple(cover.placed.position) == pytest.approx((0.0, 0.0, 0.0), abs=1e-12)
    assert cover.placed.orientation.Z == pytest.approx(0.0, abs=1e-12)
    assert call["output_dir"] == tmp_path / "out"


def test_a_prismatic_joint_slides_the_moving_part_along_its_axis(tmp_path, recorder):
    run_export(tmp_path, built=assembly(kind="prismatic"), q=12.0, delta=0.0)
    moving = next(p.solid for p in recorder.calls[0]["pieces"] if p.name == "moving")
    assert tuple(moving.placed.position) == pytest.approx((12.0, 0.0, 0.0), abs=1e-12)


def test_the_pose_block_names_the_joint_the_deviation_the_requirement_and_the_gap(
    tmp_path, recorder
):
    run_export(tmp_path)
    block = recorder.calls[0]["pose"]
    assert block == {
        "kind": "assembly",
        "assembly_id": "demo",
        "source": "family demo version 1",
        "joint": {
            "id": "hinge",
            "type": "revolute",
            "q": 30.0,
            "unit": "deg",
            "range": [0.0, 90.0],
            "fixed_part": "fixed",
            "moving_part": "moving",
            "axis": [0.0, 0.0, 1.0],
            "origin_mm": [0.0, 0.0, 0.0],
        },
        "deviation": {
            "id": "shift",
            "part": "fixed",
            "delta_mm": 0.5,
            "range_mm": [-1.0, 1.0],
            "direction": [0.0, 1.0, 0.0],
        },
        "requirement": {
            "id": "gap",
            "type": "minimum_clearance",
            "parts": ["moving", "fixed"],
            "minimum_mm": 1.5,
        },
        "measurement": {
            "distance_mm": 2.5,
            "overlap": False,
            "witness_points_mm": {"first": [1.0, 2.0, 3.0], "second": [4.0, 5.0, 6.0]},
        },
    }
    json.dumps(block, allow_nan=False)


def test_a_prismatic_joint_reports_its_coordinate_in_millimetres(tmp_path, recorder):
    run_export(tmp_path, built=assembly(kind="prismatic"), q=12.0, delta=0.0)
    joint = recorder.calls[0]["pose"]["joint"]
    assert (joint["type"], joint["unit"], joint["q"]) == ("prismatic", "mm", 12.0)


def test_the_pose_is_measured_once_at_the_pose_that_is_exported(tmp_path, recorder):
    built = assembly()
    _, calls = run_export(tmp_path, built=built, q=30, delta=1)
    assert calls == [(built, 30, 1)]
    block = recorder.calls[0]["pose"]
    assert block["joint"]["q"] == 30.0 and type(block["joint"]["q"]) is float
    assert block["deviation"]["delta_mm"] == 1.0 and type(block["deviation"]["delta_mm"]) is float


def test_an_overlap_has_no_witness_points(tmp_path, recorder):
    run_export(
        tmp_path,
        measure=lambda built, q, delta: measured(q, delta, overlap=True),
    )
    measurement = recorder.calls[0]["pose"]["measurement"]
    assert measurement == {"distance_mm": 0.0, "overlap": True, "witness_points_mm": None}


def test_the_tessellation_tolerance_reaches_the_mesh_writer(tmp_path, recorder):
    run_export(tmp_path)
    assert recorder.calls[0]["tolerance"] == meshes.DEFAULT_TESSELLATION_TOLERANCE_MM
    run_export(tmp_path, tessellation_tolerance_mm=0.05)
    assert recorder.calls[1]["tolerance"] == 0.05


def test_the_manifest_that_the_writer_returns_is_returned(tmp_path, recorder):
    manifest, _ = run_export(tmp_path)
    assert [piece["name"] for piece in manifest["pieces"]] == ["fixed", "moving", "cover"]
    assert manifest["pose"]["kind"] == "assembly"


@pytest.mark.parametrize("q", [-0.1, 90.5, math.nan, math.inf, True, "30"])
def test_a_joint_coordinate_outside_its_range_is_refused_before_any_measurement(
    tmp_path, recorder, q
):
    with pytest.raises(pose.PoseError):
        run_export(tmp_path, q=q)
    assert recorder.calls == []
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize("delta", [-1.5, 1.01, math.nan, None])
def test_a_deviation_outside_its_range_is_refused_before_any_measurement(tmp_path, recorder, delta):
    with pytest.raises(pose.PoseError):
        run_export(tmp_path, delta=delta)
    assert recorder.calls == []


def test_a_range_edge_is_exported(tmp_path, recorder):
    run_export(tmp_path, q=90.0, delta=-1.0)
    run_export(tmp_path, q=0.0, delta=1.0)
    assert len(recorder.calls) == 2


def test_a_failed_measurement_writes_nothing_and_is_not_swallowed(tmp_path, recorder):
    def failing(built, q, delta):
        raise NativeQueryError("worker_timeout", "no reply within 10 s")

    with pytest.raises(NativeQueryError) as raised:
        run_export(tmp_path, measure=failing)
    assert raised.value.reason_code == "worker_timeout"
    assert recorder.calls == []
    assert not (tmp_path / "out").exists()


def test_a_part_that_is_not_a_cad_shape_is_refused_by_name(tmp_path, recorder):
    parts = {"fixed": Solid("fixed"), "moving": Solid("moving"), "cover": "a string"}
    with pytest.raises(export.ExportError, match="cover"):
        run_export(tmp_path, built=assembly(parts=parts))
    assert recorder.calls == []


def test_a_part_id_with_two_dots_is_refused_because_the_viewer_refuses_its_file_name(
    tmp_path, recorder
):
    parts = {"fixed": Solid("fixed"), "moving": Solid("moving"), "a..b": Solid("a..b")}
    with pytest.raises(export.ExportError, match=r"a\.\.b"):
        run_export(tmp_path, built=assembly(parts=parts))
    assert recorder.calls == []


def test_a_single_dot_in_a_part_id_is_exported(tmp_path, recorder):
    parts = {"fixed": Solid("fixed"), "moving": Solid("moving"), "a.b": Solid("a.b")}
    run_export(tmp_path, built=assembly(parts=parts))
    assert [piece.name for piece in recorder.calls[0]["pieces"]] == ["fixed", "moving", "a.b"]


def test_an_object_that_is_not_an_assembly_is_refused(tmp_path, recorder):
    with pytest.raises(pose.PoseError):
        export.export_pose("demo", 0.0, 0.0, tmp_path / "out", measure_fn=measured)
    assert recorder.calls == []


# --- arena assembly export-meshes ---------------------------------------------------------------


def cli(argv, capsys, **seams):
    code = acli.main(argv, **seams)
    out, err = capsys.readouterr()
    return code, out, err


@pytest.mark.parametrize(
    ("argv", "needle"),
    [
        (["--q", "30", "--delta-mm", "0", "--output", "o"], "--sidecar"),
        (
            ["--sidecar", "a.yaml", "--family", "lever-stop", "--q", "30", "--delta-mm", "0"]
            + ["--output", "o"],
            "not allowed with",
        ),
        (["--family", "lever-stop", "--delta-mm", "0", "--output", "o"], "--q"),
        (["--family", "lever-stop", "--q", "30", "--output", "o"], "--delta-mm"),
        (["--family", "lever-stop", "--q", "30", "--delta-mm", "0"], "--output"),
        (["--family", "lever-stop", "--q", "thirty", "--delta-mm", "0", "--output", "o"], "plain"),
        (["--family", "lever-stop", "--q", "nan", "--delta-mm", "0", "--output", "o"], "plain"),
        (["--family", "lever-stop", "--q", "4_5", "--delta-mm", "0", "--output", "o"], "plain"),
        (["--family", "lever-stop", "--q", "1", "--delta-mm", "inf", "--output", "o"], "plain"),
        (
            ["--family", "lever-stop", "--q", "1", "--delta-mm", "0", "--output", "o"]
            + ["--tessellation-mm", "1e"],
            "plain",
        ),
    ],
    ids=[
        "no-source",
        "two-sources",
        "no-q",
        "no-delta",
        "no-output",
        "q-text",
        "q-nan",
        "q-underscore",
        "delta-inf",
        "tessellation-text",
    ],
)
def test_the_command_needs_one_source_a_pose_and_an_output(
    capsys, tmp_path, monkeypatch, argv, needle
):
    monkeypatch.chdir(tmp_path)
    code, out, err = cli(["export-meshes", *argv], capsys)
    assert code == 2 and out == ""
    assert needle in err
    assert not (tmp_path / "o").exists()


def test_a_negative_deviation_can_follow_the_option_with_a_space_or_an_equals_sign(
    capsys, tmp_path
):
    for form in (["--delta-mm=-0.5"], ["--delta-mm", "-0.5"]):
        argv = ["export-meshes", "--family", "nonesuch", "--q", "1", *form, "--output", "o"]
        code, out, err = cli(argv, capsys)
        assert code == 2 and "unknown family" in err


def test_an_unknown_family_is_refused_naming_the_known_ones(capsys, tmp_path):
    argv = ["export-meshes", "--family", "nonesuch", "--q", "1", "--delta-mm", "0"]
    code, out, err = cli([*argv, "--output", str(tmp_path / "o")], capsys)
    assert code == 2 and out == ""
    assert err.startswith("refused: ") and "unknown family 'nonesuch'" in err
    assert "hinged-flap-post" in err
    assert not (tmp_path / "o").exists()


@pytest.mark.parametrize(
    ("param", "needle"),
    [
        ("flap_length_mm", "NAME=VALUE"),
        ("flap_length_mm=abc", "not a plain decimal"),
        ("flap_length_mm=nan", "not a plain decimal"),
        ("flap_length_mm=500", "flap_length_mm"),
        ("nonesuch_mm=1", "nonesuch_mm"),
    ],
)
def test_a_bad_parameter_is_refused_and_names_the_field(capsys, tmp_path, param, needle):
    argv = ["export-meshes", "--family", "hinged-flap-post", "--q", "1", "--delta-mm", "0"]
    code, out, err = cli([*argv, "--param", param, "--output", str(tmp_path / "o")], capsys)
    assert code == 2 and err.startswith("refused: ") and needle in err
    assert not (tmp_path / "o").exists()


def test_a_repeated_parameter_is_refused(capsys, tmp_path):
    argv = ["export-meshes", "--family", "hinged-flap-post", "--q", "1", "--delta-mm", "0"]
    two = ["--param", "flap_length_mm=40", "--param", "flap_length_mm=41"]
    code, out, err = cli([*argv, *two, "--output", str(tmp_path / "o")], capsys)
    assert code == 2 and "flap_length_mm" in err and "twice" in err


def test_a_parameter_with_a_sidecar_is_refused(capsys, tmp_path):
    path = write_world(tmp_path / "world")
    argv = ["export-meshes", "--sidecar", str(path), "--q", "1", "--delta-mm", "0"]
    argv += ["--param", "flap_length_mm=40", "--output", str(tmp_path / "o")]
    code, out, err = cli(argv, capsys, reader=FakeReader())
    assert code == 2 and "--param" in err and "--family" in err
    assert not (tmp_path / "o").exists()


def test_a_refused_sidecar_exits_two_and_names_the_field(capsys, tmp_path):
    document = good_document()
    document["parts"][1]["step"]["sha256"] = "c" * 64
    path = write_world(tmp_path / "world", document)
    argv = ["export-meshes", "--sidecar", str(path), "--q", "1", "--delta-mm", "0"]
    code, out, err = cli([*argv, "--output", str(tmp_path / "o")], capsys, reader=FakeReader())
    assert code == 2 and err.startswith("refused: ") and "parts[1].step.sha256" in err
    assert not (tmp_path / "o").exists()


def test_a_missing_sidecar_is_refused(capsys, tmp_path):
    argv = ["export-meshes", "--sidecar", str(tmp_path / "none.yaml"), "--q", "1"]
    code, out, err = cli([*argv, "--delta-mm", "0", "--output", str(tmp_path / "o")], capsys)
    assert code == 2 and err.startswith("refused: sidecar")


def test_a_sidecar_whose_parts_are_not_cad_shapes_is_refused_by_name(capsys, tmp_path):
    path = write_world(tmp_path / "world")
    argv = ["export-meshes", "--sidecar", str(path), "--q", "1", "--delta-mm", "0"]
    code, out, err = cli(
        [*argv, "--output", str(tmp_path / "o")],
        capsys,
        reader=FakeReader(named_solids()),
        measure=lambda built, q, delta: measured(q, delta),
    )
    assert code == 2 and "not a CAD shape" in err and "pin" in err
    assert not (tmp_path / "o").exists()


def test_the_export_text_names_the_gap_the_files_and_what_was_not_judged(
    capsys, tmp_path, monkeypatch
):
    monkeypatch.setattr(meshes, "export_meshes", _fake_writer)
    path = write_world(tmp_path / "world")
    argv = ["export-meshes", "--sidecar", str(path), "--q", "30", "--delta-mm=-0.25"]
    code, out, err = cli(
        [*argv, "--output", str(tmp_path / "o")],
        capsys,
        reader=_solid_reader(),
        measure=lambda built, q, delta: PoseMeasurement(
            parts=("pin", "block"),
            q=q,
            delta_mm=delta,
            distance_mm=2.125,
            point_on_first_mm=(0.0, 0.0, 0.0),
            point_on_second_mm=(2.125, 0.0, 0.0),
            overlap=False,
        ),
    )
    assert code == 0 and err == ""
    assert "assembly: hinge.assembly" in out
    assert "pose: q=30 deg delta_mm=-0.25" in out
    assert "measured_gap_mm: 2.125" in out
    assert "requirement: gap minimum_clearance pin block minimum=1.5 mm" in out
    assert "unit: mm; view unit: m, +Y up" in out
    assert f"wrote {tmp_path / 'o' / 'pin.glb'} sha256={'1' * 64}" in out
    assert f"wrote {tmp_path / 'o' / 'manifest.json'}" in out
    assert "no verdict" in out.lower()


def test_the_json_output_is_the_manifest(capsys, tmp_path, monkeypatch):
    monkeypatch.setattr(meshes, "export_meshes", _fake_writer)
    path = write_world(tmp_path / "world")
    argv = ["export-meshes", "--sidecar", str(path), "--q", "30", "--delta-mm", "0", "--json"]
    code, out, err = cli(
        [*argv, "--output", str(tmp_path / "o")],
        capsys,
        reader=_solid_reader(),
        measure=lambda built, q, delta: measured(q, delta),
    )
    document = json.loads(out)
    assert code == 0 and err == ""
    assert document["pose"]["kind"] == "assembly"
    assert [piece["name"] for piece in document["pieces"]] == ["pin", "block"]


def test_the_arena_command_hands_export_meshes_to_the_assembly_command(monkeypatch):
    from tolerance_arena import cli as arena_cli

    seen: list[list[str]] = []
    monkeypatch.setattr(arena_cli.assembly_cli, "main", lambda argv, **_: seen.append(argv) or 0)
    assert arena_cli.main(["assembly", "export-meshes", "--family", "lever-stop"]) == 0
    assert seen == [["export-meshes", "--family", "lever-stop"]]


def test_the_assembly_help_lists_the_export_command(capsys):
    assert acli.main(["--help"]) == 0
    assert "export-meshes" in capsys.readouterr().out


def sidecar_argv(tmp_path, *extra):
    path = write_world(tmp_path / "world")
    base = ["export-meshes", "--sidecar", str(path), "--q", "30", "--delta-mm", "0"]
    return [*base, "--output", str(tmp_path / "o"), *extra]


@pytest.mark.parametrize(
    ("raised", "needle"),
    [
        (NativeQueryError("worker_timeout", "no reply within 10 s"), "worker_timeout"),
        (meshes.MeshExportError("export_failed", "pin: the glTF file holds no mesh"), "no mesh"),
        (OSError("disk full"), "disk full"),
        (pose.PoseError("q 400 lies outside its range"), "q 400"),
        (export.ExportError("part 'pin' is not a CAD shape"), "not a CAD shape"),
    ],
    ids=["query", "mesh", "os", "pose", "export"],
)
def test_every_failure_of_the_export_is_a_refusal_that_writes_nothing_more(
    capsys, tmp_path, monkeypatch, raised, needle
):
    def failing(*args, **kwargs):
        raise raised

    monkeypatch.setattr(meshes, "export_meshes", failing)
    code, out, err = cli(
        sidecar_argv(tmp_path),
        capsys,
        reader=_solid_reader(),
        measure=lambda built, q, delta: measured(q, delta),
    )
    assert code == 2 and out == ""
    assert err.startswith("refused: ") and needle in err
    assert err.count("\n") == 1


def test_a_failed_gap_query_is_refused_before_a_file_is_written(capsys, tmp_path):
    def failing(built, q, delta):
        raise NativeQueryError("worker_crashed", "worker exited with code -9")

    code, out, err = cli(sidecar_argv(tmp_path), capsys, reader=_solid_reader(), measure=failing)
    assert code == 2 and "worker_crashed" in err
    assert not (tmp_path / "o").exists()


def test_a_tessellation_tolerance_of_zero_is_refused(capsys, tmp_path):
    code, out, err = cli(
        sidecar_argv(tmp_path, "--tessellation-mm", "0"),
        capsys,
        reader=_solid_reader(),
        measure=lambda built, q, delta: measured(q, delta),
    )
    assert code == 2 and "invalid_tessellation" in err
    assert not (tmp_path / "o").exists()


def test_an_overlap_is_said_in_the_text_and_a_gap_is_not_called_an_overlap(
    capsys, tmp_path, monkeypatch
):
    monkeypatch.setattr(meshes, "export_meshes", _fake_writer)
    code, out, err = cli(
        sidecar_argv(tmp_path),
        capsys,
        reader=_solid_reader(),
        measure=lambda built, q, delta: measured(q, delta, overlap=True),
    )
    assert code == 0 and "measured_gap_mm: 0 (the parts touch or overlap)" in out
    code, out, err = cli(
        sidecar_argv(tmp_path),
        capsys,
        reader=_solid_reader(),
        measure=lambda built, q, delta: measured(q, delta),
    )
    assert code == 0 and "measured_gap_mm: 2.5\n" in out and "touch or overlap" not in out


def test_a_family_pose_names_the_planted_parameters_or_the_replaced_ones(
    capsys, tmp_path, monkeypatch
):
    monkeypatch.setattr(meshes, "export_meshes", _fake_writer)
    monkeypatch.setattr(export.measure_module, "measure", lambda built, q, delta: None)
    seen = {}

    def build(family_id, params):
        seen["params"] = dict(params)
        return assembly()

    monkeypatch.setattr(acli.families, "build", build)
    argv = ["export-meshes", "--family", "hinged-flap-post", "--q", "30", "--delta-mm", "0"]
    argv += ["--output", str(tmp_path / "o")]
    measure = lambda built, q, delta: measured(q, delta)  # noqa: E731
    code, out, err = cli(argv, capsys, measure=measure)
    planted = dict(families.planted("hinged-flap-post").params)
    assert code == 0 and "built from: family hinged-flap-post, planted parameters" in out
    assert seen["params"] == planted
    code, out, err = cli(
        [*argv, "--param", "flap_length_mm=30", "--param", "post_radius_mm=3"],
        capsys,
        measure=measure,
    )
    assert code == 0 and "built from: family hinged-flap-post, 2 parameter(s) replaced" in out
    assert seen["params"] == {**planted, "flap_length_mm": 30.0, "post_radius_mm": 3.0}


def _fake_writer(pieces, output_dir, *, tessellation_tolerance_mm, pose):
    pieces = list(pieces)
    return {
        "pieces": [
            {"name": p.name, "file_name": f"{p.name}.glb", "sha256": str(i + 1) * 64}
            for i, p in enumerate(pieces)
        ],
        "pose": dict(pose),
    }


def _solid_reader():
    """A stub STEP reader whose solids are stand-in parts instead of text markers."""
    from tolerance_arena.assembly import step_import as si

    inner = FakeReader(named_solids())

    def read(path: Path) -> si.StepContent:
        content = inner(path)
        return si.StepContent(
            inspection=content.inspection,
            solids=tuple(Solid(name) for name in content.solids),
        )

    return read
