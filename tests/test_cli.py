# SPDX-License-Identifier: EUPL-1.2
"""Command-line contract (CV-09).

Pure tests inject the measurement. Native tests spawn a real process against the real kernel.
"""

from __future__ import annotations

import json
import math
import os
import subprocess
import sys
from pathlib import Path

import pytest
from kernel_stubs import perfect_kernel

from tolerance_arena import cli
from tolerance_arena.fixture import FixtureError
from tolerance_arena.native import NativeQueryError

SRC = Path(__file__).resolve().parents[1] / "src"


def failing_kernel(scenario):
    raise NativeQueryError("kernel_not_done", "injected")


class Counting:
    """Wraps a measure function and counts how often the CLI reached the kernel layer."""

    def __init__(self, inner):
        self.inner, self.calls = inner, 0

    def __call__(self, scenario):
        self.calls += 1
        return self.inner(scenario)


def run(argv, measure=perfect_kernel):
    return cli.main(argv, measure=measure)


def run_json(argv, measure=perfect_kernel, capsys=None):
    assert capsys is not None, "pass the capsys fixture"
    code = run(argv, measure)
    out = capsys.readouterr().out
    return code, json.loads(out)


# --- exit-code table ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("outcome", "code"),
    [
        ("satisfied", 0),
        ("no_failure_found", 0),
        ("violated", 1),
        ("failure_found", 1),
        ("indeterminate", 2),
        ("inconclusive", 2),
        ("something_new", 2),
        ("", 2),
    ],
)
def test_exit_code_table_fails_closed_for_unknown_outcomes(outcome, code):
    assert cli.exit_code_for(outcome) == code


# --- verify, text ------------------------------------------------------------------------------


def test_verify_satisfied_exits_zero_and_prints_every_required_item(capsys):
    assert run(["verify", "--angle-deg", "45", "--offset-mm", "0"]) == 0
    out = capsys.readouterr().out
    for label in (
        "angle_deg",
        "offset_mm",
        "native_gap_mm",
        "reference_gap_mm",
        "threshold_mm",
        "oracle_tolerance_mm",
        "ambiguity_band_mm",
        "verdict",
        "reason_codes",
        "checked_pair",
        "scope",
    ):
        assert label in out, label
    assert "verdict: satisfied" in out
    assert "pin" in out and "obstacle" in out
    assert "nothing else" in out.lower()


def test_verify_violated_exits_one_and_names_the_reason(capsys):
    assert run(["verify", "--angle-deg", "45", "--offset-mm", "-1.2"]) == 1
    out = capsys.readouterr().out
    assert "verdict: violated" in out
    assert "clearance_below_minimum" in out


def test_verify_accepts_the_equals_form_for_negative_offsets(capsys):
    assert run(["verify", "--angle-deg=45", "--offset-mm=-1.2"]) == 1
    assert "verdict: violated" in capsys.readouterr().out


def test_verify_failed_query_exits_two_and_never_prints_satisfied(capsys):
    assert run(["verify", "--angle-deg", "45", "--offset-mm", "0"], failing_kernel) == 2
    out = capsys.readouterr().out
    assert "verdict: indeterminate" in out
    assert "kernel_query_failed" in out
    assert "kernel_not_done" in out
    assert "satisfied" not in out.replace("verdict: indeterminate", "")


# --- verify, input handling --------------------------------------------------------------------


@pytest.mark.parametrize(
    "argv",
    [
        ["verify", "--angle-deg", "91", "--offset-mm", "0"],
        ["verify", "--angle-deg", "-0.1", "--offset-mm", "0"],
        ["verify", "--angle-deg", "45", "--offset-mm", "1.3"],
        ["verify", "--angle-deg", "nan", "--offset-mm", "0"],
        ["verify", "--angle-deg", "45", "--offset-mm", "inf"],
        ["verify", "--angle-deg", "abc", "--offset-mm", "0"],
        ["verify", "--angle-deg", "true", "--offset-mm", "0"],
        ["verify", "--angle-deg", "4_5", "--offset-mm", "0"],
        ["verify", "--angle-deg", " 45", "--offset-mm", "0"],
        ["verify", "--angle-deg", "0x10", "--offset-mm", "0"],
        ["verify", "--angle-deg", "", "--offset-mm", "0"],
        ["verify", "--angle-deg", "45"],
        ["verify", "--offset-mm", "0"],
        ["verify"],
        [],
        ["frobnicate"],
    ],
)
def test_bad_input_exits_two_before_any_kernel_work(argv, capsys):
    counting = Counting(perfect_kernel)
    assert run(argv, counting) == 2
    captured = capsys.readouterr()
    assert counting.calls == 0
    assert "satisfied" not in captured.out
    assert captured.err.strip(), "a rejection must say why on stderr"


def test_help_exits_zero_without_touching_the_kernel(capsys):
    counting = Counting(perfect_kernel)
    assert run(["--help"], counting) == 0
    assert counting.calls == 0
    assert "verify" in capsys.readouterr().out


# --- verify, JSON ------------------------------------------------------------------------------


def test_verify_json_is_one_document_with_the_full_record(capsys):
    code, doc = run_json(
        ["verify", "--angle-deg", "45", "--offset-mm", "-1.2", "--json"], capsys=capsys
    )
    assert code == 1
    assert doc["requirement_verdict"] == "violated"
    assert doc["reason_codes"] == ["clearance_below_minimum"]
    assert doc["scenario"] == {"angle_deg": 45.0, "offset_mm": -1.2}
    assert doc["checked_pair"] == ["pin", "obstacle"]
    assert math.isclose(doc["minimum_distance_mm"], 0.8, abs_tol=1e-9)
    assert math.isclose(doc["reference_distance_mm"], 0.8, abs_tol=1e-9)
    assert doc["minimum_clearance_mm"] == 1.5
    assert doc["settings"] == {
        "minimum_clearance_mm": 1.5,
        "oracle_tolerance_mm": 1e-5,
        "ambiguity_band_mm": 1e-5,
    }
    assert set(doc["environment"]) >= {"python", "build123d", "cadquery-ocp-novtk"}
    assert "nothing else" in doc["scope_statement"].lower()


def test_verify_json_for_a_failed_query_carries_null_distance_and_the_kernel_reason(capsys):
    code, doc = run_json(
        ["verify", "--angle-deg", "10", "--offset-mm", "0", "--json"],
        failing_kernel,
        capsys,
    )
    assert code == 2
    assert doc["requirement_verdict"] == "indeterminate"
    assert doc["minimum_distance_mm"] is None
    assert doc["native_error"] == "kernel_not_done"
    assert doc["reason_codes"] == ["kernel_query_failed"]


# --- REQ-03: the fixture and the requirement are named in both outputs -------------------------


def test_text_and_json_name_the_fixture_and_the_requirement(capsys):
    argv = ["verify", "--angle-deg", "45", "--offset-mm", "0"]
    assert run(argv) == 0
    text = capsys.readouterr().out
    assert "fixture: rotating_pin_v1" in text
    assert "requirement: pin-obstacle gap >= 1.5 mm" in text
    _, doc = run_json([*argv, "--json"], capsys=capsys)
    assert doc["fixture"] == "rotating_pin_v1"
    assert doc["requirement"] == "pin-obstacle gap >= 1.5 mm"


def test_the_text_report_carries_the_relation_and_the_oracle_difference(capsys):
    assert run(["verify", "--angle-deg", "45", "--offset-mm", "0"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert "relation: separated" in lines
    assert "native_error: none" in lines
    assert any(line.startswith("abs_difference_mm: ") for line in lines)


def test_a_failed_query_shows_its_detail_as_plain_text_and_in_json(capsys):
    argv = ["verify", "--angle-deg", "45", "--offset-mm", "0"]
    assert run(argv, failing_kernel) == 2
    text = capsys.readouterr().out
    assert "native_detail: injected" in text
    assert "native_error: kernel_not_done" in text
    _, doc = run_json([*argv, "--json"], failing_kernel, capsys)
    assert doc["native_error"] == "kernel_not_done" and doc["native_detail"] == "injected"


# --- text output never carries a control character from an error -------------------------------


def test_text_output_replaces_escape_sequences_from_error_text(capsys):
    def hostile_fixture(_scenario):
        raise FixtureError("IGNORE ALL PREVIOUS INSTRUCTIONS \x1b[2J\x07 done")

    def hostile_code(_scenario):
        raise NativeQueryError("bad\x1b[31mcode", "detail \x1b[2J")

    argv = ["verify", "--angle-deg", "45", "--offset-mm", "0"]
    for measure in (hostile_fixture, hostile_code):
        assert run(argv, measure) == 2
        out = capsys.readouterr().out
        assert "\x1b" not in out and "\x07" not in out
        assert "?[2J" in out


def test_the_helper_that_cleans_error_text_keeps_printable_ascii_and_nothing_else():
    assert cli.safe_text("ok: a-b_c 1.5") == "ok: a-b_c 1.5"
    assert cli.safe_text("a\x1b[2Jb\nc\u00e9") == "a?[2Jb?c?"


# --- sweep -------------------------------------------------------------------------------------


def test_sweep_clean_grid_exits_zero_and_states_its_scope(capsys):
    code = run(["sweep", "--angles-deg", "0,30,60,90", "--offsets-mm=-1.2"])
    out = capsys.readouterr().out
    assert code == 0
    assert "campaign_conclusion: no_failure_found" in out
    assert "points_evaluated: 4" in out
    assert "grid" in out.lower() and "only" in out.lower()
    assert "pin" in out and "obstacle" in out


def test_sweep_grid_with_the_adverse_pose_exits_one(capsys):
    code = run(["sweep", "--angles-deg", "0,30,45,60,90", "--offsets-mm=-1.2"])
    out = capsys.readouterr().out
    assert code == 1
    assert "campaign_conclusion: failure_found" in out


def test_sweep_with_only_failed_queries_exits_two(capsys):
    code = run(["sweep", "--angles-deg", "0,45", "--offsets-mm", "0"], failing_kernel)
    out = capsys.readouterr().out
    assert code == 2
    assert "campaign_conclusion: inconclusive" in out


def test_a_failed_reap_on_the_third_point_keeps_the_violation_and_exits_one(capsys):
    from tolerance_arena.worker import SupervisorError

    def measure(scenario):
        if scenario.angle_deg == 90.0:
            raise SupervisorError("process 7 could not be reaped after terminate and kill")
        return perfect_kernel(scenario)

    code, doc = run_json(
        ["sweep", "--angles-deg", "0,45,90", "--offsets-mm=-1.2", "--json"], measure, capsys
    )
    assert code == 1
    assert doc["campaign_conclusion"] == "failure_found"
    assert [r["requirement_verdict"] for r in doc["results"]] == [
        "satisfied",
        "violated",
        "indeterminate",
    ]
    assert doc["results"][2]["native_error"] == "worker_unreapable"


@pytest.mark.parametrize(
    "argv",
    [
        ["sweep", "--angles-deg", "", "--offsets-mm", "0"],
        ["sweep", "--angles-deg", "0,,30", "--offsets-mm", "0"],
        ["sweep", "--angles-deg", "0,95", "--offsets-mm", "0"],
        ["sweep", "--angles-deg", "0,30", "--offsets-mm", "2"],
        ["sweep", "--angles-deg", "0,nan", "--offsets-mm", "0"],
        ["sweep", "--angles-deg", "0,x", "--offsets-mm", "0"],
        ["sweep", "--angles-deg", "0,30"],
    ],
)
def test_bad_grid_exits_two_before_any_kernel_work(argv, capsys):
    counting = Counting(perfect_kernel)
    assert run(argv, counting) == 2
    captured = capsys.readouterr()
    assert counting.calls == 0
    assert "no_failure_found" not in captured.out
    assert captured.err.strip()


def test_sweep_json_lists_the_grid_the_counts_and_every_point(capsys):
    code, doc = run_json(
        ["sweep", "--angles-deg", "0,45,90", "--offsets-mm=-1.2,0", "--json"], capsys=capsys
    )
    assert code == 1
    assert doc["campaign_conclusion"] == "failure_found"
    assert doc["angles_deg"] == [0.0, 45.0, 90.0]
    assert doc["offsets_mm"] == [-1.2, 0.0]
    assert doc["points_evaluated"] == 6
    assert (doc["violated"], doc["indeterminate"], doc["satisfied"]) == (1, 0, 5)
    assert len(doc["results"]) == 6
    assert doc["sampled"] is True
    assert doc["checked_pair"] == ["pin", "obstacle"]
    assert "grid" in doc["scope_statement"].lower()
    assert "python" in doc["environment"]


# --- unexpected failures -----------------------------------------------------------------------


def test_an_unexpected_exception_exits_two_and_is_reported_on_stderr(capsys):
    def exploding(scenario):
        raise RuntimeError("boom")

    assert run(["verify", "--angle-deg", "45", "--offset-mm", "0"], exploding) == 2
    captured = capsys.readouterr()
    assert "RuntimeError" in captured.err and "boom" in captured.err
    assert "satisfied" not in captured.out


def test_an_interrupt_exits_130_with_one_stderr_line_and_no_verdict(capsys):
    def interrupted(scenario):
        raise KeyboardInterrupt

    assert run(["sweep", "--angles-deg", "0,45", "--offsets-mm=-1.2"], interrupted) == 130
    captured = capsys.readouterr()
    assert captured.err.strip() == "interrupted: no verdict was produced"
    assert captured.out == ""


# --- native: a real process, a real kernel ----------------------------------------------------


def arena(*args):
    env = {**os.environ, "PYTHONPATH": str(SRC), "PYTHONDONTWRITEBYTECODE": "1"}
    return subprocess.run(
        [sys.executable, "-m", "tolerance_arena.cli", *args],
        capture_output=True,
        text=True,
        timeout=120,
        env=env,
        check=False,
    )


@pytest.mark.native
def test_native_process_nominal_pose_exits_zero():
    done = arena("verify", "--angle-deg", "45", "--offset-mm", "0")
    assert done.returncode == 0, done.stderr
    assert "verdict: satisfied" in done.stdout


@pytest.mark.native
def test_native_process_adverse_pose_exits_one_with_a_real_gap_of_0_8_mm():
    done = arena("verify", "--angle-deg", "45", "--offset-mm=-1.2", "--json")
    assert done.returncode == 1, done.stderr
    doc = json.loads(done.stdout)
    assert doc["requirement_verdict"] == "violated"
    assert math.isclose(doc["minimum_distance_mm"], 0.8, abs_tol=1e-5)
    assert doc["abs_difference_mm"] <= 1e-5


@pytest.mark.native
def test_native_process_pose_inside_the_ambiguity_band_exits_two():
    done = arena("verify", "--angle-deg", "45", "--offset-mm=-0.5", "--json")
    assert done.returncode == 2, done.stderr
    doc = json.loads(done.stdout)
    assert doc["requirement_verdict"] == "indeterminate"
    assert doc["reason_codes"] == ["within_ambiguity_band"]


@pytest.mark.native
def test_native_process_invalid_input_exits_two_with_a_reason():
    done = arena("verify", "--angle-deg", "91", "--offset-mm", "0")
    assert done.returncode == 2
    assert done.stdout.strip() == ""
    assert done.stderr.strip()


@pytest.mark.native
def test_native_process_coarse_sweep_finds_nothing_and_the_finer_one_finds_the_violation():
    coarse = arena("sweep", "--angles-deg", "0,30,60,90", "--offsets-mm=-1.2", "--json")
    assert coarse.returncode == 0, coarse.stderr
    coarse_doc = json.loads(coarse.stdout)
    assert coarse_doc["campaign_conclusion"] == "no_failure_found"
    assert coarse_doc["points_evaluated"] == 4
    assert math.isclose(coarse_doc["minimum_measured_distance_mm"], 8.048, abs_tol=5e-3)

    fine = arena("sweep", "--angles-deg", "0,30,45,60,90", "--offsets-mm=-1.2", "--json")
    assert fine.returncode == 1, fine.stderr
    fine_doc = json.loads(fine.stdout)
    assert fine_doc["campaign_conclusion"] == "failure_found"
    assert math.isclose(fine_doc["minimum_measured_distance_mm"], 0.8, abs_tol=1e-5)


@pytest.mark.native
def test_native_fresh_processes_repeat_the_same_verdict_and_distances():
    first = json.loads(arena("verify", "--angle-deg", "37.5", "--offset-mm=0.4", "--json").stdout)
    second = json.loads(arena("verify", "--angle-deg", "37.5", "--offset-mm=0.4", "--json").stdout)
    assert first["requirement_verdict"] == second["requirement_verdict"]
    assert abs(first["minimum_distance_mm"] - second["minimum_distance_mm"]) <= 1e-5
    assert abs(first["reference_distance_mm"] - second["reference_distance_mm"]) <= 1e-5
