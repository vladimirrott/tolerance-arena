# SPDX-License-Identifier: EUPL-1.2
"""Verdict rules, fail-closed behaviour and the finite sweep (CV-03 to CV-06, CV-08).

Tests that need the real kernel carry the ``native`` marker. The rest inject a ``measure``
function, which is the designed seam for proving that a failed query cannot pass.
"""

from __future__ import annotations

import math

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from kernel_stubs import measurement, perfect_kernel

from tolerance_arena import verify
from tolerance_arena.fixture import FixtureError
from tolerance_arena.native import NativeQueryError
from tolerance_arena.verify import (
    AMBIGUITY_BAND_MM,
    MINIMUM_CLEARANCE_MM,
    ORACLE_TOLERANCE_MM,
    InvalidScenario,
    aggregate_conclusion,
    classify_clearance,
    evaluate,
    sweep,
    validate_scenario,
)

LOW = MINIMUM_CLEARANCE_MM - AMBIGUITY_BAND_MM
HIGH = MINIMUM_CLEARANCE_MM + AMBIGUITY_BAND_MM


def failing_kernel(reason="kernel_not_done"):
    def measure(scenario):
        raise NativeQueryError(reason, "injected")

    return measure


# --- constants --------------------------------------------------------------------------------


def test_named_settings_are_frozen_values_from_the_spec():
    assert MINIMUM_CLEARANCE_MM == 1.5
    assert ORACLE_TOLERANCE_MM == 1e-5
    assert AMBIGUITY_BAND_MM == 1e-5
    assert verify.CHECKED_PAIR == ("pin", "obstacle")


# --- CV-05 input validation -------------------------------------------------------------------


def test_valid_scenarios_are_accepted_including_integers_and_the_corners():
    for angle, offset in [(45, -1.2), (0, 0), (90, 1.2), (45.0, 0.0)]:
        scenario = validate_scenario(angle, offset)
        assert (scenario.angle_deg, scenario.offset_mm) == (angle, offset)


@pytest.mark.parametrize(
    "angle, offset",
    [
        (-0.001, 0.0),
        (90.001, 0.0),
        (45.0, -1.2001),
        (45.0, 1.2001),
        (math.nan, 0.0),
        (45.0, math.nan),
        (math.inf, 0.0),
        (45.0, -math.inf),
        (True, 0.0),
        (45.0, False),
        ("45", 0.0),
        (45.0, "0"),
        (None, 0.0),
        (45.0, None),
    ],
)
def test_invalid_scenarios_are_rejected_without_coercion(angle, offset):
    with pytest.raises(InvalidScenario):
        validate_scenario(angle, offset)


def test_rejected_scenario_never_reaches_the_kernel():
    calls = []
    with pytest.raises(InvalidScenario):
        sweep([45.0, 91.0], [0.0], measure=lambda s: calls.append(s) or perfect_kernel(s))
    assert calls == []


def test_variation_must_be_a_variation_instance():
    scenario = validate_scenario(45.0, 0.0)
    with pytest.raises(InvalidScenario, match="variation must be a Variation"):
        evaluate(scenario, lambda s: None, variation="coating")
    with pytest.raises(InvalidScenario, match="variation must be a Variation"):
        sweep([45.0], [0.0], lambda s: None, variation="coating")


# --- CV-04 verdict rules ----------------------------------------------------------------------


@pytest.mark.parametrize(
    "distance, agrees, relation, verdict, reasons",
    [
        (0.8, True, "separated", "violated", ("clearance_below_minimum",)),
        (1.0, True, "separated", "violated", ("clearance_below_minimum",)),
        (LOW - 1e-9, True, "separated", "violated", ("clearance_below_minimum",)),
        (LOW, True, "separated", "indeterminate", ("within_ambiguity_band",)),
        (1.5, True, "separated", "indeterminate", ("within_ambiguity_band",)),
        (HIGH, True, "separated", "indeterminate", ("within_ambiguity_band",)),
        (HIGH + 1e-9, True, "separated", "satisfied", ()),
        (2.0, True, "separated", "satisfied", ()),
        (2.0, True, "unknown", "indeterminate", ("relation_unclassified",)),
        (0.0, True, "unknown", "violated", ("clearance_below_minimum", "relation_unclassified")),
        (2.0, False, "separated", "indeterminate", ("native_reference_mismatch",)),
        (0.8, False, "separated", "indeterminate", ("native_reference_mismatch",)),
    ],
)
def test_classification_table(distance, agrees, relation, verdict, reasons):
    assert classify_clearance(distance, agrees=agrees, relation=relation) == (verdict, reasons)


@settings(max_examples=300, deadline=None)
@given(d=st.floats(0.0, 10.0), agrees=st.booleans())
def test_property_verdict_follows_the_gap(d, agrees):
    relation = "separated" if d > 1e-5 else "unknown"
    verdict, _ = classify_clearance(d, agrees=agrees, relation=relation)
    if not agrees:
        expected = "indeterminate"
    elif d < 1.5 - 1e-5:
        expected = "violated"
    elif d <= 1.5 + 1e-5:
        expected = "indeterminate"
    else:
        expected = "satisfied"
    assert verdict == expected


# --- CV-03 / CV-06 fail closed ----------------------------------------------------------------


def test_positive_control_a_perfect_kernel_can_produce_satisfied():
    result = evaluate(validate_scenario(45.0, 0.0), measure=perfect_kernel)
    assert result.requirement_verdict == "satisfied"
    assert result.relation == "separated"
    assert result.reason_codes == ()


@pytest.mark.parametrize(
    "reason",
    [
        "kernel_not_done",
        "kernel_exception",
        "kernel_no_solution",
        "empty_shape",
        "kernel_non_finite",
    ],
)
def test_a_failed_query_is_indeterminate_and_never_substituted_by_the_oracle(reason):
    result = evaluate(validate_scenario(45.0, 0.0), measure=failing_kernel(reason))
    assert result.requirement_verdict == "indeterminate"
    assert result.reason_codes == ("kernel_query_failed",)
    assert result.native_error == reason
    assert result.minimum_distance_mm is None
    assert result.abs_difference_mm is None
    assert result.witness_points_mm is None


@settings(max_examples=60, deadline=None)
@given(angle=st.floats(0.0, 90.0), offset=st.floats(-1.2, 1.2))
def test_property_no_failing_query_ever_yields_satisfied(angle, offset):
    result = evaluate(validate_scenario(angle, offset), measure=failing_kernel())
    assert result.requirement_verdict != "satisfied"


def test_a_failed_fixture_check_is_indeterminate_too():
    def broken_fixture(scenario):
        raise FixtureError("pin does not match the fixture")

    result = evaluate(validate_scenario(45.0, 0.0), measure=broken_fixture)
    assert result.requirement_verdict == "indeterminate"
    assert result.reason_codes == ("fixture_check_failed",)


def test_a_kernel_value_that_disagrees_with_the_oracle_is_indeterminate():
    def liar(scenario):  # claims 2.0 mm where the true gap is 0.8 mm
        return measurement(2.0)

    result = evaluate(validate_scenario(45.0, -1.2), measure=liar)
    assert result.requirement_verdict == "indeterminate"
    assert result.reason_codes == ("native_reference_mismatch",)
    assert result.abs_difference_mm == pytest.approx(1.2, abs=1e-9)


def test_kernel_inclusion_evidence_blocks_a_separated_relation():
    def inclusion(scenario):
        return measurement(2.0, inner=True)

    result = evaluate(validate_scenario(45.0, 0.0), measure=inclusion)
    assert result.relation == "unknown"
    assert result.requirement_verdict == "indeterminate"
    assert result.reason_codes == ("relation_unclassified",)


def test_an_unexpected_exception_is_not_swallowed():
    def bug(scenario):
        raise KeyError("a programming error must stay loud")

    with pytest.raises(KeyError):
        evaluate(validate_scenario(45.0, 0.0), measure=bug)


# --- CV-08 aggregation and sweep --------------------------------------------------------------


@pytest.mark.parametrize(
    "verdicts, conclusion",
    [
        (["satisfied", "satisfied"], "no_failure_found"),
        (["satisfied", "violated"], "failure_found"),
        (["indeterminate", "violated", "satisfied"], "failure_found"),
        (["satisfied", "indeterminate"], "inconclusive"),
        (["indeterminate"], "inconclusive"),
        (["violated"], "failure_found"),
    ],
)
def test_campaign_conclusion_rules(verdicts, conclusion):
    assert aggregate_conclusion(verdicts) == conclusion


def test_an_empty_campaign_cannot_pass_by_vacuous_aggregation():
    with pytest.raises(ValueError):
        aggregate_conclusion([])


@settings(max_examples=200, deadline=None)
@given(st.lists(st.sampled_from(["satisfied", "violated", "indeterminate"]), min_size=1))
def test_property_conclusion_matches_the_rule(verdicts):
    got = aggregate_conclusion(verdicts)
    if "violated" in verdicts:
        assert got == "failure_found"
    elif "indeterminate" in verdicts:
        assert got == "inconclusive"
    else:
        assert got == "no_failure_found"


@settings(max_examples=100, deadline=None)
@given(
    angles=st.lists(st.floats(0.0, 90.0), min_size=1, max_size=3, unique=True),
    offsets=st.lists(st.floats(-1.2, 1.2), min_size=1, max_size=2, unique=True),
    extra_angles=st.lists(st.floats(0.0, 90.0), max_size=2),
    extra_offsets=st.lists(st.floats(-1.2, 1.2), max_size=2),
)
def test_property_failure_found_on_a_grid_implies_failure_found_on_any_larger_grid(
    angles, offsets, extra_angles, extra_offsets
):
    small = sweep(angles, offsets, measure=perfect_kernel)
    large = sweep(
        sorted(set(angles) | set(extra_angles)),
        sorted(set(offsets) | set(extra_offsets)),
        measure=perfect_kernel,
    )
    if small.campaign_conclusion == "failure_found":
        assert large.campaign_conclusion == "failure_found"


@pytest.mark.parametrize(
    "angles, offsets",
    [([], [0.0]), ([45.0], []), ([45.0, 91.0], [0.0]), ([45.0], [0.0, 1.3]), ([True], [0.0])],
)
def test_empty_or_out_of_domain_grids_are_rejected_whole(angles, offsets):
    with pytest.raises(InvalidScenario):
        sweep(angles, offsets, measure=perfect_kernel)


def test_sweep_reports_its_grid_counts_and_sampled_scope():
    result = sweep([0.0, 45.0, 90.0], [-1.2, 0.0], measure=perfect_kernel)
    assert result.points_evaluated == 6
    assert result.angles_deg == (0.0, 45.0, 90.0)
    assert result.offsets_mm == (-1.2, 0.0)
    assert result.sampled is True
    assert result.checked_pair == ("pin", "obstacle")
    assert result.campaign_conclusion == "failure_found"
    assert (result.violated, result.indeterminate, result.satisfied) == (1, 0, 5)
    assert result.minimum_measured_distance_mm == pytest.approx(0.8, abs=1e-12)
    assert "grid" in result.scope_statement and "6" in result.scope_statement


def test_sweep_reports_a_violation_and_the_indeterminate_points_together():
    def flaky(scenario):
        if scenario.angle_deg == 0.0:
            raise NativeQueryError("kernel_not_done", "injected")
        return perfect_kernel(scenario)

    result = sweep([0.0, 45.0], [-1.2], measure=flaky)
    assert result.campaign_conclusion == "failure_found"
    assert (result.violated, result.indeterminate) == (1, 1)


def test_sweep_with_only_failed_queries_is_inconclusive_not_clean():
    result = sweep([0.0, 90.0], [0.0], measure=failing_kernel())
    assert result.campaign_conclusion == "inconclusive"
    assert result.minimum_measured_distance_mm is None


def test_sweep_with_all_points_satisfied_is_no_failure_found_with_a_scope_statement():
    result = sweep([0.0, 30.0, 60.0, 90.0], [-1.2], measure=perfect_kernel)
    assert result.campaign_conclusion == "no_failure_found"
    assert "only" in result.scope_statement.lower()


def test_environment_names_the_stack():
    env = verify.environment()
    assert {"python", "build123d", "cadquery-ocp-novtk", "tolerance-arena"} <= env.keys()
    assert all(isinstance(v, str) and v for v in env.values())


# --- real kernel ------------------------------------------------------------------------------


@pytest.mark.native
def test_native_nominal_pose_satisfies_the_requirement():
    result = evaluate(validate_scenario(45.0, 0.0))
    assert result.requirement_verdict == "satisfied"
    assert result.relation == "separated"
    assert result.minimum_distance_mm == pytest.approx(2.0, abs=ORACLE_TOLERANCE_MM)
    assert result.reference_distance_mm == pytest.approx(2.0, abs=1e-12)
    assert result.checked_pair == ("pin", "obstacle")
    assert result.witness_points_mm is not None


@pytest.mark.native
def test_native_adverse_pose_violates_the_requirement():
    result = evaluate(validate_scenario(45.0, -1.2))
    assert result.requirement_verdict == "violated"
    assert result.reason_codes == ("clearance_below_minimum",)
    assert result.minimum_distance_mm == pytest.approx(0.8, abs=ORACLE_TOLERANCE_MM)


@pytest.mark.native
def test_native_pose_at_exactly_1_5_mm_is_inside_the_ambiguity_band():
    result = evaluate(validate_scenario(45.0, -0.5))
    assert result.minimum_distance_mm == pytest.approx(1.5, abs=1e-9)
    assert result.requirement_verdict == "indeterminate"
    assert result.reason_codes == ("within_ambiguity_band",)


@pytest.mark.native
def test_native_coarse_grid_misses_the_violation_and_a_grid_with_45_deg_finds_it():
    coarse = sweep([0.0, 30.0, 60.0, 90.0], [-1.2])
    assert coarse.campaign_conclusion == "no_failure_found"
    assert coarse.minimum_measured_distance_mm == pytest.approx(8.048, abs=2e-3)
    assert "only" in coarse.scope_statement.lower()
    finer = sweep([0.0, 15.0, 30.0, 45.0, 60.0, 75.0, 90.0], [-1.2, 0.0, 1.2])
    assert finer.campaign_conclusion == "failure_found"
    assert finer.violated == 1
    assert finer.minimum_measured_distance_mm == pytest.approx(0.8, abs=ORACLE_TOLERANCE_MM)


def test_aggregation_rejects_an_unknown_verdict():
    with pytest.raises(ValueError):
        verify.aggregate_conclusion(["satisfied", "bogus"])
