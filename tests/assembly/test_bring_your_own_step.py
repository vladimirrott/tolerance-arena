# SPDX-License-Identifier: EUPL-1.2
"""The bring-your-own-STEP page and the sample sidecars (issue 55), checked with no kernel.

``docs/bring-your-own-step.md`` quotes the printed output of real runs. The transcript of those
runs is ``tests/data/byos_walk.json`` and the native test ``test_bring_your_own_step_native.py``
repeats the runs and compares them with it. These tests compare the page with the transcript, so a
line or a number that no run printed fails here, and they check the sample sidecars against the
truth files and the STEP bytes.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

import pytest
from byos_doc import (
    ELISION,
    Block,
    command_blocks,
    normalise,
    numbers_in,
    page_problems,
    sed_expression,
    unexplained,
)
from byos_walk import (
    AGREEMENT_MM,
    DOC,
    EDITED_LINE,
    NAMES,
    NESTED_FILE,
    NESTED_SNIPPET,
    ROOT,
    VARYING,
    Step,
    load_transcript,
    recorded_steps,
    refusals,
    sample_sidecar,
    sample_step,
    truth,
)

from tolerance_arena.assembly import sidecar as sc
from tolerance_arena.assembly import step_import as si
from tolerance_arena.assembly import types as t

SAMPLES = ROOT / "assets" / "step-samples"
README = ROOT / "README.md"
DASHES = (chr(0x2014), chr(0x2013))  # the em dash and the en dash, which the writing rules ban

# Numbers on the page that are limits of the code or labels of the walk, not results of a run.
# Each comes from the code that enforces it, so a changed limit fails this test.
CONSTANTS = (
    0.0,
    1.0,
    2.0,  # exit statuses
    float(sc.MAX_PARTS),  # parts in one sidecar
    float(si.MAX_STEP_BYTES),  # bytes of one STEP file
    AGREEMENT_MM,  # how closely the kernel gap must match the sampled truth of a sample pose
)


# --- the sample sidecars ----------------------------------------------------------------------


@pytest.mark.parametrize("name", NAMES)
def test_the_sample_sidecar_pins_its_step_file_and_agrees_with_its_truth_file(name: str) -> None:
    text = (SAMPLES / f"{name}.assembly.yaml").read_text(encoding="utf-8")
    parsed = sc.parse_sidecar(text)
    document = truth(ROOT, name)
    digest = hashlib.sha256((SAMPLES / f"{name}.step").read_bytes()).hexdigest()
    assert [(p.id, p.file, p.sha256, p.solid) for p in parsed.parts] == [
        (part["id"], f"{name}.step", digest, part["step_label"]) for part in document["parts"]
    ]
    assert parsed.joint == t.JointSpec(**document["joint"])
    assert parsed.deviation == t.DeviationSpec(**document["deviation"])
    assert parsed.requirement == t.RequirementSpec(**document["requirement"])


# --- the page ---------------------------------------------------------------------------------


def page() -> str:
    return DOC.read_text(encoding="utf-8")


def test_the_page_states_the_limits_and_what_was_tested() -> None:
    text = page()
    lowered = text.lower()
    for needle in (
        "one joint",
        "one scalar deviation",
        "one checked pair",
        "solids only",
        "datums",
        "form tolerances",
        "not a certification",
        "nested assembly transforms",
        "written by the build123d kernel",
        "no vendor-exported file was tested",
        "arena assembly inspect",
        "arena assembly validate",
        "arena assembly verify",
        "arena assembly sweep",
        "arena assembly search",
        "arena assembly replay",
        "arena assembly report",
        "arena assembly export-meshes",
        "what you cannot do",
        "what the tool refuses",
    ):
        assert needle.lower() in lowered, f"docs/bring-your-own-step.md must state: {needle}"
    assert DASHES[0] not in text and DASHES[1] not in text, "no em or en dashes"


def test_the_page_says_which_values_repeat_and_which_vary() -> None:
    text = page()
    assert "deterministic" in text
    for name in VARYING:
        assert name in text, f"the page must name the value that varies: {name}"


def recorded_runs() -> dict[str, tuple[int, tuple[str, ...]]]:
    runs: dict[str, tuple[int, tuple[str, ...]]] = {}
    for steps in recorded_steps().values():
        for step in steps:
            assert step.command not in runs, f"two steps run {step.command}"
            runs[step.command] = (step.exit_code, step.printed())
    return runs


def test_every_command_block_of_the_page_matches_one_recorded_run_and_every_run_has_a_block() -> (
    None
):
    blocks = command_blocks(page())
    assert page_problems(blocks, recorded_runs(), lambda line: line) == []


def test_the_recorded_walk_holds_both_samples_every_step_and_the_exit_status_of_each() -> None:
    steps = load_transcript()["walk"]
    assert set(steps) == {*NAMES, "refusals", "limits"}
    for name in NAMES:
        assert [s["name"] for s in steps[name]] == [
            "inspect",
            "validate",
            "verify-nominal",
            "verify-planted",
            "sweep",
            "search",
            "replay",
            "report",
            "export",
        ]
        assert [s["exit_code"] for s in steps[name]] == [0, 0, 0, 1, 0, 1, 1, 0, 0], name
    assert [s["name"] for s in steps["refusals"]] == [
        *(case.name for case in refusals(ROOT)),
        "pose-out-of-range",
        "sweep-without-grid",
        "replay-edited-sidecar",
    ]
    assert {s["exit_code"] for s in steps["refusals"]} == {2}
    assert all(s["stdout"] == [] and s["stderr"] for s in steps["refusals"])
    assert [(s["name"], s["program"], s["exit_code"]) for s in steps["limits"]] == [
        ("nested-write", "python", 0),
        ("nested-inspect", "arena", 0),
    ]


def values_of(document: Any) -> list[float]:
    """Every number inside a JSON value."""
    if isinstance(document, bool):
        return []
    if isinstance(document, int | float):
        return [float(document)]
    if isinstance(document, dict):
        return [v for item in document.values() for v in values_of(item)]
    if isinstance(document, list):
        return [v for item in document for v in values_of(item)]
    return []


def numbers_of(text: str) -> list[float]:
    return [float(token) for token in numbers_in(text)]


def explaining_values(walk: dict[str, list[Step]], versions: dict[str, str]) -> list[float]:
    """The numbers a run printed or was given, the numbers in the sample files and the constants."""
    values = list(CONSTANTS)
    for steps in walk.values():
        for step in steps:
            values += numbers_of(" ".join([step.program, *step.argv, *step.printed()]))
    values += numbers_of(" ".join(versions.values()))
    for name in NAMES:
        values += values_of(truth(ROOT, name))
        values += numbers_of((ROOT / sample_sidecar(name)).read_text(encoding="utf-8"))
    return values


def recorded_values() -> list[float]:
    document = load_transcript()
    return explaining_values(recorded_steps(document), document["recorded_with"])


def test_every_number_of_the_page_appears_in_a_recorded_run_a_sample_file_or_a_constant() -> None:
    missing = unexplained(page(), recorded_values())
    assert missing == [], f"numbers that no run printed and no file holds: {missing}"


def test_the_number_audit_flags_a_number_that_no_run_printed() -> None:
    values = recorded_values()
    forged = page() + "\nThe gap fell to 0.123456789 mm and the budget was 77.\n"
    assert unexplained(forged, values) == ["0.123456789", "77"]
    assert unexplained("a gap of 1.2 mm", [1.1999999999999993]) == []
    assert unexplained("a gap of 1.3 mm", [1.1999999999999993]) == ["1.3"]
    assert unexplained("1e-5 mm", [1e-05]) == []
    assert unexplained("3 findings", [3.5]) == ["3"]
    assert unexplained("latency_s: 27.996957", []) == []
    assert unexplained("file: nested.step\nsize_bytes: 18422", []) == []
    assert unexplained("file: other.step\nsize_bytes: 18422", []) == ["18422"]


def test_the_block_check_flags_a_line_the_run_did_not_print_and_a_wrong_exit_status() -> None:
    runs = recorded_runs()
    blocks = command_blocks(page())
    victim = next(b for b in blocks if b.command.startswith("arena assembly verify"))
    command_runs = {victim.command: runs[victim.command]}
    changed = tuple(line.replace("native_gap_mm: ", "native_gap_mm: 9") for line in victim.lines)
    forged = Block(victim.command, changed, victim.exit_code)
    assert page_problems([forged], command_runs, lambda line: line)
    wrong_exit = Block(victim.command, victim.lines, victim.exit_code + 1)
    assert page_problems([wrong_exit], command_runs, lambda line: line)
    reordered = Block(victim.command, tuple(reversed(victim.lines)), victim.exit_code)
    assert page_problems([reordered], command_runs, lambda line: line)
    twice = [victim, victim]
    assert page_problems(twice, command_runs, lambda line: line) == [
        f"{victim.command}: the page shows it 2 times, not once"
    ]


def test_the_elision_marker_drops_lines_and_nothing_else() -> None:
    block = Block("arena x", ("a", ELISION, "c"), 0)
    assert page_problems([block], {"arena x": (0, ("a", "b", "c"))}, lambda s: s) == []
    assert page_problems([block], {"arena x": (0, ("a", "b"))}, lambda s: s) != []


def test_the_page_shows_the_edit_that_makes_each_refused_sidecar() -> None:
    text = page()
    for case in refusals(ROOT):
        if case.edit.kind == "replace":
            assert sed_expression(case.edit.old, case.edit.new) in text, case.name
        else:
            assert f"echo '{case.edit.new}' >>" in text, case.name
        assert f"{case.name}.assembly.yaml" in text
    assert f"echo '{EDITED_LINE}' >>" in text


def test_the_normaliser_keeps_what_repeats_and_replaces_what_varies() -> None:
    assert normalise("latency_s: 55.334919") == "latency_s: <varies>"
    assert normalise("wrote a.glb sha256=" + "ab" * 32) == "wrote a.glb sha256=<varies>"
    assert normalise("native_gap_mm: 1.1999999999999993") == normalise("native_gap_mm: 1.2")
    assert normalise("native_gap_mm: 1.2") != normalise("native_gap_mm: 1.3")
    assert normalise("minimum_mm: 2") == "minimum_mm: 2"
    assert normalise("bbox_min_mm=(-4.440892099e-16, 0)") == normalise("bbox_min_mm=(4.4e-16, 0)")
    digest = "sha256: " + "cd" * 32
    assert normalise(digest) == digest
    assert normalise("size_bytes: 7103", written_file=True) == "size_bytes: <varies>"
    assert normalise(digest, written_file=True) == "sha256: <varies>"
    assert normalise("solids: 1", written_file=True) == "solids: 1"


def test_the_transcript_names_the_build_it_was_recorded_with() -> None:
    document = load_transcript()
    assert set(document["recorded_with"]) == {
        "python",
        "build123d",
        "cadquery-ocp-novtk",
        "tolerance-arena",
    }
    assert document["varying"] == VARYING
    assert document["schema_version"] == 1


def test_the_page_shows_the_committed_sidecar_it_explains() -> None:
    shown = (SAMPLES / "latch-hook.assembly.yaml").read_text(encoding="utf-8").rstrip("\n")
    assert shown in page()


def test_the_page_explains_how_to_read_its_blocks() -> None:
    text = page()
    assert ELISION in text and "[exit N]" in text


def test_the_page_holds_the_script_that_writes_the_nested_file_and_the_edits_it_runs() -> None:
    text = page()
    assert NESTED_SNIPPET in text
    assert f"python {NESTED_FILE}" in text


def test_the_page_names_the_files_of_both_samples_and_their_sidecars() -> None:
    text = page()
    for name in NAMES:
        assert sample_step(name) in text and sample_sidecar(name) in text
        assert f"assets/step-samples/{name}.truth.json" in text


def test_the_committed_transcript_is_valid_json_with_two_samples_and_refusals() -> None:
    raw = (ROOT / "tests" / "data" / "byos_walk.json").read_text(encoding="utf-8")
    assert list(json.loads(raw)["walk"]) == [*NAMES, "refusals", "limits"]


# --- the README -------------------------------------------------------------------------------


def test_the_readme_links_the_page_and_states_the_limits() -> None:
    text = README.read_text(encoding="utf-8")
    assert "docs/bring-your-own-step.md" in text
    section = text.split("## Bring your own STEP", 1)[1].split("\n## ", 1)[0]
    for needle in ("one joint", "one checked pair", "not a certification", "no vendor-exported"):
        assert needle in section, needle
    assert DASHES[0] not in section and DASHES[1] not in section
