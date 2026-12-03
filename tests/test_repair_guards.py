# SPDX-License-Identifier: EUPL-1.2
"""Negative controls for the repair plan, identity and fixed-policy guards (issue 16)."""

from __future__ import annotations

import json

import pytest
from pydantic import ValidationError
from test_repair import (
    SOURCE_ID,
    SOURCE_SCENARIO,
    DesignOracle,
    compared,
    make_campaign,
    propose,
    reseal_bundle,
)

from tolerance_arena import bindings, repair, repair_policy, verify


def test_a_plan_with_the_wrong_attempt_count_or_case_count_is_rejected():
    campaign, _ = make_campaign()
    with pytest.raises(ValidationError):
        campaign.plan.__class__.model_validate(
            campaign.plan.model_dump() | {"attempts_per_design": 89}
        )
    with pytest.raises(ValidationError):
        campaign.plan.__class__.model_validate(
            campaign.plan.model_dump() | {"cases": campaign.plan.cases[:-1]}
        )


def test_a_plan_with_another_seed_or_source_is_rejected():
    campaign, _ = make_campaign()
    with pytest.raises(repair.InvalidPlan, match="seed"):
        repair.validate_plan(
            campaign.plan.model_copy(update={"seed": 1}),
            campaign.policy,
            campaign.source,
        )
    with pytest.raises(repair.InvalidPlan, match="source"):
        repair.validate_plan(
            campaign.plan.model_copy(update={"source_counterexample_id": "cx-other"}),
            campaign.policy,
            campaign.source,
        )


def test_a_policy_with_different_frozen_cases_is_rejected():
    campaign, _ = make_campaign()
    other = repair_policy.default_policy(
        frozen_validation=repair_policy.freeze_validation_cases(
            [repair_policy.ValidationCase(case_id="other", angle_deg=1.0, offset_mm=0.0)]
        )
    )
    with pytest.raises(repair.InvalidPlan, match="frozen"):
        repair.validate_plan(campaign.plan, other, campaign.source)


def test_a_result_with_a_forged_evaluation_key_or_result_id_is_rejected():
    campaign, _ = make_campaign()
    result = campaign.source.result
    with pytest.raises(ValidationError):
        result.__class__.model_validate(result.model_dump() | {"evaluation_key": "0" * 64})
    with pytest.raises(ValidationError):
        result.__class__.model_validate(result.model_dump() | {"result_id": "res-0000000000000000"})


def test_a_source_case_must_be_a_confirmed_violation():
    campaign, _ = make_campaign()
    scenario = verify.Scenario(angle_deg=45.0, offset_mm=0.0)
    satisfied = repair.evaluate_design(
        scenario,
        46.0,
        policy=campaign.policy,
        design=campaign.original,
        comparison_case_id=repair.comparison_case_id(scenario),
        attempt_id=repair.attempt_id("satisfied-source"),
        measure=DesignOracle(),
    )
    assert satisfied.clearance.requirement_verdict == "satisfied"
    with pytest.raises(ValidationError, match="confirmed violation"):
        repair.SourceCase(
            counterexample_id=SOURCE_ID,
            scenario=scenario,
            result=satisfied,
        )


def test_a_non_radius_candidate_is_refused_before_native_screening():
    binding = repair_policy.AllowedBinding(
        binding_id="pin_radius",
        parameter="pin_radius_mm",
        unit="mm",
        minimum=1.5,
        maximum=2.5,
    )
    campaign, measure = make_campaign(
        bindings=repair_policy.default_allowed_bindings() + (binding,)
    )
    proposal = propose(campaign, binding_id="pin_radius", value=2.1)
    campaign = repair.with_proposal(campaign, proposal)
    before = len(measure.calls)
    with pytest.raises(repair.InvalidProposal, match="only obstacle_placement_radius"):
        repair.screen_source_case(campaign, measure)
    assert len(measure.calls) == before


def test_the_advisory_guard_uses_its_own_band_not_the_hard_requirement():
    campaign, measure = make_campaign()
    campaign = repair.screen_source_case(
        repair.with_proposal(campaign, propose(campaign, 46.7)), measure
    )
    campaign = repair.select_candidate(campaign)
    campaign = repair.run_paired_validation(campaign, measure)
    paired = campaign.paired_validation
    assert paired is not None
    assert paired.candidate.guard_outcome == "not_met"
    source_result = campaign.source_screening.candidate_result
    assert source_result.clearance.minimum_distance_mm == pytest.approx(1.5)
    assert source_result.clearance.requirement_verdict == "indeterminate"
    source_guard = repair._guard_status(source_result)
    assert source_guard == "not_met", "the source at 1.5 mm is below the 1.55 guard"


def test_the_nominal_radius_is_validated_before_a_measure_call():
    campaign, _ = make_campaign()
    called = []

    def measure(scenario, radius):
        called.append((scenario, radius))
        return DesignOracle()(scenario, radius)

    with pytest.raises(verify.InvalidScenario):
        repair.evaluate_design(
            SOURCE_SCENARIO,
            48.0,
            policy=campaign.policy,
            design=campaign.original,
            comparison_case_id=repair.comparison_case_id(SOURCE_SCENARIO),
            attempt_id=repair.attempt_id("bad-radius"),
            measure=measure,
        )
    assert called == []


def test_realize_uses_the_selected_design_radius_plus_the_relative_offset():
    realized = bindings.realize(45.0, -1.2, nominal_radius_mm=46.8)
    assert realized.nominal_obstacle_radius_mm == 46.8
    assert realized.obstacle_placement_radius_mm == pytest.approx(45.6)
    with pytest.raises(bindings.BindingError):
        bindings.realize(45.0, -1.2, nominal_radius_mm=47.1)


def test_a_manifest_with_a_resealed_hash_is_still_checked_against_its_files(tmp_path):
    campaign, measure = make_campaign()
    campaign = repair.screen_source_case(repair.with_proposal(campaign, propose(campaign)), measure)
    campaign = repair.select_candidate(campaign)
    campaign = repair.run_paired_validation(campaign, measure)
    directory = tmp_path / "bundle"
    repair.write_bundle(directory, campaign)
    manifest_path = directory / repair.MANIFEST_FILE
    manifest = repair.Manifest.model_validate_json(manifest_path.read_text())
    forged = repair.Manifest(files={**manifest.files, repair.PLAN_FILE: "0" * 64})
    manifest_path.write_text(forged.model_dump_json(indent=2) + "\n")
    with pytest.raises(repair.RepairError, match="manifest hash"):
        repair.load_bundle(directory)


def test_a_resealed_plan_with_another_attempt_or_case_count_is_rejected():
    campaign, _ = make_campaign()
    plan = campaign.plan
    with pytest.raises(ValidationError):
        plan.__class__.model_validate(
            plan.model_dump() | {"attempts_per_design": 89, "plan_hash": ""}
        )
    with pytest.raises(ValidationError):
        plan.__class__.model_validate(
            plan.model_dump() | {"cases": plan.cases[:-1], "plan_hash": ""}
        )


def test_a_resealed_plan_hash_is_still_checked_against_its_content():
    campaign, _ = make_campaign()
    with pytest.raises(ValidationError):
        campaign.plan.__class__.model_validate(campaign.plan.model_dump() | {"plan_hash": "0" * 64})


def test_validate_plan_rechecks_the_hash_and_the_declared_cases():
    campaign, _ = make_campaign()
    plan = campaign.plan
    with pytest.raises(repair.InvalidPlan, match="hash"):
        repair.validate_plan(
            plan.model_copy(update={"versions": {"numpy": "0"}}),
            campaign.policy,
            campaign.source,
        )
    forged_case = plan.cases[0].model_copy(update={"offset_mm": 0.5})
    forged = plan.model_copy(update={"cases": (forged_case, *plan.cases[1:])})
    forged = forged.model_copy(update={"plan_hash": forged.content_hash()})
    with pytest.raises(repair.InvalidPlan, match="declared generator"):
        repair.validate_plan(forged, campaign.policy, campaign.source)


def test_a_different_frozen_plan_file_is_not_overwritten(tmp_path):
    campaign, _ = make_campaign()
    other, _ = make_campaign(source_scenario=verify.Scenario(angle_deg=45.0, offset_mm=-1.0))
    repair.write_validation_plan(tmp_path, campaign.plan)
    with pytest.raises(repair.InvalidPlan, match="already exists"):
        repair.write_validation_plan(tmp_path, other.plan)


def test_a_proposal_id_that_does_not_match_its_content_is_rejected():
    campaign, _ = make_campaign()
    proposal = propose(campaign)
    with pytest.raises(ValidationError):
        repair.RepairProposal.model_validate(
            proposal.model_dump() | {"proposal_id": "rprop-" + "0" * 16}
        )


def test_the_cap_reservation_and_paired_charge_are_fixed():
    with pytest.raises(ValidationError):
        repair.RepairBudget(evaluation_cap=201)
    with pytest.raises(ValidationError):
        repair.RepairBudget(reserved=0)
    budget = repair.RepairBudget(paired_attempts=200)
    with pytest.raises(repair.RepairBudgetExhausted, match="evaluation_credits"):
        budget.charge_paired()


def test_a_stored_outcome_and_guard_must_follow_the_results():
    campaign, measure = make_campaign()
    campaign = repair.run_paired_validation(
        repair.select_candidate(
            repair.screen_source_case(repair.with_proposal(campaign, propose(campaign)), measure)
        ),
        measure,
    )
    paired = campaign.paired_validation
    assert paired is not None
    with pytest.raises(ValidationError):
        repair.DesignValidation.model_validate(
            paired.candidate.model_dump() | {"outcome": "failure_found"}
        )
    with pytest.raises(ValidationError):
        repair.DesignValidation.model_validate(
            paired.candidate.model_dump() | {"guard_outcome": "not_met"}
        )


def test_a_paired_case_needs_two_designs_and_a_completed_plan_needs_180_attempts():
    campaign, measure = make_campaign()
    source = campaign.source.result
    with pytest.raises(ValidationError):
        repair.PairedCase(
            case_id="case-x",
            comparison_case_id=source.comparison_case_id,
            scenario=campaign.source.scenario,
            original_result=source,
            candidate_result=source,
        )
    campaign = repair.run_paired_validation(
        repair.select_candidate(
            repair.screen_source_case(repair.with_proposal(campaign, propose(campaign)), measure)
        ),
        measure,
        should_stop=lambda: len(measure.calls) >= 60,
    )
    interrupted = campaign.paired_validation
    assert interrupted is not None
    with pytest.raises(ValidationError):
        repair.PairedValidation.model_validate(
            interrupted.model_dump() | {"execution": "completed"}
        )


def test_a_campaign_source_must_belong_to_the_original_revision():
    campaign, _ = make_campaign()
    other_original = repair_policy.original_revision(
        campaign.policy, values={"obstacle_placement_radius": 46.5}
    )
    with pytest.raises(ValidationError):
        repair.RepairCampaign.model_validate(campaign.model_dump() | {"original": other_original})


def test_review_refuses_a_non_proposal_and_unapproved_evidence():
    from typing import cast

    campaign, _ = make_campaign()
    with pytest.raises(repair.InvalidProposal, match="must be a RepairProposal"):
        repair.review_proposal(cast(repair.RepairProposal, object()), campaign)
    with pytest.raises(repair.InvalidProposal, match="approved source evidence"):
        repair.proposal_from_values(
            campaign,
            binding_id="obstacle_placement_radius",
            new_nominal_value_mm=46.8,
            rationale="Cite an unknown result.",
            evidence_ids=("res-0000000000000000",),
            provenance="manual",
        )


def test_an_unscreened_candidate_cannot_be_selected():
    campaign, _ = make_campaign()
    with pytest.raises(repair.NotReady, match="screened candidate"):
        repair.select_candidate(campaign)


def test_a_failed_or_missing_case_makes_the_guard_incomplete():
    campaign, measure = make_campaign()
    campaign = repair.screen_source_case(repair.with_proposal(campaign, propose(campaign)), measure)
    campaign = repair.select_candidate(campaign)
    fail_measure = DesignOracle(fail_at=1)
    campaign = repair.run_paired_validation(campaign, fail_measure)
    paired = campaign.paired_validation
    assert paired is not None
    assert paired.original.failed == 1
    assert paired.original.missing == 0
    assert paired.original.guard_outcome == "incomplete"
    assert repair.guard_outcome(paired.original.results, 0) == "incomplete"


def test_comparison_curves_must_match_the_paired_cases():
    campaign, measure = make_campaign()
    campaign = repair.run_paired_validation(
        repair.select_candidate(
            repair.screen_source_case(repair.with_proposal(campaign, propose(campaign)), measure)
        ),
        measure,
    )
    comparison = repair.build_comparison(campaign)
    with pytest.raises(ValidationError):
        repair.RepairComparison.model_validate(comparison.model_dump() | {"original_curve": ()})


def test_the_fixed_policy_and_registered_original_are_checked_directly():
    campaign, measure = make_campaign()
    campaign = repair.run_paired_validation(
        repair.select_candidate(
            repair.screen_source_case(repair.with_proposal(campaign, propose(campaign)), measure)
        ),
        measure,
    )
    comparison = repair.build_comparison(campaign)
    bad_policy = comparison.policy.model_copy(update={"angle_bounds_deg": (0.0, 80.0)})
    with pytest.raises(repair.InvalidPlan, match="fixed requirement"):
        repair._require_fixed_policy(comparison.model_copy(update={"policy": bad_policy}))
    other_original = repair_policy.original_revision(
        comparison.policy, values={"obstacle_placement_radius": 46.5}
    )
    with pytest.raises(repair.InvalidPlan, match="registered 46.0"):
        repair._require_fixed_policy(comparison.model_copy(update={"original": other_original}))


def test_replay_checks_each_match_flag_separately():
    campaign, _ = make_campaign()
    stored = campaign.source.result
    changed_verdict = stored.model_copy(
        update={
            "clearance": stored.clearance.model_copy(update={"requirement_verdict": "satisfied"})
        }
    )
    assert (
        repair._check_replay("original", "source", stored, changed_verdict).verdict_match is False
    )
    changed_id = stored.model_copy(update={"result_id": "res-0000000000000000"})
    assert repair._check_replay("original", "source", stored, changed_id).result_id_match is False


def test_apply_refuses_a_ledger_for_another_original():
    campaign, measure = make_campaign()
    campaign = repair.run_paired_validation(
        repair.select_candidate(
            repair.screen_source_case(repair.with_proposal(campaign, propose(campaign)), measure)
        ),
        measure,
    )
    other_original = repair_policy.original_revision(
        campaign.policy, values={"obstacle_placement_radius": 46.5}
    )
    ledger = repair_policy.RevisionLedger(policy=campaign.policy, original=other_original)
    with pytest.raises(repair.InvalidProposal, match="another original"):
        repair.apply_reviewed(ledger, campaign)


def test_an_explanation_needs_evidence_and_only_stored_numbers():
    campaign, _ = make_campaign()
    result = campaign.source.result
    with pytest.raises(repair.InvalidProposal, match="cites no result id"):
        repair.validate_explanation_numbers("no numbers here", (), (result,))
    with pytest.raises(repair.InvalidProposal, match="unsupported_number"):
        repair.validate_explanation_numbers("the gap is 9.9 mm", (result.result_id,), (result,))


def test_no_failure_found_needs_at_least_one_completed_evaluation():
    assert repair.design_outcome((), 0) == "inconclusive"
    campaign, _ = make_campaign()
    assert repair.design_outcome((campaign.source.result,), 0) == "failure_found"


def test_the_evaluation_key_separates_two_nominal_radii():
    campaign, _ = make_campaign()
    result = campaign.source.result
    common = {
        "policy_hash": result.policy_hash,
        "design_revision_id": result.design_revision_id,
        "design_hash": result.design_hash,
        "scenario": result.scenario,
        "verifier": result.verifier,
        "settings": result.clearance.settings,
    }
    assert repair.evaluation_key(**common, nominal_radius_mm=46.0) != repair.evaluation_key(
        **common, nominal_radius_mm=44.0
    )


def test_an_explanation_number_glued_to_a_unit_or_a_letter_is_still_read():
    campaign, _ = make_campaign()
    result = campaign.source.result
    stored = result.clearance.minimum_distance_mm
    repair.validate_explanation_numbers(f"the gap is {stored}mm", (result.result_id,), (result,))
    for text in ("the gap is 9.9mm", "gap9.9", "the gap is 9.9mm.", "(9.9mm)", "x=9.9mm"):
        with pytest.raises(repair.InvalidProposal, match="unsupported_number"):
            repair.validate_explanation_numbers(text, (result.result_id,), (result,))


def test_an_explanation_with_a_non_ascii_digit_is_refused():
    campaign, _ = make_campaign()
    result = campaign.source.result
    for text in (
        "the gap is \uff19.\uff19 mm",
        "the gap is \u0669 mm",
        "the gap is 9\u0660 mm",
        "the gap is \u00bd mm",
        "the gap is 9\u00b2 mm",
    ):
        with pytest.raises(repair.InvalidProposal, match="unsupported_number"):
            repair.validate_explanation_numbers(text, (result.result_id,), (result,))


def _reseal_result_at_radius(result: dict, radius: float) -> None:
    """Rewrite one stored result so that it is internally consistent at another radius."""
    scenario = verify.Scenario.model_validate(result["scenario"])
    settings = verify.Settings.model_validate(result["clearance"]["settings"])
    forged = verify.evaluate(
        scenario,
        lambda item: DesignOracle()(item, radius),
        settings,
        nominal_radius_mm=radius,
    )
    result["clearance"] = json.loads(forged.model_dump_json())
    key = repair.evaluation_key(
        policy_hash=result["policy_hash"],
        design_revision_id=result["design_revision_id"],
        design_hash=result["design_hash"],
        scenario=scenario,
        verifier=tuple(repair.m.VersionFact.model_validate(item) for item in result["verifier"]),
        settings=settings,
        nominal_radius_mm=radius,
    )
    result["evaluation_key"] = key
    result["result_id"] = repair.result_id_for(key)


def test_a_bundle_result_measured_at_another_radius_than_its_design_is_rejected(tmp_path):
    campaign, measure = make_campaign()
    campaign = compared(campaign, measure=measure)
    directory = tmp_path / "comparison"
    repair.write_bundle(directory, campaign)
    reseal_bundle(
        directory,
        mutate=lambda document: _reseal_result_at_radius(
            document["paired_validation"]["pairs"][0]["candidate_result"], 46.9
        ),
    )
    with pytest.raises(repair.InvalidPlan, match="nominal radius"):
        repair.load_bundle(directory)


def test_a_paired_result_measured_at_another_radius_than_the_original_is_rejected(tmp_path):
    campaign, measure = make_campaign()
    campaign = compared(campaign, measure=measure)
    directory = tmp_path / "comparison"
    repair.write_bundle(directory, campaign)
    reseal_bundle(
        directory,
        mutate=lambda document: _reseal_result_at_radius(
            document["paired_validation"]["pairs"][0]["original_result"], 46.9
        ),
    )
    with pytest.raises(repair.InvalidPlan, match="nominal radius"):
        repair.load_bundle(directory)


def test_a_replay_measures_at_the_design_radius_not_the_stored_one():
    campaign, measure = make_campaign()
    campaign = compared(campaign, measure=measure)
    candidate = campaign.candidate.revision
    stored = campaign.source_screening.candidate_result
    forged = stored.model_copy(
        update={"clearance": stored.clearance.model_copy(update={"nominal_radius_mm": 46.9})}
    )
    oracle = DesignOracle()
    comparison = type("Holder", (), {"policy": campaign.policy})()
    repair._replay_one(forged, comparison=comparison, design=candidate, measure=oracle)
    expected = candidate.value_of(repair.DEFAULT_BINDING_ID)
    assert [call[2] for call in oracle.calls] == [expected]
    assert expected != 46.9


def test_a_design_without_an_obstacle_radius_is_refused_as_an_invalid_plan():
    campaign, _ = make_campaign()
    bare = campaign.original.model_copy(update={"parameters": ()})
    with pytest.raises(repair.InvalidPlan, match="no obstacle placement radius"):
        repair._design_radius(bare)
