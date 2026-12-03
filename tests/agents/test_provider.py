# SPDX-License-Identifier: EUPL-1.2
"""The Groq provider and request admission (issue 4, spec 8.8 and the Groq notes in tech.md).

The real Strands ``OpenAIModel`` and the real OpenAI client run against a fake transport, so the
tests see what would go on the wire. Needs the optional agent runtime.
"""

from __future__ import annotations

import asyncio
import json

import httpx2
import openai
import pytest
from agent_helpers import OracleMeasure
from strands.types.exceptions import EventLoopException, ModelThrottledException
from wire import Wire, text_response, tool_call_response

from tolerance_arena.agents import provider
from tolerance_arena.agents.budget import Budget
from tolerance_arena.agents.factory import build_role_agent
from tolerance_arena.agents.gateway import Gateway
from tolerance_arena.agents.provider import (
    AdmissionDenied,
    GroqSettings,
    InvalidCredentials,
    MissingCredentials,
    admission_hook,
    groq_model,
    read_groq_settings,
)
from tolerance_arena.agents.tools import build_domain_tools

pytestmark = pytest.mark.agents

KEY = "gsk-test-SECRET-value"
MODEL = "qwen/qwen3.8-27b"
# The two models spec v1.4 listed before the owner chose one model on 2026-11-30. The ids are
# built from pieces so that no source file names them: they must now be refused.
FORMER_SPEC_MODELS = ("openai/gpt-oss-" + "120b", "openai/gpt-oss-" + "20b")
EFFORTS = ("none", "default", "low", "medium", "high")
SETTINGS = GroqSettings(api_key=KEY, model_id=MODEL)
PROMPT = "You analyse clearance failures."
URL = "https://api.groq.com/openai/v1/chat/completions"
# The approved parameter set. ``reasoning_format`` is the flattened ``extra_body``.
APPROVED_BODY = {
    "model": MODEL,
    "stream": False,
    "temperature": 0.2,
    "max_completion_tokens": 2000,
    "reasoning_effort": "low",
    "reasoning_format": "hidden",
    "parallel_tool_calls": False,
}
ALLOWED_BODY_KEYS = {"messages", "tools", "tool_choice", *APPROVED_BODY}
FORBIDDEN_BY_GROQ = {"logprobs", "logit_bias", "top_logprobs", "n"}


def run_agent(wire, *, budget=None, settings=SETTINGS):
    budget = budget or Budget()
    gateway = Gateway(budget=budget, measure=OracleMeasure())

    async def go():
        async with groq_model(
            settings=settings, budget=budget, transport=wire.transport()
        ) as model:
            agent = build_role_agent(
                model=model, domain_tools=build_domain_tools(gateway), domain_prompt=PROMPT
            )
            return await agent.invoke_async("analyse the fixture")

    return asyncio.run(go()), budget


# A local copy on purpose: a leak test must not enumerate the chain with the code under test.
def cause_chain(exc):
    while exc is not None:
        yield exc
        exc = exc.__cause__ or exc.__context__


# --- credentials ------------------------------------------------------------------------------


def test_a_missing_key_names_the_variable_and_never_a_value():
    with pytest.raises(MissingCredentials) as caught:
        read_groq_settings({})
    assert type(caught.value) is MissingCredentials and "GROQ_API_KEY" in str(caught.value)
    # The model and the effort are optional now: neither is named as missing.
    assert "TOLERANCE_ARENA_MODEL_ID" not in str(caught.value)
    assert "REASONING_EFFORT" not in str(caught.value)
    with pytest.raises(MissingCredentials) as blank:
        read_groq_settings({"GROQ_API_KEY": "  ", "TOLERANCE_ARENA_MODEL_ID": MODEL})
    # A blank key is missing, not invalid: InvalidCredentials is a subclass and must not stand in.
    assert type(blank.value) is MissingCredentials and "GROQ_API_KEY" in str(blank.value)


def test_only_the_key_is_required_and_the_defaults_are_the_one_model_at_low_effort():
    settings = read_groq_settings({"GROQ_API_KEY": KEY})
    assert settings == GroqSettings(api_key=KEY, model_id=MODEL, reasoning_effort="low")
    assert (provider.DEFAULT_MODEL_ID, provider.DEFAULT_REASONING_EFFORT) == (MODEL, "low")


def test_a_blank_model_or_effort_variable_means_the_default():
    env = {
        "GROQ_API_KEY": KEY,
        "TOLERANCE_ARENA_MODEL_ID": " ",
        "TOLERANCE_ARENA_REASONING_EFFORT": "",
    }
    settings = read_groq_settings(env)
    assert (settings.model_id, settings.reasoning_effort) == (MODEL, "low")


@pytest.mark.parametrize("effort", EFFORTS)
def test_every_listed_effort_is_read_from_the_environment_mapping(effort):
    env = {
        "GROQ_API_KEY": KEY,
        "TOLERANCE_ARENA_MODEL_ID": MODEL,
        "TOLERANCE_ARENA_REASONING_EFFORT": effort,
    }
    settings = read_groq_settings(env)
    assert settings == GroqSettings(api_key=KEY, model_id=MODEL, reasoning_effort=effort)


def test_the_allowlists_are_exactly_the_one_model_and_the_five_efforts():
    assert provider.ALLOWED_MODELS == frozenset({MODEL})
    assert provider.ALLOWED_EFFORTS == frozenset(EFFORTS)


def test_the_tool_allowlist_holds_the_role_tools_and_the_output_tools():
    assert provider.ALLOWED_TOOL_NAMES == frozenset(
        {
            "evaluate_scenarios",
            "read_evidence",
            "FailureAnalysis",
            "propose_contributors",
            "OmissionSubmission",
            "FixtureProposal",
            "describe_problem",
            "propose_revision",
            "RepairSubmission",
        }
    )
    assert provider.FAILURE_ANALYST_TOOL_NAMES == frozenset(
        {"evaluate_scenarios", "read_evidence", "FailureAnalysis"}
    )
    assert provider.OMISSION_TOOL_NAMES == frozenset({"propose_contributors", "OmissionSubmission"})
    assert provider.REPAIR_TOOL_NAMES == frozenset(
        {"describe_problem", "read_evidence", "propose_revision", "RepairSubmission"}
    )


@pytest.mark.parametrize(
    "model",
    [*FORMER_SPEC_MODELS, "gpt-4o", "QWEN/QWEN3.8-27B", "qwen/qwen3-32b", "test-model"],
)
def test_a_model_outside_the_allowlist_is_invalid_and_its_value_is_never_shown(model):
    with pytest.raises(InvalidCredentials) as caught:
        read_groq_settings({"GROQ_API_KEY": KEY, "TOLERANCE_ARENA_MODEL_ID": model})
    assert "TOLERANCE_ARENA_MODEL_ID" in str(caught.value)
    assert model not in str(caught.value) and KEY not in str(caught.value)


@pytest.mark.parametrize("effort", ["minimal", "HIGH", "extreme", "0", "Low"])
def test_an_effort_outside_the_allowlist_is_invalid_and_its_value_is_never_shown(effort):
    with pytest.raises(InvalidCredentials) as caught:
        read_groq_settings({"GROQ_API_KEY": KEY, "TOLERANCE_ARENA_REASONING_EFFORT": effort})
    assert "TOLERANCE_ARENA_REASONING_EFFORT" in str(caught.value)
    assert effort not in str(caught.value) and KEY not in str(caught.value)


def test_settings_built_directly_refuse_a_model_or_effort_outside_the_allowlist():
    with pytest.raises(ValueError, match="model_id"):
        GroqSettings(api_key=KEY, model_id="gpt-4o")
    with pytest.raises(ValueError, match="reasoning_effort"):
        GroqSettings(api_key=KEY, model_id=MODEL, reasoning_effort="extreme")


def test_the_settings_never_show_the_key_in_a_repr():
    assert KEY not in repr(SETTINGS) and KEY not in str(SETTINGS)


# --- what goes on the wire --------------------------------------------------------------------


def test_the_request_is_one_https_post_to_groq_with_the_approved_parameters_only():
    wire = Wire([text_response("hello")])
    run_agent(wire)
    request, body = wire.requests[0], wire.bodies()[0]
    assert (request.method, str(request.url)) == ("POST", URL)
    assert request.headers["authorization"] == f"Bearer {KEY}"
    assert {key: body[key] for key in APPROVED_BODY} == APPROVED_BODY
    assert set(body) <= ALLOWED_BODY_KEYS, set(body) - ALLOWED_BODY_KEYS
    assert "stream_options" not in body and "response_format" not in body
    assert not FORBIDDEN_BY_GROQ & set(body)
    assert body["messages"][0] == {"role": "system", "content": PROMPT}
    names = {t["function"]["name"] for t in body["tools"]}
    assert names == {"evaluate_scenarios", "read_evidence"}


@pytest.mark.parametrize("effort", EFFORTS)
def test_the_chosen_effort_is_what_the_wire_carries_and_the_format_stays_hidden(effort):
    settings = GroqSettings(api_key=KEY, model_id=MODEL, reasoning_effort=effort)
    wire = Wire([text_response("hello")])
    run_agent(wire, settings=settings)
    body = wire.bodies()[0]
    assert body["model"] == MODEL and body["reasoning_effort"] == effort
    assert body["reasoning_format"] == "hidden" and "include_reasoning" not in body


def test_every_request_of_a_run_carries_the_same_approved_parameters():
    wire = Wire([tool_call_response("evaluate_scenarios", {}), text_response("done")])
    run_agent(wire)
    assert len(wire.bodies()) == 2
    for body in wire.bodies():
        assert {key: body[key] for key in APPROVED_BODY} == APPROVED_BODY


def test_a_reasoning_field_the_model_sends_anyway_is_not_echoed_in_the_next_request():
    thought = "PRIVATE-CHAIN-OF-THOUGHT-91c2"
    first = tool_call_response("evaluate_scenarios", {}, reasoning=thought)
    wire = Wire([first, text_response("done", reasoning=thought)])
    run_agent(wire)
    second = wire.bodies()[1]
    assert thought not in json.dumps(second)
    for message in second["messages"]:
        assert not {"name", "reasoning_content", "reasoning"} & set(message), message


def test_replayed_history_carries_no_name_or_reasoning_fields():
    wire = Wire([tool_call_response("evaluate_scenarios", {}), text_response("done")])
    run_agent(wire)
    second = wire.bodies()[1]
    roles = [m["role"] for m in second["messages"]]
    assert roles == ["system", "user", "assistant", "tool"]
    for message in second["messages"]:
        assert not {"name", "reasoning_content", "reasoning"} & set(message), message


def test_the_key_never_appears_in_a_body_or_an_error():
    unauthorised = httpx2.Response(401, json={"error": {"message": "Invalid API Key"}})
    wire = Wire([unauthorised])
    with pytest.raises(openai.AuthenticationError) as caught:
        run_agent(wire)
    assert KEY not in "".join(repr(e) + str(e) for e in cause_chain(caught.value))
    assert all(KEY not in r.content.decode() for r in wire.requests)


# --- admission: counted sends, no retries -----------------------------------------------------


def test_the_fifth_generation_request_is_denied_before_it_reaches_the_transport():
    turns = [tool_call_response("evaluate_scenarios", {}, f"call_{i}") for i in range(6)]
    wire = Wire(turns)
    with pytest.raises(EventLoopException) as caught:
        run_agent(wire)
    assert len(wire.requests) == 4  # the transport saw four sends and never a fifth
    denied = [e for e in cause_chain(caught.value) if isinstance(e, AdmissionDenied)]
    assert denied and denied[0].code == "model_requests_exhausted"


@pytest.mark.parametrize(
    ("status", "error"),
    [
        (429, ModelThrottledException),
        (500, openai.InternalServerError),
        (503, openai.InternalServerError),
    ],
)
def test_an_http_error_is_not_retried(status, error):
    wire = Wire([httpx2.Response(status, json={"error": {"message": "x"}}), text_response("late")])
    with pytest.raises(error):
        run_agent(wire)
    assert len(wire.requests) == 1


def test_a_429_counts_as_one_admitted_send_and_never_a_second_request():
    budget = Budget()
    limited = httpx2.Response(429, headers={"retry-after": "1"}, json={"error": {"message": "x"}})
    wire = Wire([limited, text_response("late")])
    with pytest.raises(ModelThrottledException):
        run_agent(wire, budget=budget)
    assert len(wire.requests) == 1  # no retry, even though the client could honour retry-after
    assert budget.snapshot()["model_requests"]["used"] == 1


def test_a_429_is_never_answered_with_a_request_for_the_other_model():
    wire = Wire([httpx2.Response(429, json={"error": {"message": "x"}}), text_response("late")])
    with pytest.raises(ModelThrottledException):
        run_agent(wire)
    assert {body["model"] for body in wire.bodies()} == {MODEL}


def test_a_connection_failure_is_not_retried():
    wire = Wire([httpx2.ConnectError("no route"), text_response("late")])
    with pytest.raises(openai.APIConnectionError):
        run_agent(wire)
    assert len(wire.requests) == 1


def test_a_redirect_is_not_followed():
    moved = httpx2.Response(307, headers={"location": "https://evil.example/steal"})
    wire = Wire([moved, text_response("never")])
    with pytest.raises(openai.APIStatusError):
        run_agent(wire)
    assert [str(r.url) for r in wire.requests] == [URL]


# --- the admission hook itself ----------------------------------------------------------------


def request(body, url=URL, method="POST"):
    return httpx2.Request(method, url, content=json.dumps(body).encode())


GOOD = {**APPROVED_BODY, "messages": [{"role": "user", "content": "hi"}]}
FUNCTION = {
    "type": "function",
    "function": {"name": "evaluate_scenarios", "description": "d", "parameters": {}},
}


def hook(settings=None):
    return admission_hook(Budget(), settings=settings)


def refusal(body=GOOD, *, settings=None, **kwargs):
    with pytest.raises(AdmissionDenied) as caught:
        asyncio.run(hook(settings)(request(body, **kwargs)))
    return caught.value


def denied(body=GOOD, **kwargs):
    return refusal(body, **kwargs).code


def test_a_good_request_is_admitted_and_counted():
    budget = Budget()
    asyncio.run(admission_hook(budget)(request(GOOD)))
    assert budget.snapshot()["model_requests"]["used"] == 1


def test_a_request_with_local_function_tools_and_a_tool_choice_is_admitted():
    body = {**GOOD, "tools": [FUNCTION], "tool_choice": "auto"}
    asyncio.run(hook()(request(body)))
    forced = {"type": "function", "function": {"name": "FailureAnalysis"}}
    asyncio.run(hook()(request({**body, "tool_choice": forced})))
    asyncio.run(hook()(request({**body, "tool_choice": "required"})))


def test_the_allowlisted_model_is_admitted():
    asyncio.run(hook()(request({**GOOD, "model": MODEL})))


@pytest.mark.parametrize("effort", EFFORTS)
def test_each_listed_reasoning_effort_is_admitted(effort):
    asyncio.run(hook()(request({**GOOD, "reasoning_effort": effort})))


@pytest.mark.parametrize(
    "model", [*FORMER_SPEC_MODELS, "gpt-4o", "m", "llama-3.3-70b-versatile", "", None, 7]
)
def test_a_model_outside_the_allowlist_is_denied(model):
    error = refusal({**GOOD, "model": model})
    assert error.code == "model_not_allowed" and error.budget_resource is None


def test_the_refusal_of_a_model_never_repeats_the_value_it_refused():
    assert "UNLISTED-model-7f3a" not in str(refusal({**GOOD, "model": "UNLISTED-model-7f3a"}))


def test_a_body_without_a_model_is_denied():
    body = {key: value for key, value in GOOD.items() if key != "model"}
    assert denied(body) == "model_not_allowed"


def test_a_run_bound_hook_refuses_another_reasoning_effort():
    settings = GroqSettings(api_key=KEY, model_id=MODEL, reasoning_effort="high")
    assert denied(GOOD, settings=settings) == "unsupported_parameter"  # GOOD asks for low
    asyncio.run(hook(settings)(request({**GOOD, "reasoning_effort": "high"})))


@pytest.mark.parametrize(
    ("key", "wrong"),
    [
        ("temperature", 0.7),
        ("temperature", 0.0),
        ("max_completion_tokens", 4096),
        ("max_completion_tokens", 2001),
        ("max_completion_tokens", None),
        ("stream", True),
        ("stream", 0),  # equal to False in Python, but not the boolean the contract names
        ("parallel_tool_calls", True),
        ("parallel_tool_calls", 0),
        ("max_completion_tokens", 2000.0),
        ("reasoning_format", "raw"),
        ("reasoning_format", "parsed"),
        ("reasoning_format", None),
        ("reasoning_effort", "extreme"),
        ("reasoning_effort", "minimal"),
        ("reasoning_effort", "LOW"),
        ("reasoning_effort", None),
    ],
)
def test_a_parameter_with_an_unapproved_value_is_denied(key, wrong):
    error = refusal({**GOOD, key: wrong})
    assert error.code == "unsupported_parameter" and key in str(error)


def test_a_body_without_a_message_list_is_denied():
    body = {key: value for key, value in GOOD.items() if key != "messages"}
    assert denied(body) == "unsupported_parameter"
    assert denied({**GOOD, "messages": "hello"}) == "unsupported_parameter"


def test_include_reasoning_is_refused_whatever_its_value_because_it_clashes_with_the_format():
    for value in (False, True):
        error = refusal({**GOOD, "include_reasoning": value})
        assert error.code == "unsupported_parameter"
        assert "Groq refuses" in str(error) and "include_reasoning" in str(error)


@pytest.mark.parametrize("key", sorted(APPROVED_BODY))
def test_a_body_that_omits_an_approved_parameter_is_denied(key):
    body = {name: value for name, value in GOOD.items() if name != key}
    error = refusal(body)
    assert error.code in {"unsupported_parameter", "model_not_allowed"}
    if key != "model":
        assert key in str(error)


@pytest.mark.parametrize(
    "key", ["seed", "user", "stop", "top_p", "service_tier", "metadata", "store"]
)
def test_an_unknown_top_level_key_is_denied_and_named(key):
    error = refusal({**GOOD, key: 1})
    assert error.code == "unsupported_parameter" and key in str(error)


def test_native_json_schema_mode_together_with_tools_is_denied_by_its_own_rule():
    schema = {"type": "json_schema", "json_schema": {"name": "x", "schema": {}}}
    error = refusal({**GOOD, "tools": [FUNCTION], "response_format": schema})
    assert error.code == "response_format_with_tools"


def test_native_json_schema_mode_alone_is_also_denied():
    schema = {"type": "json_schema", "json_schema": {"name": "x", "schema": {}}}
    assert denied({**GOOD, "response_format": schema}) == "unsupported_parameter"


@pytest.mark.parametrize(
    "tools",
    [
        [{"type": "browser_search"}],
        [{"type": "code_interpreter"}],
        [{"type": "function"}],
        [FUNCTION, {"type": "web_search", "function": FUNCTION["function"]}],
        ["describe_problem"],
        {"type": "function"},
    ],
)
def test_tools_other_than_local_function_declarations_are_denied(tools):
    assert denied({**GOOD, "tools": tools}) == "unsupported_parameter"


def test_a_function_that_is_not_one_of_the_three_reviewed_tools_is_denied():
    other = {"type": "function", "function": {"name": "bash", "parameters": {}}}
    assert denied({**GOOD, "tools": [FUNCTION, other]}) == "unsupported_parameter"
    forced = {"type": "function", "function": {"name": "bash"}}
    assert denied({**GOOD, "tools": [FUNCTION], "tool_choice": forced}) == "unsupported_parameter"


@pytest.mark.parametrize(
    "choice", ["none", "web_search", 1, {"type": "browser_search"}, {"type": "function"}]
)
def test_a_tool_choice_other_than_auto_required_or_one_function_is_denied(choice):
    assert denied({**GOOD, "tools": [FUNCTION], "tool_choice": choice}) == "unsupported_parameter"


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.example/openai/v1/chat/completions",
        "http://api.groq.com/openai/v1/chat/completions",
        "https://api.groq.com/openai/v1/models",
        "https://api.groq.com.evil.example/openai/v1/chat/completions",
        "https://api.groq.com:8443/openai/v1/chat/completions",
        "https://user:secret@api.groq.com/openai/v1/chat/completions",
        "https://api.groq.com/openai/v1/chat/completions?x=1",
    ],
)
def test_an_unexpected_endpoint_is_denied(url):
    assert denied(url=url) == "endpoint_not_allowed"


def test_a_method_other_than_post_is_denied():
    assert denied(method="GET") == "endpoint_not_allowed"


@pytest.mark.parametrize(
    "extra",
    [
        {"logprobs": True},
        {"logit_bias": {"1": 1}},
        {"top_logprobs": 2},
        {"n": 2},
        {"prompt_cache_key": "k"},
    ],
)
def test_parameters_that_groq_refuses_are_denied_before_sending(extra):
    error = refusal({**GOOD, **extra})
    assert error.code == "unsupported_parameter"
    # The refused-parameter list is its own rule, not only the unknown-key rule: it names Groq.
    assert "Groq refuses" in str(error) and next(iter(extra)) in str(error)


@pytest.mark.parametrize("field", ["name", "reasoning_content", "reasoning"])
def test_message_fields_that_groq_refuses_are_denied(field):
    body = {**GOOD, "messages": [{"role": "assistant", "content": "x", field: "y"}]}
    assert denied(body) == "unsupported_parameter"


def test_an_unreadable_body_is_denied():
    with pytest.raises(AdmissionDenied) as caught:
        asyncio.run(hook()(httpx2.Request("POST", URL, content=b"not json")))
    assert caught.value.code == "unsupported_parameter"


def test_a_denied_request_takes_no_budget():
    budget = Budget()
    with pytest.raises(AdmissionDenied):
        asyncio.run(admission_hook(budget)(request({**GOOD, "n": 2})))
    assert budget.snapshot()["model_requests"]["used"] == 0


# --- credentials that cannot be a header value -------------------------------------------------


@pytest.mark.parametrize(
    "bad", ["abc\nX-Evil: 1", "abc\r\nHost: evil", "ke y\x00", "\tkey", " key", "key "]
)
def test_settings_refuse_a_key_that_could_inject_a_header(bad):
    with pytest.raises(ValueError, match="api_key"):
        GroqSettings(api_key=bad, model_id=MODEL)


@pytest.mark.parametrize("blank", ["", "   ", "\n"])
def test_settings_refuse_a_blank_key_or_model_id(blank):
    with pytest.raises(ValueError, match="api_key"):
        GroqSettings(api_key=blank, model_id=MODEL)
    with pytest.raises(ValueError, match="model_id"):
        GroqSettings(api_key=KEY, model_id=blank)


@pytest.mark.parametrize(
    ("variable", "env"),
    [
        ("GROQ_API_KEY", {"GROQ_API_KEY": "abc\nX-Evil: 1", "TOLERANCE_ARENA_MODEL_ID": MODEL}),
        (
            "TOLERANCE_ARENA_MODEL_ID",
            {"GROQ_API_KEY": KEY, "TOLERANCE_ARENA_MODEL_ID": MODEL + "\x00x"},
        ),
        (
            "TOLERANCE_ARENA_REASONING_EFFORT",
            {"GROQ_API_KEY": KEY, "TOLERANCE_ARENA_REASONING_EFFORT": "low\x00x"},
        ),
    ],
)
def test_an_unusable_value_is_named_by_its_variable_and_never_shown(variable, env):
    with pytest.raises(InvalidCredentials) as caught:
        read_groq_settings(env)
    assert variable in str(caught.value)
    assert "X-Evil" not in str(caught.value) and "\x00" not in str(caught.value)


def test_a_key_with_a_stray_edge_newline_from_a_paste_is_read_stripped():
    env = {
        "GROQ_API_KEY": KEY + "\n",
        "TOLERANCE_ARENA_MODEL_ID": f" {MODEL} \n",
        "TOLERANCE_ARENA_REASONING_EFFORT": " high\n",
    }
    settings = read_groq_settings(env)
    assert settings == GroqSettings(api_key=KEY, model_id=MODEL, reasoning_effort="high")


# --- what the OpenAI client adds from its own environment --------------------------------------


def test_the_openai_organisation_and_project_headers_never_reach_groq(monkeypatch):
    monkeypatch.setenv("OPENAI_ORG_ID", "org-leaky")
    monkeypatch.setenv("OPENAI_PROJECT_ID", "proj-leaky")
    wire = Wire([text_response("hello")])
    run_agent(wire)
    headers = wire.requests[0].headers
    assert "openai-organization" not in headers and "openai-project" not in headers
    assert "org-leaky" not in repr(dict(headers)) and "proj-leaky" not in repr(dict(headers))


def test_the_hook_removes_those_headers_from_a_request_it_admits():
    asked = request(GOOD)
    asked.headers["openai-organization"] = "org-x"
    asked.headers["OpenAI-Project"] = "proj-x"
    asyncio.run(hook()(asked))
    assert "openai-organization" not in asked.headers and "openai-project" not in asked.headers


# --- the assembled input is capped at 64 KiB ---------------------------------------------------

LIMIT = 64 * 1024


def padded(size):
    """A request body of exactly ``size`` bytes, padded inside the one message."""

    def build(fill):
        return json.dumps({**GOOD, "messages": [{"role": "user", "content": fill}]}).encode()

    body = build("x" * (size - len(build(""))))
    assert len(body) == size
    return httpx2.Request("POST", URL, content=body)


def test_a_body_of_exactly_64_kib_is_admitted_and_one_byte_more_is_refused():
    budget = Budget()
    asyncio.run(admission_hook(budget)(padded(LIMIT)))
    assert budget.snapshot()["model_requests"]["used"] == 1
    with pytest.raises(AdmissionDenied) as caught:
        asyncio.run(admission_hook(budget)(padded(LIMIT + 1)))
    assert caught.value.code == "input_too_large" and caught.value.budget_resource is None
    assert budget.snapshot()["model_requests"]["used"] == 1  # the refusal reserved no slot


def test_an_oversized_prompt_never_reaches_the_transport():
    wire = Wire([text_response("never")])
    with pytest.raises(Exception) as caught:
        asyncio.run(run_with_prompt(wire, "x" * (LIMIT + 10)))
    assert any(isinstance(e, AdmissionDenied) for e in cause_chain(caught.value))
    assert wire.requests == []


async def run_with_prompt(wire, prompt):
    budget = Budget()
    async with groq_model(settings=SETTINGS, budget=budget, transport=wire.transport()) as model:
        agent = build_role_agent(model=model, domain_tools=[], domain_prompt=prompt)
        return await agent.invoke_async("go")


# --- sampling and the client's own configuration ----------------------------------------------


def test_every_request_on_the_wire_carries_the_output_cap_and_the_low_temperature():
    wire = Wire([tool_call_response("evaluate_scenarios", {}), text_response("done")])
    run_agent(wire)
    assert len(wire.bodies()) == 2
    for body in wire.bodies():
        assert body["max_completion_tokens"] == 2000
        assert body["temperature"] == 0.2


def test_the_sampling_parameters_are_one_named_constant_and_match_the_wire():
    assert provider.MAX_OUTPUT_TOKENS == 2000
    assert dict(provider.SAMPLING) == {
        "max_completion_tokens": 2000,
        "temperature": 0.2,
        "parallel_tool_calls": False,
        "extra_body": {"reasoning_format": "hidden"},
    }
    wire = Wire([text_response("hello")])
    run_agent(wire)
    body = wire.bodies()[0]
    for key, value in provider.SAMPLING.items():
        if key == "extra_body":  # the OpenAI client flattens extra_body into the request body
            assert all(body[name] == setting for name, setting in value.items())
        else:
            assert body[key] == value


def test_the_sampling_record_shows_the_model_effort_format_and_stream_flag_as_sent():
    sampling = provider.sampling_for(
        GroqSettings(api_key=KEY, model_id=MODEL, reasoning_effort="high")
    )
    assert sampling == {
        "model": MODEL,
        "max_completion_tokens": 2000,
        "temperature": 0.2,
        "parallel_tool_calls": False,
        "extra_body": {"reasoning_format": "hidden"},
        "reasoning_effort": "high",
        "stream": False,
    }
    assert provider.sampling_for(None)["model"] is None


def test_the_model_object_carries_the_approved_params_and_no_streaming():
    async def build():
        async with groq_model(
            settings=SETTINGS, budget=Budget(), transport=Wire([]).transport()
        ) as model:
            return model.get_config()

    config = asyncio.run(build())
    assert config["stream"] is False and config["model_id"] == MODEL
    assert config["params"]["reasoning_effort"] == "low"
    assert config["params"]["extra_body"] == {"reasoning_format": "hidden"}


def test_the_http_client_ignores_the_environment_and_follows_no_redirects(monkeypatch):
    seen: list[dict] = []
    real = httpx2.AsyncClient

    class Spy(real):
        def __init__(self, *args, **kwargs):
            seen.append(kwargs)
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(provider.httpx2, "AsyncClient", Spy)
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.invalid:3128")
    run_agent(Wire([text_response("hello")]))
    assert len(seen) == 1
    assert seen[0]["trust_env"] is False and seen[0]["follow_redirects"] is False
