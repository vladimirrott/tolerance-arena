# SPDX-License-Identifier: EUPL-1.2
"""The restricted repair role (issue 16). Scripted model and fake wire only.

The role can describe the allowed edit, read approved source evidence and submit one proposal.
It cannot evaluate, apply, search, or write a measured number that the source results do not hold.
"""

from __future__ import annotations

import asyncio
import json

import pytest
from scripted import ScriptedModel, tool_call
from wire import Wire, tool_call_response

from tolerance_arena import repair, repair_policy, verify
from tolerance_arena.agents.analyst import load_prompt
from tolerance_arena.agents.budget import Budget
from tolerance_arena.agents.repair import (
    RepairGateway,
    propose_repair_with_groq,
    run_repair_proposal,
)
from tolerance_arena.kernel_types import NativeMeasurement
from tolerance_arena.oracle import reference_clearance_mm

pytestmark = pytest.mark.agents

KEY = "gsk-repair-SECRET-value"
ENV = {"GROQ_API_KEY": KEY, "TOLERANCE_ARENA_MODEL_ID": "qwen/qwen3.8-27b"}
SOURCE_SCENARIO = verify.Scenario(angle_deg=45.0, offset_mm=-1.2)


class DesignOracle:
    def __init__(self) -> None:
        self.calls: list[tuple[float, float, float]] = []

    def __call__(self, scenario: verify.Scenario, radius: float) -> NativeMeasurement:
        self.calls.append((scenario.angle_deg, scenario.offset_mm, radius))
        gap = reference_clearance_mm(scenario.angle_deg, scenario.offset_mm, radius)
        return NativeMeasurement(gap, (0.0, 0.0, 0.0), (gap, 0.0, 0.0), False, 1)


def make_campaign(*, extra_binding: bool = False):
    planned = repair.planned_validation_cases(SOURCE_SCENARIO)
    bindings = repair_policy.default_allowed_bindings()
    values = None
    if extra_binding:
        bindings += (
            repair_policy.AllowedBinding(
                binding_id="pin_radius",
                parameter="pin_radius_mm",
                unit="mm",
                minimum=1.5,
                maximum=2.5,
            ),
        )
        values = {"pin_radius": 2.0}
    policy = repair_policy.default_policy(
        frozen_validation=repair_policy.freeze_validation_cases(
            [case.validation_case() for case in planned]
        ),
        allowed_bindings=bindings,
        design_note="Prefer the mounting radius when the source evidence supports it.",
    )
    original = repair_policy.original_revision(policy, values=values)
    measure = DesignOracle()
    result = repair.evaluate_design(
        SOURCE_SCENARIO,
        46.0,
        policy=policy,
        design=original,
        comparison_case_id=repair.comparison_case_id(SOURCE_SCENARIO),
        attempt_id=repair.attempt_id("source-original"),
        measure=measure,
    )
    source = repair.SourceCase(
        counterexample_id="cx-agent",
        scenario=SOURCE_SCENARIO,
        result=result,
    )
    campaign = repair.create_campaign(policy=policy, original=original, source=source)
    return campaign, measure


def gateway_for(campaign, measure=None, budget=None):
    return RepairGateway(
        campaign=campaign,
        budget=budget or Budget(),
        measure=measure or DesignOracle(),
    )


def proposal_payload(campaign, **changes):
    payload = {
        "binding_id": "obstacle_placement_radius",
        "new_nominal_value_mm": 46.8,
        "rationale": "Increase the declared radius for the cited source case.",
        "evidence_ids": [campaign.source.result.result_id],
    }
    payload.update(changes)
    return payload


def run_scripted(turns, campaign=None, gateway=None):
    campaign = campaign or make_campaign()[0]
    gateway = gateway or gateway_for(campaign)
    return asyncio.run(
        run_repair_proposal(
            model=ScriptedModel(turns),
            gateway=gateway,
            budget=gateway.budget,
        )
    )


def test_the_role_has_only_scope_evidence_and_proposal_tools():
    campaign, _ = make_campaign()
    run = run_scripted(
        [
            tool_call("describe_problem", {}),
            tool_call("read_evidence", {"ids": [campaign.source.result.result_id]}),
            tool_call("propose_revision", proposal_payload(campaign)),
            tool_call("RepairSubmission", {"summary": "Review the cited proposal."}),
        ],
        campaign,
    )
    assert run.status == "completed", run.detail
    assert run.admitted_tools == ("describe_problem", "propose_revision", "read_evidence")
    assert run.proposal is not None
    assert run.review is not None
    assert run.review.changes[0].new_nominal_value_mm == 46.8
    assert run.review.evidence_ids == (campaign.source.result.result_id,)


def test_the_model_sees_the_design_note_but_not_the_frozen_cases():
    campaign, _ = make_campaign(extra_binding=True)
    model = ScriptedModel(
        [
            tool_call("propose_revision", proposal_payload(campaign)),
            tool_call("RepairSubmission", {"summary": "Review the cited proposal."}),
        ]
    )
    asyncio.run(run_repair_proposal(model=model, gateway=gateway_for(campaign)))
    request = model.requests[0]
    assert "design note" in request["system_prompt"].lower()
    first_message = json.dumps(request["messages"][0])
    assert "Prefer the mounting radius" in first_message
    rendered = json.dumps(request["messages"])
    assert "source-replay" not in rendered
    assert "sobol-000" not in rendered
    assert "grid-000" not in rendered


def test_a_multi_binding_policy_still_produces_exactly_one_candidate():
    campaign, _ = make_campaign(extra_binding=True)
    run = run_scripted(
        [
            tool_call("propose_revision", proposal_payload(campaign)),
            tool_call("RepairSubmission", {"summary": "Review the cited proposal."}),
        ],
        campaign,
    )
    assert run.status == "completed"
    assert run.proposal is not None
    assert len(run.proposal.candidate.changes) == 1
    assert run.review is not None
    assert run.review.changes[0].binding_id == "obstacle_placement_radius"
    assert run.review.design_note == campaign.policy.design_note


def test_an_explanation_number_absent_from_source_results_is_rejected():
    campaign, _ = make_campaign()
    payload = proposal_payload(
        campaign,
        rationale="Set 46.8 mm because the measured gap is 0.8 mm.",
    )
    run = run_scripted(
        [
            tool_call("propose_revision", payload),
            tool_call("RepairSubmission", {"summary": "Review the cited proposal."}),
        ],
        campaign,
    )
    assert run.status == "completed"
    assert run.proposal is None
    errors = [
        block
        for message in run.record["trace"]
        for block in message["content"]
        if block["kind"] == "tool_result" and block["status"] == "error"
    ]
    assert errors and "unsupported_number" in errors[0]["text"]
    assert "46.8" not in json.dumps(run.record["proposal"])


def test_an_unknown_result_id_is_rejected():
    campaign, _ = make_campaign()
    payload = proposal_payload(campaign, evidence_ids=["res-0000000000000000"])
    run = run_scripted(
        [
            tool_call("propose_revision", payload),
            tool_call("RepairSubmission", {"summary": "Review the cited proposal."}),
        ],
        campaign,
    )
    assert run.status == "completed"
    assert run.proposal is None
    assert "unknown_evidence_id" in json.dumps(run.record["trace"])


def test_an_optimal_or_certified_explanation_is_rejected():
    campaign, _ = make_campaign()
    payload = proposal_payload(
        campaign,
        rationale="This optimal radius is certified for the cited source case.",
    )
    run = run_scripted(
        [
            tool_call("propose_revision", payload),
            tool_call("RepairSubmission", {"summary": "Review the cited proposal."}),
        ],
        campaign,
    )
    assert run.status == "completed"
    assert run.proposal is None
    assert "unsupported_claim" in json.dumps(run.record["trace"])


def test_a_second_ai_proposal_is_refused():
    campaign, _ = make_campaign()
    run = run_scripted(
        [
            tool_call("propose_revision", proposal_payload(campaign), "call-1"),
            tool_call(
                "propose_revision",
                proposal_payload(campaign, new_nominal_value_mm=46.9),
                "call-2",
            ),
            tool_call("RepairSubmission", {"summary": "Review the cited proposal."}),
        ],
        campaign,
    )
    assert run.status == "completed"
    assert run.proposal is not None
    assert run.proposal.candidate.changes[0].new_nominal_value_mm == 46.8
    assert "proposal_limit" in json.dumps(run.record["trace"])


def test_a_malformed_proposal_spends_a_dispatch_but_creates_nothing():
    campaign, _ = make_campaign()
    run = run_scripted(
        [
            tool_call("propose_revision", {"wrong": 1}),
            tool_call("RepairSubmission", {"summary": "Review the cited proposal."}),
        ],
        campaign,
    )
    assert run.status == "completed"
    assert run.proposal is None
    assert run.record["budget"]["tool_dispatches"]["used"] == 1
    assert "invalid_request" in json.dumps(run.record["trace"])


def test_the_fake_wire_sends_only_the_allowlisted_tools_and_keeps_the_key_out():
    campaign, _ = make_campaign()
    wire = Wire(
        [
            tool_call_response("read_evidence", {"ids": [campaign.source.result.result_id]}),
            tool_call_response("propose_revision", proposal_payload(campaign)),
            tool_call_response("RepairSubmission", {"summary": "Review the cited proposal."}),
        ]
    )
    run = asyncio.run(
        propose_repair_with_groq(
            env=ENV,
            campaign=campaign,
            measure=DesignOracle(),
            transport=wire.transport(),
        )
    )
    assert run.status == "completed", run.detail
    assert len(wire.requests) == 3
    assert run.record["budget"]["model_requests"]["used"] == 3
    assert KEY not in json.dumps(run.record)
    names = {
        tool["function"]["name"]
        for body in wire.bodies()
        for tool in body.get("tools", [])
        if tool.get("type") == "function"
    }
    assert names == {
        "describe_problem",
        "read_evidence",
        "propose_revision",
        "RepairSubmission",
    }


def test_a_second_invocation_on_one_budget_is_refused_without_a_model_call():
    campaign, _ = make_campaign()
    budget = Budget()
    gateway = gateway_for(campaign, budget=budget)
    first = run_scripted(
        [
            tool_call("propose_revision", proposal_payload(campaign)),
            tool_call("RepairSubmission", {"summary": "Review the cited proposal."}),
        ],
        campaign,
        gateway,
    )
    assert first.status == "completed"
    model = ScriptedModel([tool_call("RepairSubmission", {"summary": "Again."})])
    second = asyncio.run(run_repair_proposal(model=model, gateway=gateway, budget=gateway.budget))
    assert second.status == "budget_exhausted"
    assert model.requests == []


def test_the_gateway_rejects_unknown_arguments_and_bad_evidence_requests():
    from tolerance_arena.agents.gateway import ToolRejected

    campaign, _ = make_campaign()
    gateway = gateway_for(campaign)
    with pytest.raises(ToolRejected) as caught:
        gateway.describe_problem({"unexpected": 1})
    assert caught.value.code == "invalid_request"
    with pytest.raises(ToolRejected) as caught:
        gateway.read_evidence({"ids": "abc"})
    assert caught.value.code == "invalid_request"
    with pytest.raises(ToolRejected) as caught:
        gateway.validate_text("   ", (campaign.source.result.result_id,))
    assert caught.value.code == "invalid_rationale"


def test_a_boolean_proposed_value_is_an_invalid_request():
    campaign, _ = make_campaign()
    payload = proposal_payload(campaign, new_nominal_value_mm=True)
    run = run_scripted(
        [
            tool_call("propose_revision", payload),
            tool_call("RepairSubmission", {"summary": "Review the cited proposal."}),
        ],
        campaign,
    )
    assert run.proposal is None
    assert "invalid_request" in json.dumps(run.record["trace"])


def test_a_run_rejects_an_unknown_status():
    from typing import Any, cast

    from tolerance_arena.agents.repair import RepairRun

    with pytest.raises(ValueError, match="unknown status"):
        RepairRun(cast(Any, "bogus"), None, None, {"status": "bogus"})


def test_a_run_refuses_a_budget_the_gateway_does_not_own():
    campaign, _ = make_campaign()
    gateway = gateway_for(campaign)
    with pytest.raises(ValueError, match="budget must be"):
        asyncio.run(
            run_repair_proposal(
                model=ScriptedModel([]),
                gateway=gateway,
                budget=Budget(),
            )
        )


def test_a_completed_run_needs_reported_usage():
    campaign, _ = make_campaign()
    turn = tool_call("RepairSubmission", {"summary": "Review the cited proposal."})
    turn[-1] = {
        "metadata": {
            "usage": {"inputTokens": 0, "outputTokens": 0, "totalTokens": 0},
            "metrics": {"latencyMs": 1},
        }
    }
    run = run_scripted([turn], campaign)
    assert run.status == "provider_error"
    assert run.error_code == "usage_not_reported"


def test_a_run_without_structured_output_is_not_completed(monkeypatch):
    from types import SimpleNamespace
    from typing import Any

    from tolerance_arena.agents import repair as repair_role

    class FakeAgent:
        def __init__(self) -> None:
            self.tool_registry = SimpleNamespace(get_all_tools_config=lambda: {})
            self.messages: list[dict[str, Any]] = []

        async def invoke_async(self, *args: Any, **kwargs: Any) -> Any:
            return SimpleNamespace(
                metrics=SimpleNamespace(accumulated_usage={"totalTokens": 1}),
                stop_reason="end_turn",
                structured_output=None,
            )

    monkeypatch.setattr(repair_role, "build_role_agent", lambda **kwargs: FakeAgent())
    campaign, _ = make_campaign()
    run = run_scripted([], campaign)
    assert run.status == "no_structured_output"


def test_http_429_maps_to_provider_rate_limited():
    import httpx2
    import openai

    from tolerance_arena.agents.repair import _failed_status

    request = httpx2.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    response = httpx2.Response(429, request=request)
    status, code, _ = _failed_status(
        openai.APIStatusError("rate limited", response=response, body=None)
    )
    assert (status, code) == ("provider_rate_limited", "http_429")


def repair_prompt() -> str:
    return load_prompt("repair_proposer")


def test_the_repair_prompt_forbids_describe_problem_because_the_first_message_carries_it():
    prompt = " ".join(repair_prompt().split())
    # The prompt names the tool once, to forbid it. Any other mention would invite the call.
    assert prompt.count("describe_problem") == 1
    assert prompt.count("so do not call `describe_problem`") == 1
    assert "four model requests" in prompt
    assert "first user message" in prompt


def test_the_repair_prompt_asks_for_a_rationale_without_digits():
    prompt = " ".join(repair_prompt().split()).lower()
    assert "write the rationale without any digit" in prompt
    assert "a rejected proposal uses a request you cannot spare" in prompt
    assert "new_nominal_value_mm" in prompt


def test_the_repair_prompt_orders_read_evidence_then_one_proposal_with_one_retry():
    prompt = " ".join(repair_prompt().split())
    read = prompt.index("1. `read_evidence`")
    propose = prompt.index("2. `propose_revision`")
    finish = prompt.index("`RepairSubmission`")
    assert read < propose < finish
    assert "send one corrected proposal" in prompt
    assert "exactly once" not in prompt


class OrderFollowingModel(ScriptedModel):
    """Takes the tool order the system prompt gives: `describe_problem` first only when asked."""

    def __init__(self, campaign, rationales: list[str]) -> None:
        super().__init__([])
        self.campaign = campaign
        self.rationales = list(rationales)
        self.step = 0

    async def stream(self, messages, tool_specs=None, system_prompt=None, **kwargs):
        self.requests.append({"messages": messages, "system_prompt": system_prompt})
        prompt = " ".join((system_prompt or "").split())
        plan = ["read_evidence", "propose_revision", "propose_revision", "RepairSubmission"]
        if "`describe_problem` to read" in prompt:
            plan.insert(0, "describe_problem")
        name = plan[self.step]
        self.step += 1
        source = self.campaign.source.result.result_id
        if name == "describe_problem":
            turn = tool_call(name, {})
        elif name == "read_evidence":
            turn = tool_call(name, {"ids": [source]})
        elif name == "propose_revision":
            rationale = self.rationales.pop(0)
            turn = tool_call(name, proposal_payload(self.campaign, rationale=rationale))
        else:
            turn = tool_call(name, {"summary": "Review the cited proposal."})
        for event in turn:
            yield event


def test_one_rejected_proposal_still_fits_the_four_request_budget():
    campaign, _ = make_campaign()
    model = OrderFollowingModel(
        campaign,
        [
            "The gap of 0.8 is below the minimum clearance.",
            "The gap is below the minimum clearance.",
        ],
    )
    gateway = gateway_for(campaign)
    run = asyncio.run(run_repair_proposal(model=model, gateway=gateway, budget=gateway.budget))
    assert run.status == "completed", (run.status, run.detail)
    assert len(model.requests) == 4


def test_the_repair_prompt_extends_the_no_digit_rule_to_the_summary():
    prompt = " ".join(repair_prompt().split()).lower()
    after_summary = prompt.split("`repairsubmission`", 1)[1]
    assert "summary" in after_summary
    assert "without any digit" in after_summary
    assert "top of the allowed range" in after_summary


def test_a_summary_that_names_the_top_of_the_range_is_refused_as_an_unsupported_number():
    campaign, _ = make_campaign()
    source = campaign.source.result.result_id
    run = run_scripted(
        [
            tool_call("read_evidence", {"ids": [source]}),
            tool_call("propose_revision", proposal_payload(campaign)),
            tool_call("RepairSubmission", {"summary": "Raise the radius to 47 mm."}),
        ],
        campaign,
    )
    assert run.status == "unsupported_claim"
    assert run.error_code == "unsupported_number"
