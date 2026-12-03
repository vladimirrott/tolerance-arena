# SPDX-License-Identifier: EUPL-1.2
"""The STEP importer of issue 50: declared unit, solids and what it refuses.

The pure rules (unit names, usable solids) run in the fast gate. Everything that reads a real
file is marked native. A failed OCCT read followed by ``FileUnits`` crashes the process on the
installed build, so the junk and truncated files are read in a child process: a crash fails the
test.
"""

from __future__ import annotations

import json
import math
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from tolerance_arena.assembly import step_import as si

ROOT = Path(__file__).resolve().parents[2]


# --- pure rules -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("names", "unit", "factor"),
    [
        (["millimetre"], "millimetre", 1.0),
        (["centimetre"], "centimetre", 10.0),
        (["micrometre"], "micrometre", 0.001),
        (["metre"], "metre", 1000.0),
        (["INCH"], "inch", 25.4),
        (["inch"], "inch", 25.4),
        (["FOOT"], "foot", 304.8),
        (["metre", "metre"], "metre", 1000.0),
    ],
)
def test_a_known_declared_unit_reports_its_millimetre_factor(names, unit, factor):
    assert si.length_unit(names) == (unit, factor)


@pytest.mark.parametrize(
    ("names", "word"),
    [
        ([], "no length unit"),
        ([""], "no length unit"),
        (["FURLONG"], "FURLONG"),
        (["kilometre"], "kilometre"),
        (["millimetre", "metre"], "more than one"),
        (["millimetre", ""], "no length unit"),
    ],
)
def test_an_unreadable_or_mixed_declared_unit_is_refused(names, word):
    with pytest.raises(si.StepImportError) as caught:
        si.length_unit(names)
    assert word in str(caught.value)


class Stub:
    def __init__(self, volume=100.0, valid=True, lo=(0.0, 0.0, 0.0), hi=(1.0, 2.0, 3.0)):
        self.volume, self.is_valid, self._box = volume, valid, (lo, hi)

    def bounding_box(self):
        lo, hi = self._box

        class Corner:
            def __init__(self, v):
                self.X, self.Y, self.Z = v

        class Box:
            min, max = Corner(lo), Corner(hi)

        return Box


def test_a_solid_is_described_by_its_volume_box_and_validity():
    described = si.describe_solid(2, "arm", Stub(volume=12.5, hi=(4.0, 5.0, 6.0)))
    assert described == si.StepSolid(2, "arm", 12.5, (0.0, 0.0, 0.0), (4.0, 5.0, 6.0), True)
    assert si.solid_problem(described) is None


@pytest.mark.parametrize(
    ("solid", "word"),
    [
        (Stub(valid=False), "not valid"),
        (Stub(volume=0.0), "volume"),
        (Stub(volume=-3.0), "volume"),
        (Stub(volume=math.nan), "volume"),
        (Stub(volume=math.inf), "volume"),
        (Stub(hi=(math.inf, 1.0, 1.0)), "bounding box"),
        (Stub(lo=(math.nan, 0.0, 0.0)), "bounding box"),
    ],
    ids=["invalid", "zero", "negative", "nan", "inf", "box-inf", "box-nan"],
)
def test_an_unusable_solid_has_a_problem_that_says_why(solid, word):
    problem = si.solid_problem(si.describe_solid(0, "", solid))
    assert problem is not None and word in problem


def test_a_shape_whose_properties_raise_is_listed_as_invalid_not_trusted():
    class Broken:
        @property
        def volume(self):
            raise RuntimeError("boom")

        is_valid = True

        def bounding_box(self):
            raise RuntimeError("boom")

    described = si.describe_solid(0, "", Broken())
    assert si.solid_problem(described) is not None


# --- real files -----------------------------------------------------------------------------

native = pytest.mark.native


@pytest.fixture
def files(tmp_path):
    from assembly_step_files import box_at, write_named_step, write_step_in_unit

    class Files:
        pass

    made = Files()
    made.dir = tmp_path
    made.write_unit = lambda unit, size=(25.4, 50.8, 76.2), name=None: write_step_in_unit(
        box_at(0.0, size), tmp_path / (name or f"box_{unit}.step"), unit
    )
    made.write_named = lambda name, *solids: write_named_step(tmp_path / name, *solids)
    made.box_at = box_at
    return made


UNIT_CASES = ["MM", "CM", "M", "UM", "INCH", "FT"]


@native
@pytest.mark.parametrize("unit", UNIT_CASES)
def test_a_file_in_any_accepted_unit_is_read_at_the_same_size_in_millimetres(files, unit):
    from assembly_step_files import UNITS

    name, factor = UNITS[unit]
    content = si.read_step(files.write_unit(unit))
    assert content.inspection.length_unit == si.length_unit([name])[0]
    assert content.inspection.unit_mm == factor
    (solid,) = content.inspection.solids
    size = tuple(h - lo for lo, h in zip(solid.bbox_min_mm, solid.bbox_max_mm, strict=True))
    assert size == pytest.approx((25.4, 50.8, 76.2), rel=1e-6)
    assert solid.volume_mm3 == pytest.approx(25.4 * 50.8 * 76.2, rel=1e-6)
    assert solid.valid and len(content.solids) == 1


@native
def test_an_inch_file_holds_inch_numbers_and_is_read_as_millimetres(files):
    """The file stores 1.5 for the half height; the importer returns 38.1 mm for it."""
    import re

    path = files.write_unit("INCH")
    points = [line for line in path.read_text().splitlines() if "CARTESIAN_POINT" in line]
    numbers = [float(n) for line in points for n in re.findall(r"-?\d+\.\d*", line)]
    assert any(abs(n - 1.5) < 1e-9 for n in numbers), "the file must hold inch numbers"
    (solid,) = si.read_step(path).inspection.solids
    assert solid.bbox_max_mm[2] == pytest.approx(38.1, rel=1e-6)
    assert solid.bbox_min_mm[2] == pytest.approx(-38.1, rel=1e-6)


@native
@settings(
    max_examples=25, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(
    size=st.tuples(*[st.floats(min_value=1.0, max_value=300.0)] * 3),
    unit=st.sampled_from(UNIT_CASES),
)
def test_property_volumes_survive_the_file_in_every_unit(files, size, unit):
    path = files.write_unit(unit, size, name="p.step")
    (solid,) = si.read_step(path).inspection.solids
    assert solid.volume_mm3 == pytest.approx(size[0] * size[1] * size[2], rel=1e-6)
    assert solid.valid


@native
def test_an_unknown_declared_unit_is_refused(files):
    path = files.write_unit("FT", name="furlong.step")
    path.write_text(path.read_text().replace("'FOOT'", "'FURLONG'"))
    with pytest.raises(si.StepImportError) as caught:
        si.read_step(path)
    assert "FURLONG" in str(caught.value)


@native
def test_a_file_that_declares_no_length_unit_is_refused(files):
    path = files.write_unit("MM", name="nounit.step")
    path.write_text(path.read_text().replace("LENGTH_UNIT()", "FOO_UNIT()"))
    with pytest.raises(si.StepImportError) as caught:
        si.read_step(path)
    assert "no length unit" in str(caught.value)


@native
def test_a_file_that_is_not_step_is_refused_without_crashing_the_process(files):
    junk = files.dir / "junk.step"
    junk.write_bytes(b"ISO-10303-21;\nHEADER;\nGARBAGE")  # passes the header check, fails the parse
    good = files.write_unit("MM", name="good.step")
    truncated = files.dir / "truncated.step"
    truncated.write_bytes(good.read_bytes()[: len(good.read_bytes()) // 2])
    script = (
        "import json, sys\n"
        "from pathlib import Path\n"
        "from tolerance_arena.assembly import step_import as si\n"
        "out = {}\n"
        "for name in sys.argv[1:]:\n"
        "    try:\n"
        "        si.read_step(Path(name)); out[name] = 'read'\n"
        "    except si.StepImportError as exc:\n"
        "        out[name] = str(exc)\n"
        "print(json.dumps(out))\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", script, str(junk), str(truncated)],
        capture_output=True,
        text=True,
        cwd=ROOT,
        timeout=120,
        check=False,
    )
    assert done.returncode == 0, f"the importer crashed: exit {done.returncode}"
    lines = done.stdout.strip().splitlines()
    assert len(lines) == 1, f"the kernel printed on stdout: {done.stdout!r}"
    outcome = json.loads(lines[0])
    assert set(outcome) == {str(junk), str(truncated)}
    assert all("cannot be read as STEP" in text for text in outcome.values()), outcome


@native
def test_a_step_file_with_no_solid_is_refused(files):
    from build123d import Face, export_step

    path = files.dir / "face.step"
    export_step(Face.make_rect(3, 3), path)
    with pytest.raises(si.StepImportError) as caught:
        si.read_step(path)
    assert "no solid" in str(caught.value)


@native
def test_a_step_file_with_an_empty_data_section_is_refused(files):
    path = files.dir / "empty.step"
    path.write_bytes(b"ISO-10303-21;\nHEADER;\nENDSEC;\nDATA;\nENDSEC;\nEND-ISO-10303-21;\n")
    with pytest.raises(si.StepImportError) as caught:
        si.read_step(path)
    assert "no solid" in str(caught.value) or "no length unit" in str(caught.value)


@native
def test_solids_are_listed_in_file_order_with_their_names_and_locations(files):
    path = files.write_named(
        "two.step",
        ("post", files.box_at(0.0, (10.0, 10.0, 10.0))),
        ("my pin.1", files.box_at(30.0, (2.0, 4.0, 6.0))),
    )
    content = si.read_step(path)
    first, second = content.inspection.solids
    assert (first.index, first.name) == (0, "post")
    assert (second.index, second.name) == (1, "my_pin_1")  # OCCT cleans ' ' and '.'
    assert second.bbox_min_mm[0] == pytest.approx(29.0) and second.bbox_max_mm[0] == pytest.approx(
        31.0
    )
    assert second.volume_mm3 == pytest.approx(48.0, rel=1e-6)
    assert len(content.solids) == 2
    assert content.solids[1].volume == pytest.approx(48.0, rel=1e-6)


@native
def test_a_compound_of_unnamed_solids_lists_each_one_by_index(files):
    from build123d import Box, Compound, Location, export_step

    path = files.dir / "plain.step"
    export_step(Compound([Box(1, 1, 1), Box(2, 2, 2).move(Location((5, 0, 0)))]), path)
    first, second = si.read_step(path).inspection.solids
    assert (first.index, first.name, second.index, second.name) == (0, "", 1, "")
    assert second.volume_mm3 == pytest.approx(8.0, rel=1e-6)


@native
def test_the_target_unit_of_the_reader_must_be_millimetres(files):
    from OCP.Interface import Interface_Static

    path = files.write_unit("MM")
    si.read_step(path)  # sets up the static
    assert Interface_Static.SetCVal_s("xstep.cascade.unit", "M")
    try:
        with pytest.raises(si.StepImportError) as caught:
            si.read_step(path)
        assert "xstep.cascade.unit" in str(caught.value)
    finally:
        Interface_Static.SetCVal_s("xstep.cascade.unit", "MM")
    assert si.read_step(path).inspection.solids


@native
def test_reading_prints_nothing_on_the_standard_streams(files, capfd):
    si.read_step(files.write_unit("INCH"))
    captured = capfd.readouterr()
    assert captured.out == "" and captured.err == ""


@native
def test_read_step_returns_solids_the_kernel_can_measure(files):
    content = si.read_step(files.write_unit("M"))
    (solid,) = content.solids
    assert solid.volume == pytest.approx(25.4 * 50.8 * 76.2, rel=1e-6)


def test_the_importer_names_its_types_without_importing_the_kernel_at_module_load():
    code = (
        "import sys\n"
        "from tolerance_arena.assembly import step_import, sidecar\n"
        "print('build123d' in sys.modules or 'OCP' in sys.modules)\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        cwd=ROOT,
        timeout=60,
        check=False,
    )
    assert done.stdout.strip() == "False", done.stderr


def test_read_step_fails_closed_when_the_kernel_raises(monkeypatch, tmp_path):
    path = tmp_path / "x.step"
    path.write_bytes(b"ISO-10303-21;")

    def explode(_path: Any) -> Any:
        raise RuntimeError("kernel exploded")

    monkeypatch.setattr(si, "_read_with_kernel", explode)
    with pytest.raises(si.StepImportError) as caught:
        si.read_step(path)
    assert "kernel exploded" in str(caught.value)


def test_a_file_without_the_step_header_is_refused_before_the_kernel(monkeypatch, tmp_path):
    path = tmp_path / "x.step"
    path.write_bytes(b"hello")
    monkeypatch.setattr(si, "_read_with_kernel", lambda _p: pytest.fail("kernel called"))
    with pytest.raises(si.StepImportError) as caught:
        si.read_step(path)
    assert "ISO-10303-21" in str(caught.value)
