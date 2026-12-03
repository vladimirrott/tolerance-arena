# SPDX-License-Identifier: EUPL-1.2
"""One failure-analyst run end to end (issue 4, spec 8.2, 8.5, 8.6 and 8.7).

The outcome of a run is always derived from the verifier's stored verdicts. Whatever the model says,
whatever goes wrong, the run returns a typed status and keeps the evidence the verifier produced.
Needs the optional agent runtime.
"""

from __future__ import annotations

import asyncio
import copy
import json
import re
import threading
import time

import httpx2
import pytest
from agent_helpers import OracleMeasure
from scripted import ScriptedModel, refused, say, tool_call
from strands.models.model import Model
from strands.types.exceptions import StructuredOutputException
from wire import Wire, text_response, tool_call_response

from tolerance_arena.agents.analyst import (
    _BLOCKED,
    _SDK_CAPS,
    SDK_LIMITS,
    AnalysisRun,
    _failed,
    _trace,
    _trace_block,
    analyse_with_groq,
    load_prompt,
    rate_limit_metadata,
    run_failure_analysis,
)
from tolerance_arena.agents.budget import Budget, BudgetLimits
from tolerance_arena.agents.gateway import Gateway, ParameterBox, result_id
from tolerance_arena.agents.schemas import FailureAnalysis
from tolerance_arena.verify import Scenario

pytestmark = pytest.mark.agents

ADVERSE = {"scenarios": [{"angle_deg": 45, "offset_mm": -1.2}]}
ADVERSE_ID = result_id(Scenario(angle_deg=45, offset_mm=-1.2))
GOOD = {
    "summary": "At 45 degrees with the obstacle 1.2 mm inward the measured gap is 0.8 mm.",
    "evidence_ids": [ADVERSE_ID],
    "suggested_next_action": "inspect_finding",
}


def setup(limits=None, measure=None):
    budget = Budget(limits)
    return Gateway(budget=budget, measure=measure or OracleMeasure()), budget


def analyse(model, gateway=None, budget=None, **kwargs):
    if gateway is None:
        gateway, budget = setup()
    return asyncio.run(
        run_failure_analysis(model=model, gateway=gateway, budget=gateway.budget, **kwargs)
    )


def test_a_completed_run_returns_a_typed_analysis_and_a_derived_outcome():
    model = ScriptedModel(
        [tool_call("evaluate_scenarios", ADVERSE), tool_call("FailureAnalysis", GOOD)]
    )
    run = analyse(model)
    assert isinstance(run, AnalysisRun) and run.status == "completed"
    assert isinstance(run.analysis, FailureAnalysis) and run.analysis.evidence_ids == (ADVERSE_ID,)
    assert run.outcome == "failure_found"  # from the stored verdict, not from the model's words
    assert run.evidence_ids == (ADVERSE_ID,)
    assert run.stop_reason == "tool_use"  # the structured-output tool call ends the loop
    assert run.error_code is None
    assert run.usage["totalTokens"] > 0
    assert run.budget["agent_invocations"] == {"used": 1, "limit": 1}


def test_the_run_keeps_a_trace_of_what_was_said_and_called():
    model = ScriptedModel(
        [tool_call("evaluate_scenarios", ADVERSE), tool_call("FailureAnalysis", GOOD)]
    )
    run = analyse(model)
    kinds = [(m["role"], [b["kind"] for b in m["content"]]) for m in run.trace]
    assert kinds[0] == ("user", ["text"])
    assert ("assistant", ["tool_use"]) in kinds and ("user", ["tool_result"]) in kinds
    call = next(b for m in run.trace for b in m["content"] if b["kind"] == "tool_use")
    assert call["name"] == "evaluate_scenarios" and call["input"] == ADVERSE
    result = next(b for m in run.trace for b in m["content"] if b["kind"] == "tool_result")
    assert result["status"] == "success" and ADVERSE_ID in result["text"]


def test_the_trace_never_carries_reasoning_text():
    reasoning = [
        {"messageStart": {"role": "assistant"}},
        {"contentBlockStart": {"start": {}}},
        {"contentBlockDelta": {"delta": {"reasoningContent": {"text": "SECRET-THOUGHTS"}}}},
        {"contentBlockStop": {}},
        {
            "contentBlockStart": {
                "start": {"toolUse": {"toolUseId": "c1", "name": "FailureAnalysis"}}
            }
        },
        {
            "contentBlockDelta": {
                "delta": {"toolUse": {"input": json.dumps({**GOOD, "evidence_ids": []})}}
            }
        },
        {"contentBlockStop": {}},
        {"messageStop": {"stopReason": "tool_use"}},
        {
            "metadata": {
                "usage": {"inputTokens": 1, "outputTokens": 1, "totalTokens": 2},
                "metrics": {"latencyMs": 1},
            }
        },
    ]
    run = analyse(ScriptedModel([reasoning]))
    assert "SECRET-THOUGHTS" not in repr(run.trace)


def test_the_model_sees_the_domain_prompt_and_nothing_planted():
    model = ScriptedModel([tool_call("FailureAnalysis", {**GOOD, "evidence_ids": []}), say("ok")])
    analyse(model)
    prompt = model.requests[0]["system_prompt"]
    assert "failure analyst" in prompt and "result id" in prompt and "1.5 mm" in prompt
    assert "45" not in prompt and "-1.2" not in prompt  # no planted answer in the instructions


def test_a_cited_id_that_no_verifier_result_carries_withholds_the_analysis():
    invented = {**GOOD, "evidence_ids": ["res-0000000000000000"]}
    model = ScriptedModel(
        [
            tool_call("evaluate_scenarios", ADVERSE),
            tool_call("FailureAnalysis", invented),
            say("ok"),
        ]
    )
    run = analyse(model)
    assert run.status == "unsupported_claim" and run.error_code == "unknown_evidence_id"
    assert run.analysis is None
    assert run.outcome == "failure_found" and run.evidence_ids == (ADVERSE_ID,)  # evidence kept


def test_a_claim_the_evidence_cannot_back_withholds_the_analysis():
    boastful = {**GOOD, "summary": "This is the optimal design and it is certified."}
    model = ScriptedModel(
        [
            tool_call("evaluate_scenarios", ADVERSE),
            tool_call("FailureAnalysis", boastful),
            say("ok"),
        ]
    )
    run = analyse(model)
    assert run.status == "unsupported_claim" and run.error_code == "unsupported_claim"
    assert run.analysis is None and run.outcome == "failure_found"


def test_an_answer_that_never_becomes_structured_is_its_own_status():
    model = ScriptedModel(
        [say("I think it fails."), say("It fails at 45."), say("Really."), say("x")]
    )
    run = analyse(model)
    assert run.status == "no_structured_output" and run.analysis is None
    assert run.outcome == "inconclusive"  # nothing was measured: never a pass


def test_a_run_that_measured_nothing_never_reports_a_clean_outcome():
    model = ScriptedModel([tool_call("FailureAnalysis", {**GOOD, "evidence_ids": []}), say("ok")])
    run = analyse(model)
    assert run.outcome == "inconclusive"


def test_a_second_invocation_on_the_same_budget_is_denied_without_a_model_call():
    gateway, budget = setup()
    first = ScriptedModel([tool_call("FailureAnalysis", {**GOOD, "evidence_ids": []}), say("ok")])
    analyse(first, gateway, budget)
    second = ScriptedModel([say("never asked")])
    run = analyse(second, gateway, budget)
    assert run.status == "budget_exhausted" and run.error_code == "agent_invocations"
    assert second.requests == []


def test_cancellation_during_a_tool_stops_the_run_and_keeps_the_evidence():
    cancel = threading.Event()
    oracle = OracleMeasure()

    def measure_then_cancel(scenario):
        cancel.set()  # the controller's Stop arrives while the verifier is working
        return oracle(scenario)

    gateway, _ = setup(measure=measure_then_cancel)
    model = ScriptedModel([tool_call("evaluate_scenarios", ADVERSE), say("never reached")])
    run = analyse(model, gateway, cancel_signal=cancel)
    assert run.status == "cancelled" and run.stop_reason == "cancelled"
    assert run.analysis is None and run.evidence_ids == (ADVERSE_ID,)
    assert len(model.requests) == 1


def test_a_signal_already_set_means_no_model_request():
    cancel = threading.Event()
    cancel.set()
    model = ScriptedModel([say("never asked")])
    gateway, budget = setup()
    run = analyse(model, gateway, cancel_signal=cancel)
    assert run.status == "cancelled" and model.requests == []
    # refused before the run began: no invocation spent, no agent built
    assert run.admitted_tools == () and budget.snapshot()["agent_invocations"]["used"] == 0
    again = analyse(
        ScriptedModel([tool_call("FailureAnalysis", {**GOOD, "evidence_ids": []})]), gateway
    )
    assert again.status != "budget_exhausted"


def test_a_structured_output_failure_anywhere_in_the_cause_chain_has_its_own_status():
    # The SDK swallows this exception while a structured_output_attempts limit applies, and the
    # analyst always sets one, so the classifier is tested on the exception chain directly.
    gateway, _ = setup()
    inner = StructuredOutputException("no structured output")
    for exc in (inner, RuntimeError("loop failed")):
        if exc is not inner:
            exc.__cause__ = inner
        run = _failed(gateway, exc, ())
        assert run.status == "no_structured_output"
        assert run.error_code == "StructuredOutputException" and run.analysis is None
    plain = _failed(gateway, RuntimeError("boom"), ())
    assert plain.status == "provider_error" and plain.error_code == "RuntimeError"


class SlowModel(Model):
    """Never answers within the deadline."""

    def update_config(self, **kwargs):
        return None

    def get_config(self):
        return {"model_id": "slow"}

    async def structured_output(self, *args, **kwargs):
        raise NotImplementedError
        yield

    async def stream(self, *args, **kwargs):
        await asyncio.sleep(30)
        yield {}


def test_the_phase_deadline_stops_a_model_that_does_not_answer():
    gateway, _ = setup(BudgetLimits(active_seconds=0.4))
    started = time.monotonic()
    run = analyse(SlowModel(), gateway)
    assert time.monotonic() - started < 5
    assert run.status == "budget_exhausted" and run.error_code == "active_seconds"


def test_a_raised_provider_error_is_a_status_without_the_message_text():
    from strands.types.exceptions import ModelThrottledException

    model = ScriptedModel([ModelThrottledException("Bearer gsk-leaky-token was throttled")])
    run = analyse(model)
    assert run.status == "provider_error" and run.error_code == "ModelThrottledException"
    assert "gsk-leaky-token" not in repr(run)


def test_a_request_the_controller_refused_is_a_denial_not_a_provider_error():
    from tolerance_arena.agents.provider import AdmissionDenied

    model = ScriptedModel([AdmissionDenied("unsupported_parameter", "Groq refuses n=2")])
    run = analyse(model)
    assert run.status == "request_denied" and run.error_code == "unsupported_parameter"


def test_a_filtered_answer_is_blocked_output():
    model = ScriptedModel([refused("content_filtered")])
    run = analyse(model)
    assert run.status == "blocked_output" and run.error_code == "content_filtered"
    assert run.analysis is None and run.outcome == "inconclusive"


# --- against the fake wire ---------------------------------------------------------------------

ENV = {"GROQ_API_KEY": "gsk-wire-SECRET", "TOLERANCE_ARENA_MODEL_ID": "qwen/qwen3.8-27b"}


def analyse_on_wire(wire, env=ENV):
    gateway, budget = setup()
    run = asyncio.run(
        analyse_with_groq(env=env, gateway=gateway, budget=budget, transport=wire.transport())
    )
    return run, gateway


def test_missing_credentials_turn_the_ai_action_off_before_any_request():
    wire = Wire([])
    run, _ = analyse_on_wire(wire, env={})
    assert run.status == "missing_credentials" and "GROQ_API_KEY" in run.detail
    assert wire.requests == [] and run.outcome == "inconclusive"


def test_a_full_run_over_the_wire_counts_real_sends_and_keeps_the_key_out():
    wire = Wire(
        [
            tool_call_response("evaluate_scenarios", ADVERSE),
            tool_call_response("FailureAnalysis", GOOD),
        ]
    )
    run, _ = analyse_on_wire(wire)
    assert run.status == "completed" and run.outcome == "failure_found"
    assert len(wire.requests) == 2 == run.budget["model_requests"]["used"]
    assert "gsk-wire-SECRET" not in repr(run)


def test_a_model_that_keeps_calling_tools_hits_the_sdk_turn_cap_after_four_requests():
    wire = Wire([tool_call_response("evaluate_scenarios", {}, f"call_{i}") for i in range(6)])
    run, _ = analyse_on_wire(wire)
    assert len(wire.requests) == 4
    assert run.status == "budget_exhausted" and run.error_code == "limit_turns"


def test_the_admission_cap_denies_a_request_the_sdk_would_still_send():
    wire = Wire([tool_call_response("evaluate_scenarios", {}, f"call_{i}") for i in range(6)])
    gateway, budget = setup(BudgetLimits(model_requests=2))
    run = asyncio.run(
        analyse_with_groq(env=ENV, gateway=gateway, budget=budget, transport=wire.transport())
    )
    assert len(wire.requests) == 2  # the third was refused before it reached the transport
    assert run.status == "budget_exhausted" and run.error_code == "model_requests_exhausted"
    assert run.budget["model_requests"] == {"used": 2, "limit": 2}


def test_an_http_failure_is_a_provider_error_after_one_request():
    wire = Wire([httpx2.Response(500, json={"error": {"message": "boom"}}), text_response("late")])
    run, _ = analyse_on_wire(wire)
    assert len(wire.requests) == 1
    assert run.status == "provider_error" and run.error_code == "InternalServerError"


@pytest.mark.parametrize("status", [400, 401, 403, 404, 422, 500, 502, 503])
def test_every_other_http_failure_keeps_its_provider_error_status(status):
    wire = Wire([httpx2.Response(status, json={"error": {"message": "x"}}), text_response("late")])
    run, _ = analyse_on_wire(wire)
    assert run.status == "provider_error" and run.rate_limit == {}
    assert len(wire.requests) == 1


def test_an_unlisted_model_turns_the_ai_action_off_before_any_request():
    wire = Wire([])
    env = {"GROQ_API_KEY": "gsk-wire-SECRET", "TOLERANCE_ARENA_MODEL_ID": "gpt-4o-UNLISTED"}
    run, _ = analyse_on_wire(wire, env=env)
    assert run.status == "missing_credentials" and run.error_code == "invalid_credentials"
    assert "TOLERANCE_ARENA_MODEL_ID" in run.detail and "gpt-4o-UNLISTED" not in repr(run)
    assert wire.requests == []


# --- HTTP 429 is its own typed status (spec 8.8) -------------------------------------------------

LIMIT_HEADERS = {
    "retry-after": "7",
    "x-ratelimit-reset-requests": "2m59.56s",
    "x-ratelimit-reset-tokens": "7.66s",
}


def limited(**headers):
    body = {
        "error": {"message": "Rate limit reached", "type": "tokens", "code": "rate_limit_exceeded"}
    }
    return httpx2.Response(429, headers=headers, json=body)


def test_a_429_is_provider_rate_limited_with_the_retry_and_reset_metadata_only():
    headers = {**LIMIT_HEADERS, "x-ratelimit-remaining-tokens": "0", "x-request-id": "req_01"}
    wire = Wire([limited(**headers), text_response("late")])
    run, _ = analyse_on_wire(wire)
    assert run.status == "provider_rate_limited" and run.error_code == "http_429"
    assert run.rate_limit == LIMIT_HEADERS  # remaining counts and ids are not retained
    assert run.analysis is None and run.admitted_tools


def test_a_429_is_sent_once_counted_once_and_never_retried_or_moved_to_the_small_model():
    wire = Wire([limited(**LIMIT_HEADERS), text_response("late")])
    run, _ = analyse_on_wire(wire)
    assert len(wire.requests) == 1 and run.budget["model_requests"]["used"] == 1
    assert {body["model"] for body in wire.bodies()} == {"qwen/qwen3.8-27b"}


def test_a_429_without_headers_is_still_provider_rate_limited():
    run, _ = analyse_on_wire(Wire([limited()]))
    assert run.status == "provider_rate_limited" and run.rate_limit == {}


def test_a_429_after_a_measurement_keeps_the_counterexample_and_the_evidence():
    wire = Wire([tool_call_response("evaluate_scenarios", ADVERSE), limited(**LIMIT_HEADERS)])
    run, gateway = analyse_on_wire(wire)
    assert run.status == "provider_rate_limited"
    assert run.outcome == "failure_found" and run.evidence_ids == (ADVERSE_ID,)
    assert [m["result_id"] for m in gateway.measured()] == [ADVERSE_ID]
    assert len(wire.requests) == 2 and run.budget["model_requests"]["used"] == 2
    assert run.rate_limit == LIMIT_HEADERS


def test_a_message_that_only_looks_like_throttling_is_not_a_429():
    body = {"error": {"message": "rate limit rate_limit_exceeded too many requests"}}
    wire = Wire([httpx2.Response(500, json=body), text_response("late")])
    run, _ = analyse_on_wire(wire)
    assert run.status == "provider_error" and run.rate_limit == {}


@pytest.mark.parametrize(
    "value", ["7", "2m59.56s", "7.66s", "250ms", "1h2m3s", "Wed, 21 Oct 2026 07:28:00 GMT"]
)
def test_a_timing_value_is_kept(value):
    assert rate_limit_metadata({"retry-after": value}) == {"retry-after": value}


@pytest.mark.parametrize(
    "value",
    [
        "gsk-wire-SECRET",
        "Bearer abc",
        "7; rm -rf",
        "x" * 300,
        "9" * 300,
        "",
        " ",
        "7\x01",
        "<b>7</b>",
        "-7",
        "7 8",
    ],
)
def test_a_value_that_is_not_a_timing_is_dropped_not_cut_down(value):
    assert rate_limit_metadata({"retry-after": value}) == {}


def test_only_retry_after_and_reset_headers_are_kept_and_names_are_lowercase():
    headers = {
        "Retry-After": "3",
        "X-RateLimit-Reset-Requests": "1s",
        "x-ratelimit-reset-": "1s",
        "x-ratelimit-reset-tokens-extra-long-name": "1s",
        "x-ratelimit-limit-requests": "30",
        "authorization": "7",
        "set-cookie": "7",
    }
    assert rate_limit_metadata(headers) == {"retry-after": "3", "x-ratelimit-reset-requests": "1s"}


def test_the_metadata_is_bounded_in_count():
    headers = {f"x-ratelimit-reset-{name}": "1s" for name in "abcdefghijkl"}
    assert len(rate_limit_metadata(headers)) <= 4


def test_a_run_that_was_not_rate_limited_cannot_carry_rate_limit_metadata():
    gateway, _ = setup()
    with pytest.raises(ValueError, match="rate"):
        AnalysisRun(
            status="provider_error",
            analysis=None,
            outcome="inconclusive",
            evidence_ids=(),
            stop_reason=None,
            usage=None,
            budget=gateway.budget.snapshot(),
            counters=gateway.budget.counters(),
            error_code="X",
            rate_limit={"retry-after": "1"},
        )


def test_a_rate_limited_run_needs_an_error_code_like_every_other_failure():
    gateway, _ = setup()
    with pytest.raises(ValueError, match="error code"):
        AnalysisRun(
            status="provider_rate_limited",
            analysis=None,
            outcome="inconclusive",
            evidence_ids=(),
            stop_reason=None,
            usage=None,
            budget=gateway.budget.snapshot(),
            counters=gateway.budget.counters(),
            error_code=None,
        )


# --- the deadline separates the budget from a model's own timeout ------------------------------


def test_a_timeout_raised_inside_the_model_is_a_provider_error_not_a_spent_budget():
    run = analyse(ScriptedModel([TimeoutError("read timed out")]))
    assert run.status == "provider_error"
    assert run.error_code != "active_seconds"
    assert "read timed out" not in repr(run)


class DelayedModel(ScriptedModel):
    """A scripted model whose every turn takes ``delay`` seconds."""

    def __init__(self, turns, delay):
        super().__init__(turns)
        self.delay = delay

    async def stream(self, *args, **kwargs):
        await asyncio.sleep(self.delay)
        async for event in super().stream(*args, **kwargs):
            yield event


def test_two_slow_turns_stop_at_the_allowance_not_after_both():
    gateway, _ = setup(BudgetLimits(active_seconds=0.5))
    model = DelayedModel(
        [tool_call("evaluate_scenarios", ADVERSE), tool_call("FailureAnalysis", {**GOOD})],
        delay=0.3,
    )
    started = time.monotonic()
    run = analyse(model, gateway)
    assert time.monotonic() - started < 0.8
    assert run.status == "budget_exhausted" and run.error_code == "active_seconds"


class FakeClock:
    now = 1000.0

    def __call__(self):
        return self.now


def test_the_deadline_counts_the_time_the_phase_already_used():
    clock = FakeClock()
    budget = Budget(BudgetLimits(active_seconds=0.5), clock=clock)
    gateway = Gateway(budget=budget, measure=OracleMeasure())
    clock.now += 0.4  # 0.1 s of the allowance is left when the analyst starts
    model = DelayedModel([tool_call("FailureAnalysis", {**GOOD, "evidence_ids": []})], delay=0.3)
    started = time.monotonic()
    run = analyse(model, gateway)
    assert time.monotonic() - started < 0.25
    assert run.status == "budget_exhausted" and run.error_code == "active_seconds"


# --- exactly one typed status -------------------------------------------------------------------


def test_a_failure_to_build_the_agent_is_a_provider_error_after_the_invocation_was_spent(
    monkeypatch,
):
    def broken(**_kwargs):
        raise RuntimeError("secret build detail")

    monkeypatch.setattr("tolerance_arena.agents.analyst.build_role_agent", broken)
    gateway, budget = setup()
    run = analyse(ScriptedModel([say("never asked")]), gateway)
    assert run.status == "provider_error" and run.error_code == "agent_build_failed"
    assert run.detail == "RuntimeError" and "secret" not in repr(run)
    assert budget.snapshot()["agent_invocations"]["used"] == 1
    assert run.analysis is None and run.admitted_tools == ()


def test_a_missing_prompt_is_a_provider_error_not_an_exception(monkeypatch):
    def missing(*_args, **_kwargs):
        raise FileNotFoundError("prompts/failure_analyst.md")

    monkeypatch.setattr("tolerance_arena.agents.analyst.load_prompt", missing)
    run = analyse(ScriptedModel([say("never asked")]))
    assert run.status == "provider_error" and run.error_code == "agent_build_failed"


def test_a_cancelled_inner_task_is_the_cancelled_status():
    cancel = threading.Event()
    run = analyse(ScriptedModel([asyncio.CancelledError()]), cancel_signal=cancel)
    assert run.status == "cancelled" and run.stop_reason == "cancelled"
    assert run.error_code == "cancelled" and cancel.is_set()


def test_cancelling_the_surrounding_task_sets_the_signal_and_propagates():
    cancel = threading.Event()
    gateway, _ = setup()

    async def go():
        task = asyncio.ensure_future(
            run_failure_analysis(
                model=SlowModel(), gateway=gateway, budget=gateway.budget, cancel_signal=cancel
            )
        )
        await asyncio.sleep(0.2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(go())
    assert cancel.is_set()


def test_a_malformed_message_cannot_hide_the_error_that_ended_the_run(monkeypatch):
    from strands.types.exceptions import ModelThrottledException

    def malformed(_messages):
        raise KeyError("role")

    monkeypatch.setattr("tolerance_arena.agents.analyst._trace", malformed)
    run = analyse(ScriptedModel([ModelThrottledException("slow down")]))
    assert run.status == "provider_error" and run.error_code == "ModelThrottledException"
    assert run.trace == () and "trace_unavailable" in run.detail


def test_the_trace_helper_keeps_known_blocks_drops_reasoning_and_does_not_swallow_a_bad_message():
    assert _trace_block({"text": "hi"}) == {"kind": "text", "text": "hi"}
    assert _trace_block({"reasoningContent": {"text": "x"}}) is None
    assert _trace_block({"toolUse": {"name": "n", "input": {"a": 1}}}) == {
        "kind": "tool_use",
        "name": "n",
        "input": {"a": 1},
    }
    result = {"toolResult": {"status": "success", "content": [{"text": "a"}, {"json": {}}]}}
    assert _trace_block(result) == {"kind": "tool_result", "status": "success", "text": "a"}
    assert _trace([{"role": "user", "content": [{"text": "q"}, {"image": {}}]}]) == (
        {"role": "user", "content": [{"kind": "text", "text": "q"}]},
    )
    with pytest.raises(KeyError):
        _trace([{"content": []}])
    with pytest.raises(KeyError):
        _trace([{"role": "user"}])


# --- the budget is the gateway's budget ---------------------------------------------------------


def test_a_budget_that_is_not_the_gateways_is_refused():
    gateway, _ = setup()
    other = Budget()
    with pytest.raises(ValueError, match="gateway"):
        asyncio.run(run_failure_analysis(model=ScriptedModel([]), gateway=gateway, budget=other))
    with pytest.raises(ValueError, match="gateway"):
        asyncio.run(analyse_with_groq(env=ENV, gateway=gateway, budget=other))
    assert other.snapshot()["agent_invocations"]["used"] == 0
    assert gateway.budget.snapshot()["agent_invocations"]["used"] == 0


# --- the run object states its own invariants ---------------------------------------------------

ZERO = {"inputTokens": 0, "outputTokens": 0, "totalTokens": 0}
FULL = {"inputTokens": 1, "outputTokens": 1, "totalTokens": 2}
ANALYSIS_OBJECT = FailureAnalysis(
    summary="The gap is 0.8 mm.", evidence_ids=[ADVERSE_ID], suggested_next_action="inspect_finding"
)


def make_run(**over):
    fields = {
        "status": "provider_error",
        "analysis": None,
        "outcome": "inconclusive",
        "evidence_ids": (),
        "stop_reason": None,
        "usage": ZERO,
        "budget": {"model_requests": {"used": 0, "limit": 4}},
        "counters": {"requested_evaluations": 0},
        "error_code": "RuntimeError",
    }
    return AnalysisRun(**{**fields, **over})


@pytest.mark.parametrize(
    "over",
    [
        {"status": "finished"},
        {"status": "completed", "error_code": None, "analysis": None},
        {"analysis": ANALYSIS_OBJECT, "evidence_ids": (ADVERSE_ID,)},  # not completed, has analysis
        {"status": "completed", "analysis": ANALYSIS_OBJECT, "evidence_ids": (ADVERSE_ID,)},
        {"error_code": None},
        {"outcome": "no_failure_found", "evidence_ids": ()},
        {
            "status": "completed",
            "error_code": None,
            "analysis": ANALYSIS_OBJECT,
            "evidence_ids": (),
            "outcome": "failure_found",
        },
        {
            "status": "completed",
            "error_code": None,
            "analysis": ANALYSIS_OBJECT,
            "evidence_ids": (ADVERSE_ID,),
            "usage": None,
        },
    ],
    ids=[
        "unknown-status",
        "completed-without-analysis",
        "analysis-without-completed",
        "completed-with-error-code",
        "failure-without-error-code",
        "clean-outcome-without-evidence",
        "analysis-cites-unmeasured-id",
        "completed-with-unknown-usage",
    ],
)
def test_an_inconsistent_run_cannot_be_built(over):
    with pytest.raises(ValueError):
        make_run(**over)


def test_a_consistent_completed_run_can_be_built():
    run = make_run(
        status="completed",
        error_code=None,
        analysis=ANALYSIS_OBJECT,
        evidence_ids=(ADVERSE_ID,),
        outcome="failure_found",
        usage=FULL,
    )
    assert run.status == "completed"


def test_the_numbers_a_run_carries_are_read_only_copies():
    source = {"model_requests": {"used": 1, "limit": 4}}
    usage = dict(FULL)
    run = make_run(budget=source, usage=usage, counters={"cache_hits": 0})
    source["model_requests"]["used"] = 99
    usage["totalTokens"] = 99
    assert run.budget["model_requests"]["used"] == 1 and run.usage["totalTokens"] == 2
    for mapping in (run.budget, run.budget["model_requests"], run.usage, run.counters):
        with pytest.raises(TypeError):
            mapping["used"] = 0


# --- usage is unknown when the model was asked and reported nothing ----------------------------


def test_no_model_request_means_a_known_zero_usage():
    run, _ = analyse_on_wire(Wire([]), env={})
    assert run.status == "missing_credentials" and run.usage == ZERO
    cancelled = threading.Event()
    cancelled.set()
    early = analyse(ScriptedModel([say("never asked")]), cancel_signal=cancelled)
    assert early.status == "cancelled" and early.usage == ZERO
    gateway, budget = setup()
    budget.begin_invocation()
    spent = analyse(ScriptedModel([say("never asked")]), gateway)
    assert spent.status == "budget_exhausted" and spent.usage == ZERO


def test_a_request_that_failed_without_usage_leaves_usage_unknown():
    wire = Wire([httpx2.Response(500, json={"error": {"message": "boom"}})])
    run, _ = analyse_on_wire(wire)
    assert run.budget["model_requests"]["used"] == 1
    assert run.status == "provider_error" and run.usage is None


def test_an_answer_that_reported_no_usage_is_not_completed():
    empty = {**GOOD, "evidence_ids": [], "suggested_next_action": "stop"}
    answer = tool_call_response("FailureAnalysis", empty)
    wire = Wire([{key: value for key, value in answer.items() if key != "usage"}])
    run, _ = analyse_on_wire(wire)
    assert run.usage is None
    assert run.status == "provider_error" and run.error_code == "usage_not_reported"
    assert run.analysis is None


def test_reported_usage_is_kept_as_reported():
    wire = Wire(
        [
            tool_call_response("evaluate_scenarios", ADVERSE),
            tool_call_response("FailureAnalysis", GOOD),
        ]
    )
    run, _ = analyse_on_wire(wire)
    assert run.status == "completed" and run.usage["totalTokens"] == 30


# --- every budget path is the same status -------------------------------------------------------


def test_a_budget_error_raised_directly_is_a_spent_budget():
    from tolerance_arena.agents.budget import BudgetExhausted

    gateway, _ = setup()
    wrapped = RuntimeError("loop failed")
    wrapped.__cause__ = BudgetExhausted("tool_dispatches")
    run = _failed(gateway, wrapped, ())
    assert run.status == "budget_exhausted" and run.error_code == "tool_dispatches"


def test_an_admission_denied_for_any_budget_resource_is_a_spent_budget():
    from tolerance_arena.agents.provider import AdmissionDenied

    gateway, _ = setup()
    for resource in ("model_requests", "active_seconds"):
        denial = AdmissionDenied(f"{resource}_exhausted", "spent", budget_resource=resource)
        run = _failed(gateway, denial, ())
        assert run.status == "budget_exhausted" and run.error_code == f"{resource}_exhausted"
    refused = _failed(gateway, AdmissionDenied("input_too_large", "too big"), ())
    assert refused.status == "request_denied"
    # a code that merely ends in "_exhausted" is not a budget unless the denial names a resource
    lookalike = _failed(gateway, AdmissionDenied("pool_exhausted", "x"), ())
    assert lookalike.status == "request_denied"


def test_the_expired_phase_denies_the_request_as_a_spent_budget_through_admission():
    from tolerance_arena.agents.provider import admission_hook

    clock = FakeClock()
    budget = Budget(clock=clock)
    clock.now += 500.0
    approved = {
        "model": "qwen/qwen3.8-27b",
        "messages": [],
        "stream": False,
        "temperature": 0.2,
        "max_completion_tokens": 2000,
        "reasoning_effort": "low",
        "parallel_tool_calls": False,
        "reasoning_format": "hidden",
    }
    request = httpx2.Request(
        "POST",
        "https://api.groq.com/openai/v1/chat/completions",
        content=json.dumps(approved).encode(),
    )
    with pytest.raises(Exception) as caught:
        asyncio.run(admission_hook(budget)(request))
    assert caught.value.budget_resource == "active_seconds"


# --- the numbers of the secondary SDK caps ------------------------------------------------------


def test_the_sdk_caps_are_the_spec_numbers_and_cannot_be_changed():
    assert dict(SDK_LIMITS) == {
        "turns": 4,
        "output_tokens": 2000,
        "total_tokens": 10000,
        "structured_output_attempts": 2,
    }
    with pytest.raises(TypeError):
        SDK_LIMITS["turns"] = 400  # type: ignore[index]
    assert isinstance(_BLOCKED, frozenset) and isinstance(_SDK_CAPS, frozenset)


def test_an_http_400_records_the_providers_status_code_and_message():
    body = {"error": {"message": "reasoning_content is not supported", "code": "bad_field"}}
    run, _ = analyse_on_wire(Wire([httpx2.Response(400, json=body)]))
    assert run.status == "provider_error"
    assert run.detail is not None
    for part in ("http_400", "bad_field", "reasoning_content is not supported"):
        assert part in run.detail


def test_a_long_provider_message_is_cut_before_it_reaches_the_record():
    body = {"error": {"message": "x" * 5000}}
    run, _ = analyse_on_wire(Wire([httpx2.Response(400, json=body)]))
    assert run.detail is not None and len(run.detail) < 600


def _message_text(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(part.get("text", "") for part in content if isinstance(part, dict))
    return ""


def first_user_text(gateway, wire):
    asyncio.run(
        analyse_with_groq(
            env=ENV, gateway=gateway, budget=gateway.budget, transport=wire.transport()
        )
    )
    body = wire.bodies()[0]
    first_user = next(message for message in body["messages"] if message["role"] == "user")
    return _message_text(first_user["content"])


def test_the_first_request_states_the_declared_ranges_requirement_and_budget_limits():
    box = ParameterBox(angle_deg=(10, 50), offset_mm=(-1, 0.5))
    limits = BudgetLimits(
        evaluation_credits=17,
        model_requests=3,
        tool_dispatches=5,
        active_seconds=42,
        agent_invocations=1,
        max_batch=6,
    )
    gateway = Gateway(budget=Budget(limits), measure=OracleMeasure(), box=box)
    text = first_user_text(gateway, Wire([text_response("done")]))
    for expected in (
        "angle_deg: 10.0 to 50.0 degrees",
        "offset_mm: -1.0 to 0.5 mm",
        "minimum_clearance_mm: 1.5 mm",
        "evaluation_credits: 17",
        "model_requests: 3",
        "tool_dispatches: 5",
        "active_seconds: 42",
        "agent_invocations: 1",
    ):
        assert expected in text


def test_the_first_message_asks_for_the_offset_as_signed_decimal_text():
    gateway = Gateway(budget=Budget(), measure=OracleMeasure())
    text = first_user_text(gateway, Wire([text_response("done")]))
    line = next(row for row in text.splitlines() if row.startswith("- offset_mm:"))
    assert "-1.2 to 1.2 mm" in line and "signed decimal text" in line
    angle = next(row for row in text.splitlines() if row.startswith("- angle_deg:"))
    assert "text" not in angle


def test_the_prompt_asks_for_the_offset_as_signed_decimal_text_and_the_angle_as_a_number():
    prompt = load_prompt()
    block = " ".join(
        prompt.split("- `evaluate_scenarios`")[1].split("- `read_evidence`")[0].split()
    )
    assert "`offset_mm` as signed decimal text" in block
    assert "`angle_deg` as a number" in block


def test_the_first_message_is_rendered_from_gateway_describe_output(monkeypatch):
    calls = []
    original = Gateway.describe_problem

    def spy(self, raw):
        calls.append(raw)
        return original(self, raw)

    monkeypatch.setattr(Gateway, "describe_problem", spy)
    box = ParameterBox(angle_deg=(0, 60), offset_mm=(-1.2, 0.6))
    gateway = Gateway(budget=Budget(), measure=OracleMeasure(), box=box)
    text = first_user_text(gateway, Wire([text_response("done")]))
    assert calls == [{}]
    assert "angle_deg: 0.0 to 60.0 degrees" in text


def test_the_prompt_forbids_describe_problem_and_names_the_first_message_number_sources():
    prompt = load_prompt().lower()
    # The v4 prompt names the tool once, to forbid it. Every other mention would invite the call.
    assert prompt.count("describe_problem") == 1
    assert " ".join(prompt.split()).count("so do not call `describe_problem`") == 1
    for phrase in (
        "first message",
        "declared ranges",
        "minimum clearance",
        "budget limits",
        "tool result",
    ):
        assert phrase in prompt


class DescribeFirstWhenPrompted(ScriptedModel):
    """The old prompt's extra turn, taken only when the system prompt still asks for it."""

    def __init__(self, measurements):
        super().__init__([])
        self.measurements = list(measurements)
        self.index = 0
        self.described = False

    async def stream(self, messages, tool_specs=None, system_prompt=None, **kwargs):
        self.requests.append(
            {
                "messages": copy.deepcopy(messages),
                "tool_specs": copy.deepcopy(tool_specs),
                "system_prompt": system_prompt,
            }
        )
        if "call `describe_problem` first" in (system_prompt or "").lower() and not self.described:
            self.described = True
            turn = tool_call("describe_problem", {})
        elif self.index < len(self.measurements):
            turn = tool_call(
                "evaluate_scenarios", self.measurements[self.index], f"measure-{self.index}"
            )
            self.index += 1
        else:
            turn = tool_call("FailureAnalysis", GOOD)
        for event in turn:
            yield event


@pytest.mark.parametrize("n", [1, 2, 3])
def test_n_measurement_turns_then_an_answer_use_n_plus_one_requests(n):
    model = DescribeFirstWhenPrompted([ADVERSE] * n)
    run = analyse(model)
    assert len(model.requests) == n + 1
    assert run.status == "completed"


def test_property_the_first_user_message_carries_only_declared_numbers():
    box = ParameterBox(angle_deg=(0, 60), offset_mm=(-1.2, 0.6))
    gateway = Gateway(budget=Budget(), measure=OracleMeasure(), box=box)
    text = first_user_text(gateway, Wire([text_response("done")]))
    found = {float(value) for value in re.findall(r"-?\d+(?:\.\d+)?", text)}
    allowed = {0.0, 60.0, -1.2, 0.6, 1.5, 500.0, 4.0, 8.0, 120.0, 1.0}
    assert allowed <= found
    assert found <= allowed


def test_the_prompt_describes_the_coverage_block_without_a_pose_or_gap():
    prompt = load_prompt().lower()
    assert "coverage" in prompt
    assert "distinct measured poses" in prompt
    assert "smallest gap" in prompt
    assert "unsampled" in prompt
    for planted in ("45", "-1.2", "0.8"):
        assert planted not in prompt


def test_the_prompt_tells_the_model_to_answer_when_one_request_remains():
    prompt = load_prompt()
    assert "requests_remaining" in prompt
    assert "final answer" in prompt


def test_property_the_prompt_teaches_boundary_sampling_without_a_pose_or_gap():
    prompt = " ".join(load_prompt().lower().split())  # the prompt wraps its lines
    for phrase in ("corner", "edge midpoint", "smallest measured gap", "half the step"):
        assert phrase in prompt
    for planted in ("45", "-1.2", "0.8"):
        assert planted not in prompt


def sampling_section():
    """The sampling procedure with its original case, on one line, without the next heading."""
    prompt = load_prompt()
    heading = "## Sampling procedure"
    assert heading in prompt
    return " ".join(prompt.split(heading, 1)[1].split("\n## ", 1)[0].split())


def test_the_sampling_procedure_names_no_planted_pose_or_gap():
    section = sampling_section()
    # The procedure numbers its three calls, halves a step and holds 8 scenarios per call. A digit
    # inside a name such as a0 or o1 is a coordinate label. No decimal, no negative number and no
    # number above 8 may appear: those are where a pose or a gap would sit.
    numbers = re.findall(r"(?<![A-Za-z])-?\d+(?:\.\d+)?", section)
    assert numbers
    assert set(numbers) <= {"1", "2", "3", "8"}, numbers
    for planted in ("45", "-1.2", "0.8", "1.5", "2.0"):
        assert planted not in section


def test_the_sampling_procedure_is_three_numbered_calls_that_fit_the_budget():
    section = sampling_section()
    assert "Use these three tool calls, then answer." in section
    calls = re.findall(r"\b([123])\. (First|Second|Third) call\b", section)
    assert calls == [("1", "First"), ("2", "Second"), ("3", "Third")]
    limits = BudgetLimits()
    sizes = [int(n) for n in re.findall(r"(\d+) scenarios", section)]
    assert sizes == [8, 8, 8]
    assert max(sizes) <= limits.max_batch
    assert len(calls) <= limits.tool_dispatches
    assert len(calls) + 1 <= limits.model_requests  # three tool calls, then the final answer
    assert sum(sizes) <= limits.evaluation_credits


def test_the_first_call_covers_the_four_corners_of_the_declared_box():
    section = sampling_section()
    assert "1. First call, 8 scenarios that cover the declared box." in section
    assert "the four corners (a0,o0), (a0,o1), (a1,o0), (a1,o1)" in section


def test_the_first_call_covers_the_four_edge_midpoints_of_the_declared_box():
    section = sampling_section()
    assert (
        "the four edge midpoints ((a0+a1)/2,o0), ((a0+a1)/2,o1), (a0,(o0+o1)/2), (a1,(o0+o1)/2)."
        in section
    )
    assert "The eight scenarios are" in section


def test_the_first_call_takes_the_box_from_the_first_message_with_its_signs():
    section = sampling_section()
    assert (
        "Write the box as angle from `a0` to `a1` and offset from `o0` to `o1`, using the numbers"
        " from the first message, negative ones included."
    ) in section


def test_the_second_call_refines_around_the_smallest_measured_gap():
    section = sampling_section()
    assert (
        "2. Second call, 8 scenarios around the smallest measured gap of the first call." in section
    )
    assert "A smaller gap is closer to a failure." in section


def test_the_second_call_steps_the_way_the_gap_shrank_up_to_the_range_end():
    section = sampling_section()
    assert "step along each axis in the direction in which the gap got smaller" in section
    assert "as far as the declared range allows" in section
    assert "measure the poses on that side, including the range end itself." in section


def test_the_third_call_runs_only_while_a_gap_shrinks_and_halves_the_step():
    section = sampling_section()
    assert (
        "3. Third call, only if a gap is still shrinking: 8 scenarios around the new smallest gap"
        " with half the step."
    ) in section


def test_the_procedure_forbids_describe_problem_because_it_costs_a_model_request():
    section = sampling_section()
    assert (
        "The first message already declares every range, the requirement and the budget, so do not"
        " call `describe_problem`: it would use one of your four model requests."
    ) in section
