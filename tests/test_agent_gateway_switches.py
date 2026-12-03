# SPDX-License-Identifier: EUPL-1.2
"""The two ablation switches of the gateway (rung v6, experiments K and O).

``omit_coverage`` drops the coverage block from an ``evaluate_scenarios`` result.
``withhold_results`` returns the result id and the status of each pose and nothing else: the gap,
the verdict and the coverage stay in the stored measurement, which the harness still scores. With
both switches off the result is byte-identical to the one of tag ``eval-v5``. The tests use an
oracle-backed stand-in for the kernel, so they need neither CAD nor a model.
"""

from __future__ import annotations

import json

import pytest
from agent_helpers import OracleMeasure

from tolerance_arena.agents.budget import Budget, BudgetLimits
from tolerance_arena.agents.gateway import (
    ABLATIONS,
    WITHHELD_NOTICE,
    Gateway,
    ToolRejected,
    ablation_switches,
    compact_json,
    result_id,
)
from tolerance_arena.verify import Scenario

ADVERSE = {"angle_deg": 45, "offset_mm": -1.2}
NOMINAL = {"angle_deg": 45, "offset_mm": 0}
ADVERSE_ID = result_id(Scenario(angle_deg=45, offset_mm=-1.2))

# Captured from the tree of tag eval-v5 with a clock that never advances: one pose at 45 degrees
# and offset "-1.2", then read_evidence on its id. The default gateway must keep producing them.
GOLDEN_EVALUATION = (
    '{"results":[{"index":0,"status":"evaluated","result_id":"res-7e78f36ae53fc1d7",'
    '"angle_deg":45.0,"offset_mm":-1.2,"verdict":"violated",'
    '"reason_codes":["clearance_below_minimum"],"gap_mm":0.799999999999998,'
    '"minimum_clearance_mm":1.5,"native_error":null,"cache_hit":false}],'
    '"coverage":{"distinct_poses":1,"angle_deg":{"min":45.0,"max":45.0,"thirds":[0,1,0],'
    '"unsampled_ends":["low","high"]},"offset_mm":{"min":-1.2,"max":-1.2,"thirds":[1,0,0],'
    '"unsampled_ends":["high"]},"smallest_gap":{"result_id":"res-7e78f36ae53fc1d7",'
    '"angle_deg":45.0,"offset_mm":-1.2,"gap_mm":0.799999999999998}},'
    '"budget":{"evaluation_credits":{"used":1,"limit":500},"model_requests":{"used":0,"limit":4},'
    '"tool_dispatches":{"used":1,"limit":8},"agent_invocations":{"used":0,"limit":1},'
    '"active_seconds":{"used":0.0,"limit":120.0}}}'
)
GOLDEN_EVIDENCE = (
    '{"evidence":[{"id":"res-7e78f36ae53fc1d7","status":"found","scenario":'
    '{"angle_deg":45.0,"offset_mm":-1.2},"verdict":"violated",'
    '"reason_codes":["clearance_below_minimum"],"gap_mm":0.799999999999998,"relation":"separated",'
    '"native_error":null,"provenance":{"checked_pair":["pin","obstacle"],'
    '"minimum_clearance_mm":1.5,"oracle_tolerance_mm":1e-05,"ambiguity_band_mm":1e-05}}]}'
)
LEAKS = ('"gap_mm":', '"verdict":', '"coverage":', '"reason_codes":', '"minimum_clearance_mm":')


def make(*, limits=None, **switches):
    measure = OracleMeasure()
    budget = Budget(limits, clock=lambda: 0.0)
    return Gateway(budget=budget, measure=measure, **switches), budget, measure


def evaluate(gateway, *scenarios, **kwargs):
    return gateway.evaluate_scenarios({"scenarios": list(scenarios)}, **kwargs)


# --- both switches off: the bytes of tag eval-v5 ------------------------------------------------


def test_with_both_switches_off_a_result_is_byte_identical_to_the_one_of_tag_eval_v5():
    gateway, _, _ = make()
    assert compact_json(evaluate(gateway, {"angle_deg": 45, "offset_mm": "-1.2"})) == (
        GOLDEN_EVALUATION
    )


def test_with_both_switches_off_read_evidence_is_byte_identical_to_the_one_of_tag_eval_v5():
    gateway, _, _ = make()
    evaluate(gateway, {"angle_deg": 45, "offset_mm": "-1.2"})
    assert compact_json(gateway.read_evidence({"ids": [ADVERSE_ID]})) == GOLDEN_EVIDENCE


def test_naming_both_switches_off_is_the_default():
    named, _, _ = make(omit_coverage=False, withhold_results=False)
    default, _, _ = make()
    assert compact_json(evaluate(named, ADVERSE, NOMINAL)) == compact_json(
        evaluate(default, ADVERSE, NOMINAL)
    )


# --- arm K: no coverage block -------------------------------------------------------------------


def test_omit_coverage_drops_the_coverage_block_and_nothing_else():
    full, _, _ = make()
    omitted, _, _ = make(omit_coverage=True)
    expected = evaluate(full, ADVERSE, NOMINAL)
    out = evaluate(omitted, ADVERSE, NOMINAL)
    assert list(out) == ["results", "budget"]
    assert out["results"] == expected["results"]
    assert out["budget"] == expected["budget"]
    assert '"coverage"' not in compact_json(out)


def test_omit_coverage_keeps_the_gap_the_verdict_and_the_stored_measurement():
    full, _, _ = make()
    omitted, _, _ = make(omit_coverage=True)
    evaluate(full, ADVERSE, NOMINAL)
    out = evaluate(omitted, ADVERSE, NOMINAL)
    first = out["results"][0]
    assert first["verdict"] == "violated" and first["gap_mm"] == pytest.approx(0.8)
    assert omitted.measured() == full.measured()
    assert omitted.outcome() == "failure_found"


def test_omit_coverage_keeps_the_last_request_notice():
    gateway, budget, _ = make(omit_coverage=True)
    for _ in range(3):
        budget.reserve_model_request()
    out = evaluate(gateway, ADVERSE)
    assert "coverage" not in out
    assert out["requests_remaining"] == 1 and "instruction" in out


def test_omit_coverage_does_not_change_read_evidence():
    full, _, _ = make()
    omitted, _, _ = make(omit_coverage=True)
    evaluate(full, ADVERSE)
    evaluate(omitted, ADVERSE)
    assert omitted.read_evidence({"ids": [ADVERSE_ID]}) == full.read_evidence({"ids": [ADVERSE_ID]})


# --- arm O: results withheld --------------------------------------------------------------------


def test_the_withheld_notice_is_one_fixed_sentence_that_names_what_it_withholds():
    assert WITHHELD_NOTICE.endswith(".") and WITHHELD_NOTICE.count(".") == 1
    for word in ("experiment", "withholds", "gap", "verdicts", "coverage"):
        assert word in WITHHELD_NOTICE
    assert "—" not in WITHHELD_NOTICE and "–" not in WITHHELD_NOTICE


def test_withhold_results_returns_the_id_and_the_status_of_each_pose_and_the_notice():
    gateway, _, _ = make(withhold_results=True)
    out = evaluate(gateway, ADVERSE, NOMINAL)
    assert list(out) == ["results", "withheld", "budget"]
    assert out["withheld"] == WITHHELD_NOTICE
    assert out["results"] == [
        {"index": 0, "status": "evaluated", "result_id": ADVERSE_ID},
        {
            "index": 1,
            "status": "evaluated",
            "result_id": result_id(Scenario(angle_deg=45, offset_mm=0)),
        },
    ]


def test_withhold_results_leaks_no_gap_verdict_coverage_or_reason():
    gateway, _, _ = make(withhold_results=True)
    text = compact_json(evaluate(gateway, ADVERSE, NOMINAL, {"angle_deg": 10, "offset_mm": "0.5"}))
    for leak in LEAKS:
        assert leak not in text
    assert "0.79" not in text and "violated" not in text and "satisfied" not in text


def test_withhold_results_still_measures_and_stores_every_pose_with_the_real_kernel():
    full, _, full_measure = make()
    held, _, held_measure = make(withhold_results=True)
    evaluate(full, ADVERSE, NOMINAL)
    evaluate(held, ADVERSE, NOMINAL)
    assert held.measured() == full.measured()
    assert [(s.angle_deg, s.offset_mm) for s in held_measure.calls] == [
        (s.angle_deg, s.offset_mm) for s in full_measure.calls
    ]
    assert held.measured()[0]["gap_mm"] is not None
    assert {row["verdict"] for row in held.measured()} == {"violated", "satisfied"}
    assert held.outcome() == "failure_found"
    assert ADVERSE_ID in held.evidence_ids()


def test_withhold_results_charges_the_same_budget_and_reports_it():
    full, full_budget, _ = make()
    held, held_budget, _ = make(withhold_results=True)
    out_full = evaluate(full, ADVERSE, NOMINAL)
    out_held = evaluate(held, ADVERSE, NOMINAL)
    assert held_budget.snapshot() == full_budget.snapshot()
    assert held_budget.counters() == full_budget.counters()
    assert out_held["budget"] == out_full["budget"]


def test_withhold_results_shows_an_invalid_pose_as_the_input_rejection_it_is():
    full, _, _ = make()
    held, _, _ = make(withhold_results=True)
    outside = {"angle_deg": 200, "offset_mm": "0"}
    expected = evaluate(full, outside)["results"][0]
    row = evaluate(held, outside)["results"][0]
    assert row == expected and row["status"] == "invalid"
    assert held.measured() == ()


def test_withhold_results_shows_a_repeated_pose_without_the_cache_flag():
    gateway, _, _ = make(withhold_results=True)
    evaluate(gateway, ADVERSE)
    again = evaluate(gateway, ADVERSE)["results"][0]
    assert again == {"index": 0, "status": "evaluated", "result_id": ADVERSE_ID}


def test_withhold_results_keeps_the_last_request_notice():
    gateway, budget, _ = make(withhold_results=True)
    for _ in range(3):
        budget.reserve_model_request()
    out = evaluate(gateway, ADVERSE)
    assert out["requests_remaining"] == 1 and "instruction" in out


def test_withhold_results_withholds_the_gap_in_read_evidence_too():
    gateway, _, _ = make(withhold_results=True)
    evaluate(gateway, ADVERSE)
    out = gateway.read_evidence({"ids": [ADVERSE_ID, "res-0000000000000000"]})
    assert out["evidence"] == [
        {"id": ADVERSE_ID, "status": "found"},
        {"id": "res-0000000000000000", "status": "not_found"},
    ]
    assert out["withheld"] == WITHHELD_NOTICE
    text = compact_json(out)
    for leak in LEAKS + ('"scenario":', '"provenance":', '"relation":'):
        assert leak not in text


def test_a_retried_delivery_of_a_withheld_result_is_the_same_withheld_result():
    gateway, budget, _ = make(withhold_results=True)
    first = evaluate(gateway, ADVERSE, request_id="req-1")
    used = budget.snapshot()["evaluation_credits"]["used"]
    again = evaluate(gateway, ADVERSE, request_id="req-1")
    assert again == first and again["withheld"] == WITHHELD_NOTICE
    assert budget.snapshot()["evaluation_credits"]["used"] == used


def test_both_switches_on_give_the_withheld_result():
    both, _, _ = make(omit_coverage=True, withhold_results=True)
    held, _, _ = make(withhold_results=True)
    assert compact_json(evaluate(both, ADVERSE, NOMINAL)) == compact_json(
        evaluate(held, ADVERSE, NOMINAL)
    )


def test_a_withheld_result_stays_inside_the_result_bound_and_a_batch_of_eight_works():
    gateway, _, _ = make(withhold_results=True)
    batch = [{"angle_deg": 10 * i, "offset_mm": "0.1"} for i in range(8)]
    out = evaluate(gateway, *batch)
    assert len(out["results"]) == 8
    assert all(set(row) == {"index", "status", "result_id"} for row in out["results"])


def test_a_rejected_call_is_rejected_the_same_way_with_the_switch_on():
    gateway, _, _ = make(withhold_results=True, limits=BudgetLimits(max_batch=2))
    with pytest.raises(ToolRejected) as caught:
        evaluate(gateway, ADVERSE, NOMINAL, ADVERSE)
    assert caught.value.code == "invalid_request"


# --- the switches are validated -----------------------------------------------------------------


@pytest.mark.parametrize("name", ["omit_coverage", "withhold_results"])
@pytest.mark.parametrize("value", ["yes", 1, 0, None, "true", [], {}])
def test_a_switch_that_is_not_a_bool_is_refused(name, value):
    with pytest.raises(ValueError, match=name):
        Gateway(budget=Budget(), measure=OracleMeasure(), **{name: value})


def test_the_ablation_names_are_the_three_arms():
    assert ABLATIONS == ("none", "omit_coverage", "withhold_results")


@pytest.mark.parametrize(
    ("name", "switches"),
    [
        ("none", {"omit_coverage": False, "withhold_results": False}),
        ("omit_coverage", {"omit_coverage": True, "withhold_results": False}),
        ("withhold_results", {"omit_coverage": False, "withhold_results": True}),
    ],
)
def test_an_ablation_name_selects_its_switches(name, switches):
    assert ablation_switches(name) == switches
    gateway = Gateway(budget=Budget(), measure=OracleMeasure(), **ablation_switches(name))
    assert isinstance(gateway, Gateway)


@pytest.mark.parametrize(
    "name", ["", "None", "omit", "Omit_Coverage", "withhold", "both", "off", " none", None, 0, True]
)
def test_an_unknown_ablation_name_is_refused(name):
    with pytest.raises(ValueError, match="ablation"):
        ablation_switches(name)


def test_the_switches_are_keyword_only():
    with pytest.raises(TypeError):
        Gateway(Budget(), OracleMeasure(), None, True)  # type: ignore[misc]


def test_a_withheld_result_is_valid_json_with_the_notice_as_text():
    gateway, _, _ = make(withhold_results=True)
    decoded = json.loads(compact_json(evaluate(gateway, ADVERSE)))
    assert isinstance(decoded["withheld"], str)
