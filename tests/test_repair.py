# SPDX-License-Identifier: EUPL-1.2
"""Reviewed AI repair proposal, paired validation and offline replay (issue 16).

Fast tests use an analytic stand-in for the native query. They exercise the controller rules,
identity, budget, result separation and bundle contract; the native gate uses the real kernel.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tolerance_arena import hashing, repair, repair_policy, verify
from tolerance_arena.kernel_types import NativeMeasurement
from tolerance_arena.oracle import reference_clearance_mm

SOURCE_SCENARIO = verify.Scenario(angle_deg=45.0, offset_mm=-1.2)
SOURCE_ID = "cx-source-1"


class DesignOracle:
    """A deterministic stand-in for the kernel, aware of the candidate design radius."""

    def __init__(self, *, fail_at: int | None = None) -> None:
        self.calls: list[tuple[float, float, float]] = []
        self.fail_at = fail_at

    def __call__(self, scenario: verify.Scenario, radius: float) -> NativeMeasurement:
        self.calls.append((scenario.angle_deg, scenario.offset_mm, radius))
        if self.fail_at is not None and len(self.calls) == self.fail_at:
            from tolerance_arena.kernel_types import NativeQueryError

            raise NativeQueryError("kernel_not_done", "injected native failure")
        gap = reference_clearance_mm(scenario.angle_deg, scenario.offset_mm, radius)
        return NativeMeasurement(gap, (0.0, 0.0, 0.0), (gap, 0.0, 0.0), False, 1)


class BiasedOracle(DesignOracle):
    """A stand-in for a different numerical environment: every gap is shifted."""

    def __call__(self, scenario: verify.Scenario, radius: float) -> NativeMeasurement:
        measurement = super().__call__(scenario, radius)
        return NativeMeasurement(
            measurement.distance_mm + 0.25,
            measurement.point_on_first_mm,
            measurement.point_on_second_mm,
            measurement.inner_solution,
            measurement.solution_count,
        )


def policy_for(source_scenario=SOURCE_SCENARIO, *, bindings=None, note=None):
    planned = repair.planned_validation_cases(source_scenario)
    kwargs = {
        "frozen_validation": repair_policy.freeze_validation_cases(
            [case.validation_case() for case in planned]
        )
    }
    if bindings is not None:
        kwargs["allowed_bindings"] = bindings
    if note is not None:
        kwargs["design_note"] = note
    return repair_policy.default_policy(**kwargs)


def make_campaign(*, bindings=None, note=None, source_scenario=SOURCE_SCENARIO):
    policy = policy_for(source_scenario, bindings=bindings, note=note)
    original = repair_policy.original_revision(
        policy,
        values={"pin_radius": 2.0} if bindings is not None else None,
    )
    measure = DesignOracle()
    comparison_id = repair.comparison_case_id(source_scenario)
    result = repair.evaluate_design(
        source_scenario,
        46.0,
        policy=policy,
        design=original,
        comparison_case_id=comparison_id,
        attempt_id=repair.attempt_id("source-original", SOURCE_ID),
        measure=measure,
    )
    source = repair.SourceCase(
        counterexample_id=SOURCE_ID,
        scenario=source_scenario,
        result=result,
    )
    campaign = repair.create_campaign(policy=policy, original=original, source=source)
    return campaign, measure


def propose(campaign, value=46.8, *, binding_id="obstacle_placement_radius", rationale=None):
    source_id = campaign.source.result.result_id
    return repair.proposal_from_values(
        campaign,
        binding_id=binding_id,
        new_nominal_value_mm=value,
        rationale=rationale or "Increase the declared nominal radius for the cited source case.",
        evidence_ids=(source_id,),
        provenance="model",
    )


def reviewed(campaign, value=46.8):
    proposal = propose(campaign, value)
    review = repair.review_proposal(proposal, campaign)
    return repair.with_proposal(campaign, proposal), review


def screened(campaign, value=46.8, *, measure=None):
    campaign, _ = reviewed(campaign, value)
    return repair.screen_source_case(campaign, measure)


def compared(campaign, *, measure=None, stop_after=None):
    campaign = screened(campaign, measure=measure)
    campaign = repair.select_candidate(campaign)
    started = len(measure.calls) if measure is not None else 0
    should_stop = None
    if stop_after is not None:

        def should_stop() -> bool:
            return len(measure.calls) - started >= stop_after

    return repair.run_paired_validation(campaign, measure, should_stop=should_stop)


def reseal_bundle(directory: Path, *, mutate) -> None:
    comparison_path = directory / repair.COMPARISON_FILE
    document = json.loads(comparison_path.read_text())
    mutate(document)
    comparison_path.write_text(json.dumps(document, indent=2, allow_nan=False) + "\n")
    manifest_path = directory / repair.MANIFEST_FILE
    manifest = json.loads(manifest_path.read_text())
    for name in manifest["files"]:
        manifest["files"][name] = repair.file_sha256(directory / name)
    manifest["seal"] = ""
    sealed = repair.Manifest.model_validate(manifest)
    manifest_path.write_text(sealed.model_dump_json(indent=2) + "\n")


# --- frozen plan -------------------------------------------------------------------------------


def test_the_plan_has_57_grid_32_sobol_and_one_source_replay_in_order():
    cases = repair.planned_validation_cases(SOURCE_SCENARIO)
    assert len(cases) == 90
    assert [case.kind for case in cases].count("grid") == 57
    assert [case.kind for case in cases].count("sobol") == 32
    assert cases[-1].kind == "source_replay"
    assert (cases[-1].angle_deg, cases[-1].offset_mm) == (45.0, -1.2)
    assert len({case.case_id for case in cases}) == 90
    assert len({case.comparison_case_id for case in cases}) == 89
    assert cases[0].angle_rad == pytest.approx(0.0)
    assert cases[56].angle_rad == pytest.approx(3.141592653589793 / 2)
    assert all(-1.2 <= case.offset_mm <= 1.2 for case in cases)


def test_the_plan_is_frozen_before_a_proposal_and_binds_the_policy():
    campaign, measure = make_campaign()
    assert campaign.plan.attempts_per_design == 90
    assert campaign.plan.seed == 20261201
    assert campaign.plan.source_counterexample_id == SOURCE_ID
    assert campaign.plan.plan_hash == campaign.plan.content_hash()
    assert campaign.policy.frozen_validation.cases == tuple(
        case.validation_case() for case in campaign.plan.cases
    )
    before = len(measure.calls)
    proposal = propose(campaign)
    reviewed_campaign = repair.with_proposal(campaign, proposal)
    assert reviewed_campaign.candidate is None
    assert len(measure.calls) == before, "a proposal must not dispatch geometry"
    scope = repair.proposal_scope(reviewed_campaign)
    assert scope.allowed_bindings == reviewed_campaign.policy.allowed_bindings
    assert "FROZEN" not in hashing.canonical_bytes(scope).decode()


def test_an_altered_plan_or_policy_is_rejected_before_measurement():
    campaign, measure = make_campaign()
    forged_case = campaign.plan.cases[0].model_copy(update={"offset_mm": 0.5})
    forged_plan = campaign.plan.model_copy(
        update={"cases": (forged_case, *campaign.plan.cases[1:])}
    )
    with pytest.raises(repair.InvalidPlan):
        repair.validate_plan(forged_plan, campaign.policy, campaign.source)
    before = len(measure.calls)
    with pytest.raises(repair.InvalidPlan):
        repair.validate_plan(
            campaign.plan,
            campaign.policy,
            campaign.source,
            expected_hash="0" * 64,
        )
    assert len(measure.calls) == before


# --- review and proposal validation -------------------------------------------------------------


def test_review_shows_the_edit_units_limits_and_fixed_requirements_without_cad():
    campaign, measure = make_campaign()
    before = len(measure.calls)
    _, review = reviewed(campaign)
    assert review.changes[0].binding_id == "obstacle_placement_radius"
    assert review.changes[0].previous_value_mm == 46.0
    assert review.changes[0].new_nominal_value_mm == 46.8
    assert review.changes[0].delta_mm == pytest.approx(0.8)
    assert review.changes[0].unit == "mm"
    assert (review.changes[0].minimum, review.changes[0].maximum) == (46.0, 47.0)
    assert review.minimum_clearance_mm == 1.5
    assert review.offset_bounds_mm == (-1.2, 1.2)
    assert review.advisory_guard_mm == 0.05
    assert review.evidence_ids == (campaign.source.result.result_id,)
    assert len(measure.calls) == before


@pytest.mark.parametrize("value", [45.9, 47.1, 46.0, float("nan"), float("inf"), True, "46.8"])
def test_an_invalid_edit_is_rejected_without_a_kernel_call(value):
    campaign, measure = make_campaign()
    before = len(measure.calls)
    with pytest.raises((repair.InvalidProposal, ValueError)):
        propose(campaign, value)
    assert len(measure.calls) == before


def test_stale_identity_policy_tampering_and_an_unsupported_binding_are_rejected():
    campaign, measure = make_campaign()
    before = len(measure.calls)
    with pytest.raises(repair.InvalidProposal, match="stale_base_revision"):
        stale = propose(campaign).model_copy(
            update={
                "candidate": propose(campaign).candidate.model_copy(
                    update={"base_design_revision_id": "rev-" + "0" * 64}
                )
            }
        )
        repair.review_proposal(stale, campaign)
    bad_source = propose(campaign).model_copy(
        update={
            "candidate": propose(campaign).candidate.model_copy(
                update={"source_counterexample_id": "cx-other"}
            )
        }
    )
    with pytest.raises(repair.InvalidProposal, match="source_counterexample"):
        repair.review_proposal(bad_source, campaign)
    with pytest.raises(repair.InvalidProposal, match="unsupported_binding"):
        propose(campaign, binding_id="obstacle_radius")
    with pytest.raises(repair.InvalidProposal, match="policy_hash"):
        repair.review_proposal(
            propose(campaign).model_copy(
                update={
                    "candidate": propose(campaign).candidate.model_copy(
                        update={"policy_hash": "0" * 64}
                    )
                }
            ),
            campaign,
        )
    assert len(measure.calls) == before


def test_two_or_three_bindings_choose_exactly_one_and_show_the_note():
    extra = repair_policy.AllowedBinding(
        binding_id="pin_radius",
        parameter="pin_radius_mm",
        unit="mm",
        minimum=1.5,
        maximum=2.5,
    )
    campaign, _ = make_campaign(
        bindings=repair_policy.default_allowed_bindings() + (extra,),
        note="Prefer the mounting radius when it addresses the cited source evidence.",
    )
    proposal = propose(campaign)
    review = repair.review_proposal(proposal, campaign)
    assert len(proposal.candidate.changes) == 1
    assert review.changes[0].binding_id == "obstacle_placement_radius"
    assert review.design_note == campaign.policy.design_note
    assert review.evidence_ids == (campaign.source.result.result_id,)
    with pytest.raises(repair.InvalidProposal, match="exactly one"):
        repair.proposal_from_values(
            campaign,
            changes=(
                repair_policy.BindingChange(
                    binding_id="obstacle_placement_radius", new_nominal_value_mm=46.8
                ),
                repair_policy.BindingChange(binding_id="pin_radius", new_nominal_value_mm=2.1),
            ),
            rationale="Change two bindings.",
            evidence_ids=(campaign.source.result.result_id,),
            provenance="manual",
        )


# --- source case --------------------------------------------------------------------------------


def test_source_screening_is_explicit_and_reports_the_measured_improvement():
    campaign, measure = make_campaign()
    reviewed_campaign, _ = reviewed(campaign)
    assert len(measure.calls) == 1, "only the source confirmation has run"
    screened_campaign = repair.screen_source_case(reviewed_campaign, measure)
    result = screened_campaign.source_screening
    assert result is not None
    assert result.original_gap_mm == pytest.approx(0.8)
    assert result.candidate_gap_mm == pytest.approx(1.6)
    assert result.required_gap_mm == 1.5
    assert result.source_case_fixed is True
    assert result.original_result_id == screened_campaign.source.result.result_id
    assert result.candidate_result_id != result.original_result_id
    assert screened_campaign.candidate is not None
    assert screened_campaign.candidate.revision.revision_id != campaign.original.revision_id


def test_threshold_ambiguity_and_an_ineffective_edit_are_not_fixed():
    campaign, measure = make_campaign()
    ambiguous = screened(campaign, 46.7, measure=measure)
    assert ambiguous.source_screening is not None
    assert ambiguous.source_screening.candidate_gap_mm == pytest.approx(1.5)
    assert ambiguous.source_screening.source_case_fixed is None
    assert ambiguous.source_screening.reason == "indeterminate"

    campaign, measure = make_campaign()
    ineffective = screened(campaign, 46.1, measure=measure)
    assert ineffective.source_screening is not None
    assert ineffective.source_screening.candidate_gap_mm == pytest.approx(0.9)
    assert ineffective.source_screening.source_case_fixed is False
    assert ineffective.source_screening.reason == "violated"


def test_the_candidate_and_original_have_distinct_evaluation_identities():
    campaign, measure = make_campaign()
    screened_campaign = screened(campaign, measure=measure)
    original = screened_campaign.source.result
    candidate = screened_campaign.source_screening.candidate_result
    assert candidate is not None
    assert original.policy_hash == candidate.policy_hash
    assert original.design_hash != candidate.design_hash
    assert original.design_revision_id != candidate.design_revision_id
    assert original.evaluation_key != candidate.evaluation_key
    assert original.result_id != candidate.result_id
    assert original.comparison_case_id == candidate.comparison_case_id


# --- budget and paired validation ---------------------------------------------------------------


def test_the_180_reservation_is_held_before_screening_and_eight_is_the_limit():
    campaign, measure = make_campaign()
    campaign, _ = reviewed(campaign)
    assert campaign.budget.evaluation_cap == 200
    assert campaign.budget.reserved == 180
    assert campaign.budget.optional_remaining == 20
    before = len(measure.calls)
    for index in range(8):
        campaign = repair.screen_source_case(campaign, measure, request_id=f"req-{index}")
    assert len(measure.calls) == before + 8
    with pytest.raises(repair.RepairBudgetExhausted, match="source_screenings"):
        repair.screen_source_case(campaign, measure, request_id="req-9")
    assert len(measure.calls) == before + 8
    assert campaign.budget.reserved == 180


def test_duplicate_delivery_returns_the_same_screening_without_a_second_charge():
    campaign, measure = make_campaign()
    campaign, _ = reviewed(campaign)
    once = repair.screen_source_case(campaign, measure, request_id="same")
    before = len(measure.calls)
    twice = repair.screen_source_case(once, measure, request_id="same")
    assert len(measure.calls) == before
    assert twice.budget.source_screenings == 1
    assert twice.source_screening == once.source_screening


def test_the_full_plan_runs_fresh_paired_queries_and_separates_the_outcomes():
    campaign, measure = make_campaign()
    before = len(measure.calls)
    campaign = compared(campaign, measure=measure)
    paired = campaign.paired_validation
    assert paired is not None
    assert len(measure.calls) - before == 181, "one screening plus 180 fresh paired queries"
    assert paired.execution == "completed"
    assert paired.plan_hash == campaign.plan.plan_hash
    assert paired.attempts_required_per_design == 90
    assert paired.original.outcome == "failure_found"
    assert paired.candidate.outcome == "no_failure_found"
    assert paired.original.completed == 90
    assert paired.candidate.completed == 90
    assert paired.candidate.missing == 0
    assert paired.candidate.indeterminate == 0
    assert paired.candidate.guard_outcome == "met"
    assert len(paired.pairs) == 90
    for pair in paired.pairs:
        assert pair.original_result is not None and pair.candidate_result is not None
        assert pair.original_result.comparison_case_id == pair.candidate_result.comparison_case_id
        assert pair.original_result.result_id != pair.candidate_result.result_id
        assert pair.original_result.attempt_id != pair.candidate_result.attempt_id
        assert pair.original_result.scenario == pair.candidate_result.scenario
    comparison = repair.build_comparison(campaign)
    assert comparison.source_case_fixed is True
    assert comparison.paired_validation.candidate.outcome == "no_failure_found"
    assert len(comparison.original_curve) == len(comparison.candidate_curve) == 90


def test_interrupted_validation_keeps_a_finding_and_never_reads_as_complete():
    campaign, measure = make_campaign()
    campaign = compared(campaign, measure=measure, stop_after=60)
    paired = campaign.paired_validation
    assert paired is not None
    assert paired.execution == "interrupted"
    assert paired.original.outcome == "failure_found", "a finding survives a later stop"
    assert paired.candidate.outcome == "inconclusive"
    assert paired.candidate.missing > 0
    comparison = repair.build_comparison(campaign)
    assert comparison.source_case_fixed is True
    assert comparison.paired_validation.candidate.outcome == "inconclusive"
    with pytest.raises(repair.NotReady, match="completed paired comparison"):
        repair.apply_reviewed(
            repair_policy.RevisionLedger(policy=campaign.policy, original=campaign.original),
            campaign,
        )


def test_a_native_failure_is_failed_evidence_not_the_oracle_value():
    campaign, measure = make_campaign()
    campaign = screened(campaign, measure=measure)
    campaign = repair.select_candidate(campaign)
    fail_measure = DesignOracle(fail_at=1)
    campaign = repair.run_paired_validation(campaign, fail_measure)
    paired = campaign.paired_validation
    assert paired is not None
    failed = paired.original.results[0]
    assert failed.clearance.native_error == "kernel_not_done"
    assert failed.clearance.minimum_distance_mm is None
    assert failed.clearance.requirement_verdict == "indeterminate"
    assert paired.original.failed == 1
    assert paired.original.outcome == "failure_found", "another case confirms the violation"
    assert paired.candidate.outcome == "no_failure_found"


def test_a_second_final_validation_does_not_reset_the_same_campaign():
    campaign, measure = make_campaign()
    campaign = compared(campaign, measure=measure)
    before = len(measure.calls)
    with pytest.raises(repair.NotReady, match="already"):
        repair.run_paired_validation(campaign, measure)
    assert len(measure.calls) == before


# --- comparison document and geometry -----------------------------------------------------------


def test_the_comparison_carries_both_curves_and_the_real_displacement():
    campaign, measure = make_campaign()
    campaign = compared(campaign, measure=measure)
    comparison = repair.build_comparison(campaign)
    assert comparison.geometry.original_revision_id == campaign.original.revision_id
    assert comparison.geometry.candidate_revision_id == campaign.candidate.revision.revision_id
    assert comparison.geometry.nominal_delta_mm == pytest.approx(0.8)
    expected = 0.8 / 2**0.5
    assert comparison.geometry.displacement_mm[0] == pytest.approx(expected)
    assert comparison.geometry.displacement_mm[1] == pytest.approx(expected)
    assert comparison.geometry.displacement_mm[2] == 0.0
    assert comparison.geometry.cad_to_view == "p_view = 0.001 * (x, z, -y)"
    assert len(comparison.original_curve) == 90
    assert len(comparison.candidate_curve) == 90
    assert comparison.scope == "declared_finite_validation_cases"
    assert "nothing" in comparison.scope_statement.lower()
    assert comparison.paired_validation.candidate.outcome == "no_failure_found"


# --- apply and undo -----------------------------------------------------------------------------


def test_apply_and_undo_are_controller_actions_and_preserve_the_original():
    campaign, measure = make_campaign()
    campaign = compared(campaign, measure=measure)
    ledger = repair_policy.RevisionLedger(
        policy=campaign.policy,
        original=campaign.original,
        original_files=(repair_policy.FileDigest(name="design.json", sha256="1" * 64),),
        evidence=(repair_policy.EvidenceArtifact(name="source.json", sha256="2" * 64),),
    )
    before = (
        hashing.canonical_bytes(ledger.original),
        hashing.canonical_bytes(ledger.original_files),
        hashing.canonical_bytes(ledger.evidence),
    )
    applied = repair.apply_reviewed(ledger, campaign)
    assert applied.active_revision_id == campaign.candidate.revision.revision_id
    restored = applied.undo()
    assert restored.active_revision_id == campaign.original.revision_id
    assert (
        hashing.canonical_bytes(restored.original),
        hashing.canonical_bytes(restored.original_files),
        hashing.canonical_bytes(restored.evidence),
    ) == before


def test_there_is_no_model_facing_apply_or_undo_function():
    assert not hasattr(repair, "apply_tool")
    assert not hasattr(repair, "undo_tool")


# --- bundle and offline replay ------------------------------------------------------------------


def test_a_bundle_round_trips_offline_and_replays_both_designs(tmp_path):
    campaign, measure = make_campaign()
    campaign = compared(campaign, measure=measure)
    directory = tmp_path / "comparison"
    repair.write_bundle(directory, campaign, model_metadata={"driver": "scripted"})
    assert {path.name for path in directory.iterdir()} == {
        repair.COMPARISON_FILE,
        repair.PLAN_FILE,
        repair.MANIFEST_FILE,
    }
    loaded = repair.load_bundle(directory)
    assert loaded.comparison.plan.plan_hash == campaign.plan.plan_hash
    replay_measure = DesignOracle()
    replay = repair.replay_bundle(directory, replay_measure)
    assert replay.matched is True, replay.mismatches
    assert replay.complete is True
    assert replay.original_results == 91, "90 paired cases plus the source result"
    assert replay.candidate_results == 91, "90 paired cases plus the source screening"
    assert len(replay_measure.calls) == 182, "source, screening and 180 fresh paired queries"
    document = repair.replay_document(replay)
    assert document["matched"] is True
    assert document["model_required"] is False


def test_a_replay_in_a_different_numerical_environment_is_a_mismatch(tmp_path):
    campaign, measure = make_campaign()
    campaign = compared(campaign, measure=measure)
    directory = tmp_path / "comparison"
    repair.write_bundle(directory, campaign, model_metadata={"driver": "scripted"})
    replay = repair.replay_bundle(directory, BiasedOracle())
    assert replay.matched is False
    assert any("candidate" in mismatch and "distance" in mismatch for mismatch in replay.mismatches)


def test_a_resealed_bundle_with_a_changed_policy_is_rejected_before_replay(tmp_path):
    campaign, measure = make_campaign()
    campaign = compared(campaign, measure=measure)
    directory = tmp_path / "comparison"
    repair.write_bundle(directory, campaign)
    reseal_bundle(
        directory,
        mutate=lambda document: document["policy"]["requirement"].update(
            {"minimum_clearance_mm": 1.4}
        ),
    )
    with pytest.raises(repair.RepairError):
        repair.replay_bundle(directory, DesignOracle())


def test_an_interrupted_bundle_replays_only_its_completed_evidence(tmp_path):
    campaign, measure = make_campaign()
    campaign = compared(campaign, measure=measure, stop_after=60)
    directory = tmp_path / "comparison"
    repair.write_bundle(directory, campaign)
    replay = repair.replay_bundle(directory, DesignOracle())
    assert replay.complete is False
    assert replay.matched is True, replay.mismatches
    assert replay.original_results < 91
    assert replay.candidate_results < 91
    document = repair.replay_document(replay)
    assert document["complete"] is False
    assert "incomplete" in document["scope_statement"]


def test_the_repair_module_imports_no_agent_runtime():
    source = Path(repair.__file__).read_text()
    assert "tolerance_arena.agents" not in source
    assert "strands" not in source
    assert "groq" not in source.lower()


def test_a_bundle_plan_that_differs_from_the_comparison_plan_is_rejected(tmp_path):
    campaign, measure = make_campaign()
    campaign = compared(campaign, measure=measure)
    directory = tmp_path / "comparison"
    repair.write_bundle(directory, campaign)

    def mutate(document):
        document["plan"]["generator"]["note"] = "changed"
        resealed = repair.ValidationPlan.model_validate({**document["plan"], "plan_hash": ""})
        document["plan"]["plan_hash"] = resealed.plan_hash
        document["paired_validation"]["plan_hash"] = resealed.plan_hash

    reseal_bundle(directory, mutate=mutate)
    with pytest.raises(repair.InvalidPlan, match="differs from the comparison plan"):
        repair.load_bundle(directory)
