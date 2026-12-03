# SPDX-License-Identifier: EUPL-1.2
"""The result types refuse states that no honest run can produce (type invariants).

An honest ``ClearanceResult`` round-trips through JSON. An edited one (a verdict flipped to
``satisfied``, a gap that contradicts its reason codes, a failed query that carries a distance)
fails ``model_validate`` instead of being believed.
"""

from __future__ import annotations

import math

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from kernel_stubs import measurement, perfect_kernel
from pydantic import ValidationError

from tolerance_arena import verify as v
from tolerance_arena.kernel_types import FixtureError, NativeQueryError
from tolerance_arena.oracle import reference_clearance_mm

ANGLES = (0.0, 15.0, 30.0, 45.0, 60.0, 75.0, 90.0)
OFFSETS = (-1.2, 0.0, 1.2)


def honest(angle: float = 45.0, offset: float = -1.2, kind: str = "honest"):
    """One honest result: a perfect kernel, a mismatching one, a low gap or a failed query."""
    scenario = v.validate_scenario(angle, offset)
    reference = reference_clearance_mm(angle, offset)
    if kind == "honest":
        return v.evaluate(scenario, perfect_kernel)
    if kind == "mismatch":
        return v.evaluate(scenario, lambda _s: measurement(reference + 0.5))
    if kind == "low_gap":
        return v.evaluate(scenario, lambda _s: measurement(min(reference, 1.0)))
    if kind == "failed_query":

        def failing(_scenario):
            raise NativeQueryError("kernel_not_done", "IsDone() is false")

        return v.evaluate(scenario, failing)
    raise AssertionError(kind)


def edited(result, **changes):
    """``result`` as JSON with fields replaced, then validated: what a tampered document does."""
    document = result.model_dump(mode="json") | changes
    return v.ClearanceResult.model_validate(document)


# --- the classifier ---------------------------------------------------------------------------


@pytest.mark.parametrize("distance", [math.nan, math.inf, -math.inf])
@pytest.mark.parametrize("agrees", [True, False])
@pytest.mark.parametrize("relation", ["separated", "unknown"])
def test_a_non_finite_distance_is_indeterminate_whatever_else_is_claimed(
    distance, agrees, relation
):
    got = v.classify_clearance(distance, agrees=agrees, relation=relation)
    assert got == ("indeterminate", ("implausible_distance",))


@settings(max_examples=100, deadline=None)
@given(
    distance=st.sampled_from([math.nan, math.inf, -math.inf]),
    agrees=st.booleans(),
    relation=st.sampled_from(["separated", "unknown"]),
)
def test_property_a_non_finite_distance_never_classifies_as_satisfied_or_violated(
    distance, agrees, relation
):
    verdict, _ = v.classify_clearance(distance, agrees=agrees, relation=relation)
    assert verdict == "indeterminate"


def test_the_classifier_reads_its_thresholds_from_the_settings_it_is_given():
    wide = v.Settings(minimum_clearance_mm=3.0, ambiguity_band_mm=0.5)
    assert v.classify_clearance(2.0, agrees=True, relation="separated", settings=wide)[0] == (
        "violated"
    )
    assert v.classify_clearance(2.0, agrees=True, relation="separated")[0] == "satisfied"


# --- the tolerance magnitude ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("delta", "verdict", "reasons"),
    [
        (0.0, "satisfied", ()),
        (0.5e-5, "satisfied", ()),
        (-0.5e-5, "satisfied", ()),
        (2e-5, "indeterminate", ("native_reference_mismatch",)),
        (-2e-5, "indeterminate", ("native_reference_mismatch",)),
        (1e-3, "indeterminate", ("native_reference_mismatch",)),
        (-1e-3, "indeterminate", ("native_reference_mismatch",)),
    ],
)
def test_a_kernel_off_by_delta_agrees_only_inside_the_oracle_tolerance(delta, verdict, reasons):
    reference = reference_clearance_mm(45.0, 0.0)
    result = v.evaluate(v.validate_scenario(45.0, 0.0), lambda _s: measurement(reference + delta))
    assert (result.requirement_verdict, result.reason_codes) == (verdict, reasons)


# --- ClearanceResult: honest results validate -------------------------------------------------


@pytest.mark.parametrize("kind", ["honest", "mismatch", "low_gap", "failed_query"])
def test_all_84_honest_results_round_trip_through_validation(kind):
    count = 0
    for angle in ANGLES:
        for offset in OFFSETS:
            result = honest(angle, offset, kind)
            assert v.ClearanceResult.model_validate(result.model_dump(mode="json")) == result
            assert v.ClearanceResult.model_validate_json(result.model_dump_json()) == result
            count += 1
    assert count == 21


def test_the_result_names_its_fixture_and_the_requirement_it_judged():
    result = honest(45.0, -1.2)
    assert result.fixture == "rotating_pin_v1"
    assert result.requirement == "pin-obstacle gap >= 1.5 mm"
    document = result.model_dump(mode="json")
    assert document["fixture"] == "rotating_pin_v1"
    assert document["requirement"] == "pin-obstacle gap >= 1.5 mm"


def test_honest_json_keeps_its_field_names_and_value_types():
    document = honest(45.0, -1.2).model_dump(mode="json")
    assert document["checked_pair"] == ["pin", "obstacle"]
    assert document["reason_codes"] == ["clearance_below_minimum"]
    assert document["native_error"] is None and document["native_detail"] is None


# --- ClearanceResult: tampered or impossible results are refused ------------------------------


def test_an_indeterminate_mismatch_edited_to_satisfied_fails_validation():
    result = honest(45.0, 0.0, "mismatch")
    assert result.requirement_verdict == "indeterminate"
    with pytest.raises(ValidationError):
        edited(result, requirement_verdict="satisfied", reason_codes=[])


def test_a_satisfied_verdict_with_a_native_error_is_refused():
    with pytest.raises(ValidationError):
        edited(honest(45.0, 0.0), native_error="kernel_not_done")


def test_a_satisfied_verdict_with_a_gap_of_0_1_mm_is_refused():
    with pytest.raises(ValidationError):
        edited(
            honest(45.0, 0.0),
            minimum_distance_mm=0.1,
            abs_difference_mm=abs(0.1 - reference_clearance_mm(45.0, 0.0)),
        )


def test_a_separated_relation_with_a_gap_of_zero_is_refused():
    with pytest.raises(ValidationError):
        edited(
            honest(45.0, 0.0),
            minimum_distance_mm=0.0,
            abs_difference_mm=reference_clearance_mm(45.0, 0.0),
            relation="separated",
        )


def test_a_negative_gap_is_refused():
    with pytest.raises(ValidationError):
        edited(honest(45.0, 0.0), minimum_distance_mm=-1.0)


@pytest.mark.parametrize(
    "field", ["minimum_distance_mm", "reference_distance_mm", "abs_difference_mm"]
)
@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
def test_non_finite_measurement_fields_are_refused(field, bad):
    result = honest(45.0, 0.0)
    with pytest.raises(ValidationError):
        v.ClearanceResult.model_validate(result.model_dump() | {field: bad})


def test_a_negative_abs_difference_is_refused():
    with pytest.raises(ValidationError):
        edited(honest(45.0, 0.0), abs_difference_mm=-0.0001)


def test_an_abs_difference_that_contradicts_the_two_distances_is_refused():
    with pytest.raises(ValidationError):
        edited(honest(45.0, 0.0), abs_difference_mm=0.5)


def test_witness_points_without_a_distance_are_refused():
    failed = honest(45.0, 0.0, "failed_query")
    with pytest.raises(ValidationError):
        edited(failed, witness_points_mm=[[0.0, 0.0, 0.0], [1.0, 0.0, 0.0]])


def test_a_failed_query_that_carries_a_distance_is_refused():
    failed = honest(45.0, 0.0, "failed_query")
    with pytest.raises(ValidationError):
        edited(failed, minimum_distance_mm=2.0, abs_difference_mm=0.0)


def test_a_failed_query_cannot_be_relabelled_satisfied():
    failed = honest(45.0, 0.0, "failed_query")
    with pytest.raises(ValidationError):
        edited(failed, requirement_verdict="satisfied", reason_codes=[])


def test_a_completed_query_without_witness_points_is_refused():
    with pytest.raises(ValidationError):
        edited(honest(45.0, 0.0), witness_points_mm=None)


def test_a_different_checked_pair_is_refused():
    with pytest.raises(ValidationError):
        edited(honest(45.0, 0.0), checked_pair=["pin", "pin"])


def test_an_unknown_reason_code_is_refused():
    with pytest.raises(ValidationError):
        edited(honest(45.0, -1.2), reason_codes=["made_up_reason"])


def test_a_minimum_clearance_that_differs_from_the_settings_is_refused():
    with pytest.raises(ValidationError):
        edited(honest(45.0, 0.0), minimum_clearance_mm=-5.0)
    with pytest.raises(ValidationError):
        edited(honest(45.0, 0.0), minimum_clearance_mm=0.1)


def test_a_reference_distance_that_is_not_the_oracle_value_is_refused():
    result = honest(45.0, 0.0, "mismatch")
    with pytest.raises(ValidationError):
        edited(result, reference_distance_mm=result.minimum_distance_mm, abs_difference_mm=0.0)


def test_a_fixture_name_or_requirement_text_that_was_edited_is_refused():
    with pytest.raises(ValidationError):
        edited(honest(45.0, 0.0), fixture="another_fixture")
    with pytest.raises(ValidationError):
        edited(honest(45.0, 0.0), requirement="pin-obstacle gap >= 0.1 mm")


def test_the_scenario_of_a_result_must_be_in_the_fixture_domain():
    with pytest.raises(ValidationError):
        edited(honest(45.0, 0.0), scenario={"angle_deg": 500.0, "offset_mm": 0.0})


# --- the error text: the code is the error, the text is detail --------------------------------


def test_a_native_error_is_exactly_its_reason_code_and_the_text_goes_to_native_detail():
    result = honest(45.0, 0.0, "failed_query")
    assert result.native_error == "kernel_not_done"
    assert result.native_detail == "IsDone() is false"


def test_a_fixture_error_has_a_fixed_code_and_sanitised_detail():
    def broken(_scenario):
        raise FixtureError("pin broke \x1b[2J  and\nmore " + "x" * 400)

    result = v.evaluate(v.validate_scenario(45.0, 0.0), broken)
    assert result.native_error == "fixture_check_failed"
    assert result.reason_codes == ("fixture_check_failed",)
    detail = result.native_detail
    assert detail is not None and len(detail) <= 200
    assert all(0x20 <= ord(c) < 0x7F for c in detail)
    assert detail.startswith("pin broke ?[2J")


def test_printable_ascii_replaces_every_other_character_and_truncates():
    assert v.printable_ascii("a\x1bbéc\n", limit=10) == "a?b?c?"
    assert v.printable_ascii("x" * 50, limit=10) == "x" * 10


def test_a_native_detail_on_a_completed_query_is_refused():
    with pytest.raises(ValidationError):
        edited(honest(45.0, 0.0), native_detail="no error happened")


# --- Settings ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "changes",
    [
        {"minimum_clearance_mm": 0.0},
        {"minimum_clearance_mm": -1.5},
        {"oracle_tolerance_mm": math.nan},
        {"ambiguity_band_mm": math.inf},
        {"ambiguity_band_mm": 0.0},
        {"ambiguity_band_mm": 1.5},
        {"ambiguity_band_mm": 2.0},
        {"minimum_clearance_mm": "1.5"},
        {"unexpected": 1.0},
    ],
)
def test_settings_refuse_values_the_decision_rule_cannot_use(changes):
    with pytest.raises(ValidationError):
        v.Settings(**changes)


def test_settings_are_frozen():
    with pytest.raises(ValidationError):
        v.Settings().minimum_clearance_mm = 0.1  # type: ignore[misc]


# --- Scenario ---------------------------------------------------------------------------------


def test_a_scenario_built_around_validation_is_refused_by_evaluate():
    forged = v.Scenario.model_construct(angle_deg=500.0, offset_mm=0.0)
    with pytest.raises(v.InvalidScenario):
        v.evaluate(forged, perfect_kernel)


def test_a_scenario_copied_with_an_out_of_range_value_is_refused_by_evaluate():
    copied = v.validate_scenario(45.0, 0.0).model_copy(update={"offset_mm": 9.0})
    with pytest.raises(v.InvalidScenario):
        v.evaluate(copied, perfect_kernel)


def test_evaluate_refuses_a_non_scenario():
    with pytest.raises(v.InvalidScenario):
        v.evaluate({"angle_deg": 45.0, "offset_mm": 0.0}, perfect_kernel)  # type: ignore[arg-type]


def test_a_valid_scenario_still_evaluates_and_the_kernel_is_asked_once():
    calls = []
    result = v.evaluate(
        v.validate_scenario(45.0, 0.0), lambda s: calls.append(s) or perfect_kernel(s)
    )
    assert result.requirement_verdict == "satisfied" and len(calls) == 1


# --- SweepResult ------------------------------------------------------------------------------


def swept():
    return v.sweep([0.0, 45.0, 90.0], [-1.2, 0.0], perfect_kernel)


def tampered(**changes):
    return v.SweepResult.model_validate(swept().model_dump(mode="json") | changes)


def test_an_honest_sweep_round_trips():
    result = swept()
    assert v.SweepResult.model_validate(result.model_dump(mode="json")) == result


@pytest.mark.parametrize(
    "changes",
    [
        {"violated": 0},
        {"satisfied": 6},
        {"indeterminate": 1},
        {"points_evaluated": 5},
        {"campaign_conclusion": "no_failure_found"},
        {"campaign_conclusion": "inconclusive"},
        {"sampled": False},
        {"scope_statement": ""},
        {"scope_statement": "All poses were checked."},
        # It has the word the next guard needs, so only the prefix guard can refuse it.
        {"scope_statement": "Grid spacing was checked."},
        {"minimum_measured_distance_mm": 9.0},
        {"checked_pair": ["pin", "pin"]},
    ],
    ids=lambda changes: ",".join(f"{k}={v!r}" for k, v in changes.items()),
)
def test_a_sweep_whose_summary_contradicts_its_results_is_refused(changes):
    tampered()  # control: an unchanged document validates
    with pytest.raises(ValidationError):
        tampered(**changes)


def test_a_sweep_without_results_is_refused():
    with pytest.raises(ValidationError):
        tampered(results=[], points_evaluated=0, violated=0, satisfied=0, indeterminate=0)


def test_a_sweep_whose_results_are_not_the_grid_is_refused():
    document = swept().model_dump(mode="json")
    document["results"] = document["results"][::-1]
    with pytest.raises(ValidationError):
        v.SweepResult.model_validate(document)


def test_aggregate_conclusion_takes_any_iterable_of_verdicts():
    assert v.aggregate_conclusion(x for x in ("satisfied", "violated")) == "failure_found"
    with pytest.raises(ValueError):
        v.aggregate_conclusion(iter(()))


# --- the sweep survives a failed reap (a failed worker never aborts a campaign) ----------------


def test_a_failed_reap_on_the_last_point_is_indeterminate_and_the_earlier_violation_stands():
    from tolerance_arena.worker import SupervisorError

    def measure(scenario):
        if scenario.angle_deg == 90.0:
            raise SupervisorError("process 7 could not be reaped after terminate and kill")
        return perfect_kernel(scenario)

    result = v.sweep([0.0, 45.0, 90.0], [-1.2], measure)
    assert result.campaign_conclusion == "failure_found"
    third = result.results[2]
    assert third.requirement_verdict == "indeterminate"
    assert third.native_error == "worker_unreapable"
    assert result.results[1].requirement_verdict == "violated"
    assert (result.violated, result.indeterminate) == (1, 1)


def test_a_failed_process_start_reads_as_indeterminate_through_the_verifier():
    def measure(_scenario):
        raise NativeQueryError("worker_start_failed", "OSError: Cannot allocate memory")

    result = v.evaluate(v.validate_scenario(45.0, 0.0), measure)
    assert result.requirement_verdict == "indeterminate"
    assert result.native_error == "worker_start_failed"


# --- the environment helper -------------------------------------------------------------------


def test_distribution_version_reports_an_installed_package_and_a_missing_one():
    assert v.distribution_version("pydantic") not in ("", "not installed")
    assert v.distribution_version("no-such-distribution-xyz") == "not installed"
    assert v.environment()["build123d"] == v.distribution_version("build123d")
