# SPDX-License-Identifier: EUPL-1.2
"""The domain tools as the Strands runtime sees them (issue 4, spec 8.4).

Needs the optional agent runtime. The scripted model plays the part of a provider, so the real
agent loop dispatches the tools and feeds their results back.
"""

from __future__ import annotations

import json

import pytest
from agent_helpers import OracleMeasure
from scripted import ScriptedModel, say, tool_call

from tolerance_arena.agents.budget import Budget
from tolerance_arena.agents.factory import build_role_agent
from tolerance_arena.agents.gateway import Gateway, result_id
from tolerance_arena.agents.schemas import FailureAnalysis
from tolerance_arena.agents.tools import build_domain_tools
from tolerance_arena.verify import Scenario

pytestmark = pytest.mark.agents

ADVERSE_ID = result_id(Scenario(angle_deg=45, offset_mm=-1.2))


def run(turns, *, measure=None, structured=False):
    measure = measure or OracleMeasure()
    gateway = Gateway(budget=Budget(), measure=measure)
    model = ScriptedModel(turns)
    agent = build_role_agent(
        model=model, domain_tools=build_domain_tools(gateway), domain_prompt="prompt"
    )
    kwargs = {"structured_output_model": FailureAnalysis} if structured else {}
    result = agent("analyse the fixture", **kwargs)
    return result, model, gateway, measure


def tool_result_text(model, request_index):
    """The text of the tool result the runtime sent back in the given model request."""
    messages = model.requests[request_index]["messages"]
    blocks = [b["toolResult"] for m in messages for b in m["content"] if "toolResult" in b]
    return blocks[-1]["status"], "".join(c.get("text", "") for c in blocks[-1]["content"])


def test_the_declarations_carry_the_fixture_bounds_and_forbid_extra_keys():
    gateway = Gateway(budget=Budget(), measure=OracleMeasure())
    specs = {t.tool_spec["name"]: t.tool_spec for t in build_domain_tools(gateway)}
    batch = specs["evaluate_scenarios"]["inputSchema"]["json"]
    item = batch["properties"]["scenarios"]["items"]
    assert batch["additionalProperties"] is False and item["additionalProperties"] is False
    assert batch["properties"]["scenarios"]["maxItems"] == 8
    assert (
        item["properties"]["angle_deg"]["minimum"],
        item["properties"]["angle_deg"]["maximum"],
    ) == (0.0, 90.0)
    assert (
        item["properties"]["offset_mm"]["minimum"],
        item["properties"]["offset_mm"]["maximum"],
    ) == (-1.2, 1.2)
    assert specs["read_evidence"]["inputSchema"]["json"]["properties"]["ids"]["maxItems"] == 8
    assert "at most 8" in specs["read_evidence"]["description"]
    assert "1 to 8 scenarios" in specs["evaluate_scenarios"]["description"]
    assert specs["describe_problem"]["inputSchema"]["json"]["properties"] == {}


def test_the_evaluate_declaration_describes_the_coverage_block():
    gateway = Gateway(budget=Budget(), measure=OracleMeasure())
    specs = {t.tool_spec["name"]: t.tool_spec for t in build_domain_tools(gateway)}
    description = specs["evaluate_scenarios"]["description"]
    assert "coverage block" in description
    assert "stored results" in description


def test_a_scenario_batch_is_measured_and_the_result_reaches_the_model():
    adverse = {"scenarios": [{"angle_deg": 45, "offset_mm": -1.2}]}
    _, model, gateway, measure = run([tool_call("evaluate_scenarios", adverse), say("done")])
    status, text = tool_result_text(model, 1)
    body = json.loads(text)
    assert status == "success"
    assert body["results"][0]["result_id"] == ADVERSE_ID
    assert body["results"][0]["verdict"] == "violated"
    assert len(measure.calls) == 1
    assert gateway.evidence_ids() == {ADVERSE_ID}


def test_raw_values_are_not_coerced_on_the_way_to_the_verifier():
    bad = {"scenarios": [{"angle_deg": "45", "offset_mm": True}]}
    _, model, _, measure = run([tool_call("evaluate_scenarios", bad), say("done")])
    _, text = tool_result_text(model, 1)
    assert measure.calls == []
    assert json.loads(text)["results"][0]["status"] == "invalid"


@pytest.mark.parametrize("arguments", [{}, {"scenarios": []}, {"scenarios": [1] * 9}, [], "x"])
def test_a_rejected_call_comes_back_as_a_typed_error_the_model_can_read(arguments):
    _, model, _, measure = run([tool_call("evaluate_scenarios", arguments), say("done")])
    status, text = tool_result_text(model, 1)
    assert status == "error" and "invalid_request" in text
    assert measure.calls == []


def test_an_unexpected_failure_inside_a_tool_is_an_error_without_a_traceback():
    def broken(_scenario):
        raise RuntimeError("secret internal detail /home/user/key")

    adverse = {"scenarios": [{"angle_deg": 45, "offset_mm": -1.2}]}
    _, model, _, _ = run([tool_call("evaluate_scenarios", adverse), say("done")], measure=broken)
    status, text = tool_result_text(model, 1)
    assert status == "error" and "internal_error" in text
    assert "secret" not in text and "/home" not in text and "Traceback" not in text


def test_the_budget_refuses_the_ninth_tool_call_through_the_real_loop():
    turns = [tool_call("describe_problem", {}, f"call-{i}") for i in range(9)] + [say("done")]
    _, model, gateway, _ = run(turns)
    status, text = tool_result_text(model, 9)
    assert status == "error" and "budget_exhausted" in text and "tool_dispatches" in text
    assert gateway._budget.snapshot()["tool_dispatches"]["used"] == 8


def test_the_analysis_comes_back_typed_and_its_ids_resolve():
    adverse = {"scenarios": [{"angle_deg": 45, "offset_mm": -1.2}]}
    analysis = {
        "summary": "The measured gap at 45 degrees and -1.2 mm is 0.8 mm.",
        "evidence_ids": [ADVERSE_ID],
        "suggested_next_action": "inspect_finding",
    }
    result, _, gateway, _ = run(
        [
            tool_call("evaluate_scenarios", adverse),
            tool_call("FailureAnalysis", analysis),
            say("ok"),
        ],
        structured=True,
    )
    assert isinstance(result.structured_output, FailureAnalysis)
    assert set(result.structured_output.evidence_ids) <= gateway.evidence_ids()
