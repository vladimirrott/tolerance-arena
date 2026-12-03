# SPDX-License-Identifier: EUPL-1.2
"""The pin commands print the same bytes as before issue 53 (AP-01, property 1).

``tests/data/pin_golden.json`` was captured from the code before the first assembly-pipeline source
change. Every command runs with an analytic stand-in for the kernel, so the test is fast and
deterministic: the measured gap is the oracle value. The search clock is fixed and the verifier
versions are fixed, because latency and installed versions are not part of what must stay equal.

Issue 16 added one field, ``nominal_radius_mm`` (46.0 by default), to the JSON documents of
``verify`` and ``sweep`` so that a repair comparison records the radius it measured. The two stored
outputs ``verify-nominal-json`` and ``sweep-json`` were regenerated for that field and differ from
the earlier capture by that line only.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from tolerance_arena import cli as arena_cli
from tolerance_arena import search as search_mod
from tolerance_arena import verify as v
from tolerance_arena.kernel_types import NativeMeasurement
from tolerance_arena.oracle import reference_clearance_mm

GOLDEN = Path(__file__).parent / "data" / "pin_golden.json"
FIXED_ENVIRONMENT = {
    "python": "0.0.0",
    "build123d": "0.0.0",
    "cadquery-ocp-novtk": "0.0.0",
    "tolerance-arena": "0.0.0",
}


def oracle_measure(scenario: v.Scenario) -> NativeMeasurement:
    gap = reference_clearance_mm(scenario.angle_deg, scenario.offset_mm)
    return NativeMeasurement(gap, (0.0, 0.0, 0.0), (gap, 0.0, 0.0), False, 1)


COMMANDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("fixture", ("fixture", "rotating-pin", "--output", ".")),
    ("verify-adverse", ("verify", "--angle-deg", "45", "--offset-mm=-1.2")),
    ("verify-nominal-json", ("verify", "--angle-deg", "0", "--offset-mm", "0", "--json")),
    ("verify-far", ("verify", "--angle-deg", "90", "--offset-mm", "1.2")),
    ("verify-spec", ("verify", "--spec", "mechanism.yaml", "--scenario", "scenario.json")),
    ("sweep", ("sweep", "--angles-deg", "0,30,60,90", "--offsets-mm=-1.2,0,1.2")),
    ("sweep-json", ("sweep", "--angles-deg", "0,45,90", "--offsets-mm", "0", "--json")),
    (
        "search-seed1",
        ("search", "--spec", "mechanism.yaml", "--budget", "12", "--seed", "1", "--output", "b1"),
    ),
    (
        "search-seed2-json",
        (
            "search",
            "--spec",
            "mechanism.yaml",
            "--budget",
            "12",
            "--seed",
            "2",
            "--output",
            "b2",
            "--json",
        ),
    ),  # fmt: skip
    (
        "search-sobol",
        (
            "search",
            "--spec",
            "mechanism.yaml",
            "--budget",
            "12",
            "--seed",
            "3",
            "--strategy",
            "sobol",
            "--output",
            "b3",
        ),
    ),  # fmt: skip
    ("replay", ("replay", "b1")),
    ("replay-json", ("replay", "b2", "--json")),
    ("report-markdown", ("report", "b1")),
    ("report-html", ("report", "b1", "--format", "html")),
)


def capture(
    directory: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> dict[str, dict[str, object]]:
    monkeypatch.chdir(directory)
    monkeypatch.setattr(search_mod, "time", SimpleNamespace(monotonic=lambda: 0.0))
    monkeypatch.setattr(v, "environment", lambda: dict(FIXED_ENVIRONMENT))
    captured: dict[str, dict[str, object]] = {}
    for name, argv in COMMANDS:
        code = arena_cli.main(list(argv), measure=oracle_measure)
        out, err = capsys.readouterr()
        captured[name] = {"argv": list(argv), "exit": code, "stdout": out, "stderr": err}
    return captured


def test_the_pin_commands_print_the_bytes_stored_before_the_assembly_pipeline(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    stored = json.loads(GOLDEN.read_text(encoding="utf-8"))
    assert [name for name, _ in COMMANDS] == list(stored), "the command list changed"
    now = capture(tmp_path, capsys, monkeypatch)
    for name in stored:
        assert now[name]["argv"] == stored[name]["argv"]
        assert now[name]["exit"] == stored[name]["exit"], name
        assert now[name]["stderr"] == stored[name]["stderr"], name
        assert now[name]["stdout"] == stored[name]["stdout"], name


def test_the_stored_pin_output_is_not_empty_and_covers_every_verdict_exit() -> None:
    stored = json.loads(GOLDEN.read_text(encoding="utf-8"))
    assert len(stored) == len(COMMANDS) == 14
    assert all(entry["stdout"] for entry in stored.values())
    assert {entry["exit"] for entry in stored.values()} >= {0, 1}


def test_the_pin_domain_stays_the_fixture_domain_after_an_assembly_check_in_the_process() -> None:
    for angle, offset in ((-0.001, 0.0), (90.001, 0.0), (45.0, -1.2001), (45.0, 1.2001)):
        with pytest.raises(v.InvalidScenario):
            v.validate_scenario(angle, offset)
    assert v.validate_scenario(0.0, -1.2).angle_deg == 0.0
    assert v.validate_scenario(90.0, 1.2).offset_mm == 1.2
    assert v.CHECKED_PAIR == ("pin", "obstacle")
