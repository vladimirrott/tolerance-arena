# SPDX-License-Identifier: EUPL-1.2
"""The Groq provider and request admission (spec 8.8, owner decision in .kiro/steering/tech.md).

Strands' ``OpenAIModel`` talks to Groq's OpenAI-compatible endpoint through an injected client. The
client has zero retries and no redirects, so every outbound request is one the admission hook saw.
The hook runs before a request is sent: it checks the endpoint, the model and the parameter set
against the approved ones, refuses the parameters Groq answers with HTTP 400, and reserves one model
request from the budget. A request it denies never reaches the transport. The API key stays in the
process environment: it is read once into a settings object whose ``repr`` omits it, and no error
message names its value.

The HTTP layer is ``httpx2``, where the spec names ``httpx``. The locked ``openai`` 3.x requires
``httpx2`` (``Requires-Dist: httpx2``), annotates ``http_client`` as ``httpx2.AsyncClient`` and
builds its own timeouts from ``httpx2`` types. A plain ``httpx`` client passes through duck typing
in a mock run, but nothing supports that, so the hook and the transport stay on ``httpx2``.
"""

from __future__ import annotations

import base64
import binascii
import json
import re
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

import httpx2
import openai
from strands.models.openai import OpenAIModel

from tolerance_arena import sketch_input
from tolerance_arena.agents.budget import Budget, BudgetExhausted

GROQ_BASE_URL = "https://api.groq.com/openai/v1"
_HOST = "api.groq.com"
_PATH = "/openai/v1/chat/completions"
_KEY_VARIABLE = "GROQ_API_KEY"
_MODEL_VARIABLE = "TOLERANCE_ARENA_MODEL_ID"
_EFFORT_VARIABLE = "TOLERANCE_ARENA_REASONING_EFFORT"
# Owner decision of 2026-11-30, which supersedes the model list of spec v1.4 section 8.8: the one
# allowed model is a Groq PREVIEW model, which Groq may retire on short notice. The allowlist is
# this one constant, so a retirement is a one-line change and recorded runs replay offline.
DEFAULT_MODEL_ID = "qwen/qwen3.8-27b"
ALLOWED_MODELS = frozenset({DEFAULT_MODEL_ID})
ALLOWED_EFFORTS = frozenset({"none", "default", "low", "medium", "high"})
# Each role's manifest is pinned by its own test. The admission hook accepts the union, because
# it sees the wire and not the role; the factory is what keeps a role to its own tools.
FAILURE_ANALYST_TOOL_NAMES = frozenset({"evaluate_scenarios", "read_evidence", "FailureAnalysis"})
OMISSION_TOOL_NAMES = frozenset({"propose_contributors", "OmissionSubmission"})
FIXTURE_BUILDER_TOOL_NAMES = frozenset({"FixtureProposal"})
REPAIR_TOOL_NAMES = frozenset(
    {"describe_problem", "read_evidence", "propose_revision", "RepairSubmission"}
)
ALLOWED_TOOL_NAMES = (
    FAILURE_ANALYST_TOOL_NAMES
    | OMISSION_TOOL_NAMES
    | FIXTURE_BUILDER_TOOL_NAMES
    | REPAIR_TOOL_NAMES
)

# An untested starting choice: a live smoke test tunes it.
DEFAULT_REASONING_EFFORT = "low"
# ``include_reasoning`` belongs to other Groq models, and Groq documents it as mutually exclusive
# with ``reasoning_format``, which this model needs.
_REFUSED_BODY_KEYS = frozenset(
    {
        "logprobs",
        "logit_bias",
        "top_logprobs",
        "prompt_cache_key",
        "prompt_cache_retention",
        "include_reasoning",
    }
)
_REFUSED_MESSAGE_KEYS = frozenset({"name", "reasoning_content", "reasoning"})
MAX_OUTPUT_TOKENS = 2000
MAX_INPUT_BYTES = 64 * 1024  # spec 8.6: the assembled input of one request
# The one vision request of the sketch step (issue 24) carries an image of at most
# ``sketch_input.MAX_IMAGE_BYTES``, which base64 grows by a third. The bound holds that image and
# the two text parts, and stays under Groq's 20 MB request limit for an image request.
MAX_IMAGE_REQUEST_BYTES = 6 * 1024 * 1024
# Spec 8.8: the provider answers in one piece. UI progress comes from controller events instead.
STREAM = False
# Sent with every request and copied into the run record. ``extra_body`` is the OpenAI client's
# way to add a provider field: it lands as ``reasoning_format`` at the top level of the body.
# Groq requires ``parsed`` or ``hidden`` when tools are used, and ``raw`` answers HTTP 400. Hidden
# keeps the thinking out of the response, so no reasoning text can reach a record or a replay.
# Steering tech.md asks for low temperature. The model supports parallel tool calls, but the
# gateway and the budget accounting are sequential by design, so they stay off. Thinking tokens
# count against ``max_completion_tokens``; Groq allows 16,384, and a live test tunes the 2,000.
SAMPLING: Mapping[str, Any] = MappingProxyType(
    {
        "max_completion_tokens": MAX_OUTPUT_TOKENS,
        "temperature": 0.2,
        "parallel_tool_calls": False,
        "extra_body": MappingProxyType({"reasoning_format": "hidden"}),
    }
)
# The sketch step's one vision request (issue 24): a plain-text transcription, so temperature is 0
# and the request carries no tool and no tool parameter. Everything else is the approved set.
VISION_TEMPERATURE = 0.0
VISION_SAMPLING: Mapping[str, Any] = MappingProxyType(
    {
        "max_completion_tokens": MAX_OUTPUT_TOKENS,
        "temperature": VISION_TEMPERATURE,
        "extra_body": MappingProxyType({"reasoning_format": "hidden"}),
    }
)
_VISION_BODY_KEYS = frozenset(
    {"model", "messages", "stream", "reasoning_effort"}
    | (VISION_SAMPLING.keys() - {"extra_body"})
    | VISION_SAMPLING["extra_body"].keys()
)
_DATA_URL = re.compile(r"data:image/(png|jpeg);base64,([A-Za-z0-9+/]+={0,2})")
# The parameters the admission hook accepts besides the model and the messages: what the model
# object sends, written the way they appear in the request body.
_BODY_KEYS = frozenset(
    {"model", "messages", "stream", "reasoning_effort", "tools", "tool_choice"}
    | (SAMPLING.keys() - {"extra_body"})
    | SAMPLING["extra_body"].keys()
)
_AUTO_CHOICES = frozenset({"auto", "required"})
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
    model_id: str = DEFAULT_MODEL_ID
    reasoning_effort: str = DEFAULT_REASONING_EFFORT

    def __post_init__(self) -> None:
        # The key becomes an Authorization header, so a newline in it would add a header line.
        # The messages name the field and never the value.
        for name in ("api_key", "model_id", "reasoning_effort"):
            if not _usable(getattr(self, name)):
                raise ValueError(f"{name} must be non-blank, printable and without edge whitespace")
        if self.model_id not in ALLOWED_MODELS:
            raise ValueError("model_id is not on the model allowlist")
        if self.reasoning_effort not in ALLOWED_EFFORTS:
            raise ValueError("reasoning_effort is not one of none, default, low, medium or high")


def read_groq_settings(env: Mapping[str, str]) -> GroqSettings:
    """Read the key, the optional model id and the optional reasoning effort.

    The key is required and a blank key counts as missing. A blank model or effort means the
    default. A value with a control character inside, or one outside its allowlist, counts as
    invalid and the message names the variable only. Whitespace at either end (a pasted newline)
    is dropped.
    """
    key = env.get(_KEY_VARIABLE, "").strip()
    if not key:
        raise MissingCredentials(f"AI actions are off: set {_KEY_VARIABLE}")
    model_id = env.get(_MODEL_VARIABLE, "").strip() or DEFAULT_MODEL_ID
    effort = env.get(_EFFORT_VARIABLE, "").strip() or DEFAULT_REASONING_EFFORT
    invalid = [
        name
        for name, value, allowed in (
            (_KEY_VARIABLE, key, None),
            (_MODEL_VARIABLE, model_id, ALLOWED_MODELS),
            (_EFFORT_VARIABLE, effort, ALLOWED_EFFORTS),
        )
        if not _usable(value) or (allowed is not None and value not in allowed)
    ]
    if invalid:
        raise InvalidCredentials(
            f"AI actions are off: {', '.join(invalid)} holds a value it cannot have"
        )
    return GroqSettings(api_key=key, model_id=model_id, reasoning_effort=effort)


def _fixed_params() -> dict[str, Any]:
    """A plain, mutable copy of ``SAMPLING``."""
    params = {key: value for key, value in SAMPLING.items() if key != "extra_body"}
    params["extra_body"] = dict(SAMPLING["extra_body"])
    return params


def model_params(settings: GroqSettings) -> dict[str, Any]:
    """The ``params`` of the model object: the fixed sampling set plus the chosen effort."""
    return {**_fixed_params(), "reasoning_effort": settings.reasoning_effort}


def vision_model_params(settings: GroqSettings) -> dict[str, Any]:
    """The ``params`` of the vision model: temperature 0 and the approved reasoning parameters."""
    params = {key: value for key, value in VISION_SAMPLING.items() if key != "extra_body"}
    params["extra_body"] = dict(VISION_SAMPLING["extra_body"])
    return {**params, "reasoning_effort": settings.reasoning_effort}


def sampling_for(settings: GroqSettings | None) -> dict[str, Any]:
    """What one request carries, for the run record. Without settings the effort is ``None``."""
    return {
        "model": settings.model_id if settings else None,
        **_fixed_params(),
        "reasoning_effort": settings.reasoning_effort if settings else None,
        "stream": STREAM,
    }


def _check_endpoint(request: httpx2.Request) -> None:
    url = request.url
    plain = url.port in (None, 443) and not url.userinfo and not url.query
    if (
        request.method != "POST"
        or url.scheme != "https"
        or url.host != _HOST
        or url.path != _PATH
        or not plain
    ):
        raise AdmissionDenied(
            "endpoint_not_allowed", f"only POST https://{_HOST}{_PATH} may be called"
        )


def _parse_body(request: httpx2.Request, limit: int = MAX_INPUT_BYTES) -> dict[str, Any]:
    if len(request.content) > limit:
        raise AdmissionDenied(
            "input_too_large", f"the request is over {limit} bytes: nothing was sent"
        )
    try:
        body = json.loads(request.content)
    except (ValueError, TypeError) as exc:
        raise AdmissionDenied("unsupported_parameter", "the request body is not JSON") from exc
    if not isinstance(body, dict):
        raise AdmissionDenied("unsupported_parameter", "the request body is not a JSON object")
    return body


def _same(value: Any, expected: Any) -> bool:
    """Equal and of the same type, so ``0`` is not ``False`` and ``2000.0`` is not ``2000``."""
    return type(value) is type(expected) and value == expected


def _check_model(body: Mapping[str, Any]) -> None:
    model = body.get("model")
    if not isinstance(model, str) or model not in ALLOWED_MODELS:
        raise AdmissionDenied("model_not_allowed", "the request names a model that is not allowed")


def _check_parameters(
    body: Mapping[str, Any], settings: GroqSettings | None, *, vision: bool = False
) -> None:
    sampling = VISION_SAMPLING if vision else SAMPLING
    unknown = sorted(set(body) - (_VISION_BODY_KEYS if vision else _BODY_KEYS))
    if unknown:
        raise AdmissionDenied(
            "unsupported_parameter", f"parameters outside the approved set: {unknown}"
        )
    expected: dict[str, Any] = {
        key: value for key, value in sampling.items() if key != "extra_body"
    }
    expected.update(sampling["extra_body"])
    expected["stream"] = STREAM
    if settings is not None:
        expected["reasoning_effort"] = settings.reasoning_effort
    for key in sorted(expected):
        if key not in body or not _same(body[key], expected[key]):
            raise AdmissionDenied(
                "unsupported_parameter", f"parameter {key} is missing or not the approved value"
            )
    effort = body.get("reasoning_effort")
    if not isinstance(effort, str) or effort not in ALLOWED_EFFORTS:
        raise AdmissionDenied(
            "unsupported_parameter", "parameter reasoning_effort is missing or not approved"
        )


def _is_function_declaration(tool: Any) -> bool:
    function = tool.get("function") if isinstance(tool, dict) else None
    return (
        isinstance(tool, dict)
        and set(tool) == {"type", "function"}
        and tool["type"] == "function"
        and isinstance(function, dict)
        and function.get("name") in ALLOWED_TOOL_NAMES
    )


def _is_tool_choice(choice: Any) -> bool:
    if isinstance(choice, str):
        return choice in _AUTO_CHOICES
    return (
        isinstance(choice, dict)
        and set(choice) == {"type", "function"}
        and choice["type"] == "function"
        and isinstance(choice["function"], dict)
        and set(choice["function"]) == {"name"}
        and choice["function"]["name"] in ALLOWED_TOOL_NAMES
    )


def _check_tools(body: Mapping[str, Any]) -> None:
    tools = body.get("tools", [])
    if not isinstance(tools, list) or not all(_is_function_declaration(tool) for tool in tools):
        raise AdmissionDenied(
            "unsupported_parameter", "tools must be local function declarations only"
        )
    if "tool_choice" in body and not _is_tool_choice(body["tool_choice"]):
        raise AdmissionDenied(
            "unsupported_parameter", "tool_choice must be auto, required or one named function"
        )


def _check_messages(body: Mapping[str, Any]) -> None:
    messages = body.get("messages")
    if not isinstance(messages, list):
        raise AdmissionDenied("unsupported_parameter", "the request has no message list")
    for message in messages:
        bad = sorted(_REFUSED_MESSAGE_KEYS & set(message)) if isinstance(message, dict) else []
        if bad:
            raise AdmissionDenied("unsupported_parameter", f"Groq refuses message fields: {bad}")


def _refuse_images(body: Mapping[str, Any]) -> None:
    """Only the vision profile may carry an image; every other request is text."""
    for message in body.get("messages", ()):
        content = message.get("content") if isinstance(message, dict) else None
        blocks = content if isinstance(content, list) else ()
        if any(isinstance(b, dict) and b.get("type") == "image_url" for b in blocks):
            raise AdmissionDenied(
                "image_not_allowed", "an image is allowed only in the sketch vision request"
            )


def _text_within_bound(value: Any) -> bool:
    return isinstance(value, str) and len(value.encode("utf-8")) <= MAX_INPUT_BYTES


def _check_image_url(image_url: Any) -> None:
    if not isinstance(image_url, dict) or set(image_url) != {"url"}:
        raise AdmissionDenied(
            "image_not_allowed", "an image block holds one url and no other field"
        )
    url = image_url["url"]
    match = _DATA_URL.fullmatch(url) if isinstance(url, str) else None
    if match is None:
        raise AdmissionDenied(
            "image_not_allowed", "the image must be a base64 PNG or JPEG data URL"
        )
    try:
        data = base64.b64decode(match[2], validate=True)
    except binascii.Error as exc:
        raise AdmissionDenied("image_not_allowed", "the image is not valid base64") from exc
    if len(data) > sketch_input.MAX_IMAGE_BYTES or sketch_input.detect_format(data) != match[1]:
        raise AdmissionDenied(
            "image_not_allowed",
            f"the image is over {sketch_input.MAX_IMAGE_BYTES} bytes "
            f"or is not the {match[1]} it claims",
        )


def _check_vision_messages(body: Mapping[str, Any]) -> None:
    """One optional system text, then one user message of one text block and one image block."""
    messages = body.get("messages")
    shape = "the vision request is an optional system text and one user text-and-image message"
    if not isinstance(messages, list) or not 1 <= len(messages) <= 2:
        raise AdmissionDenied("unsupported_parameter", shape)
    *system, last = messages
    for message in messages:
        if not isinstance(message, dict) or set(message) != {"role", "content"}:
            raise AdmissionDenied("unsupported_parameter", shape)
    if system and (system[0]["role"] != "system" or not _text_within_bound(system[0]["content"])):
        raise AdmissionDenied("unsupported_parameter", shape)
    content = last["content"]
    if last["role"] != "user" or not isinstance(content, list) or len(content) != 2:
        raise AdmissionDenied("unsupported_parameter", shape)
    text, image = content
    if (
        not isinstance(text, dict)
        or set(text) != {"type", "text"}
        or text["type"] != "text"
        or not _text_within_bound(text["text"])
        or not isinstance(image, dict)
        or set(image) != {"type", "image_url"}
        or image["type"] != "image_url"
    ):
        raise AdmissionDenied("unsupported_parameter", shape)
    _check_image_url(image["image_url"])


def _check_body(
    request: httpx2.Request, settings: GroqSettings | None = None, *, vision: bool = False
) -> None:
    body = _parse_body(request, MAX_IMAGE_REQUEST_BYTES if vision else MAX_INPUT_BYTES)
    if "response_format" in body and body.get("tools"):
        raise AdmissionDenied(
            "response_format_with_tools",
            "Groq cannot combine native JSON Schema output with tools: nothing was sent",
        )
    refused = sorted(_REFUSED_BODY_KEYS & set(body))
    if refused or body.get("n", 1) != 1:
        raise AdmissionDenied(
            "unsupported_parameter", f"Groq refuses these parameters: {refused or ['n']}"
        )
    _check_model(body)
    _check_parameters(body, settings, vision=vision)
    if vision:
        _check_messages(body)
        _check_vision_messages(body)
        return
    _check_tools(body)
    _check_messages(body)
    _refuse_images(body)


def admission_hook(
    budget: Budget, settings: GroqSettings | None = None, *, vision: bool = False
) -> Callable[[httpx2.Request], Awaitable[None]]:
    """An async request hook: check the request, then reserve one model request, or raise.

    With ``settings`` the hook also pins the reasoning effort of this run. Without them it accepts
    any allowlisted effort. The model has one allowlisted value, so it needs no pin.

    ``vision=True`` admits the sketch step's one request instead: temperature 0, no tool and one
    PNG or JPEG data URL, under its own size bound. The default profile refuses every image.
    """

    async def admit(request: httpx2.Request) -> None:
        for name in _FOREIGN_HEADERS:
            request.headers.pop(name, None)
        _check_endpoint(request)
        _check_body(request, settings, vision=vision)
        try:
            budget.reserve_model_request()
        except BudgetExhausted as exc:
            raise AdmissionDenied(
                f"{exc.resource}_exhausted",
                f"{exc.resource} exhausted: no further model request is sent",
                budget_resource=exc.resource,
            ) from exc

    return admit


class VisionOpenAIModel(OpenAIModel):
    """``OpenAIModel`` with the two request changes an image block needs, and nothing more.

    Strands' own image block carries a ``format`` key beside the URL, which the Groq documentation
    does not show, so this builder sends the documented ``{"url": data URL}`` only. An empty tool
    list is dropped from the body: the vision request has no tool and no ``tools`` field.
    """

    @classmethod
    def format_request_message_content(cls, content: Any, **kwargs: Any) -> dict[str, Any]:
        if "image" in content:
            mime = {"png": "image/png", "jpeg": "image/jpeg"}.get(content["image"]["format"])
            if mime is None:
                raise TypeError("only png and jpeg images are sent")
            data = base64.b64encode(content["image"]["source"]["bytes"]).decode("ascii")
            return {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{data}"}}
        return super().format_request_message_content(content, **kwargs)

    def format_request(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        request = super().format_request(*args, **kwargs)
        if not request.get("tools"):
            request.pop("tools", None)
        return request


@asynccontextmanager
async def groq_model(
    *,
    settings: GroqSettings,
    budget: Budget,
    transport: httpx2.AsyncBaseTransport | None = None,
    vision: bool = False,
) -> AsyncIterator[OpenAIModel]:
    """A Groq model with zero retries, no redirects and every request admitted by ``budget``.

    ``vision`` selects the sketch step's profile: its model builds the image block and its hook
    admits that one request shape. ``transport`` exists for tests; production uses the default
    network transport with zero transport retries. The caller owns the clients for the life of
    the ``async with`` block.
    """
    timeout = httpx2.Timeout(20.0, connect=5.0, read=20.0, write=10.0, pool=5.0)
    async with httpx2.AsyncClient(
        transport=transport or httpx2.AsyncHTTPTransport(retries=0),
        timeout=timeout,
        follow_redirects=False,
        trust_env=False,
        event_hooks={"request": [admission_hook(budget, settings, vision=vision)]},
    ) as http_client:
        async with openai.AsyncOpenAI(
            api_key=settings.api_key,
            base_url=GROQ_BASE_URL,
            max_retries=0,
            timeout=timeout,
            http_client=http_client,
        ) as client:
            model_class = VisionOpenAIModel if vision else OpenAIModel
            yield model_class(
                client=client,
                model_id=settings.model_id,
                stream=STREAM,
                params=vision_model_params(settings) if vision else model_params(settings),
            )
