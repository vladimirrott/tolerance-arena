# SPDX-License-Identifier: EUPL-1.2
"""The live-run record and the numerical baseline it is compared with (issue 4, Proof).

A record is plain JSON with no credential in it, labelled as a recording, and it carries a
comparison with a declared numerical baseline that claims nothing the data cannot support.
Needs the optional agent runtime; the fake wire stands in for Groq.
"""

from __future__ import annotations

import asyncio
import json

import httpx2
import pytest
from agent_helpers import OracleMeasure
from wire import Wire, text_chunks, tool_call_chunks

from tolerance_arena.agents.gateway import result_id
from tolerance_arena.agents.record import (
    BASELINE_ANGLES_DEG,
    BASELINE_OFFSETS_MM,
    execute,
    library_versions,
    numerical_baseline,
    scrub,
)
from tolerance_arena.verify import Scenario

pytestmark = pytest.mark.agents

KEY = "gsk-record-SECRET-value"
ENV = {"GROQ_API_KEY": KEY, "TOLERANCE_ARENA_MODEL_ID": "test-model"}
ADVERSE = {"scenarios": [{"angle_deg": 45, "offset_mm": -1.2}]}
ADVERSE_ID = result_id(Scenario(angle_deg=45, offset_mm=-1.2))
ANALYSIS = {
    "summary": "At 45 degrees with the obstacle 1.2 mm inward the measured gap is 0.8 mm.",
    "evidence_ids": [ADVERSE_ID],
    "suggested_next_action": "inspect_finding",
}


def record_for(wire, measure=None, env=ENV):
    return asyncio.run(
        execute(env=env, measure=measure or OracleMeasure(), transport=wire.transport())
    )


def completed_wire():
    return Wire(
        [
            tool_call_chunks("evaluate_scenarios", ADVERSE),
            tool_call_chunks("FailureAnalysis", ANALYSIS),
        ]
    )


def test_the_baseline_is_a_declared_grid_measured_by_the_same_verifier():
    measure = OracleMeasure()
    baseline = numerical_baseline(measure)
    points = len(BASELINE_ANGLES_DEG) * len(BASELINE_OFFSETS_MM)
    assert baseline["evaluations"] == points == len(measure.calls) == 21
    assert baseline["method"] == "grid sweep"
    assert baseline["angles_deg"] == list(BASELINE_ANGLES_DEG)
    assert baseline["smallest_gap_mm"] == pytest.approx(0.8)
    assert baseline["conclusion"] == "failure_found" and baseline["violated"] >= 1


def test_the_baseline_covers_the_fixture_domain_it_claims_to_sample():
    assert (min(BASELINE_ANGLES_DEG), max(BASELINE_ANGLES_DEG)) == (0, 90)
    assert (min(BASELINE_OFFSETS_MM), max(BASELINE_OFFSETS_MM)) == (-1.2, 1.2)


def test_a_completed_record_carries_provider_model_versions_tools_ids_usage_and_stop_reason():
    record = record_for(completed_wire())
    assert record["provider"] == "groq" and record["model_id"] == "test-model"
    assert record["base_url"] == "https://api.groq.com/openai/v1"
    assert record["status"] == "completed" and record["stop_reason"] == "tool_use"
    assert record["admitted_tools"] == ["describe_problem", "evaluate_scenarios", "read_evidence"]
    assert record["analysis"]["evidence_ids"] == [ADVERSE_ID]
    assert [m["result_id"] for m in record["measured"]] == [ADVERSE_ID]
    assert record["usage"]["totalTokens"] > 0 and record["budget"]["model_requests"]["used"] == 2
    for name in ("strands-agents", "strands-harness", "openai", "tolerance-arena", "python"):
        assert record["versions"][name] and record["versions"][name] != "not installed"
    assert record["started_at"].endswith("Z") and record["elapsed_s"] >= 0


def test_the_record_is_labelled_as_a_recording_and_scopes_its_comparison():
    record = record_for(completed_wire())
    assert record["label"].startswith("RECORDED LIVE RUN")
    comparison = record["comparison"]
    assert comparison["agent_evaluations_requested"] == 1
    assert comparison["agent_smallest_gap_mm"] == pytest.approx(0.8)
    assert comparison["agent_found_violation"] is True
    assert (
        comparison["baseline_evaluations"] == 21 and comparison["baseline_found_violation"] is True
    )
    assert "no claim" in comparison["note"].lower() and "faster" in comparison["note"].lower()


def test_the_comparison_never_credits_the_agent_with_a_violation_it_did_not_measure():
    wire = Wire([tool_call_chunks("FailureAnalysis", {**ANALYSIS, "evidence_ids": []})])
    record = record_for(wire)
    assert record["comparison"]["agent_found_violation"] is False
    assert record["comparison"]["agent_smallest_gap_mm"] is None
    assert record["outcome"] == "inconclusive"


def test_the_record_is_plain_json_with_no_credential_anywhere():
    leaky = {**ANALYSIS, "summary": f"The key {KEY} is irrelevant; the gap is 0.8 mm."}
    wire = Wire(
        [
            tool_call_chunks("evaluate_scenarios", ADVERSE),
            tool_call_chunks("FailureAnalysis", leaky),
        ]
    )
    record = record_for(wire)
    text = json.dumps(record, allow_nan=False)
    assert KEY not in text and "[redacted]" in text
    assert all(KEY not in r.content.decode() for r in wire.requests)  # nor in any request body


def test_scrub_replaces_a_secret_at_any_depth_and_leaves_numbers_alone():
    value = {"a": [f"x {KEY} y", {"b": KEY}], "n": 1.5, "t": (KEY,), "none": None}
    clean = scrub(value, [KEY])
    assert clean == {
        "a": ["x [redacted] y", {"b": "[redacted]"}],
        "n": 1.5,
        "t": ["[redacted]"],
        "none": None,
    }
    assert scrub("nothing here", [KEY]) == "nothing here"
    assert scrub("", [KEY]) == ""


def test_scrub_ignores_an_empty_secret_instead_of_blanking_the_text():
    assert scrub("keep this", [""]) == "keep this"


def test_a_missing_credential_still_yields_a_record_that_says_so():
    record = record_for(Wire([]), env={})
    assert record["status"] == "missing_credentials" and record["outcome"] == "inconclusive"
    assert record["model_id"] is None and record["measured"] == []


def test_usage_is_unknown_not_zero_when_the_provider_never_reported_it():
    done = record_for(completed_wire())
    assert done["usage_known"] is True and done["usage"]["totalTokens"] > 0
    failed = record_for(Wire([httpx2.Response(500, json={"error": {"message": "boom"}})]))
    assert failed["status"] == "provider_error"
    assert failed["usage"] is None and failed["usage_known"] is False


def test_a_failed_run_keeps_the_evidence_measured_before_the_failure():
    wire = Wire(
        [
            tool_call_chunks("evaluate_scenarios", ADVERSE),
            text_chunks("no structure"),
            text_chunks("again"),
            text_chunks("x"),
        ]
    )
    record = record_for(wire)
    assert record["status"] != "completed"
    assert record["outcome"] == "failure_found" and [
        m["result_id"] for m in record["measured"]
    ] == [ADVERSE_ID]


def test_library_versions_report_what_is_installed():
    versions = library_versions()
    assert versions["pydantic"] and versions["python"].count(".") == 2
