# SPDX-License-Identifier: EUPL-1.2
"""Rung v7, arm H: one model call, then a deterministic Nelder-Mead search (protocol amendment).

Registered in "Amendment 2026-12-04: rung v7" of docs/analyst-evaluation-protocol.md. The tests run
the optimiser on pure functions, the gateway additions on an oracle-backed stand-in for the CAD
worker, and the whole record on the fake Groq wire. Nothing leaves the process.
"""

from __future__ import annotations

import asyncio
import json
import re

import pytest
from agent_helpers import OracleMeasure
from wire import Wire, tool_call_response

from tolerance_arena.agents import hybrid as hy
from tolerance_arena.agents.analyst import SDK_LIMITS, analyse_with_groq
from tolerance_arena.agents.budget import Budget, BudgetLimits
from tolerance_arena.agents.gateway import Gateway, ParameterBox, ToolRejected, result_id
from tolerance_arena.agents.record import execute
from tolerance_arena.kernel_types import NativeQueryError
from tolerance_arena.oracle import reference_clearance_mm
from tolerance_arena.verify import Scenario

KEY = "gsk-hybrid-SECRET-value"
ENV = {"GROQ_API_KEY": KEY, "TOLERANCE_ARENA_MODEL_ID": "qwen/qwen3.8-27b"}
BOX = ParameterBox(angle_deg=(0.0, 60.0), offset_mm=(-1.2, 0.6))


def bowl(point):
    u, v = point
    return 1.5 + 3.0 * ((u - 0.3) ** 2 + (v - 0.7) ** 2)


def ridge(point):
    u, v = point
    return 1.4 + abs(u - 0.5) * 2.0 + 0.1 * v


def flat(_point):
    return 2.0


def recording(function):
    calls: list[tuple[tuple[float, float], str]] = []

    def measure(unit, move):
        calls.append((unit, move))
        return function(unit)

    return measure, calls


# --- the optimiser -----------------------------------------------------------------------------


@pytest.mark.parametrize("budget", range(0, 31))
@pytest.mark.parametrize("landscape", [bowl, ridge, flat], ids=["bowl", "ridge", "flat"])
def test_the_search_measures_exactly_the_budget_it_was_given(landscape, budget):
    measure, calls = recording(landscape)
    start = (0.4, 0.6)
    probes = hy.nelder_mead(measure, start, landscape(start), budget)
    assert len(calls) == budget == len(probes)


def test_the_start_vertex_is_never_measured_again():
    measure, calls = recording(bowl)
    hy.nelder_mead(measure, (0.4, 0.6), bowl((0.4, 0.6)), 16)
    assert calls[0] == ((0.4 + hy.STEP, 0.6), "simplex")
    assert calls[1] == ((0.4, 0.6 + hy.STEP), "simplex")
    assert all(unit != (0.4, 0.6) for unit, _ in calls)


def test_a_step_that_would_leave_the_square_goes_the_other_way():
    measure, calls = recording(bowl)
    hy.nelder_mead(measure, (0.9, 0.95), bowl((0.9, 0.95)), 2)
    assert calls[0][0] == pytest.approx((0.9 - hy.STEP, 0.95))
    assert calls[1][0] == pytest.approx((0.9, 0.95 - hy.STEP))


def test_a_step_that_lands_exactly_on_the_edge_stays_inside():
    measure, calls = recording(bowl)
    hy.nelder_mead(measure, (0.75, 0.75), bowl((0.75, 0.75)), 2)
    assert calls[0][0] == (1.0, 0.75) and calls[1][0] == (0.75, 1.0)


@pytest.mark.parametrize("start", [(0.0, 0.0), (1.0, 1.0), (0.02, 0.98), (0.5, 0.5)])
@pytest.mark.parametrize("landscape", [bowl, ridge, flat], ids=["bowl", "ridge", "flat"])
def test_every_probe_lies_inside_the_unit_square(landscape, start):
    measure, calls = recording(landscape)
    hy.nelder_mead(measure, start, landscape(start), 16)
    assert all(0.0 <= u <= 1.0 and 0.0 <= v <= 1.0 for (u, v), _ in calls)


def test_the_search_is_a_function_of_the_gaps_it_measures():
    runs = []
    for _ in range(2):
        measure, calls = recording(bowl)
        hy.nelder_mead(measure, (0.4, 0.6), bowl((0.4, 0.6)), 16)
        runs.append(calls)
    assert runs[0] == runs[1]


def test_the_search_descends_on_a_bowl():
    measure, calls = recording(bowl)
    start = (0.9, 0.1)
    hy.nelder_mead(measure, start, bowl(start), 16)
    assert min(bowl(unit) for unit, _ in calls) < bowl(start) - 0.5


def test_every_move_has_a_registered_name():
    measure, calls = recording(ridge)
    hy.nelder_mead(measure, (0.1, 0.9), ridge((0.1, 0.9)), 30)
    assert {move for _, move in calls} <= {"simplex", "reflect", "expand", "contract", "shrink"}
    assert {move for _, move in calls} >= {"simplex", "reflect"}


def test_a_shrink_happens_when_nothing_improves_and_spends_exact_credits():
    measure, calls = recording(flat)
    hy.nelder_mead(measure, (0.5, 0.5), 2.0, 12)
    moves = [move for _, move in calls]
    assert "shrink" in moves and len(moves) == 12


def test_a_failed_pose_scores_worse_than_any_measured_gap():
    gaps = {}

    def measure(unit, move):
        gaps[unit] = hy.FAILED_GAP if unit[0] > 0.6 else bowl(unit)
        return gaps[unit]

    probes = hy.nelder_mead(measure, (0.5, 0.5), bowl((0.5, 0.5)), 10)
    assert len(probes) == 10 and all(p.gap == gaps[p.unit] for p in probes)


def test_a_nan_gap_is_scored_as_a_failed_pose():
    probes = hy.nelder_mead(lambda unit, move: float("nan"), (0.5, 0.5), 2.0, 4)
    assert all(p.gap == hy.FAILED_GAP for p in probes)


def test_a_missing_gap_is_scored_as_a_failed_pose():
    probes = hy.nelder_mead(lambda unit, move: None, (0.5, 0.5), 2.0, 4)
    assert all(p.gap == hy.FAILED_GAP for p in probes)


# --- the pose map ------------------------------------------------------------------------------


def test_the_unit_square_maps_onto_the_box_and_back():
    assert hy.pose_of((0.0, 0.0), BOX) == (0.0, -1.2)
    assert hy.pose_of((1.0, 1.0), BOX) == (60.0, 0.6)
    angle, offset = hy.pose_of((0.5, 0.5), BOX)
    assert (angle, offset) == (30.0, -0.3)
    assert hy.unit_of(30.0, -0.3, BOX) == pytest.approx((0.5, 0.5))


def test_a_pose_is_rounded_to_six_decimals_and_held_inside_the_box():
    angle, offset = hy.pose_of((1 / 3, 2 / 3), BOX)
    assert angle == 20.0 and offset == round(-1.2 + 1.8 * 2 / 3, 6)
    assert all(
        BOX.angle_deg[0] <= hy.pose_of((u, v), BOX)[0] <= BOX.angle_deg[1]
        and BOX.offset_mm[0] <= hy.pose_of((u, v), BOX)[1] <= BOX.offset_mm[1]
        for u in (0.0, 1e-9, 0.123456789, 0.9999999999, 1.0)
        for v in (0.0, 1e-9, 0.123456789, 0.9999999999, 1.0)
    )


# --- the gateway -------------------------------------------------------------------------------


def make_gateway(limits=None, measure=None, box=BOX):
    budget = Budget(limits)
    return hy.HybridGateway(budget=budget, measure=measure or OracleMeasure(), box=box), budget


def model_call(gateway, poses):
    scenarios = [{"angle_deg": a, "offset_mm": str(o)} for a, o in poses]
    return gateway.evaluate_scenarios({"scenarios": scenarios})


def test_a_hybrid_gateway_is_a_gateway_with_the_default_switches():
    gateway, _ = make_gateway()
    assert isinstance(gateway, Gateway)
    payload = model_call(gateway, [(10.0, 0.0)])
    assert set(payload) == {"results", "coverage", "budget"}


def test_measure_pose_stores_the_result_under_the_id_of_a_model_pose():
    gateway, _ = make_gateway()
    row = gateway.measure_pose(30.0, -0.3, move="simplex")
    expected = result_id(Scenario(angle_deg=30.0, offset_mm=-0.3))
    assert row["result_id"] == expected and row["status"] == "evaluated"
    assert [r["result_id"] for r in gateway.measured()] == [expected]
    assert gateway.evidence_ids() == {expected}


def test_measure_pose_charges_one_credit_and_no_tool_dispatch():
    gateway, budget = make_gateway()
    before = budget.snapshot()
    gateway.measure_pose(30.0, -0.3, move="simplex")
    after = budget.snapshot()
    assert after["evaluation_credits"]["used"] == before["evaluation_credits"]["used"] + 1
    assert after["tool_dispatches"] == before["tool_dispatches"]
    assert after["model_requests"] == before["model_requests"]
    assert budget.counters()["native_cad_calls"] == 1


def test_a_pose_the_model_measured_is_a_cache_hit_for_the_optimiser_and_still_costs_a_credit():
    measure = OracleMeasure()
    gateway, budget = make_gateway(measure=measure)
    model_call(gateway, [(30.0, -0.3)])
    row = gateway.measure_pose(30.0, -0.3, move="reflect")
    assert row["cache_hit"] is True and len(measure.calls) == 1
    assert budget.counters()["requested_evaluations"] == 2


def test_measure_pose_refuses_a_pose_outside_the_box_without_measuring_it():
    measure = OracleMeasure()
    gateway, _ = make_gateway(measure=measure)
    row = gateway.measure_pose(75.0, 0.0, move="reflect")
    assert row["status"] == "invalid" and measure.calls == []
    assert gateway.pose_log() == ()


def test_measure_pose_refuses_when_the_credits_are_spent():
    gateway, _ = make_gateway(limits=BudgetLimits(evaluation_credits=2))
    gateway.measure_pose(10.0, 0.0, move="simplex")
    gateway.measure_pose(20.0, 0.0, move="simplex")
    with pytest.raises(ToolRejected) as refused:
        gateway.measure_pose(30.0, 0.0, move="reflect")
    assert refused.value.code == "budget_exhausted"
    assert len(gateway.measured()) == 2


def test_measure_pose_refuses_when_the_phase_clock_has_run_out():
    class Clock:
        now = 0.0

        def __call__(self):
            return self.now

    clock = Clock()
    budget = Budget(clock=clock)
    gateway = hy.HybridGateway(budget=budget, measure=OracleMeasure(), box=BOX)
    clock.now = 500.0
    with pytest.raises(ToolRejected) as refused:
        gateway.measure_pose(10.0, 0.0, move="simplex")
    assert refused.value.code == "budget_exhausted" and "active_seconds" in str(refused.value)


def test_the_pose_log_keeps_request_order_and_names_the_phase_of_each_pose():
    gateway, _ = make_gateway()
    model_call(gateway, [(50.0, 0.0), (10.0, 0.0), (30.0, -1.0)])
    gateway.measure_pose(20.0, 0.0, move="simplex")
    gateway.measure_pose(25.0, 0.0, move="reflect")
    log = gateway.pose_log()
    assert [row["seq"] for row in log] == [1, 2, 3, 4, 5]
    assert [row["phase"] for row in log] == ["model", "model", "model", "optimiser", "optimiser"]
    assert [row["angle_deg"] for row in log] == [50.0, 10.0, 30.0, 20.0, 25.0]
    assert [row["move"] for row in log] == [None, None, None, "simplex", "reflect"]
    assert all(set(row) >= {"result_id", "verdict", "gap_mm", "cache_hit"} for row in log)


def test_an_invalid_scenario_of_the_model_is_not_in_the_pose_log_but_costs_a_credit():
    gateway, budget = make_gateway()
    gateway.evaluate_scenarios(
        {
            "scenarios": [
                {"angle_deg": 80.0, "offset_mm": "0.0"},
                {"angle_deg": 10, "offset_mm": "0"},
            ]
        }
    )
    assert [row["angle_deg"] for row in gateway.pose_log()] == [10.0]
    assert budget.counters()["requested_evaluations"] == 2


# --- the optimiser phase -----------------------------------------------------------------------


def test_the_optimiser_starts_from_the_lowest_gap_pose_of_the_call_and_spends_the_rest():
    gateway, budget = make_gateway()
    poses = [(a, o) for a in (5.0, 30.0, 55.0) for o in (-1.0, 0.2)][:6]
    model_call(gateway, poses)
    outcome = hy.run_optimiser(gateway, BOX, budget_poses=hy.POSES_PER_RUN - 6)
    assert outcome["status"] == "ran" and outcome["poses_measured"] == 18
    assert budget.counters()["requested_evaluations"] == hy.POSES_PER_RUN
    completed = [r for r in gateway.measured()][:]
    model_rows = [row for row in gateway.pose_log() if row["phase"] == "model"]
    best = min(model_rows, key=lambda row: (row["gap_mm"], row["result_id"]))
    assert outcome["start"]["result_id"] == best["result_id"]
    assert outcome["start"]["gap_mm"] == best["gap_mm"]
    assert completed


def test_a_tie_for_the_lowest_gap_goes_to_the_smaller_result_id():
    gateway, _ = make_gateway(
        measure=lambda scenario: OracleMeasure()(Scenario(angle_deg=10, offset_mm=0))
    )
    model_call(gateway, [(20.0, 0.0), (40.0, 0.0), (10.0, 0.0)])
    rows = gateway.pose_log()
    assert len({row["gap_mm"] for row in rows}) == 1
    outcome = hy.run_optimiser(gateway, BOX, budget_poses=1)
    assert outcome["start"]["result_id"] == min(row["result_id"] for row in rows)


def test_without_a_measured_pose_the_optimiser_does_not_start():
    gateway, budget = make_gateway()
    outcome = hy.run_optimiser(gateway, BOX, budget_poses=16)
    assert outcome["status"] == "no_start_pose" and outcome["start"] is None
    assert outcome["poses_measured"] == 0 and budget.counters()["requested_evaluations"] == 0


def test_with_no_credit_left_the_optimiser_does_not_start_and_says_so():
    gateway, _ = make_gateway()
    model_call(gateway, [(10.0, 0.0)])
    outcome = hy.run_optimiser(gateway, BOX, budget_poses=0)
    assert outcome["status"] == "no_credit_left" and outcome["poses_measured"] == 0


def test_the_optimiser_stops_and_says_why_when_the_clock_runs_out():
    class Clock:
        now = 0.0

        def __call__(self):
            self.now += 1.0
            return self.now

    budget = Budget(BudgetLimits(active_seconds=12.0), clock=Clock())
    gateway = hy.HybridGateway(budget=budget, measure=OracleMeasure(), box=BOX)
    model_call(gateway, [(10.0, 0.0)])
    outcome = hy.run_optimiser(gateway, BOX, budget_poses=16)
    assert outcome["status"] == "ran" and outcome["stop_reason"] == "active_seconds"
    assert 0 < outcome["poses_measured"] < 16


def test_an_optimiser_that_spends_its_budget_reports_the_budget_as_the_stop():
    gateway, _ = make_gateway()
    model_call(gateway, [(10.0, 0.0)])
    outcome = hy.run_optimiser(gateway, BOX, budget_poses=5)
    assert outcome["stop_reason"] == "budget" and outcome["poses_measured"] == 5


# --- the SDK cap -------------------------------------------------------------------------------

EIGHT = [
    {"angle_deg": 5, "offset_mm": "-1.1"},
    {"angle_deg": 55, "offset_mm": "-1.1"},
    {"angle_deg": 5, "offset_mm": "0.5"},
    {"angle_deg": 55, "offset_mm": "0.5"},
    {"angle_deg": 30, "offset_mm": "-1.1"},
    {"angle_deg": 30, "offset_mm": "0.5"},
    {"angle_deg": 5, "offset_mm": "-0.3"},
    {"angle_deg": 55, "offset_mm": "-0.3"},
]


def first_call_wire(scenarios=EIGHT, extra=()):
    return Wire([tool_call_response("evaluate_scenarios", {"scenarios": scenarios}), *extra])


def test_the_turn_cap_of_one_ends_the_loop_after_the_first_request_and_keeps_the_poses():
    wire = first_call_wire()
    gateway, budget = make_gateway()
    run = asyncio.run(
        analyse_with_groq(
            env=ENV,
            gateway=gateway,
            budget=budget,
            transport=wire.transport(),
            limits=dict(hy.HYBRID_SDK_LIMITS),
        )
    )
    assert len(wire.requests) == 1 == run.budget["model_requests"]["used"]
    assert run.status == "budget_exhausted" and run.error_code == "limit_turns"
    assert budget.counters()["requested_evaluations"] == 8 and len(gateway.measured()) == 8


def test_the_hybrid_caps_are_the_caps_of_rung_v6_with_one_turn():
    assert dict(hy.HYBRID_SDK_LIMITS) == {**SDK_LIMITS, "turns": 1}


def test_without_the_argument_the_loop_keeps_its_four_turns():
    wire = Wire([tool_call_response("evaluate_scenarios", {}, f"call_{i}") for i in range(6)])
    gateway, budget = make_gateway()
    asyncio.run(
        analyse_with_groq(env=ENV, gateway=gateway, budget=budget, transport=wire.transport())
    )
    assert len(wire.requests) == 4


# --- a whole run -------------------------------------------------------------------------------


def run_hybrid(wire, *, box=BOX, measure=None, env=ENV, **kwargs):
    return asyncio.run(
        hy.execute_hybrid(
            env=env,
            measure=measure or OracleMeasure(),
            transport=wire.transport(),
            box=box,
            **kwargs,
        )
    )


def test_a_run_makes_one_request_and_24_poses_and_ends_as_a_hybrid_run():
    wire = first_call_wire()
    record = run_hybrid(wire)
    assert len(wire.requests) == 1
    assert record["status"] == "hybrid_completed" and record["error_code"] is None
    assert record["budget"]["model_requests"]["used"] == 1
    assert record["counters"]["requested_evaluations"] == 24
    assert record["budget"]["evaluation_credits"]["used"] == 24
    assert record["comparison"]["agent_evaluations_requested"] == 24
    assert len(record["hybrid"]["poses"]) == 24 and len(record["measured"]) == 24
    assert record["ablation"] == "none" and record["dry_run"] is False


def test_the_record_keeps_the_schema_of_rung_v6_and_adds_the_hybrid_block():
    v6 = asyncio.run(
        execute(
            env=ENV,
            measure=OracleMeasure(),
            transport=Wire(
                [
                    tool_call_response("evaluate_scenarios", {"scenarios": EIGHT}),
                    tool_call_response(
                        "FailureAnalysis",
                        {"summary": "ok", "evidence_ids": [], "suggested_next_action": "stop"},
                    ),
                ]
            ).transport(),
            box=BOX,
        )
    )
    record = run_hybrid(first_call_wire())
    assert set(record) - set(v6) == {"hybrid", "dry_run"}
    assert set(v6) - set(record) == set()


def test_the_first_request_is_the_first_request_of_arm_u_byte_for_byte():
    wire_h = first_call_wire()
    run_hybrid(wire_h)
    wire_u = first_call_wire(
        extra=[
            tool_call_response(
                "FailureAnalysis",
                {"summary": "ok", "evidence_ids": [], "suggested_next_action": "stop"},
            )
        ]
    )
    asyncio.run(execute(env=ENV, measure=OracleMeasure(), transport=wire_u.transport(), box=BOX))
    assert len(wire_u.requests) == 2 and len(wire_h.requests) == 1
    assert wire_h.requests[0].content == wire_u.requests[0].content
    assert dict(wire_h.requests[0].headers) == dict(wire_u.requests[0].headers)


def test_the_first_message_still_declares_the_budget_of_arm_u():
    wire = first_call_wire()
    run_hybrid(wire)
    content = wire.bodies()[0]["messages"][-1]["content"]
    first = content if isinstance(content, str) else "\n".join(part["text"] for part in content)
    assert "- evaluation_credits: 500" in first and "- model_requests: 4" in first
    assert "- tool_dispatches: 8" in first


def test_no_model_request_follows_the_tool_result_so_the_model_reads_no_gap():
    wire = first_call_wire()
    record = run_hybrid(wire)
    assert len(wire.requests) == 1
    assert record["analysis"] is None and record["analysis_source"] == "harness"
    summary = record["harness_summary"]
    assert summary["poses_measured"] == 24
    assert record["status"] == "hybrid_completed"


def test_the_optimiser_poses_are_those_of_the_search_started_from_the_best_model_pose():
    record = run_hybrid(first_call_wire())
    block = record["hybrid"]
    poses = block["poses"]
    assert [p["phase"] for p in poses] == ["model"] * 8 + ["optimiser"] * 16
    model = poses[:8]
    best = min(model, key=lambda p: (p["gap_mm"], p["result_id"]))
    assert block["optimiser"]["start"]["result_id"] == best["result_id"]
    start = hy.unit_of(best["angle_deg"], best["offset_mm"], BOX)
    calls = []

    def measure(unit, move):
        calls.append(unit)
        angle, offset = hy.pose_of(unit, BOX)
        return reference_clearance_mm(angle, offset)

    hy.nelder_mead(measure, start, best["gap_mm"], 16)
    assert [(p["angle_deg"], p["offset_mm"]) for p in poses[8:]] == [
        hy.pose_of(unit, BOX) for unit in calls
    ]
    assert [p["move"] for p in poses[8:10]] == ["simplex", "simplex"]


def test_every_optimiser_pose_is_a_stored_measured_pose_with_the_same_id_rule():
    record = run_hybrid(first_call_wire())
    stored = {row["result_id"]: row for row in record["measured"]}
    for pose in record["hybrid"]["poses"]:
        row = stored[pose["result_id"]]
        assert row["gap_mm"] == pose["gap_mm"] and row["verdict"] == pose["verdict"]
        assert pose["result_id"] == result_id(
            Scenario(angle_deg=pose["angle_deg"], offset_mm=pose["offset_mm"])
        )


def test_a_call_of_three_scenarios_leaves_21_poses_to_the_optimiser():
    record = run_hybrid(first_call_wire(EIGHT[:3]))
    block = record["hybrid"]
    assert block["model_phase"]["credits"] == 3 and block["optimiser"]["budget"] == 21
    assert block["optimiser"]["poses_measured"] == 21
    assert record["counters"]["requested_evaluations"] == 24


def test_an_invalid_scenario_in_the_call_costs_the_optimiser_a_credit_it_would_have_had():
    bad = [*EIGHT[:7], {"angle_deg": 80, "offset_mm": "0"}]
    record = run_hybrid(first_call_wire(bad))
    assert record["hybrid"]["model_phase"]["credits"] == 8
    assert record["hybrid"]["optimiser"]["budget"] == 16
    assert record["counters"]["requested_evaluations"] == 24
    assert record["counters"]["invalid_proposals"] == 1 and len(record["measured"]) == 23


def test_a_call_that_measures_nothing_leaves_a_scored_run_without_an_optimiser():
    all_bad = [{"angle_deg": 80, "offset_mm": "0"}] * 2
    record = run_hybrid(first_call_wire(all_bad))
    assert record["hybrid"]["optimiser"]["status"] == "no_start_pose"
    assert record["measured"] == [] and record["counters"]["requested_evaluations"] == 2
    assert record["budget"]["model_requests"]["used"] == 1
    assert record["status"] == "hybrid_completed"


def test_a_provider_error_is_recorded_and_the_optimiser_never_starts():
    import httpx2

    wire = Wire([httpx2.Response(500, json={"error": {"message": "boom"}})])
    record = run_hybrid(wire)
    assert record["status"] == "provider_error"
    assert record["hybrid"]["optimiser"]["status"] == "no_start_pose"
    assert record["hybrid"]["poses"] == [] and record["measured"] == []


def test_a_rate_limit_is_recorded_with_its_own_status():
    import httpx2

    wire = Wire([httpx2.Response(429, json={"error": {"message": "slow down"}})])
    record = run_hybrid(wire)
    assert record["status"] == "provider_rate_limited" and record["measured"] == []


def test_the_key_never_reaches_the_record():
    record = run_hybrid(first_call_wire())
    assert KEY not in json.dumps(record)


def test_the_hybrid_block_names_the_arm_the_settings_and_their_digest():
    record = run_hybrid(first_call_wire())
    block = record["hybrid"]
    assert block["arm"] == "H" and block["design"] == "one_model_call_then_nelder_mead"
    assert block["config"] == hy.config() and block["config_sha256"] == hy.config_sha256()
    assert block["model_phase"]["status"] == "budget_exhausted"
    assert block["model_phase"]["error_code"] == "limit_turns"
    assert block["optimiser"]["stop_reason"] == "budget"


def test_a_failed_kernel_query_costs_a_credit_and_scores_as_a_failed_pose():
    calls = {"n": 0}
    oracle = OracleMeasure()

    def flaky(scenario):
        calls["n"] += 1
        if calls["n"] == 10:
            raise NativeQueryError("kernel_query_failed", "kernel down")
        return oracle(scenario)

    record = run_hybrid(first_call_wire(), measure=flaky)
    assert record["counters"]["requested_evaluations"] == 24
    failed = [p for p in record["hybrid"]["poses"] if p["gap_mm"] is None]
    assert len(failed) == 1


# --- the dry run -------------------------------------------------------------------------------


def test_the_stub_model_asks_for_eight_fixed_poses_inside_any_box_and_nothing_else():
    for box in (ParameterBox(), BOX, ParameterBox(angle_deg=(1.7, 83.9), offset_mm=(-0.546, 0.96))):
        record = asyncio.run(
            hy.execute_hybrid(
                env=hy.DRY_RUN_ENV,
                measure=OracleMeasure(),
                transport=hy.dry_run_transport(),
                box=box,
                dry_run=True,
            )
        )
        model = [p for p in record["hybrid"]["poses"] if p["phase"] == "model"]
        assert len(model) == 8 == record["hybrid"]["model_phase"]["credits"]
        assert record["counters"]["invalid_proposals"] == 0
        assert record["dry_run"] is True and record["status"] == "hybrid_completed"
        assert record["budget"]["model_requests"]["used"] == 1


def test_the_stub_model_is_deterministic():
    runs = [
        asyncio.run(
            hy.execute_hybrid(
                env=hy.DRY_RUN_ENV,
                measure=OracleMeasure(),
                transport=hy.dry_run_transport(),
                box=BOX,
                dry_run=True,
            )
        )
        for _ in range(2)
    ]
    assert runs[0]["hybrid"]["poses"] == runs[1]["hybrid"]["poses"]
    assert runs[0]["measured"] == runs[1]["measured"]


def test_the_stub_model_refuses_a_second_request():
    transport = hy.dry_run_transport()
    import httpx2

    body = {
        "messages": [
            {
                "role": "user",
                "content": "angle_deg: 0.0 to 60.0 degrees\n- offset_mm: -1.2 to 0.6 mm",
            }
        ]
    }

    async def go():
        async with httpx2.AsyncClient(transport=transport) as client:
            first = await client.post("http://stub.invalid/v1/chat/completions", json=body)
            assert first.status_code == 200
            await client.post("http://stub.invalid/v1/chat/completions", json=body)

    with pytest.raises(AssertionError):
        asyncio.run(go())


def test_the_dry_run_key_is_a_placeholder_and_the_stub_needs_no_network():
    assert "dry-run" in hy.DRY_RUN_ENV["GROQ_API_KEY"]
    assert re.fullmatch(r"[A-Za-z0-9._-]+", hy.DRY_RUN_ENV["GROQ_API_KEY"])


# --- guards pinned after the first mutation run ------------------------------------------------


class _Box:
    def __init__(self, angle_deg, offset_mm):
        self.angle_deg, self.offset_mm = angle_deg, offset_mm


def test_a_pose_that_rounds_to_zero_from_below_is_a_positive_zero():
    angle, offset = hy.pose_of((0.0, 0.0), _Box((-1e-7, 1.0), (-1e-7, 1.0)))
    assert str(angle) == "0.0" and str(offset) == "0.0"


def test_a_pose_that_rounds_below_the_box_is_held_at_the_edge():
    angle, offset = hy.pose_of((0.0, 0.0), _Box((4e-7, 1.0), (4e-7, 1.0)))
    assert angle == 4e-7 and offset == 4e-7


def test_the_unit_coordinate_of_a_pose_divides_by_the_span_of_the_box():
    box = _Box((10.0, 20.0), (-2.0, 2.0))
    assert hy.unit_of(15.0, 0.0, box) == (0.5, 0.5)
    assert hy.unit_of(20.0, -2.0, box) == (1.0, 0.0)


def test_the_phase_returns_to_model_after_each_search_pose():
    gateway, _ = make_gateway()
    gateway.measure_pose(20.0, 0.0, move="simplex")
    model_call(gateway, [(50.0, 0.0)])
    assert [row["phase"] for row in gateway.pose_log()] == ["optimiser", "model"]
    assert [row["move"] for row in gateway.pose_log()] == ["simplex", None]


def test_a_pose_the_kernel_could_not_measure_never_starts_the_search():
    oracle = OracleMeasure()

    def first_fails(scenario):
        if scenario.angle_deg == 5.0:
            raise NativeQueryError("kernel_query_failed", "kernel down")
        return oracle(scenario)

    gateway, _ = make_gateway(measure=first_fails)
    model_call(gateway, [(5.0, 0.0), (40.0, 0.0)])
    outcome = hy.run_optimiser(gateway, BOX, budget_poses=2)
    assert outcome["status"] == "ran" and outcome["start"]["gap_mm"] is not None
    assert outcome["start"]["angle_deg"] == 40.0


def test_a_tie_for_the_lowest_gap_goes_to_the_smaller_id_in_every_request_order():
    base = [(20.0, 0.0), (40.0, 0.0), (10.0, 0.0), (30.0, 0.0)]
    for shift in range(len(base)):
        order = base[shift:] + base[:shift]
        gateway, _ = make_gateway(
            measure=lambda scenario: OracleMeasure()(Scenario(angle_deg=10, offset_mm=0))
        )
        model_call(gateway, order)
        rows = gateway.pose_log()
        outcome = hy.run_optimiser(gateway, BOX, budget_poses=1)
        assert outcome["start"]["result_id"] == min(row["result_id"] for row in rows)


@pytest.mark.parametrize("asked", [3, 8])
def test_the_model_phase_counts_only_the_poses_of_the_call(asked):
    poses = [{"angle_deg": 5.0 + 6 * i, "offset_mm": "0.1"} for i in range(asked)]
    record = run_hybrid(first_call_wire(poses))
    phase = record["hybrid"]["model_phase"]
    assert phase["credits"] == asked and phase["poses"] == asked
    assert len(record["hybrid"]["poses"]) == 24
    assert record["hybrid"]["optimiser"]["poses_measured"] == 24 - asked


def test_a_stub_angle_stays_inside_a_box_that_rounding_would_leave():
    scenarios = hy.stub_scenarios((4e-7, 1.0), (0.0, 1.0))
    assert all(4e-7 <= s["angle_deg"] <= 1.0 for s in scenarios)
