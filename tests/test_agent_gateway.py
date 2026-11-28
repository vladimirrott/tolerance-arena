# SPDX-License-Identifier: EUPL-1.2
"""The typed gateway between the model's tool calls and the verifier (issue 4, spec 8.4 and 8.5).

Every tool receives the raw parsed JSON the model produced. Nothing is coerced, every call is
charged before it runs, and a measured number can only come from ``verify.evaluate``. These tests
use an oracle-backed stand-in for the kernel, so they need neither CAD nor a model.
"""

from __future__ import annotations

import json
import math

import pytest
from agent_helpers import OracleMeasure

from tolerance_arena import verify as v
from tolerance_arena.agents.budget import Budget, BudgetLimits
from tolerance_arena.agents.gateway import MAX_RESULT_BYTES, Gateway, ToolRejected
from tolerance_arena.kernel_types import NativeQueryError

ADVERSE = {"angle_deg": 45, "offset_mm": -1.2}
NOMINAL = {"angle_deg": 45, "offset_mm": 0}


def make(limits: BudgetLimits | None = None, measure=None, clock=None):
    measure = measure or OracleMeasure()
    kwargs = {"clock": clock} if clock else {}
    budget = Budget(limits, **kwargs)
    return Gateway(budget=budget, measure=measure), budget, measure


def evaluate(gateway, *scenarios, **kwargs):
    return gateway.evaluate_scenarios({"scenarios": list(scenarios)}, **kwargs)


# --- describe_problem -------------------------------------------------------------------------


def test_describe_problem_states_units_bounds_requirement_and_budget():
    gateway, _, _ = make()
    out = gateway.describe_problem({})
    assert out["units"] == {"angle": "degrees", "length": "millimetres"}
    assert out["parameters"]["angle_deg"]["range"] == [0.0, 90.0]
    assert out["parameters"]["offset_mm"]["range"] == [-1.2, 1.2]
    assert out["requirement"]["minimum_clearance_mm"] == 1.5
    assert out["requirement"]["checked_pair"] == ["pin", "obstacle"]
    assert out["supported_search_methods"] == []
    assert out["budget"]["tool_dispatches"] == {"used": 1, "limit": 8}


@pytest.mark.parametrize("raw", [{"path": "/etc/passwd"}, {"project_id": "other"}, [], None, "x"])
def test_describe_problem_takes_no_arguments(raw):
    gateway, budget, _ = make()
    with pytest.raises(ToolRejected) as caught:
        gateway.describe_problem(raw)
    assert caught.value.code == "invalid_request"
    assert budget.snapshot()["tool_dispatches"]["used"] == 1  # the rejected call still counts


# --- evaluate_scenarios: the happy path -------------------------------------------------------


def test_a_scenario_is_measured_by_the_verifier_and_given_a_result_id():
    gateway, budget, measure = make()
    out = evaluate(gateway, ADVERSE, NOMINAL)
    adverse, nominal = out["results"]
    expected = v.evaluate(v.validate_scenario(45, -1.2), measure=OracleMeasure())
    assert adverse["status"] == "evaluated"
    assert adverse["verdict"] == expected.requirement_verdict == "violated"
    assert adverse["gap_mm"] == expected.minimum_distance_mm
    assert adverse["reason_codes"] == ["clearance_below_minimum"]
    assert nominal["verdict"] == "satisfied" and nominal["gap_mm"] == pytest.approx(2.0)
    assert adverse["result_id"].startswith("res-") and adverse["result_id"] != nominal["result_id"]
    assert len(measure.calls) == 2
    assert budget.counters()["native_cad_calls"] == 2
    assert budget.snapshot()["evaluation_credits"]["used"] == 2


def test_the_result_id_depends_on_the_scenario_only_not_on_how_it_was_typed():
    first, _, _ = make()
    second, _, _ = make()
    a = evaluate(first, {"angle_deg": 45, "offset_mm": -1})["results"][0]["result_id"]
    b = evaluate(second, {"angle_deg": 45.0, "offset_mm": -1.0})["results"][0]["result_id"]
    c = evaluate(second, {"angle_deg": 46.0, "offset_mm": -1.0})["results"][0]["result_id"]
    assert a == b and a != c


def test_negative_zero_and_zero_are_one_pose_with_one_id():
    gateway, _, measure = make()
    a = evaluate(gateway, {"angle_deg": 45, "offset_mm": 0.0})["results"][0]
    b = evaluate(gateway, {"angle_deg": 45, "offset_mm": -0.0})["results"][0]
    assert a["result_id"] == b["result_id"] and b["cache_hit"] is True
    assert len(measure.calls) == 1


def test_a_failed_query_is_not_cached_so_a_retry_measures_again():
    answers = [NativeQueryError("worker_timeout", "no answer"), None]
    oracle = OracleMeasure()

    def flaky(scenario):
        failure = answers.pop(0)
        if failure:
            raise failure
        return oracle(scenario)

    gateway, budget, _ = make(measure=flaky)
    first = evaluate(gateway, NOMINAL)["results"][0]
    second = evaluate(gateway, NOMINAL)["results"][0]
    assert first["verdict"] == "indeterminate" and first["cache_hit"] is False
    assert second["verdict"] == "satisfied" and second["cache_hit"] is False
    assert second["result_id"] == first["result_id"]
    assert budget.counters()["native_cad_calls"] == 2
    assert gateway.outcome() == "no_failure_found"  # the retry replaced the failed record


def test_a_failed_kernel_query_is_indeterminate_and_never_a_pass():
    def failing(_scenario):
        raise NativeQueryError("worker_crashed", "the worker died")

    gateway, _, _ = make(measure=failing)
    result = evaluate(gateway, NOMINAL)["results"][0]
    assert result["status"] == "evaluated"
    assert result["verdict"] == "indeterminate"
    assert result["gap_mm"] is None
    assert result["native_error"] == "worker_crashed"
    assert result["reason_codes"] == ["kernel_query_failed"]


# --- evaluate_scenarios: what is refused ------------------------------------------------------


@pytest.mark.parametrize(
    "raw",
    [
        [],
        None,
        "scenarios",
        {},
        {"scenarios": []},
        {"scenarios": "all"},
        {"scenarios": [ADVERSE], "path": "/tmp/x"},
        {"scenarios": [ADVERSE] * 9},
    ],
)
def test_a_malformed_or_oversized_request_is_rejected_before_any_credit_or_cad_work(raw):
    gateway, budget, measure = make()
    with pytest.raises(ToolRejected) as caught:
        gateway.evaluate_scenarios(raw)
    assert caught.value.code == "invalid_request"
    assert measure.calls == []
    snap = budget.snapshot()
    assert snap["tool_dispatches"]["used"] == 1  # a rejected dispatch counts toward the cap
    assert snap["evaluation_credits"]["used"] == 0


@pytest.mark.parametrize(
    "bad",
    [
        {"angle_deg": True, "offset_mm": 0},
        {"angle_deg": "45", "offset_mm": 0},
        {"angle_deg": math.nan, "offset_mm": 0},
        {"angle_deg": math.inf, "offset_mm": 0},
        {"angle_deg": 45, "offset_mm": 1.2000001},
        {"angle_deg": -0.1, "offset_mm": 0},
        {"angle_deg": 91, "offset_mm": 0},
        {"angle_deg": 45},
        {"angle_deg": 45, "offset_mm": 0, "pose": "hidden"},
        [45, 0],
        None,
    ],
)
def test_an_invalid_scenario_is_reported_charged_and_never_measured(bad):
    gateway, budget, measure = make()
    out = evaluate(gateway, bad, NOMINAL)
    invalid, valid = out["results"]
    assert invalid["status"] == "invalid" and invalid["problem"]
    assert "result_id" not in invalid
    assert valid["status"] == "evaluated"  # one bad neighbour does not sink the batch
    assert len(measure.calls) == 1
    assert budget.snapshot()["evaluation_credits"]["used"] == 2
    assert budget.counters()["invalid_proposals"] == 1


def test_a_repeated_scenario_is_a_cache_hit_and_still_costs_a_credit():
    gateway, budget, measure = make()
    first = evaluate(gateway, ADVERSE)["results"][0]
    second, third = evaluate(gateway, ADVERSE, {"angle_deg": 45.0, "offset_mm": -1.2})["results"]
    assert first["cache_hit"] is False
    assert second["cache_hit"] is True and third["cache_hit"] is True
    assert second["result_id"] == first["result_id"] == third["result_id"]
    assert len(measure.calls) == 1
    assert budget.counters()["cache_hits"] == 2
    assert budget.snapshot()["evaluation_credits"]["used"] == 3


def test_a_batch_that_does_not_fit_the_credits_is_refused_whole():
    gateway, budget, measure = make(BudgetLimits(evaluation_credits=3))
    with pytest.raises(ToolRejected) as caught:
        evaluate(gateway, ADVERSE, NOMINAL, ADVERSE, NOMINAL)
    assert caught.value.code == "budget_exhausted"
    assert "evaluation_credits" in str(caught.value)
    assert measure.calls == []
    assert budget.snapshot()["evaluation_credits"]["used"] == 0
    assert len(evaluate(gateway, ADVERSE, NOMINAL)["results"]) == 2  # the refusal took nothing


def test_the_ninth_dispatch_is_refused_before_it_runs():
    gateway, budget, measure = make()
    for _ in range(8):
        evaluate(gateway, ADVERSE)
    calls = len(measure.calls)
    with pytest.raises(ToolRejected) as caught:
        evaluate(gateway, {"angle_deg": 10, "offset_mm": 0})
    assert caught.value.code == "budget_exhausted" and "tool_dispatches" in str(caught.value)
    assert len(measure.calls) == calls


def test_an_expired_phase_refuses_every_tool():
    class Clock:
        now = 0.0

        def __call__(self):
            return self.now

    clock = Clock()
    gateway, _, measure = make(clock=clock)
    clock.now = 500.0
    for call in (
        lambda: gateway.describe_problem({}),
        lambda: evaluate(gateway, ADVERSE),
        lambda: gateway.read_evidence({"ids": ["res-0"]}),
    ):
        with pytest.raises(ToolRejected) as caught:
            call()
        assert caught.value.code == "budget_exhausted" and "active_seconds" in str(caught.value)
    assert measure.calls == []


# --- idempotent delivery ----------------------------------------------------------------------


def test_the_same_request_id_and_payload_replays_the_recorded_result_without_a_debit():
    gateway, budget, measure = make()
    first = evaluate(gateway, ADVERSE, request_id="req-1")
    used = budget.snapshot()
    replay = evaluate(gateway, ADVERSE, request_id="req-1")
    assert replay["results"] == first["results"]
    assert budget.snapshot()["evaluation_credits"] == used["evaluation_credits"]
    assert budget.snapshot()["tool_dispatches"] == used["tool_dispatches"]
    assert len(measure.calls) == 1


def test_the_same_request_id_with_another_payload_is_an_error():
    gateway, _, _ = make()
    evaluate(gateway, ADVERSE, request_id="req-1")
    with pytest.raises(ToolRejected) as caught:
        evaluate(gateway, NOMINAL, request_id="req-1")
    assert caught.value.code == "request_id_conflict"


def test_a_fresh_request_id_for_the_same_coordinates_is_charged_again():
    gateway, budget, _ = make()
    evaluate(gateway, ADVERSE, request_id="req-1")
    evaluate(gateway, ADVERSE, request_id="req-2")
    assert budget.snapshot()["evaluation_credits"]["used"] == 2


def test_two_calls_without_a_request_id_are_never_treated_as_one_delivery():
    gateway, budget, _ = make()
    evaluate(gateway, ADVERSE)
    evaluate(gateway, ADVERSE)
    assert budget.snapshot()["tool_dispatches"]["used"] == 2


# --- read_evidence ----------------------------------------------------------------------------


def test_read_evidence_returns_a_bounded_summary_of_a_stored_result():
    gateway, budget, _ = make()
    result = evaluate(gateway, ADVERSE)["results"][0]
    out = gateway.read_evidence({"ids": [result["result_id"]]})
    item = out["evidence"][0]
    assert item["id"] == result["result_id"] and item["status"] == "found"
    assert item["scenario"] == {"angle_deg": 45.0, "offset_mm": -1.2}
    assert item["verdict"] == "violated" and item["gap_mm"] == result["gap_mm"]
    assert item["provenance"]["checked_pair"] == ["pin", "obstacle"]
    assert item["provenance"]["minimum_clearance_mm"] == 1.5
    assert budget.snapshot()["evaluation_credits"]["used"] == 1  # reading is not an evaluation


def test_an_id_that_this_workflow_never_produced_is_not_found():
    other, _, _ = make()
    foreign = evaluate(other, ADVERSE)["results"][0]["result_id"]
    gateway, _, _ = make()
    out = gateway.read_evidence({"ids": [foreign, "res-0000000000000000", "../../etc/passwd"]})
    assert [e["status"] for e in out["evidence"]] == ["not_found"] * 3
    assert all("verdict" not in e for e in out["evidence"])


@pytest.mark.parametrize(
    "raw",
    [
        {},
        {"ids": []},
        {"ids": "res-1"},
        {"ids": [1]},
        {"ids": [True]},
        {"ids": ["res-1"] * 9},
        {"ids": ["res-1"], "path": "/tmp"},
        None,
    ],
)
def test_read_evidence_rejects_malformed_requests(raw):
    gateway, budget, _ = make()
    with pytest.raises(ToolRejected) as caught:
        gateway.read_evidence(raw)
    assert caught.value.code == "invalid_request"
    assert budget.snapshot()["tool_dispatches"]["used"] == 1


# --- size cap ---------------------------------------------------------------------------------


def test_a_tool_result_over_16_kib_is_a_typed_failure_not_a_silent_cut():
    gateway, _, _ = make()
    with pytest.raises(ToolRejected) as caught:
        gateway._bounded({"blob": "x" * (MAX_RESULT_BYTES + 1)})
    assert caught.value.code == "result_too_large"
    small = gateway._bounded({"blob": "x" * 100})
    assert small == {"blob": "x" * 100}


def test_every_result_is_plain_json():
    gateway, _, _ = make()
    out = evaluate(gateway, ADVERSE, {"angle_deg": True, "offset_mm": 0})
    json.dumps(out, allow_nan=False)
    json.dumps(gateway.read_evidence({"ids": ["res-0"]}), allow_nan=False)
    json.dumps(gateway.describe_problem({}), allow_nan=False)


# --- the outcome belongs to the verifier ------------------------------------------------------


def test_the_campaign_outcome_comes_from_stored_verdicts_only():
    gateway, _, _ = make()
    assert gateway.outcome() == "inconclusive"  # nothing measured: never a pass
    evaluate(gateway, NOMINAL)
    assert gateway.outcome() == "no_failure_found"
    evaluate(gateway, ADVERSE)
    assert gateway.outcome() == "failure_found"


def test_an_open_case_keeps_the_outcome_inconclusive():
    def failing(_scenario):
        raise NativeQueryError("worker_timeout", "no answer")

    gateway, _, _ = make(measure=failing)
    evaluate(gateway, NOMINAL)
    assert gateway.outcome() == "inconclusive"


def test_the_gateway_lists_the_ids_it_has_measured():
    gateway, _, _ = make()
    ids = [r["result_id"] for r in evaluate(gateway, ADVERSE, NOMINAL)["results"]]
    assert gateway.evidence_ids() == frozenset(ids)


def test_measured_lists_every_stored_result_sorted_by_id_with_the_verifier_numbers():
    gateway, _, _ = make()
    evaluate(gateway, ADVERSE, NOMINAL)
    measured = gateway.measured()
    ids = [m["result_id"] for m in measured]
    assert ids == sorted(ids) and len(ids) == 2
    by_offset = {m["offset_mm"]: m for m in measured}
    assert by_offset[-1.2] == {
        "result_id": by_offset[-1.2]["result_id"],
        "angle_deg": 45.0,
        "offset_mm": -1.2,
        "verdict": "violated",
        "gap_mm": pytest.approx(0.8),
    }
    assert by_offset[0.0]["verdict"] == "satisfied"
    assert gateway.measured() == measured  # reading it changes nothing
