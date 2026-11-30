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
from wire import Wire, text_chunks, tool_call_chunks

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
SETTINGS = GroqSettings(api_key=KEY, model_id="test-model")
PROMPT = "You analyse clearance failures."
URL = "https://api.groq.com/openai/v1/chat/completions"
ALLOWED_BODY_KEYS = {
    "messages",
    "model",
    "stream",
    "stream_options",
    "tools",
    "max_completion_tokens",
    "temperature",
}
FORBIDDEN_BY_GROQ = {"logprobs", "logit_bias", "top_logprobs", "n"}


def run_agent(wire, *, budget=None):
    budget = budget or Budget()
    gateway = Gateway(budget=budget, measure=OracleMeasure())

    async def go():
        async with groq_model(
            settings=SETTINGS, budget=budget, transport=wire.transport()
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


def test_missing_credentials_name_the_variables_and_never_a_value():
    with pytest.raises(MissingCredentials) as caught:
        read_groq_settings({})
    assert "GROQ_API_KEY" in str(caught.value) and "TOLERANCE_ARENA_MODEL_ID" in str(caught.value)
    with pytest.raises(MissingCredentials) as caught:
        read_groq_settings({"GROQ_API_KEY": KEY})
    assert "TOLERANCE_ARENA_MODEL_ID" in str(caught.value) and KEY not in str(caught.value)
    with pytest.raises(MissingCredentials) as blank:
        read_groq_settings({"GROQ_API_KEY": "  ", "TOLERANCE_ARENA_MODEL_ID": "m"})
    # A blank value is missing, not invalid: InvalidCredentials is a subclass and must not stand in.
    assert type(blank.value) is MissingCredentials and "GROQ_API_KEY" in str(blank.value)
    with pytest.raises(MissingCredentials) as blank_model:
        read_groq_settings({"GROQ_API_KEY": KEY, "TOLERANCE_ARENA_MODEL_ID": ""})
    assert type(blank_model.value) is MissingCredentials


def test_complete_settings_are_read_from_the_environment_mapping():
    settings = read_groq_settings({"GROQ_API_KEY": KEY, "TOLERANCE_ARENA_MODEL_ID": "m1"})
    assert settings == GroqSettings(api_key=KEY, model_id="m1")


def test_the_settings_never_show_the_key_in_a_repr():
    assert KEY not in repr(SETTINGS) and KEY not in str(SETTINGS)


# --- what goes on the wire --------------------------------------------------------------------


def test_the_request_is_one_https_post_to_groq_with_only_known_fields():
    wire = Wire([text_chunks("hello")])
    run_agent(wire)
    request, body = wire.requests[0], wire.bodies()[0]
    assert (request.method, str(request.url)) == ("POST", URL)
    assert request.headers["authorization"] == f"Bearer {KEY}"
    assert body["model"] == "test-model" and body["stream"] is True
    assert set(body) <= ALLOWED_BODY_KEYS, set(body) - ALLOWED_BODY_KEYS
    assert not FORBIDDEN_BY_GROQ & set(body)
    assert body["messages"][0] == {"role": "system", "content": PROMPT}
    names = {t["function"]["name"] for t in body["tools"]}
    assert names == {"describe_problem", "evaluate_scenarios", "read_evidence"}


def test_replayed_history_carries_no_name_or_reasoning_fields():
    wire = Wire([tool_call_chunks("describe_problem", {}), text_chunks("done")])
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
    turns = [tool_call_chunks("describe_problem", {}, f"call_{i}") for i in range(6)]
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
    wire = Wire([httpx2.Response(status, json={"error": {"message": "x"}}), text_chunks("late")])
    with pytest.raises(error):
        run_agent(wire)
    assert len(wire.requests) == 1


def test_a_connection_failure_is_not_retried():
    wire = Wire([httpx2.ConnectError("no route"), text_chunks("late")])
    with pytest.raises(openai.APIConnectionError):
        run_agent(wire)
    assert len(wire.requests) == 1


def test_a_redirect_is_not_followed():
    moved = httpx2.Response(307, headers={"location": "https://evil.example/steal"})
    wire = Wire([moved, text_chunks("never")])
    with pytest.raises(openai.APIStatusError):
        run_agent(wire)
    assert [str(r.url) for r in wire.requests] == [URL]


# --- the admission hook itself ----------------------------------------------------------------


def request(body, url=URL, method="POST"):
    return httpx2.Request(method, url, content=json.dumps(body).encode())


GOOD = {"model": "m", "stream": True, "messages": [{"role": "user", "content": "hi"}]}


def hook():
    return admission_hook(Budget())


def denied(body=GOOD, **kwargs):
    with pytest.raises(AdmissionDenied) as caught:
        asyncio.run(hook()(request(body, **kwargs)))
    return caught.value.code


def test_a_good_request_is_admitted_and_counted():
    budget = Budget()
    asyncio.run(admission_hook(budget)(request(GOOD)))
    assert budget.snapshot()["model_requests"]["used"] == 1


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.example/openai/v1/chat/completions",
        "http://api.groq.com/openai/v1/chat/completions",
        "https://api.groq.com/openai/v1/models",
        "https://api.groq.com.evil.example/openai/v1/chat/completions",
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
    assert denied({**GOOD, **extra}) == "unsupported_parameter"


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
        GroqSettings(api_key=bad, model_id="m")


@pytest.mark.parametrize("blank", ["", "   ", "\n"])
def test_settings_refuse_a_blank_key_or_model_id(blank):
    with pytest.raises(ValueError, match="api_key"):
        GroqSettings(api_key=blank, model_id="m")
    with pytest.raises(ValueError, match="model_id"):
        GroqSettings(api_key=KEY, model_id=blank)


@pytest.mark.parametrize(
    ("variable", "env"),
    [
        ("GROQ_API_KEY", {"GROQ_API_KEY": "abc\nX-Evil: 1", "TOLERANCE_ARENA_MODEL_ID": "m"}),
        ("TOLERANCE_ARENA_MODEL_ID", {"GROQ_API_KEY": KEY, "TOLERANCE_ARENA_MODEL_ID": "m\x00x"}),
    ],
)
def test_an_unusable_value_is_named_by_its_variable_and_never_shown(variable, env):
    with pytest.raises(InvalidCredentials) as caught:
        read_groq_settings(env)
    assert variable in str(caught.value)
    assert "X-Evil" not in str(caught.value) and "\x00" not in str(caught.value)


def test_a_key_with_a_stray_edge_newline_from_a_paste_is_read_stripped():
    settings = read_groq_settings({"GROQ_API_KEY": KEY + "\n", "TOLERANCE_ARENA_MODEL_ID": " m \n"})
    assert settings == GroqSettings(api_key=KEY, model_id="m")


# --- what the OpenAI client adds from its own environment --------------------------------------


def test_the_openai_organisation_and_project_headers_never_reach_groq(monkeypatch):
    monkeypatch.setenv("OPENAI_ORG_ID", "org-leaky")
    monkeypatch.setenv("OPENAI_PROJECT_ID", "proj-leaky")
    wire = Wire([text_chunks("hello")])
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
    """A valid request body of exactly ``size`` bytes."""
    base = json.dumps({**GOOD, "pad": ""}).encode()
    body = json.dumps({**GOOD, "pad": "x" * (size - len(base))}).encode()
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
    wire = Wire([text_chunks("never")])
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
    wire = Wire([tool_call_chunks("describe_problem", {}), text_chunks("done")])
    run_agent(wire)
    assert len(wire.bodies()) == 2
    for body in wire.bodies():
        assert body["max_completion_tokens"] == 2000
        assert body["temperature"] == 0.2


def test_the_sampling_parameters_are_one_named_constant():
    assert provider.MAX_OUTPUT_TOKENS == 2000
    assert dict(provider.SAMPLING) == {"max_completion_tokens": 2000, "temperature": 0.2}


def test_the_http_client_ignores_the_environment_and_follows_no_redirects(monkeypatch):
    seen: list[dict] = []
    real = httpx2.AsyncClient

    class Spy(real):
        def __init__(self, *args, **kwargs):
            seen.append(kwargs)
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(provider.httpx2, "AsyncClient", Spy)
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.invalid:3128")
    run_agent(Wire([text_chunks("hello")]))
    assert len(seen) == 1
    assert seen[0]["trust_env"] is False and seen[0]["follow_redirects"] is False
