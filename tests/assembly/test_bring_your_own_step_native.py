# SPDX-License-Identifier: EUPL-1.2
"""The walk of ``docs/bring-your-own-step.md`` on the real kernel (issue 55).

The module runs every command of the page once, as ``python -m tolerance_arena.cli ...`` in its own
process inside an empty directory that holds a copy of ``assets/step-samples/``. The tests compare
those runs with the recorded transcript, the page and the truth files of the samples. A fast test
(``test_bring_your_own_step.py``) compares the page with the transcript, so the page, the
transcript and a live run agree.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import pytest
from byos_doc import command_blocks, normalise, page_problems, unexplained
from byos_walk import (
    AGREEMENT_MM,
    DOC,
    NAMES,
    NESTED_STEP,
    ROOT,
    RUN_DIR,
    SAMPLE_DIR,
    Step,
    finding_pose,
    recorded_steps,
    recorded_with,
    run_walk,
    truth,
)
from test_bring_your_own_step import explaining_values

pytestmark = pytest.mark.native

EXPORT_GAP_MM = 1e-6
BOX_TOLERANCE_MM = 1e-6


def sample_files() -> dict[str, str]:
    return {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted((ROOT / SAMPLE_DIR).iterdir())
    }


@pytest.fixture(scope="module")
def live(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, dict[str, list[Step]]]:
    """Run the whole walk once. The committed sample folder must come out as it went in."""
    before = sample_files()
    work = tmp_path_factory.mktemp("byos")
    walk = run_walk(work)
    assert sample_files() == before, "the walk changed a committed sample file"
    return work, walk


@pytest.mark.parametrize("key", [*NAMES, "refusals", "limits"])
def test_the_live_run_prints_what_the_transcript_recorded(
    key: str, live: tuple[Path, dict[str, list[Step]]]
) -> None:
    recorded = recorded_steps()[key]
    _, walk = live
    assert [s.name for s in walk[key]] == [s.name for s in recorded]
    for now, then in zip(walk[key], recorded, strict=True):
        assert now.argv == then.argv, now.name
        assert now.exit_code == then.exit_code, (now.name, now.stdout, now.stderr)
        written = now.name == "nested-inspect"
        assert now.program == then.program, now.name
        assert [normalise(line, written_file=written) for line in now.stdout] == [
            normalise(line, written_file=written) for line in then.stdout
        ], now.name
        assert [normalise(line) for line in now.stderr] == [
            normalise(line) for line in then.stderr
        ], now.name


def live_runs(walk: dict[str, list[Step]]) -> dict[str, tuple[int, tuple[str, ...]]]:
    return {step.command: (step.exit_code, step.printed()) for s in walk.values() for step in s}


def test_the_page_matches_the_live_run_line_for_line_and_number_for_number(
    live: tuple[Path, dict[str, list[Step]]],
) -> None:
    _, walk = live
    text = DOC.read_text(encoding="utf-8")
    assert page_problems(command_blocks(text), live_runs(walk), normalise) == []
    missing = unexplained(text, explaining_values(walk, recorded_with()))
    assert missing == [], f"numbers that this run did not print and no file holds: {missing}"


@pytest.mark.parametrize("name", NAMES)
def test_the_planted_pose_reads_below_the_requirement_and_agrees_with_the_truth_file(
    name: str, live: tuple[Path, dict[str, list[Step]]]
) -> None:
    _, walk = live
    steps = {step.name: step for step in walk[name]}
    document = truth(ROOT, name)
    planted = document["planted"]
    minimum = document["requirement"]["minimum_mm"]
    nominal = steps["verify-nominal"]
    assert nominal.exit_code == 0 and "verdict: satisfied" in nominal.stdout
    verify = steps["verify-planted"]
    assert verify.exit_code == 1 and "verdict: violated" in verify.stdout
    gap = float(next(x for x in verify.stdout if x.startswith("native_gap_mm:")).split()[1])
    assert gap < minimum
    assert abs(gap - planted["gap_mm"]) < AGREEMENT_MM
    sweep = steps["sweep"]
    assert (
        "campaign_conclusion: no_failure_found" in sweep.stdout and "satisfied: 4" in sweep.stdout
    )


@pytest.mark.parametrize("name", NAMES)
def test_the_search_replay_report_and_export_agree_on_one_finding(
    name: str, live: tuple[Path, dict[str, list[Step]]]
) -> None:
    work, walk = live
    steps = {step.name: step for step in walk[name]}
    document = truth(ROOT, name)
    minimum = document["requirement"]["minimum_mm"]
    search, replay, report, export = (
        steps["search"],
        steps["replay"],
        steps["report"],
        steps["export"],
    )
    assert search.exit_code == 1 and "conclusion: failure_found" in search.stdout
    q, delta = finding_pose(search)
    finding_gap = min(
        float(line.split("native_gap_mm=")[1].split()[0])
        for line in search.stdout
        if "verdict=violated" in line
    )
    assert finding_gap < minimum
    assert replay.exit_code == 1 and "replay: match" in replay.stdout
    stored = next(x for x in replay.stdout if x.startswith("stored_distance_mm:")).split()[1]
    assert abs(float(stored) - finding_gap) < EXPORT_GAP_MM
    assert report.exit_code == 0 and any(
        "independent second measurement" in x for x in report.stdout
    )
    assert export.exit_code == 0
    assert export.argv[export.argv.index("--q") + 1] == q
    assert f"--delta-mm={delta}" in export.argv
    manifest = json.loads(
        (work / RUN_DIR / f"{name}-pose" / "manifest.json").read_text(encoding="utf-8")
    )
    measured = manifest["pose"]["measurement"]["distance_mm"]
    assert abs(measured - finding_gap) < EXPORT_GAP_MM
    assert [piece["name"] for piece in manifest["pieces"]] == [
        part["id"] for part in document["parts"]
    ]
    assert (work / RUN_DIR / name / "manifest.json").is_file()


def test_every_refusal_exits_two_prints_to_standard_error_and_measures_nothing(
    live: tuple[Path, dict[str, list[Step]]],
) -> None:
    _, walk = live
    for step in walk["refusals"]:
        assert step.exit_code == 2, step.name
        assert step.stdout == () and step.stderr, step.name
        assert not any("native_gap_mm" in line for line in step.printed()), step.name


def test_a_solid_inside_a_placed_sub_assembly_is_listed_without_its_placement(
    live: tuple[Path, dict[str, list[Step]]],
) -> None:
    """Pins a limit the page states: the importer does not apply a nested placement.

    The file puts the sub-assembly at x = 100. The kernel's own reader puts the solid at x from 95
    to 105, and ``inspect`` lists it at x from -5 to 5. If the importer starts to apply the
    placement, this test and the page change together.
    """
    work, walk = live
    steps = {step.name: step for step in walk["limits"]}
    assert steps["nested-write"].stdout == ("build123d import_step, x from 95 to 105",)
    assert "CARTESIAN_POINT('',(100.,0.,0.))" in (work / NESTED_STEP).read_text(encoding="utf-8")
    listed = [line for line in steps["nested-inspect"].stdout if "name='inner'" in line]
    assert len(listed) == 1
    assert "bbox_min_mm=(-5, -5, -5) bbox_max_mm=(5, 5, 5)" in listed[0]


@pytest.mark.parametrize("name", NAMES)
def test_inspect_lists_each_sample_solid_with_the_box_of_its_truth_file(
    name: str, live: tuple[Path, dict[str, list[Step]]]
) -> None:
    """The samples hold no nested placement, so the listed boxes are the truth-file boxes."""
    _, walk = live
    inspect = next(step for step in walk[name] if step.name == "inspect")
    listed = [line for line in inspect.stdout if line.startswith("  [")]
    parts = truth(ROOT, name)["parts"]
    assert len(listed) == len(parts)
    for line, part in zip(listed, parts, strict=True):
        assert f"name={part['step_label']!r}" in line
        boxes = line.split("bbox_min_mm=")[1]
        numbers = [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?(?:e-?\d+)?", boxes)]
        box = part["bounding_box_mm"]
        assert numbers == pytest.approx([*box["min"], *box["max"]], abs=BOX_TOLERANCE_MM)
