# SPDX-License-Identifier: EUPL-1.2
"""The one-request fixture builder on a scripted model and the fake Groq wire (issue 23).

No network and no key: the transport is a local mock. The request body is inspected, so the
absence of domain tools, the approved parameters and the one-request budget are observed facts.
"""

from __future__ import annotations

import json

import pytest
from wire import Wire, text_response, tool_call_response

from tolerance_arena.agents import fixture_builder
from tolerance_arena.agents.provider import GroqSettings
from tolerance_arena.prose_fixture import FixtureProposal

pytestmark = pytest.mark.agents

SETTINGS = GroqSettings(api_key="gsk-test-SECRET", model_id="qwen/qwen3.8-27b")
PROPOSAL = {
    "pin_radius": {"state": "given", "value": 2, "unit": "mm", "quote": "pin of 2 mm radius"},
    "pin_orbit_radius": {"state": "given", "value": 40, "unit": "mm", "quote": "40 mm arm"},
    "obstacle_radius": {
        "state": "given",
        "value": 2,
        "unit": "mm",
        "quote": "post of 2 mm radius",
    },
    "cylinder_height": {"state": "given", "value": 8, "unit": "mm", "quote": "8 mm high"},
    "obstacle_placement_radius": {
        "state": "given",
        "value": 46,
        "unit": "mm",
        "quote": "at 46 mm",
    },
    "obstacle_placement_angle": {
        "state": "given",
        "value": 45,
        "unit": "degrees",
        "quote": "45 degrees",
    },
    "placement_offset": {
        "state": "given",
        "value": 1.2,
        "unit": "mm",
        "quote": "plus or minus 1.2 mm",
    },
    "minimum_clearance": {
        "state": "given",
        "value": 1.5,
        "unit": "mm",
        "quote": "1.5 mm requirement",
    },
    "unsupported": [],
}
DESCRIPTION = (
    "A pin of 2 mm radius on a 40 mm arm, a post of 2 mm radius at 46 mm and 45 degrees, "
    "both cylinders 8 mm high, plus or minus 1.2 mm of placement and a 1.5 mm requirement."
)


def test_one_request_without_domain_tools_returns_the_typed_proposal():
    wire = Wire([tool_call_response("FixtureProposal", PROPOSAL)])
    run = fixture_builder.run_fixture_proposal(
        DESCRIPTION, settings=SETTINGS, transport=wire.transport()
    )
    assert isinstance(run.proposal, FixtureProposal)
    assert run.proposal.pin_radius.value == 2
    assert len(wire.requests) == 1
    body = wire.bodies()[0]
    assert [tool["function"]["name"] for tool in body["tools"]] == ["FixtureProposal"]
    assert "response_format" not in body
    assert body["stream"] is False
    assert body["temperature"] == 0.2
    assert body["max_completion_tokens"] == 2000
    assert body["reasoning_format"] == "hidden"
    assert run.budget["model_requests"]["used"] == 1
    assert run.budget["model_requests"]["limit"] == 1


def test_the_request_carries_the_reviewed_prompt():
    wire = Wire([tool_call_response("FixtureProposal", PROPOSAL)])
    fixture_builder.run_fixture_proposal(DESCRIPTION, settings=SETTINGS, transport=wire.transport())
    system = wire.bodies()[0]["messages"][0]
    assert system["role"] == "system"
    assert "missing" in system["content"]
    assert "never" in system["content"].lower()
    assert "radius" in system["content"] and "diameter" in system["content"]
    assert "instruction" in system["content"].lower()


def test_a_text_answer_instead_of_the_structured_tool_is_a_typed_error():
    wire = Wire([text_response("I think it is 2 mm.")])
    with pytest.raises(fixture_builder.FixtureBuildError) as caught:
        fixture_builder.run_fixture_proposal(
            DESCRIPTION, settings=SETTINGS, transport=wire.transport()
        )
    assert caught.value.code == "no_structured_output"
    assert len(wire.requests) == 1, "a second request would break the one-request budget"


def test_malformed_structured_output_is_a_typed_error():
    bad = json.loads(json.dumps(PROPOSAL))
    bad["pin_radius"]["value"] = "two"
    wire = Wire([tool_call_response("FixtureProposal", bad)])
    with pytest.raises(fixture_builder.FixtureBuildError) as caught:
        fixture_builder.run_fixture_proposal(
            DESCRIPTION, settings=SETTINGS, transport=wire.transport()
        )
    assert caught.value.code == "no_structured_output"
    assert len(wire.requests) == 1


def test_missing_credentials_stop_before_any_request(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    with pytest.raises(fixture_builder.FixtureBuildError) as caught:
        fixture_builder.propose_fixture(DESCRIPTION, transport=None)
    assert caught.value.code == "missing_credentials"


def test_the_sync_wrapper_returns_only_the_proposal():
    wire = Wire([tool_call_response("FixtureProposal", PROPOSAL)])
    proposal = fixture_builder.propose_fixture(
        DESCRIPTION, settings=SETTINGS, transport=wire.transport()
    )
    assert isinstance(proposal, FixtureProposal)
    assert len(wire.requests) == 1


def _object_schemas(node: object):
    if isinstance(node, dict):
        if "properties" in node:
            yield node
        for value in node.values():
            yield from _object_schemas(value)
    elif isinstance(node, list):
        for item in node:
            yield from _object_schemas(item)


def test_the_tool_schema_sent_to_the_model_requires_every_property():
    # A live Groq run on 2026-12-03 failed on every request when the nested quantity fields were
    # optional: the model wrote keys such as "quote**: " and the validation never passed. The same
    # schema with every property required returned a valid proposal each time.
    wire = Wire([tool_call_response("FixtureProposal", PROPOSAL)])
    fixture_builder.run_fixture_proposal(DESCRIPTION, settings=SETTINGS, transport=wire.transport())
    parameters = wire.bodies()[0]["tools"][0]["function"]["parameters"]
    objects = list(_object_schemas(parameters))
    assert len(objects) >= 2
    for schema in objects:
        assert set(schema["required"]) == set(schema["properties"]), schema.get("title")
