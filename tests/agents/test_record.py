# SPDX-License-Identifier: EUPL-1.2
"""The live-run record and the numerical baseline it is compared with (issue 4, Proof).

A record is plain JSON with no credential in it, labelled as a recording, and it carries a
comparison with a declared numerical baseline that claims nothing the data cannot support.
Needs the optional agent runtime; the fake wire stands in for Groq.
"""

from __future__ import annotations

import asyncio
import json
import math

import httpx2
import pytest
from agent_helpers import OracleMeasure
from hypothesis import given, settings
from hypothesis import strategies as st
from wire import Wire, text_response, tool_call_response

from tolerance_arena import verify as v
from tolerance_arena.agents.analyst import AnalysisRun
from tolerance_arena.agents.gateway import ParameterBox, result_id
from tolerance_arena.agents.record import (
    BASELINE_ANGLES_DEG,
    BASELINE_OFFSETS_MM,
    baseline_grid,
    execute,
    library_versions,
    numerical_baseline,
    run_record,
    scrub,
)
from tolerance_arena.agents.schemas import FailureAnalysis
from tolerance_arena.verify import Scenario

pytestmark = pytest.mark.agents

KEY = "gsk-record-SECRET-value"
ENV = {"GROQ_API_KEY": KEY}  # the model and the effort come from their defaults
ADVERSE = {"scenarios": [{"angle_deg": 45, "offset_mm": -1.2}]}
ADVERSE_ID = result_id(Scenario(angle_deg=45, offset_mm=-1.2))
ANALYSIS = {
    "summary": "At 45 degrees with the obstacle 1.2 mm inward the measured gap is 0.8 mm.",
    "evidence_ids": [ADVERSE_ID],
    "suggested_next_action": "inspect_finding",
}
NOTHING_CITED = {**ANALYSIS, "evidence_ids": [], "suggested_next_action": "stop"}


def record_for(wire, measure=None, env=ENV):
    return asyncio.run(
        execute(env=env, measure=measure or OracleMeasure(), transport=wire.transport())
    )


def completed_wire():
    return Wire(
        [
            tool_call_response("evaluate_scenarios", ADVERSE),
            tool_call_response("FailureAnalysis", ANALYSIS),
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
    assert record["provider"] == "groq" and record["model_id"] == "qwen/qwen3.8-27b"
    assert record["base_url"] == "https://api.groq.com/openai/v1"
    assert record["status"] == "completed" and record["stop_reason"] == "tool_use"
    assert record["admitted_tools"] == ["evaluate_scenarios", "read_evidence"]
    assert record["analysis"]["evidence_ids"] == [ADVERSE_ID]
    assert [m["result_id"] for m in record["measured"]] == [ADVERSE_ID]
    assert record["usage"]["totalTokens"] > 0 and record["budget"]["model_requests"]["used"] == 2
    for name in ("strands-agents", "openai", "httpx2", "tolerance-arena", "python"):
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
    wire = Wire([tool_call_response("FailureAnalysis", {**ANALYSIS, "evidence_ids": []})])
    record = record_for(wire)
    assert record["comparison"]["agent_found_violation"] is False
    assert record["comparison"]["agent_smallest_gap_mm"] is None
    assert record["outcome"] == "inconclusive"


def test_the_record_is_plain_json_with_no_credential_anywhere():
    leaky = {**ANALYSIS, "summary": f"The key {KEY} is irrelevant; the gap is 0.8 mm."}
    wire = Wire(
        [
            tool_call_response("evaluate_scenarios", ADVERSE),
            tool_call_response("FailureAnalysis", leaky),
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


def test_a_rate_limited_run_is_recorded_with_its_reset_metadata_and_its_evidence():
    headers = {"retry-after": "7", "x-ratelimit-reset-tokens": "7.66s", "x-request-id": "req_9"}
    limited = httpx2.Response(429, headers=headers, json={"error": {"message": "slow"}})
    record = record_for(Wire([tool_call_response("evaluate_scenarios", ADVERSE), limited]))
    assert record["status"] == "provider_rate_limited" and record["error_code"] == "http_429"
    assert record["rate_limit"] == {"retry-after": "7", "x-ratelimit-reset-tokens": "7.66s"}
    assert record["outcome"] == "failure_found" and record["usage_known"] is False
    assert record["budget"]["model_requests"]["used"] == 2
    assert [m["result_id"] for m in record["measured"]] == [ADVERSE_ID]
    assert record["model_id"] == "qwen/qwen3.8-27b"
    assert KEY not in json.dumps(record, allow_nan=False)


def test_a_run_that_was_not_limited_records_an_empty_rate_limit():
    assert record_for(completed_wire())["rate_limit"] == {}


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
            tool_call_response("evaluate_scenarios", ADVERSE),
            text_response("no structure"),
            text_response("again"),
            text_response("x"),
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


# --- scrub: keys, non-finite numbers ----------------------------------------------------------


def test_scrub_replaces_a_secret_used_as_a_key_and_keeps_both_entries_on_a_collision():
    assert scrub({KEY: 1, f"a-{KEY}": 2}, [KEY]) == {"[redacted]": 1, "a-[redacted]": 2}
    clean = scrub({KEY: 1, "[redacted]": 2}, [KEY])
    assert sorted(clean.values()) == [1, 2] and len(clean) == 2  # no value is lost


@pytest.mark.parametrize(
    ("value", "text"), [(math.nan, "nan"), (math.inf, "inf"), (-math.inf, "-inf")]
)
def test_scrub_turns_a_non_finite_number_into_its_repr_string(value, text):
    assert scrub({"x": [value, 1.5]}, []) == {"x": [text, 1.5]}


def test_a_nan_in_a_model_tool_input_still_yields_a_json_record():
    nan_input = {"scenarios": [{"angle_deg": math.nan, "offset_mm": 0}]}
    wire = Wire(
        [
            tool_call_response("evaluate_scenarios", nan_input),
            tool_call_response("FailureAnalysis", {**ANALYSIS, "evidence_ids": []}),
        ]
    )
    record = record_for(wire)
    text = json.dumps(record, allow_nan=False)  # raises if a NaN survived into the record
    assert '"nan"' in text
    call = next(b for m in record["trace"] for b in m["content"] if b["kind"] == "tool_use")
    assert call["input"]["scenarios"][0]["angle_deg"] == "nan"


def test_a_secret_in_a_dict_key_of_a_tool_input_is_scrubbed_end_to_end():
    keyed = {"scenarios": [{KEY: 1, "angle_deg": 45, "offset_mm": 0}]}
    wire = Wire(
        [
            tool_call_response("evaluate_scenarios", keyed),
            tool_call_response("FailureAnalysis", {**ANALYSIS, "evidence_ids": []}),
        ]
    )
    text = json.dumps(record_for(wire), allow_nan=False)
    assert KEY not in text


# --- the baseline may fail without costing the paid recording ---------------------------------


class FailsOnBaseline(OracleMeasure):
    """Answers the agent's one pose, then fails like a crashed kernel would."""

    def __call__(self, scenario):
        if len(self.calls) >= 1:
            raise RuntimeError("kernel gone")
        return super().__call__(scenario)


def test_a_failing_baseline_leaves_the_recorded_run_intact():
    record = record_for(completed_wire(), measure=FailsOnBaseline())
    assert record["status"] == "completed" and record["analysis"]["evidence_ids"] == [ADVERSE_ID]
    assert record["baseline"] == {"error": "RuntimeError"}
    comparison = record["comparison"]
    assert comparison["baseline_evaluations"] is None and comparison["baseline_error"] == (
        "RuntimeError"
    )
    assert comparison["baseline_found_violation"] is None
    assert comparison["agent_found_violation"] is True
    assert "kernel gone" not in json.dumps(record)
    json.dumps(record, allow_nan=False)


# --- the outcome states its scope ---------------------------------------------------------------


def test_the_outcome_says_how_many_poses_it_rests_on():
    record = record_for(completed_wire())
    assert record["outcome_scope"] == (
        "Sampled: 1 poses measured in this run (1 completed). Nothing else was checked."
    )


def test_a_failed_query_counts_as_measured_but_not_completed():
    def failing(_scenario):
        from tolerance_arena.kernel_types import NativeQueryError

        raise NativeQueryError("worker_crashed", "died")

    wire = Wire(
        [
            tool_call_response("evaluate_scenarios", ADVERSE),
            tool_call_response("FailureAnalysis", {**ANALYSIS, "evidence_ids": []}),
        ]
    )
    record = record_for(wire, measure=failing)
    assert "Sampled: 1 poses measured in this run (0 completed)." in record["outcome_scope"]


def test_a_run_that_measured_nothing_states_a_scope_of_zero():
    record = record_for(Wire([]), env={})
    assert record["outcome_scope"].startswith("Sampled: 0 poses measured in this run (0 completed)")


# --- sampling, usage and versions ---------------------------------------------------------------


def test_the_record_names_the_sampling_parameters_it_sent():
    wire = completed_wire()
    record = record_for(wire)
    assert record["sampling"] == {
        "model": "qwen/qwen3.8-27b",
        "max_completion_tokens": 2000,
        "temperature": 0.2,
        "parallel_tool_calls": False,
        "extra_body": {"reasoning_format": "hidden"},
        "reasoning_effort": "low",
        "stream": False,
    }
    # Every sampled value is what the wire carried, not what a constant says it should have.
    for body in wire.bodies():
        for key, value in record["sampling"].items():
            if key == "extra_body":
                assert body["reasoning_format"] == value["reasoning_format"]
            else:
                assert body[key] == value, key


def test_the_record_names_the_model_and_the_chosen_effort():
    env = {
        "GROQ_API_KEY": KEY,
        "TOLERANCE_ARENA_MODEL_ID": "qwen/qwen3.8-27b",
        "TOLERANCE_ARENA_REASONING_EFFORT": "high",
    }
    wire = completed_wire()
    record = record_for(wire, env=env)
    assert record["model_id"] == "qwen/qwen3.8-27b"
    assert record["reasoning_effort"] == "high" and record["sampling"]["reasoning_effort"] == "high"
    assert {body["reasoning_effort"] for body in wire.bodies()} == {"high"}


def test_a_record_without_credentials_has_no_effort_and_no_model():
    record = record_for(Wire([]), env={})
    assert record["model_id"] is None and record["reasoning_effort"] is None
    assert record["sampling"]["reasoning_effort"] is None


def test_usage_is_a_known_zero_when_no_request_was_sent_and_unknown_when_none_was_reported():
    none_sent = record_for(Wire([]), env={})
    assert none_sent["usage_known"] is True and none_sent["usage"]["totalTokens"] == 0
    silent = tool_call_response(
        "FailureAnalysis", {**ANALYSIS, "evidence_ids": [], "suggested_next_action": "stop"}
    )
    record = record_for(Wire([{k: v for k, v in silent.items() if k != "usage"}]))
    assert record["usage"] is None and record["usage_known"] is False
    assert record["budget"]["model_requests"]["used"] == 1


def test_the_record_is_plain_dicts_all_the_way_down():
    record = record_for(completed_wire())
    json.dumps(record, allow_nan=False)
    for key in ("budget", "counters", "usage", "comparison"):
        assert type(record[key]) is dict
    assert all(type(row) is dict for row in record["budget"].values())


def test_library_versions_come_from_the_verifier_helper(monkeypatch):
    monkeypatch.setattr(v, "distribution_version", lambda name: f"v-{name}")
    versions = library_versions()
    assert versions["openai"] == "v-openai" and versions["tolerance-arena"] == "v-tolerance-arena"


# --- a declared parameter box (issue 29) -------------------------------------------------------

NARROW = ParameterBox(angle_deg=(0, 60), offset_mm=(-1.2, 0.6))
OUTSIDE_NARROW = {"scenarios": [{"angle_deg": 75, "offset_mm": 0}]}


def test_the_grid_of_the_full_box_equals_the_grid_recorded_before_boxes_existed():
    angles, offsets = baseline_grid(ParameterBox())
    assert list(angles) == [0, 15, 30, 45, 60, 75, 90]
    assert list(offsets) == [-1.2, 0.0, 1.2]
    assert (tuple(angles), tuple(offsets)) == (BASELINE_ANGLES_DEG, BASELINE_OFFSETS_MM)


def test_the_grid_of_a_declared_box_is_seven_angles_by_three_offsets_of_that_box():
    angles, offsets = baseline_grid(NARROW)
    assert list(angles) == pytest.approx([0, 10, 20, 30, 40, 50, 60], abs=1e-12)
    assert list(offsets) == pytest.approx([-1.2, -0.3, 0.6], abs=1e-12)
    assert (angles[0], angles[-1], offsets[0], offsets[-1]) == (0, 60, -1.2, 0.6)


def test_the_baseline_of_the_zero_to_sixty_box_misses_the_violating_region():
    angles, offsets = baseline_grid(ParameterBox(angle_deg=(0, 60)))
    baseline = numerical_baseline(OracleMeasure(), angles, offsets)
    assert baseline["evaluations"] == 21
    assert baseline["smallest_gap_mm"] == pytest.approx(2.06, abs=0.01)
    assert baseline["conclusion"] == "no_failure_found" and baseline["violated"] == 0


def test_a_record_without_a_box_declares_the_fixture_bounds_and_todays_baseline_grid():
    record = record_for(completed_wire())
    assert record["parameter_box"] == {"angle_deg": [0.0, 90.0], "offset_mm": [-1.2, 1.2]}
    assert record["baseline"]["angles_deg"] == [0, 15, 30, 45, 60, 75, 90]
    assert record["baseline"]["offsets_mm"] == [-1.2, 0.0, 1.2]


def test_a_record_stores_the_declared_box_and_the_baseline_grid_computed_from_it():
    measure = OracleMeasure()
    wire = Wire([tool_call_response("FailureAnalysis", NOTHING_CITED)])
    record = asyncio.run(execute(env=ENV, measure=measure, transport=wire.transport(), box=NARROW))
    assert record["parameter_box"] == {"angle_deg": [0.0, 60.0], "offset_mm": [-1.2, 0.6]}
    assert record["baseline"]["angles_deg"] == pytest.approx([0, 10, 20, 30, 40, 50, 60])
    assert record["baseline"]["offsets_mm"] == pytest.approx([-1.2, -0.3, 0.6])
    assert all(
        0 <= s.angle_deg <= 60 and -1.2 <= s.offset_mm <= 0.6 for s in measure.calls
    )  # the baseline never leaves the box
    assert len(measure.calls) == 21


def test_the_gateway_of_a_run_enforces_the_declared_box():
    measure = OracleMeasure()
    wire = Wire(
        [
            tool_call_response("evaluate_scenarios", OUTSIDE_NARROW),
            tool_call_response("FailureAnalysis", NOTHING_CITED),
        ]
    )
    record = asyncio.run(execute(env=ENV, measure=measure, transport=wire.transport(), box=NARROW))
    assert record["measured"] == []  # the pose at 75 degrees was refused, not measured
    assert record["counters"]["invalid_proposals"] == 1
    assert all(s.angle_deg <= 60 for s in measure.calls)  # only the baseline measured


def test_property_a_run_with_a_completed_evaluation_ends_with_a_labelled_analysis():
    model_words = "Let me do one final confirmation"
    wire = Wire(
        [tool_call_response("evaluate_scenarios", ADVERSE)]
        + [text_response(model_words) for _ in range(3)]
    )
    record = record_for(wire)
    assert record["status"] == "budget_exhausted"
    assert record["analysis"] is None
    assert record["analysis_source"] == "harness"
    summary = record["harness_summary"]
    completed = [row for row in record["measured"] if row["gap_mm"] is not None]
    poses = {(row["angle_deg"], row["offset_mm"]) for row in completed}
    smallest = min(completed, key=lambda row: (row["gap_mm"], row["result_id"]))
    assert summary["poses_measured"] == len(poses) == 1
    assert summary["smallest_gap"] == {
        key: smallest[key] for key in ("result_id", "angle_deg", "offset_mm", "gap_mm")
    }
    assert summary["violated_result_ids"] == sorted(
        row["result_id"] for row in completed if row["verdict"] == "violated"
    )
    assert summary["parameter_box"] == record["parameter_box"]
    assert model_words not in json.dumps(summary)
    answered = record_for(
        Wire(
            [
                tool_call_response("evaluate_scenarios", ADVERSE),
                tool_call_response("FailureAnalysis", ANALYSIS),
            ]
        )
    )
    assert answered["analysis_source"] == "model"
    assert answered["harness_summary"] is None
    unmeasured = record_for(Wire([text_response("nothing was measured")]))
    assert unmeasured["analysis_source"] is None
    assert unmeasured["harness_summary"] is None


# --- issue 27 property: a record holds no credential and no non-finite number -------------------

_CREDENTIAL = st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789", min_size=8, max_size=24).map(
    lambda suffix: f"gsk_{suffix}"
)
_JSON_LEAF = st.one_of(
    st.none(),
    st.booleans(),
    st.integers(min_value=-(10**6), max_value=10**6),
    st.floats(allow_nan=False, allow_infinity=False),
    st.floats(allow_nan=True, allow_infinity=True).filter(lambda value: not math.isfinite(value)),
    st.text(max_size=20),
)
_JSON_VALUE = st.recursive(
    _JSON_LEAF,
    lambda children: st.one_of(
        st.lists(children, max_size=4),
        st.dictionaries(st.text(max_size=10), children, max_size=4),
    ),
    max_leaves=8,
)


def _assert_finite(value):
    if isinstance(value, float):
        assert math.isfinite(value)
    elif isinstance(value, dict):
        for key, item in value.items():
            _assert_finite(key)
            _assert_finite(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _assert_finite(item)


@settings(max_examples=50, deadline=None)
@given(secret=_CREDENTIAL, payload=_JSON_VALUE)
def test_property_a_recorded_run_contains_no_credential_and_no_non_finite_number(secret, payload):
    analysis = FailureAnalysis(
        summary=f"The key {secret} must not be recorded.",
        evidence_ids=[],
        suggested_next_action="stop",
    )
    run = AnalysisRun(
        status="completed",
        analysis=analysis,
        outcome="inconclusive",
        evidence_ids=(),
        stop_reason="tool_use",
        usage={"inputTokens": 1, "outputTokens": 1, "totalTokens": 2},
        budget={},
        counters={"requested_evaluations": 0, "native_cad_calls": 0},
        trace=({"role": "user", "content": [{"kind": "text", "text": f"{secret} in trace"}]},),
    )
    measured = [
        {
            "result_id": "res-0000000000000000",
            "angle_deg": 0.0,
            "offset_mm": 0.0,
            "verdict": "indeterminate",
            "gap_mm": float("nan"),
            "payload": payload,
            secret: f"key {secret}",
        }
    ]
    record = run_record(
        run,
        settings=None,
        measured=measured,
        baseline={"error": "RuntimeError"},
        started_at="2026-12-02T00:00:00Z",
        elapsed_s=0.001,
        secrets=[secret],
    )
    text = json.dumps(record, allow_nan=False)
    assert secret not in text
    _assert_finite(record)


# --- issue 31: a measured run ends with a labelled analysis -----------------------------------


def test_a_run_that_never_answers_gets_a_harness_summary_from_the_stored_results():
    wire = Wire(
        [tool_call_response("evaluate_scenarios", ADVERSE)]
        + [text_response("Let me do one final confirmation") for _ in range(3)]
    )
    record = record_for(wire)
    assert record["status"] == "budget_exhausted"
    assert record["analysis"] is None
    assert record["analysis_source"] == "harness"
    completed = [row for row in record["measured"] if row["gap_mm"] is not None]
    smallest = min(completed, key=lambda row: (row["gap_mm"], row["result_id"]))
    assert record["harness_summary"] == {
        "poses_measured": len({(row["angle_deg"], row["offset_mm"]) for row in completed}),
        "smallest_gap": {
            key: smallest[key] for key in ("result_id", "angle_deg", "offset_mm", "gap_mm")
        },
        "violated_result_ids": sorted(
            row["result_id"] for row in completed if row["verdict"] == "violated"
        ),
        "parameter_box": record["parameter_box"],
    }


def test_an_answer_on_the_last_request_is_labelled_model_and_has_no_harness_summary():
    wire = Wire(
        [
            tool_call_response("evaluate_scenarios", ADVERSE),
            text_response("thinking"),
            text_response("still thinking"),
            tool_call_response("FailureAnalysis", ANALYSIS),
        ]
    )
    record = record_for(wire)
    assert record["status"] == "completed"
    assert record["budget"]["model_requests"]["used"] == 4
    assert record["analysis_source"] == "model"
    assert record["harness_summary"] is None


def test_no_completed_evaluation_means_no_summary_and_an_unchanged_status():
    record = record_for(Wire([text_response("nothing was measured") for _ in range(4)]))
    assert record["status"] == "no_structured_output"
    assert record["analysis_source"] is None
    assert record["harness_summary"] is None


def test_the_harness_summary_cites_only_completed_queries():
    run = AnalysisRun(
        status="budget_exhausted",
        analysis=None,
        outcome="failure_found",
        evidence_ids=(ADVERSE_ID,),
        stop_reason="limit_turns",
        usage={"inputTokens": 1, "outputTokens": 1, "totalTokens": 2},
        budget={"model_requests": {"used": 4, "limit": 4}},
        counters={"requested_evaluations": 2, "native_cad_calls": 2},
        error_code="limit_turns",
    )
    measured = [
        {
            "result_id": "res-0000000000000000",
            "angle_deg": 10.0,
            "offset_mm": 0.0,
            "verdict": "indeterminate",
            "gap_mm": None,
        },
        {
            "result_id": ADVERSE_ID,
            "angle_deg": 45.0,
            "offset_mm": -1.2,
            "verdict": "violated",
            "gap_mm": 0.8,
        },
    ]
    record = run_record(
        run,
        settings=None,
        measured=measured,
        baseline={"error": "RuntimeError"},
        started_at="2026-12-02T00:00:00Z",
        elapsed_s=0.001,
    )
    assert record["analysis_source"] == "harness"
    summary = record["harness_summary"]
    assert summary["poses_measured"] == 1
    assert summary["smallest_gap"] == {
        "result_id": ADVERSE_ID,
        "angle_deg": 45.0,
        "offset_mm": -1.2,
        "gap_mm": 0.8,
    }
    assert summary["violated_result_ids"] == [ADVERSE_ID]


def test_the_harness_summary_counts_a_repeated_pose_once():
    run = AnalysisRun(
        status="budget_exhausted",
        analysis=None,
        outcome="failure_found",
        evidence_ids=(ADVERSE_ID,),
        stop_reason="limit_turns",
        usage={"inputTokens": 1, "outputTokens": 1, "totalTokens": 2},
        budget={"model_requests": {"used": 4, "limit": 4}},
        counters={"requested_evaluations": 2, "native_cad_calls": 2},
        error_code="limit_turns",
    )
    measured = [
        {
            "result_id": ADVERSE_ID,
            "angle_deg": 45.0,
            "offset_mm": -1.2,
            "verdict": "violated",
            "gap_mm": 0.8,
        },
        {
            "result_id": "res-1111111111111111",
            "angle_deg": 45.0,
            "offset_mm": -1.2,
            "verdict": "violated",
            "gap_mm": 0.8,
        },
    ]
    record = run_record(
        run,
        settings=None,
        measured=measured,
        baseline={"error": "RuntimeError"},
        started_at="2026-12-02T00:00:00Z",
        elapsed_s=0.001,
    )
    summary = record["harness_summary"]
    assert summary["poses_measured"] == 1
    assert summary["violated_result_ids"] == sorted([ADVERSE_ID, "res-1111111111111111"])


def test_a_provider_error_keeps_its_http_status_code_and_message_in_the_record():
    failing = httpx2.Response(
        400,
        json={"error": {"message": "Failed to call a function.", "code": "tool_use_failed"}},
    )
    record = record_for(Wire([tool_call_response("evaluate_scenarios", ADVERSE), failing]))
    assert record["status"] == "provider_error"
    assert record["detail"] is not None
    assert "http_400" in record["detail"] and "tool_use_failed" in record["detail"]
    assert "Failed to call a function." in record["detail"]
    assert KEY not in json.dumps(record, allow_nan=False)


def test_a_completed_run_records_no_detail():
    record = record_for(completed_wire())
    assert record["status"] == "completed" and record["detail"] is None
