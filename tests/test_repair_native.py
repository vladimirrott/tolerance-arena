# SPDX-License-Identifier: EUPL-1.2
"""Real-kernel proof for issue 16: design regeneration, paired validation and offline replay."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from test_repair import SOURCE_ID, SOURCE_SCENARIO, policy_for

from tolerance_arena import fixture, repair, repair_policy, verify
from tolerance_arena.kernel_types import NativeMeasurement
from tolerance_arena.oracle import reference_clearance_mm

pytestmark = pytest.mark.native

SRC = str(Path(__file__).resolve().parents[1] / "src")


def real_measure(scenario: verify.Scenario, radius: float) -> NativeMeasurement:
    return verify.measure_scenario(scenario, nominal_radius_mm=radius)


class CountingMeasure:
    def __init__(self) -> None:
        self.calls: list[tuple[float, float, float]] = []

    def __call__(self, scenario: verify.Scenario, radius: float) -> NativeMeasurement:
        self.calls.append((scenario.angle_deg, scenario.offset_mm, radius))
        return real_measure(scenario, radius)


def native_campaign(measure):
    policy = policy_for()
    original = repair_policy.original_revision(policy)
    result = repair.evaluate_design(
        SOURCE_SCENARIO,
        46.0,
        policy=policy,
        design=original,
        comparison_case_id=repair.comparison_case_id(SOURCE_SCENARIO),
        attempt_id=repair.attempt_id("native-source"),
        measure=measure,
    )
    source = repair.SourceCase(
        counterexample_id=SOURCE_ID,
        scenario=SOURCE_SCENARIO,
        result=result,
    )
    return repair.create_campaign(policy=policy, original=original, source=source)


def proposed(campaign, value=46.8):
    proposal = repair.proposal_from_values(
        campaign,
        binding_id="obstacle_placement_radius",
        new_nominal_value_mm=value,
        rationale="Increase the declared radius for the cited source case.",
        evidence_ids=(campaign.source.result.result_id,),
        provenance="model",
    )
    return repair.with_proposal(campaign, proposal)


def test_the_real_kernel_measures_the_original_and_candidate_source_cases():
    measure = CountingMeasure()
    campaign = native_campaign(measure)
    campaign = repair.screen_source_case(proposed(campaign), measure)
    screening = campaign.source_screening
    assert screening is not None
    assert screening.original_gap_mm == pytest.approx(0.8, abs=1e-9)
    assert screening.candidate_gap_mm == pytest.approx(1.6, abs=1e-9)
    assert screening.source_case_fixed is True
    assert len(measure.calls) == 2
    assert screening.original_result.clearance.reference_distance_mm == pytest.approx(0.8)
    assert screening.candidate_result is not None
    assert screening.candidate_result.clearance.reference_distance_mm == pytest.approx(1.6)
    assert screening.candidate_result.clearance.abs_difference_mm <= 1e-5


def test_the_real_candidate_geometry_has_the_declared_placement_and_displacement():
    original = fixture.build_obstacle(-1.2, 46.0)
    candidate = fixture.build_obstacle(-1.2, 46.8)
    old_center = original.center()
    new_center = candidate.center()
    expected = 0.8 / 2**0.5
    assert new_center.X - old_center.X == pytest.approx(expected, abs=1e-9)
    assert new_center.Y - old_center.Y == pytest.approx(expected, abs=1e-9)
    assert new_center.Z == pytest.approx(old_center.Z, abs=1e-12)
    assert candidate.volume == pytest.approx(original.volume, rel=1e-12)


def test_the_real_paired_plan_runs_180_fresh_queries_and_replays_in_a_fresh_process(tmp_path):
    measure = CountingMeasure()
    campaign = native_campaign(measure)
    campaign = repair.screen_source_case(proposed(campaign), measure)
    campaign = repair.select_candidate(campaign)
    before = len(measure.calls)
    campaign = repair.run_paired_validation(campaign, measure)
    assert len(measure.calls) - before == 180
    paired = campaign.paired_validation
    assert paired is not None
    assert paired.execution == "completed"
    assert paired.original.outcome == "failure_found"
    assert paired.candidate.outcome == "no_failure_found"
    assert paired.original.completed == paired.candidate.completed == 90
    assert paired.original.failed == paired.candidate.failed == 0
    assert paired.original.missing == paired.candidate.missing == 0
    assert paired.candidate.guard_outcome == "met"

    bundle = tmp_path / "comparison"
    repair.write_bundle(bundle, campaign, model_metadata={"driver": "native-test"})
    code = (
        "import sys; sys.path.insert(0, sys.argv[1]); "
        "from tolerance_arena.cli import main; "
        "sys.argv = [sys.argv[0], *sys.argv[2:]]; raise SystemExit(main())"
    )
    done = subprocess.run(
        [
            sys.executable,
            "-I",
            "-c",
            code,
            SRC,
            "repair-replay",
            str(bundle),
            "--in-process",
            "--json",
        ],
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    document = json.loads(done.stdout)
    assert document["matched"] is True, document["mismatches"]
    assert document["complete"] is True
    assert document["model_required"] is False
    assert document["original_results"] == 91
    assert document["candidate_results"] == 91
    assert document["source_case_fixed"] is True
    assert document["original_outcome"] == "failure_found"
    assert document["candidate_outcome"] == "no_failure_found"
    assert "nothing else" in document["scope_statement"].lower()


def test_the_real_threshold_case_is_indeterminate_not_fixed():
    measure = CountingMeasure()
    campaign = native_campaign(measure)
    campaign = repair.screen_source_case(proposed(campaign, 46.7), measure)
    screening = campaign.source_screening
    assert screening is not None
    assert screening.candidate_gap_mm == pytest.approx(1.5, abs=1e-9)
    assert screening.candidate_result is not None
    assert screening.candidate_result.clearance.requirement_verdict == "indeterminate"
    assert screening.candidate_result.clearance.reason_codes == ("within_ambiguity_band",)
    assert screening.source_case_fixed is None
    assert screening.candidate_result.clearance.reference_distance_mm == pytest.approx(1.5)
    assert reference_clearance_mm(45.0, -1.2, 46.7) == pytest.approx(1.5)
