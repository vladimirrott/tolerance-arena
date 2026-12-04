# SPDX-License-Identifier: EUPL-1.2
"""What the model sees under the two ablation switches of rung v6, on the wire.

A scripted Groq answers one conversation: two evaluation calls, one read of the evidence and the
final answer. The tests hash the request bodies that reach the transport, which are the only honest
copy of what a model reads. With both switches off the system prompt, the tool declarations, the
first message and every tool result are the bytes of the tag that this tree extends (``eval-v5``
for the tree of arm U, ``eval-v4`` for arm S). The hashes below were taken from those tags. Only the
system prompt differs between the two trees, so its hash and the hash of the whole conversation are
the two lines that a prompt change must touch. Needs the optional agent runtime.
"""

from __future__ import annotations

import asyncio
import hashlib
import json

import pytest
from agent_helpers import OracleMeasure
from wire import Wire, tool_call_response

from tolerance_arena.agents.analyst import (
    DEFAULT_TASK,
    _first_message,
    analyse_with_groq,
    load_prompt,
)
from tolerance_arena.agents.budget import Budget
from tolerance_arena.agents.gateway import (
    WITHHELD_NOTICE,
    Gateway,
    ParameterBox,
    ablation_switches,
    result_id,
)
from tolerance_arena.agents.record import execute
from tolerance_arena.agents.tools import _specs
from tolerance_arena.verify import Scenario

# The system prompt of this tree: the three-call procedure of arm S at tag eval-v4.
PROMPT_SHA = "bf29ee8fa9dbf2e69b03f85e3ebb8bd6f5e6ea7b0fd822ed82ae93aabd8ad78c"
# The hash of the whole scripted conversation with that prompt, both switches off.
WHOLE_SHA = "ac393fddbceba35bf7bea56ab33f9a98f6c755129f5af16bf473b4fcd4fc87fa"
# The same conversation without the system message: it does not depend on the prompt.
SPECS_SHA = "6b3651c663813132fee43c746ce8283cc1b9f9f11d9c98bb5a4c36f15f86be6a"
FIRST_MESSAGE_SHA = "719e93f5aaf7f65b6094a745b9d288032a672aca97b177d59095ab5d7d8af364"
TOOLS_SHA = "1257c66b474c871c4205e36778a8359aa7ad7749dcf0216f5fae2c9b92c0ee7c"
MESSAGES_SHA = "b86ac01131a51f03ffb24d1bc2f7488de6d4fa178e65372069052578c82ccb5a"

ENV = {"GROQ_API_KEY": "gsk-v6-not-a-key", "TOLERANCE_ARENA_MODEL_ID": "qwen/qwen3.8-27b"}
ADVERSE_ID = result_id(Scenario(angle_deg=45, offset_mm=-1.2))
BATCH_ONE = {
    "scenarios": [
        {"angle_deg": 45, "offset_mm": "-1.2"},
        {"angle_deg": 0, "offset_mm": "0"},
        {"angle_deg": 90, "offset_mm": "1.2"},
    ]
}
BATCH_TWO = {"scenarios": [{"angle_deg": 30, "offset_mm": "0.5"}, BATCH_ONE["scenarios"][0]]}
FINAL = {
    "summary": "At 45 degrees with the obstacle 1.2 mm inward the measured gap is 0.8 mm.",
    "evidence_ids": [ADVERSE_ID],
    "suggested_next_action": "inspect_finding",
}
LEAKS = ('"gap_mm":', '"verdict":', '"coverage":', '"reason_codes":')


def sha(value):
    text = (
        value
        if isinstance(value, str)
        else json.dumps(value, sort_keys=True, separators=(",", ":"))
    )
    return hashlib.sha256(text.encode()).hexdigest()


def script():
    return Wire(
        [
            tool_call_response("evaluate_scenarios", BATCH_ONE, "call_1"),
            tool_call_response("read_evidence", {"ids": [ADVERSE_ID]}, "call_2"),
            tool_call_response("evaluate_scenarios", BATCH_TWO, "call_3"),
            tool_call_response("FailureAnalysis", FINAL, "call_4"),
        ]
    )


def converse(ablation="none", final=None):
    """Run the scripted conversation under ``ablation``: the run, the wire and the gateway."""
    wire = script()
    if final is not None:
        wire.responses[-1] = tool_call_response("FailureAnalysis", final, "call_4")
    budget = Budget(clock=lambda: 0.0)
    gateway = Gateway(budget=budget, measure=OracleMeasure(), **ablation_switches(ablation))
    run = asyncio.run(
        analyse_with_groq(env=ENV, gateway=gateway, budget=budget, transport=wire.transport())
    )
    return run, wire, gateway


def tool_results(wire):
    """The text of every tool message that the last request carried, in order."""
    return [m["content"] for m in wire.bodies()[-1]["messages"] if m["role"] == "tool"]


def non_system(body):
    return [m for m in body["messages"] if m["role"] != "system"]


# --- both switches off: the bytes of tag eval-v5 ------------------------------------------------


def test_the_system_prompt_is_the_one_of_this_trees_arm():
    assert sha(load_prompt()) == PROMPT_SHA


def test_the_whole_scripted_conversation_is_byte_identical_to_tag_eval_v5_with_both_switches_off():
    run, wire, _ = converse("none")
    assert run.status == "completed" and len(wire.requests) == 4
    assert sha(wire.bodies()) == WHOLE_SHA


def test_the_parts_of_the_conversation_that_do_not_depend_on_the_prompt_are_pinned_one_by_one():
    run, wire, gateway = converse("none")
    bodies = wire.bodies()
    assert sha(_specs()) == SPECS_SHA
    assert sha(_first_message(gateway, DEFAULT_TASK)) == FIRST_MESSAGE_SHA
    assert sha([b["tools"] for b in bodies]) == TOOLS_SHA
    assert sha([non_system(b) for b in bodies]) == MESSAGES_SHA


# --- arm K: the same conversation without the coverage block ------------------------------------


def test_omit_coverage_changes_only_the_tool_results_of_evaluate_scenarios():
    _, wire_u, _ = converse("none")
    _, wire_k, _ = converse("omit_coverage")
    for body_u, body_k in zip(wire_u.bodies(), wire_k.bodies(), strict=True):
        assert body_u["messages"][0] == body_k["messages"][0]  # the system prompt
        assert body_u["messages"][1] == body_k["messages"][1]  # the first message
        assert body_u["tools"] == body_k["tools"]
        assert {k: v for k, v in body_u.items() if k != "messages"} == {
            k: v for k, v in body_k.items() if k != "messages"
        }
    assert any('"coverage":' in text for text in tool_results(wire_u))
    assert not any('"coverage"' in text for text in tool_results(wire_k))


def test_arm_k_still_shows_the_gap_and_the_verdict():
    run, wire, gateway = converse("omit_coverage")
    first = json.loads(tool_results(wire)[0])
    assert first["results"][0]["gap_mm"] == pytest.approx(0.8)
    assert first["results"][0]["verdict"] == "violated"
    assert run.status == "completed" and run.outcome == "failure_found"
    assert gateway.measured()[0]["gap_mm"] is not None


# --- arm O: the same conversation with the results withheld -------------------------------------


def test_withhold_results_changes_only_the_tool_results():
    _, wire_u, _ = converse("none")
    _, wire_o, _ = converse("withhold_results")
    for body_u, body_o in zip(wire_u.bodies(), wire_o.bodies(), strict=True):
        assert body_u["messages"][0] == body_o["messages"][0]
        assert body_u["messages"][1] == body_o["messages"][1]
        assert body_u["tools"] == body_o["tools"]


def test_arm_o_never_shows_a_gap_a_verdict_or_the_coverage_on_the_wire():
    run, wire, gateway = converse("withhold_results")
    assert run.status == "completed"
    results = tool_results(wire)
    assert len(results) == 3
    for text in results:
        for leak in LEAKS:
            assert leak not in text
        assert WITHHELD_NOTICE in text
    for body in wire.bodies():
        for message in non_system(body)[1:]:  # after the first message, which the model reads
            if message["role"] == "tool":
                assert "0.79" not in message["content"]
    assert ADVERSE_ID in results[0]


def test_arm_o_still_measures_stores_and_scores_every_pose():
    run, wire, gateway = converse("withhold_results")
    _, _, reference = converse("none")
    assert gateway.measured() == reference.measured()
    assert run.outcome == "failure_found" and ADVERSE_ID in run.evidence_ids
    assert len(run.evidence_ids) == 4
    assert run.counters["native_cad_calls"] == 4  # BATCH_TWO repeats a pose: a cache hit


def test_the_final_answer_of_arm_o_still_passes_through_the_same_checks():
    run, _, _ = converse("withhold_results")
    assert run.status == "completed" and run.analysis.evidence_ids == (ADVERSE_ID,)
    unknown = {**FINAL, "evidence_ids": ["res-00000000000000aa"]}
    run, _, _ = converse("withhold_results", final=unknown)
    assert run.status == "unsupported_claim" and run.error_code == "unknown_evidence_id"
    safe = {**FINAL, "summary": "All poses I measured are safe."}
    run, _, _ = converse("withhold_results", final=safe)
    assert run.status == "unsupported_claim" and run.error_code == "unsupported_claim"


def test_the_trace_of_arm_o_shows_what_the_model_read_and_no_gap():
    run, _, _ = converse("withhold_results")
    texts = [
        row["text"]
        for message in run.trace
        for row in message["content"]
        if row["kind"] == "tool_result" and row["text"].startswith("{")
    ]
    assert len(texts) == 3 and all(WITHHELD_NOTICE in text for text in texts)
    assert not any(leak in text for text in texts for leak in LEAKS)


# --- the record names the ablation it ran -------------------------------------------------------


def record_of(ablation, wire=None):
    wire = wire or script()
    measure = OracleMeasure()
    return asyncio.run(
        execute(env=ENV, measure=measure, transport=wire.transport(), ablation=ablation)
    ), wire


@pytest.mark.parametrize("ablation", ["none", "omit_coverage", "withhold_results"])
def test_a_record_names_the_ablation_that_produced_it(ablation):
    record, _ = record_of(ablation)
    assert record["ablation"] == ablation and record["status"] == "completed"


def test_a_record_without_the_argument_names_no_ablation():
    wire = script()
    record = asyncio.run(execute(env=ENV, measure=OracleMeasure(), transport=wire.transport()))
    assert record["ablation"] == "none"


def test_a_record_of_arm_o_keeps_the_measured_rows_and_hides_them_in_the_trace():
    record, _ = record_of("withhold_results")
    assert {row["verdict"] for row in record["measured"]} == {"violated", "satisfied"}
    assert all(row["gap_mm"] is not None for row in record["measured"])
    texts = [r["text"] for m in record["trace"] for r in m["content"] if r["kind"] == "tool_result"]
    assert texts and not any(leak in text for text in texts for leak in LEAKS)


def test_an_unknown_ablation_is_refused_before_any_request():
    wire = script()
    with pytest.raises(ValueError, match="ablation"):
        asyncio.run(
            execute(env=ENV, measure=OracleMeasure(), transport=wire.transport(), ablation="x")
        )
    assert wire.requests == []


def test_the_box_and_the_ablation_work_together():
    wire = Wire(
        [
            tool_call_response(
                "evaluate_scenarios", {"scenarios": [{"angle_deg": 45, "offset_mm": "-1.2"}]}
            ),
            tool_call_response("FailureAnalysis", FINAL, "call_2"),
        ]
    )
    record = asyncio.run(
        execute(
            env=ENV,
            measure=OracleMeasure(),
            transport=wire.transport(),
            box=ParameterBox(angle_deg=(30.0, 60.0)),
            ablation="omit_coverage",
        )
    )
    assert record["parameter_box"]["angle_deg"] == [30.0, 60.0]
    assert record["ablation"] == "omit_coverage"
