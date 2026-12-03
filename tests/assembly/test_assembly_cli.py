# SPDX-License-Identifier: EUPL-1.2
"""``arena assembly validate`` and ``arena assembly inspect`` (issue 50).

The fast tests inject a stub reader. The native tests write real STEP files in millimetres, inches
and metres and run the commands end to end.
"""

from __future__ import annotations

import json
import math
import os
from pathlib import Path

import pytest
from assembly_sidecar_docs import text
from assembly_world import (
    PIN_BYTES,
    FakeReader,
    good_document,
    info,
    named_solids,
    sha,
    write_world,
)

from tolerance_arena import cli as arena_cli
from tolerance_arena.assembly import cli as acli
from tolerance_arena.assembly import step_import as si


def run(argv, reader=None, capsys=None):
    code = acli.main(argv, reader=reader)
    out, err = capsys.readouterr()
    return code, out, err


# --- validate -------------------------------------------------------------------------------


def test_validate_prints_the_assembly_and_says_nothing_was_measured(tmp_path, capsys):
    path = write_world(tmp_path)
    code, out, err = run(["validate", str(path)], FakeReader(named_solids()), capsys)
    assert code == 0 and err == ""
    assert "assembly: hinge.assembly" in out
    assert f"source: sidecar hinge.assembly.yaml sha256 {sha(path.read_bytes())}" in out
    assert "pin: file=pin.step" in out and "block: file=block.step" in out
    assert "unit=millimetre" in out and "volume_mm3=100" in out
    assert "bbox_min_mm=(0, 0, 0)" in out and "bbox_max_mm=(1, 2, 3)" in out
    assert "joint: hinge revolute fixed_part=block moving_part=pin" in out
    assert "axis=(0, 0, 1)" in out and "range=(0, 90) deg" in out
    assert "deviation: shift part=block direction=(0, 1, 0) range=(-0.5, 0.5) mm" in out
    assert "requirement: gap minimum_clearance pin block minimum=1.5 mm" in out
    assert "nothing was measured" in out.lower()


def test_validate_json_holds_the_same_content(tmp_path, capsys):
    path = write_world(tmp_path)
    code, out, err = run(["validate", "--json", str(path)], FakeReader(named_solids()), capsys)
    document = json.loads(out)
    assert code == 0 and err == ""
    assert document["valid"] is True
    assert document["assembly_id"] == "hinge.assembly"
    assert document["sidecar_sha256"] == sha(path.read_bytes())
    assert document["source"] == f"sidecar hinge.assembly.yaml sha256 {sha(path.read_bytes())}"
    pin, block = document["parts"]
    assert (pin["id"], pin["file"], pin["length_unit"]) == ("pin", "pin.step", "millimetre")
    assert block["solid"]["index"] == 1 and block["solid"]["name"] == "block"
    assert block["solid"]["volume_mm3"] == 100.0 and block["solid"]["valid"] is True
    assert block["solid"]["bbox_max_mm"] == [1.0, 2.0, 3.0]
    assert document["joint"]["kind"] == "revolute" and document["joint"]["range"] == [0.0, 90.0]
    assert document["deviation"]["range_mm"] == [-0.5, 0.5]
    assert document["requirement"]["parts"] == ["pin", "block"]
    assert "nothing was measured" in document["scope_statement"].lower()


def test_a_refused_sidecar_exits_two_and_names_the_field_on_standard_error(tmp_path, capsys):
    document = good_document()
    document["parts"][1]["step"]["sha256"] = "c" * 64
    path = write_world(tmp_path, document)
    code, out, err = run(["validate", str(path)], FakeReader(named_solids()), capsys)
    assert code == 2 and out == ""
    assert err.startswith("refused: parts[1].step.sha256: ")


def test_a_refused_sidecar_in_json_is_a_document_on_standard_output(tmp_path, capsys):
    document = good_document()
    document["joint"]["axis"] = [0, 0, 3]
    path = write_world(tmp_path, document)
    code, out, err = run(["validate", "--json", str(path)], FakeReader(named_solids()), capsys)
    parsed = json.loads(out)
    assert code == 2 and err == ""
    assert parsed["valid"] is False and parsed["field"] == "joint"
    assert "axis" in parsed["error"]


def test_a_missing_sidecar_exits_two(tmp_path, capsys):
    code, out, err = run(["validate", str(tmp_path / "none.yaml")], None, capsys)
    assert code == 2 and "refused: sidecar: file not found" in err


def test_error_text_cannot_carry_an_escape_sequence(tmp_path, capsys):
    document = good_document()
    document["\x1b[31mevil"] = 1
    path = write_world(tmp_path, document)
    code, out, err = run(["validate", str(path)], FakeReader(named_solids()), capsys)
    assert code == 2 and "\x1b" not in err and "evil" in err


def test_a_part_file_name_cannot_carry_an_escape_sequence_into_the_text_output(tmp_path, capsys):
    hostile = "pin\x1b[31m.step"
    document = good_document()
    document["parts"][0]["step"]["file"] = hostile
    path = write_world(tmp_path, document)
    (tmp_path / hostile).write_bytes(PIN_BYTES)
    reader = FakeReader({hostile: [info(0, "pin")], "block.step": named_solids()["block.step"]})
    code, out, err = run(["validate", str(path)], reader, capsys)
    assert code == 0 and err == ""
    assert "\x1b" not in out and "pin?[31m.step" in out
    code, out, err = run(["validate", "--json", str(path)], reader, capsys)
    assert code == 0 and json.loads(out)["parts"][0]["file"] == hostile


def test_a_sidecar_file_name_cannot_carry_an_escape_sequence_into_the_text_output(tmp_path, capsys):
    path = write_world(tmp_path)
    hostile = path.with_name("hinge\x1b[31m.assembly.yaml")
    path.rename(hostile)
    code, out, err = run(["validate", str(hostile)], FakeReader(named_solids()), capsys)
    assert code == 0 and err == ""
    assert "\x1b" not in out and "assembly: hinge?[31m.assembly" in out
    assert "source: sidecar hinge?[31m.assembly.yaml sha256 " in out


def test_usage_errors_exit_two_and_help_exits_zero(capsys):
    assert acli.main([]) == 2
    assert acli.main(["validate"]) == 2
    assert acli.main(["inspect"]) == 2
    assert acli.main(["bogus"]) == 2
    assert acli.main(["validate", "--help"]) == 0
    assert acli.main(["--help"]) == 0
    capsys.readouterr()


# --- inspect --------------------------------------------------------------------------------


def step_file(tmp_path: Path, name: str = "any.step") -> Path:
    path = tmp_path / name
    path.write_bytes(b"ISO-10303-21; a stand-in for the stub reader")
    return path


def inspect_reader():
    return FakeReader(
        {
            "any.step": [
                info(0, "arm", volume=12.5, lo=(0.0, 0.0, 0.0), hi=(4.0, 5.0, 6.0)),
                info(1, "", volume=float("nan"), valid=False, lo=(float("nan"), 0.0, 0.0)),
            ]
        }
    )


def test_inspect_prints_size_hash_unit_and_every_solid(tmp_path, capsys):
    path = step_file(tmp_path)
    code, out, err = run(["inspect", str(path)], inspect_reader(), capsys)
    assert code == 0 and err == ""
    assert f"file: {path.name}" in out
    assert f"size_bytes: {path.stat().st_size}" in out
    assert f"sha256: {sha(path.read_bytes())}" in out
    assert "length_unit: millimetre (1 unit = 1 mm)" in out
    assert "solids: 2" in out
    assert (
        "[0] name='arm' volume_mm3=12.5 bbox_min_mm=(0, 0, 0) bbox_max_mm=(4, 5, 6) valid=yes"
        in out
    )
    assert "[1] name='' volume_mm3=none" in out and "valid=no" in out


def test_inspect_json_holds_the_same_content_with_none_for_a_missing_number(tmp_path, capsys):
    path = step_file(tmp_path)
    code, out, err = run(["inspect", "--json", str(path)], inspect_reader(), capsys)
    document = json.loads(out)
    assert code == 0 and err == ""
    assert document["file"] == path.name
    assert document["size_bytes"] == path.stat().st_size
    assert document["sha256"] == sha(path.read_bytes())
    assert document["length_unit"] == "millimetre" and document["unit_mm"] == 1.0
    first, second = document["solids"]
    assert first == {
        "index": 0,
        "name": "arm",
        "volume_mm3": 12.5,
        "bbox_min_mm": [0.0, 0.0, 0.0],
        "bbox_max_mm": [4.0, 5.0, 6.0],
        "valid": True,
    }
    assert second["valid"] is False and second["volume_mm3"] is None
    assert second["bbox_min_mm"] == [None, 0.0, 0.0]


def test_inspect_accepts_an_absolute_path_outside_the_working_folder(tmp_path, capsys):
    path = step_file(tmp_path)
    assert os.path.isabs(path)
    code, _, _ = run(["inspect", str(path)], inspect_reader(), capsys)
    assert code == 0


@pytest.mark.parametrize("flag", [[], ["--json"]])
def test_inspect_refuses_a_missing_file(tmp_path, capsys, flag):
    code, out, err = run(["inspect", *flag, str(tmp_path / "none.step")], None, capsys)
    assert code == 2
    if flag:
        assert json.loads(out) == {"readable": False, "error": "file not found"}
        assert err == ""
    else:
        assert err.startswith("refused: file not found") and out == ""


def test_inspect_refuses_a_symlink_a_directory_and_an_oversized_file(tmp_path, capsys):
    real = step_file(tmp_path)
    link = tmp_path / "link.step"
    link.symlink_to(real)
    big = tmp_path / "big.step"
    with open(big, "wb") as handle:
        handle.truncate(si.MAX_STEP_BYTES + 1)
    reader = FakeReader()
    for target, word in ((link, "symbolic link"), (tmp_path, "regular file"), (big, "larger than")):
        code, out, err = run(["inspect", str(target)], reader, capsys)
        assert code == 2 and word in err, (target, err)
    assert reader.calls == []


def test_inspect_refuses_a_file_the_importer_refuses(tmp_path, capsys):
    def reader(path):
        raise si.StepImportError("declares no length unit, so its scale cannot be trusted")

    code, out, err = run(["inspect", str(step_file(tmp_path))], reader, capsys)
    assert code == 2 and "refused: declares no length unit" in err


# --- the hook in the main command -----------------------------------------------------------


def test_the_arena_command_delegates_assembly_arguments_unchanged(monkeypatch):
    seen = []

    def fake(argv, **kwargs):
        seen.append(list(argv))
        return 7

    monkeypatch.setattr(acli, "main", fake)
    assert arena_cli.main(["assembly", "inspect", "--json", "x.step"]) == 7
    assert arena_cli.main(["assembly", "validate", "s.yaml"]) == 7
    assert arena_cli.main(["assembly", "--help"]) == 7
    assert seen == [["inspect", "--json", "x.step"], ["validate", "s.yaml"], ["--help"]]


def test_the_arena_help_lists_the_assembly_command(capsys):
    with pytest.raises(SystemExit):
        arena_cli._parser().parse_args(["--help"])
    assert "assembly" in capsys.readouterr().out


def test_the_other_commands_still_parse(capsys):
    args = arena_cli._parser().parse_args(["verify", "--angle-deg", "10", "--offset-mm", "0"])
    assert args.command == "verify"
    assert arena_cli.main(["validate-spec", "/nonexistent-spec.yaml"]) == 2
    capsys.readouterr()


# --- native: real files ---------------------------------------------------------------------

native = pytest.mark.native


def real_world(folder: Path, unit: str = "MM") -> tuple[Path, float, float]:
    """A pin and a block written in ``unit``, a sidecar that pins them, and their true volumes."""
    from assembly_step_files import write_step_in_unit
    from build123d import Box, Cylinder, Location

    pin = Cylinder(3.0, 20.0).move(Location((30.0, 0.0, 0.0)))
    block = Box(12.0, 12.0, 20.0).move(Location((0.0, 40.0, 0.0)))
    folder.mkdir(parents=True, exist_ok=True)
    write_step_in_unit(pin, folder / "pin.step", unit)
    write_step_in_unit(block, folder / "block.step", unit)
    document = good_document()
    document["parts"][0]["step"].update(
        file="pin.step", sha256=sha((folder / "pin.step").read_bytes()), solid=0
    )
    document["parts"][1]["step"].update(
        file="block.step", sha256=sha((folder / "block.step").read_bytes()), solid=0
    )
    path = folder / "hinge.assembly.yaml"
    path.write_text(text(document), encoding="utf-8")
    return path, math.pi * 3.0**2 * 20.0, 12.0 * 12.0 * 20.0


@native
@pytest.mark.parametrize("unit", ["MM", "INCH", "M", "FT", "CM", "UM"])
def test_a_sidecar_with_two_real_step_files_loads_with_the_written_volumes(tmp_path, unit):
    from tolerance_arena.assembly import sidecar as sc

    path, pin_volume, block_volume = real_world(tmp_path, unit)
    assembly = sc.load_assembly(path)
    assert assembly.parts["pin"].volume == pytest.approx(pin_volume, rel=1e-6)
    assert assembly.parts["block"].volume == pytest.approx(block_volume, rel=1e-6)
    assert assembly.joint.moving_part == "pin"


@native
def test_validate_and_inspect_run_end_to_end_through_the_arena_command(tmp_path, capsys):
    path, pin_volume, _ = real_world(tmp_path, "INCH")
    assert arena_cli.main(["assembly", "validate", "--json", str(path)]) == 0
    document = json.loads(capsys.readouterr().out)
    assert document["parts"][0]["length_unit"] == "inch"
    assert document["parts"][0]["solid"]["volume_mm3"] == pytest.approx(pin_volume, rel=1e-6)

    assert arena_cli.main(["assembly", "inspect", "--json", str(tmp_path / "pin.step")]) == 0
    inspected = json.loads(capsys.readouterr().out)
    assert inspected["length_unit"] == "inch" and inspected["unit_mm"] == 25.4
    (solid,) = inspected["solids"]
    assert solid["volume_mm3"] == pytest.approx(pin_volume, rel=1e-6) and solid["valid"] is True
    assert solid["bbox_min_mm"][0] == pytest.approx(27.0, rel=1e-6)

    assert arena_cli.main(["assembly", "inspect", str(tmp_path / "block.step")]) == 0
    assert "length_unit: inch (1 unit = 25.4 mm)" in capsys.readouterr().out


@native
def test_a_truncated_step_file_is_refused_by_inspect_without_crashing(tmp_path, capsys):
    path, _, _ = real_world(tmp_path)
    data = (tmp_path / "pin.step").read_bytes()
    (tmp_path / "cut.step").write_bytes(data[: len(data) // 2])
    assert arena_cli.main(["assembly", "inspect", str(tmp_path / "cut.step")]) == 2
    captured = capsys.readouterr()
    assert "refused: cannot be read as STEP" in captured.err and captured.out == ""
