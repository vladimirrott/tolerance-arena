# SPDX-License-Identifier: EUPL-1.2
"""The sample assembly, the script that writes it and the page that documents the sidecar."""

from __future__ import annotations

import hashlib
import math
import subprocess
import sys
from pathlib import Path

import pytest

from tolerance_arena import cli as arena_cli
from tolerance_arena.assembly import sidecar as sc
from tolerance_arena.assembly import step_import as si

ROOT = Path(__file__).resolve().parents[2]
SAMPLES = ROOT / "fixtures" / "assembly"
FILES = ("pin.step", "block.step", "hinge.assembly.yaml")


SCRIPT = ROOT / "scripts" / "make_assembly_samples.py"


def generate(out: Path) -> None:
    """Run the script in a fresh process.

    The STEP writer numbers assembly usages from a process-wide counter, so a second export in one
    process writes different bytes. A fresh process writes the committed bytes.
    """
    done = subprocess.run(
        [sys.executable, str(SCRIPT), "--out", str(out)],
        capture_output=True,
        text=True,
        cwd=ROOT,
        timeout=180,
        check=False,
    )
    assert done.returncode == 0, done.stderr


native = pytest.mark.native


@native
def test_the_script_reproduces_the_committed_files_byte_for_byte(tmp_path):
    generate(tmp_path)
    for name in FILES:
        assert (tmp_path / name).read_bytes() == (SAMPLES / name).read_bytes(), name


@native
def test_two_runs_of_the_script_agree(tmp_path):
    generate(tmp_path / "a")
    generate(tmp_path / "b")
    for name in FILES:
        assert (tmp_path / "a" / name).read_bytes() == (tmp_path / "b" / name).read_bytes(), name


@native
def test_the_committed_sidecar_loads_to_the_solids_the_script_describes():
    loaded = sc.load_assembly_detailed(SAMPLES / "hinge.assembly.yaml")
    pin, block = loaded.parts
    assert (pin.id, pin.solid.name, block.id, block.solid.name) == ("pin", "pin", "block", "block")
    assert pin.solid.volume_mm3 == pytest.approx(math.pi * 3.0**2 * 20.0, rel=1e-6)
    assert block.solid.volume_mm3 == pytest.approx(12.0 * 12.0 * 20.0, rel=1e-6)
    assert pin.solid.bbox_min_mm == pytest.approx((27.0, -3.0, -10.0), abs=1e-6)
    assert block.solid.bbox_max_mm == pytest.approx((6.0, 46.0, 10.0), abs=1e-6)
    assert loaded.assembly.joint.range == (0.0, 90.0)
    assert loaded.assembly.requirement.minimum_mm == 1.5


@native
def test_the_sample_files_read_back_with_the_pinned_hashes():
    parsed = sc.parse_sidecar((SAMPLES / "hinge.assembly.yaml").read_text(encoding="utf-8"))
    for part in parsed.parts:
        assert hashlib.sha256((SAMPLES / part.file).read_bytes()).hexdigest() == part.sha256
    assert si.read_step(SAMPLES / "pin.step").inspection.length_unit == "millimetre"


@native
def test_the_arena_command_runs_on_the_committed_samples(capsys):
    assert arena_cli.main(["assembly", "validate", str(SAMPLES / "hinge.assembly.yaml")]) == 0
    assert "nothing was measured" in capsys.readouterr().out.lower()
    assert arena_cli.main(["assembly", "inspect", str(SAMPLES / "block.step")]) == 0
    assert "solids: 1" in capsys.readouterr().out


def test_the_sample_files_are_recorded_with_their_source_and_license():
    text = (ROOT / "fixtures" / "LICENSES.md").read_text(encoding="utf-8")
    assert "fixtures/assembly/" in text and "scripts/make_assembly_samples.py" in text
    assert "EUPL-1.2" in text and "synthetic" in text.lower()


# --- the documentation ----------------------------------------------------------------------

PAGE = ROOT / "docs" / "assembly-sidecar.md"


def test_the_page_states_the_schema_every_refusal_and_the_unit_behaviour():
    text = PAGE.read_text(encoding="utf-8")
    for needle in (
        "schema_version",
        "arena assembly validate",
        "arena assembly inspect",
        "sha256",
        "hash mismatch",
        "absolute path",
        "symbolic link",
        "50,000,000",
        "1 MiB",
        "16 parts",
        "duplicate key",
        "unknown key",
        "not finite",
        "reversed",
        "unit vector",
        "itself",
        "inch",
        "foot",
        "metre",
        "millimetre",
        "xstep.cascade.unit",
        "FileUnits",
        "crash",
        "in the calling process",
    ):
        assert needle in text, f"docs/assembly-sidecar.md must state: {needle}"
    assert "—" not in text and "–" not in text, "no em or en dashes"


def test_every_unit_the_importer_accepts_appears_in_the_page():
    text = PAGE.read_text(encoding="utf-8")
    for name in si.LENGTH_UNITS_MM:
        assert name in text, name
