# SPDX-License-Identifier: EUPL-1.2
"""The Groq provider and request admission (owner decision in .kiro/steering/tech.md).

Strands' ``OpenAIModel`` talks to Groq's OpenAI-compatible endpoint through an injected client. The
client has zero retries and no redirects, so every outbound request is one the admission hook saw.
The hook runs before a request is sent: it checks the endpoint, refuses the parameters Groq
answers with HTTP 400, and reserves one model request from the budget. A request it denies never
reaches the transport. The API key stays in the process environment: it is read once into a
settings object whose ``repr`` omits it, and no error message names its value.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from types import MappingProxyType

import httpx2
import openai
from strands.models.openai import OpenAIModel

from tolerance_arena.agents.budget import Budget, BudgetExhausted

GROQ_BASE_URL = "https://api.groq.com/openai/v1"
_HOST = "api.groq.com"
_PATH = "/openai/v1/chat/completions"
_KEY_VARIABLE = "GROQ_API_KEY"
_MODEL_VARIABLE = "TOLERANCE_ARENA_MODEL_ID"
_REFUSED_BODY_KEYS = frozenset(
    {"logprobs", "logit_bias", "top_logprobs", "prompt_cache_key", "prompt_cache_retention"}
)
_REFUSED_MESSAGE_KEYS = frozenset({"name", "reasoning_content", "reasoning"})
MAX_OUTPUT_TOKENS = 2000
MAX_INPUT_BYTES = 64 * 1024  # spec 8.6: the assembled input of one request
# Sent with every request and copied into the run record. Steering tech.md asks for low temperature.
SAMPLING = MappingProxyType({"max_completion_tokens": MAX_OUTPUT_TOKENS, "temperature": 0.2})
# The OpenAI client adds these from its own environment. They name an OpenAI account, not Groq's.
_FOREIGN_HEADERS = ("openai-organization", "openai-project")


class MissingCredentials(Exception):
    """A required environment variable is unset. The message names variables, never values."""


class InvalidCredentials(MissingCredentials):
    """A variable is set but its value cannot be used. The message names the variable only."""


class AdmissionDenied(Exception):
    """A request the controller refused to send. ``code`` is stable.

    ``budget_resource`` names the budget resource that was spent when that is the reason, so a
    caller tells a spent budget from any other refusal without reading the code text.
    """

    def __init__(self, code: str, message: str, *, budget_resource: str | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.budget_resource = budget_resource


def _usable(value: str) -> bool:
    """True for a non-blank, printable value with no edge whitespace: safe as a header value."""
    return bool(value) and value.isprintable() and value == value.strip()


@dataclass(frozen=True)
class GroqSettings:
    api_key: str = field(repr=False)
    model_id: str

    def __post_init__(self) -> None:
        # The key becomes an Authorization header, so a newline in it would add a header line.
        # The message names the field and never the value.
        for name in ("api_key", "model_id"):
            if not _usable(getattr(self, name)):
                raise ValueError(f"{name} must be non-blank, printable and without edge whitespace")


def read_groq_settings(env: Mapping[str, str]) -> GroqSettings:
    """Read the key and the explicit model id.

    A blank value counts as missing. A value with a control character inside counts as invalid.
    Whitespace at either end (a pasted newline) is dropped.
    """
    key = env.get(_KEY_VARIABLE, "").strip()
    model_id = env.get(_MODEL_VARIABLE, "").strip()
    pairs = ((_KEY_VARIABLE, key), (_MODEL_VARIABLE, model_id))
    missing = [
        name for name, value in ((_KEY_VARIABLE, key), (_MODEL_VARIABLE, model_id)) if not value
    ]
    if missing:
        raise MissingCredentials(f"AI actions are off: set {', '.join(missing)}")
    invalid = [name for name, value in pairs if not _usable(value)]
    if invalid:
        raise InvalidCredentials(
            f"AI actions are off: {', '.join(invalid)} holds a character it cannot contain"
        )
    return GroqSettings(api_key=key, model_id=model_id)


def _check_endpoint(request: httpx2.Request) -> None:
    url = request.url
    if request.method != "POST" or url.scheme != "https" or url.host != _HOST or url.path != _PATH:
        raise AdmissionDenied(
            "endpoint_not_allowed", f"only POST https://{_HOST}{_PATH} may be called"
        )


def _check_body(request: httpx2.Request) -> None:
    if len(request.content) > MAX_INPUT_BYTES:
        raise AdmissionDenied(
            "input_too_large", f"the request is over {MAX_INPUT_BYTES} bytes: nothing was sent"
        )
    try:
        body = json.loads(request.content)
    except (ValueError, TypeError) as exc:
        raise AdmissionDenied("unsupported_parameter", "the request body is not JSON") from exc
    if not isinstance(body, dict):
        raise AdmissionDenied("unsupported_parameter", "the request body is not a JSON object")
    refused = sorted(_REFUSED_BODY_KEYS & set(body))
    if refused or body.get("n", 1) != 1:
        raise AdmissionDenied(
            "unsupported_parameter", f"Groq refuses these parameters: {refused or ['n']}"
        )
    for message in body.get("messages", []):
        bad = sorted(_REFUSED_MESSAGE_KEYS & set(message)) if isinstance(message, dict) else []
        if bad:
            raise AdmissionDenied("unsupported_parameter", f"Groq refuses message fields: {bad}")


def admission_hook(budget: Budget) -> Callable[[httpx2.Request], Awaitable[None]]:
    """An async request hook: check the request, then reserve one model request, or raise."""

    async def admit(request: httpx2.Request) -> None:
        for name in _FOREIGN_HEADERS:
            request.headers.pop(name, None)
        _check_endpoint(request)
        _check_body(request)
        try:
            budget.reserve_model_request()
        except BudgetExhausted as exc:
            raise AdmissionDenied(
                f"{exc.resource}_exhausted",
                f"{exc.resource} exhausted: no further model request is sent",
                budget_resource=exc.resource,
            ) from exc

    return admit


@asynccontextmanager
async def groq_model(
    *,
    settings: GroqSettings,
    budget: Budget,
    transport: httpx2.AsyncBaseTransport | None = None,
) -> AsyncIterator[OpenAIModel]:
    """A Groq model with zero retries, no redirects and every request admitted by ``budget``.

    ``transport`` exists for tests; production uses the default network transport with zero
    transport retries. The caller owns the clients for the life of the ``async with`` block.
    """
    timeout = httpx2.Timeout(20.0, connect=5.0, read=20.0, write=10.0, pool=5.0)
    async with httpx2.AsyncClient(
        transport=transport or httpx2.AsyncHTTPTransport(retries=0),
        timeout=timeout,
        follow_redirects=False,
        trust_env=False,
        event_hooks={"request": [admission_hook(budget)]},
    ) as http_client:
        async with openai.AsyncOpenAI(
            api_key=settings.api_key,
            base_url=GROQ_BASE_URL,
            max_retries=0,
            timeout=timeout,
            http_client=http_client,
        ) as client:
            yield OpenAIModel(client=client, model_id=settings.model_id, params=dict(SAMPLING))
