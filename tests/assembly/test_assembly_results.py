# SPDX-License-Identifier: EUPL-1.2
"""Assembly verdicts and the sampled sweep (AP-02, AP-04, AP-05, properties 7 and 8)."""

from __future__ import annotations

import math

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pipeline_helpers import GapMeasure, dip_gap, make_context, measurement

from tolerance_arena import verify as v
from tolerance_arena.assembly import results as r
from tolerance_arena.assembly.types import AssemblyError
from tolerance_arena.kernel_types import FixtureError, NativeQueryError

CONTEXT = make_context()


def evaluate(gap: float, *, reference: float | None = None, repeat: float | None = None, **kw):
    scenario = CONTEXT.scenario(45.0, 0.0)
    measure = lambda s: measurement(gap, repeat_mm=repeat, **kw)  # noqa: E731
    ref = None if reference is None else (lambda s: reference)
    return r.evaluate(CONTEXT, scenario, measure, reference=ref)


def test_a_gap_above_the_requirement_with_an_agreeing_reference_is_satisfied() -> None:
    result = evaluate(2.0, reference=2.0)
    assert result.requirement_verdict == "satisfied" and result.reason_codes == ()
    assert result.relation == "separated"
    assert (result.reference_source, result.reference_distance_mm) == ("analytic", 2.0)
    assert result.checked_pair == ("arm", "post") and result.assembly_id == "stub-assembly"
    assert result.requirement == "arm-post gap >= 1.5 mm"
    assert result.witness_points_mm == ((0.0, 0.0, 0.0), (2.0, 0.0, 0.0))


def test_a_gap_below_the_requirement_is_violated_with_the_pin_reason_code() -> None:
    result = evaluate(0.8, reference=0.8)
    assert result.requirement_verdict == "violated"
    assert result.reason_codes == ("clearance_below_minimum",)


def test_a_gap_inside_the_ambiguity_band_is_indeterminate_on_both_sides() -> None:
    for gap in (1.5 - 5e-6, 1.5, 1.5 + 5e-6):
        result = evaluate(gap, reference=gap)
        assert result.requirement_verdict == "indeterminate", gap
        assert result.reason_codes == ("within_ambiguity_band",)


def test_a_reference_mismatch_is_indeterminate_even_below_the_minimum() -> None:
    for gap in (0.8, 2.0):
        result = evaluate(gap, reference=gap + 0.01)
        assert result.requirement_verdict == "indeterminate"
        assert result.reason_codes == ("native_reference_mismatch",)


def test_the_second_measurement_stands_in_when_there_is_no_analytic_reference() -> None:
    agree = evaluate(2.0, repeat=2.0)
    assert (agree.reference_source, agree.reference_distance_mm) == ("remeasure", 2.0)
    assert agree.requirement_verdict == "satisfied"
    drift = evaluate(2.0, repeat=2.1)
    assert drift.requirement_verdict == "indeterminate"
    assert drift.reason_codes == ("native_reference_mismatch",)


def test_no_reference_at_all_is_never_satisfied() -> None:
    result = evaluate(2.0)
    assert result.reference_source == "none" and result.reference_distance_mm is None
    assert result.requirement_verdict == "indeterminate"
    assert result.reason_codes == ("native_reference_mismatch",)
    assert result.abs_difference_mm is None


@pytest.mark.parametrize("repeat", [math.nan, math.inf, -math.inf, -0.1])
def test_a_repeat_distance_must_be_finite_and_not_negative(repeat: float) -> None:
    with pytest.raises(ValueError):
        measurement(1.0, repeat_mm=repeat)


def test_an_overlap_is_not_separated_and_a_non_finite_distance_is_not_judged() -> None:
    overlap = evaluate(0.0, reference=0.0, overlap=True)
    assert overlap.relation == "unknown" and overlap.requirement_verdict == "violated"
    assert overlap.reason_codes == ("clearance_below_minimum", "relation_unclassified")
    with pytest.raises(ValueError):
        measurement(math.nan)  # a non-finite distance cannot even be built as a measurement


@pytest.mark.parametrize(
    ("error", "reason", "code"),
    [
        (NativeQueryError("worker_timeout", "no reply"), "worker_timeout", "kernel_query_failed"),
        (FixtureError("bad solid"), "fixture_check_failed", "fixture_check_failed"),
        (AssemblyError("pose refused"), "fixture_check_failed", "fixture_check_failed"),
    ],
)
def test_a_failed_measurement_is_indeterminate_and_never_takes_the_reference(
    error: Exception, reason: str, code: str
) -> None:
    def failing(scenario):
        raise error

    result = r.evaluate(CONTEXT, CONTEXT.scenario(45.0, 0.0), failing, reference=lambda s: 0.1)
    assert result.requirement_verdict == "indeterminate"
    assert result.reason_codes == (code,) and result.native_error == reason
    assert result.minimum_distance_mm is None and result.witness_points_mm is None
    assert result.relation == "unknown"
    assert result.reference_distance_mm == 0.1  # recorded, never used as the measurement


def test_the_error_text_is_printable_ascii_and_cut() -> None:
    def failing(scenario):
        raise NativeQueryError("kernel_exception", "bad\x1b[31m" + "x" * 500)

    result = r.evaluate(CONTEXT, CONTEXT.scenario(45.0, 0.0), failing)
    assert result.native_detail is not None
    assert "\x1b" not in result.native_detail and len(result.native_detail) <= 200


def test_evaluate_refuses_a_scenario_outside_the_range_before_measuring() -> None:
    measure = GapMeasure(lambda q, d: 4.0)
    forged = r.AssemblyScenario.model_construct(q=500.0, delta_mm=0.0)
    with pytest.raises(v.InvalidScenario):
        r.evaluate(CONTEXT, forged, measure, reference=lambda s: 4.0)
    assert measure.calls == []


def test_a_result_that_disagrees_with_itself_is_refused() -> None:
    good = evaluate(2.0, reference=2.0)
    document = good.model_dump(mode="json")
    for change in (
        {"requirement_verdict": "violated"},
        {"reason_codes": ["within_ambiguity_band"]},
        {"minimum_clearance_mm": 2.0},
        {"abs_difference_mm": 0.5},
        {"requirement": "arm-post gap >= 9 mm"},
        {"relation": "unknown"},
    ):
        with pytest.raises(ValueError):
            r.AssemblyClearanceResult.model_validate({**document, **change})
    assert r.AssemblyClearanceResult.model_validate(document) == good


def test_a_failed_result_cannot_carry_a_measurement() -> None:
    def failing(scenario):
        raise NativeQueryError("worker_crashed", "gone")

    document = r.evaluate(CONTEXT, CONTEXT.scenario(1.0, 0.0), failing).model_dump(mode="json")
    for change in (
        {"minimum_distance_mm": 2.0},
        {"requirement_verdict": "satisfied"},
        {"reason_codes": ["clearance_below_minimum"]},
        {"witness_points_mm": [[0, 0, 0], [1, 0, 0]]},
    ):
        with pytest.raises(ValueError):
            r.AssemblyClearanceResult.model_validate({**document, **change})


def sweep(qs, deltas, measure=None):
    measure = measure or GapMeasure(dip_gap, repeat=dip_gap)
    return r.sweep(CONTEXT, qs, deltas, measure), measure


def test_a_sweep_is_its_grid_in_joint_major_order_with_counts_and_scope() -> None:
    result, measure = sweep([0.0, 30.0, 60.0, 90.0], [-1.2, 0.0, 1.2])
    assert result.points_evaluated == 12 == len(result.results)
    assert [(p.scenario.q, p.scenario.delta_mm) for p in result.results[:4]] == [
        (0.0, -1.2),
        (0.0, 0.0),
        (0.0, 1.2),
        (30.0, -1.2),
    ]
    assert (result.satisfied, result.violated, result.indeterminate) == (12, 0, 0)
    assert result.campaign_conclusion == "no_failure_found"
    assert result.minimum_measured_distance_mm == 4.0
    assert result.q_spacing == (30.0, 30.0, 30.0) and result.delta_spacing_mm == (1.2, 1.2)
    assert result.scope_statement.startswith("Sampled grid only: 12 points (4 q values x 3")
    assert "joint spacing 30, 30, 30 deg" in result.scope_statement
    assert "deviation spacing 1.2, 1.2 mm" in result.scope_statement
    assert "for the pair arm/post" in result.scope_statement
    assert "nothing between the grid points" in result.scope_statement.lower() or (
        "nothing about" in result.scope_statement
    )
    assert len(measure.calls) == 12


def test_a_sweep_that_hits_the_dip_finds_the_failure() -> None:
    result, _ = sweep([30.0, 45.0, 60.0], [-1.2])
    assert result.campaign_conclusion == "failure_found" and result.violated == 1


def test_one_bad_grid_point_refuses_the_whole_grid_before_any_measurement() -> None:
    measure = GapMeasure(dip_gap)
    for qs, ds in (([0.0, 91.0], [0.0]), ([0.0], [0.0, 1.3]), ([0.0, True], [0.0]), ([], [0.0])):
        with pytest.raises(v.InvalidScenario):
            r.sweep(CONTEXT, qs, ds, measure)
    assert measure.calls == []


def test_a_single_value_grid_says_single() -> None:
    result, _ = sweep([45.0], [0.0])
    assert "single joint value" in result.scope_statement
    assert "single deviation" in result.scope_statement


def test_a_prismatic_sweep_names_millimetres_for_the_joint() -> None:
    context = make_context(kind="prismatic", q_range=(0.0, 120.0))
    result = r.sweep(
        context, [0.0, 40.0], [0.0], GapMeasure(lambda q, d: 5.0, repeat=lambda q, d: 5.0)
    )
    assert "joint spacing 40 mm" in result.scope_statement


def test_a_sweep_summary_that_disagrees_with_its_results_is_refused() -> None:
    document = sweep([0.0, 30.0], [0.0])[0].model_dump(mode="json")
    for change in (
        {"violated": 1},
        {"points_evaluated": 5},
        {"campaign_conclusion": "failure_found"},
        {"minimum_measured_distance_mm": 0.5},
        {"scope_statement": "Everything is safe."},
        {"q_spacing": [1.0]},
    ):
        with pytest.raises(ValueError):
            r.AssemblySweepResult.model_validate({**document, **change})


@settings(max_examples=60, deadline=None)
@given(
    st.floats(min_value=0.0, max_value=6.0, allow_nan=False),
    st.sampled_from(["separated", "overlap"]),
    st.sampled_from(["match", "drift", "none"]),
)
def test_property_the_assembly_verdict_follows_the_pin_decision_rule(
    gap: float, relation: str, reference_mode: str
) -> None:
    overlap = relation == "overlap" or gap == 0.0
    if overlap:
        gap = 0.0
    reference = {"match": gap, "drift": gap + 0.01, "none": None}[reference_mode]
    result = (
        evaluate(gap, reference=reference, overlap=overlap)
        if reference is not None
        else (evaluate(gap, overlap=overlap))
    )
    settings_ = CONTEXT.settings()
    separated = not overlap and gap > settings_.oracle_tolerance_mm
    agrees = reference is not None and abs(gap - reference) <= settings_.oracle_tolerance_mm
    expected = v.classify_clearance(
        0.0 if overlap else gap,
        agrees=agrees,
        relation="separated" if separated else "unknown",
        settings=settings_,
    )
    assert (result.requirement_verdict, result.reason_codes) == expected
    if result.requirement_verdict == "satisfied":
        assert agrees and separated and gap > 1.5 + settings_.ambiguity_band_mm
    if reference_mode != "match":
        assert result.requirement_verdict != "satisfied"


def test_the_analytic_reference_wins_over_the_second_measurement() -> None:
    result = evaluate(2.0, reference=2.0, repeat=2.5)
    assert result.reference_source == "analytic" and result.reference_distance_mm == 2.0
    assert result.requirement_verdict == "satisfied"


def test_a_sweep_whose_results_are_not_the_grid_in_order_is_refused() -> None:
    document = sweep([0.0, 30.0], [0.0, 0.5])[0].model_dump(mode="json")
    document["results"] = list(reversed(document["results"]))
    with pytest.raises(ValueError, match="grid"):
        r.AssemblySweepResult.model_validate(document)
    document = sweep([0.0, 30.0], [0.0])[0].model_dump(mode="json")
    document["results"][0]["checked_pair"] = ["x", "y"]
    with pytest.raises(ValueError):
        r.AssemblySweepResult.model_validate(document)


def test_a_difference_that_is_small_but_wrong_is_refused() -> None:
    """Inside the tolerance the verdict does not change, so only the difference check sees it."""
    document = evaluate(2.0, reference=2.0).model_dump(mode="json")
    with pytest.raises(ValueError, match="abs_difference_mm"):
        r.AssemblyClearanceResult.model_validate({**document, "abs_difference_mm": 5e-6})
    with pytest.raises(ValueError, match="without a reference"):
        r.AssemblyClearanceResult.model_validate(
            {**evaluate(2.0).model_dump(mode="json"), "abs_difference_mm": 0.0}
        )


def test_a_sweep_scope_must_start_with_the_sampled_prefix_even_when_it_names_the_spacing() -> None:
    document = sweep([0.0, 30.0], [0.0])[0].model_dump(mode="json")
    forged = {**document, "scope_statement": "The whole domain is proven, with spacing of 30 deg."}
    with pytest.raises(ValueError, match="Sampled grid only"):
        r.AssemblySweepResult.model_validate(forged)
    no_spacing = {**document, "scope_statement": "Sampled grid only: two points."}
    with pytest.raises(ValueError, match="spacing"):
        r.AssemblySweepResult.model_validate(no_spacing)
