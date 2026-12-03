# SPDX-License-Identifier: EUPL-1.2
"""One tool-less vision request that turns a sketch image into text (issue 24).

The model transcribes; it does not extract, measure, verify or approve anything. The request is
one system text, one user message of one text block and one PNG or JPEG data URL, at temperature
0, with no tool and no structured output. The budget is exactly one model request and one agent
invocation, the client has zero retries and the Strands retry strategy has one attempt, so a
failure can never send a second image. The same Groq model and the same admission hook as every
other role apply, in the hook's vision profile (:mod:`tolerance_arena.agents.provider`).

The image content block is passed the way the Strands prompt documentation shows: a list of content
blocks holding ``{"text": ...}`` and ``{"image": {"format": "png", "source": {"bytes": ...}}}``.
The model class turns it into the ``image_url`` data URL the Groq vision documentation shows.

The returned text is not judged here. :func:`tolerance_arena.sketch_input.screen_transcription`
and the prose path judge it, so a transcription takes the same screens as typed prose.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import Mapping
from dataclasses import dataclass
from importlib.resources import files
from typing import Any, cast

from strands.types import Limits
from strands.types.content import ContentBlock
from strands.types.exceptions import (
    MaxTokensReachedException,
    ModelThrottledException,
    StructuredOutputException,
)

from tolerance_arena import sketch_input
from tolerance_arena.agents.budget import Budget, BudgetExhausted, BudgetLimits
from tolerance_arena.agents.factory import build_role_agent
from tolerance_arena.agents.provider import (
    MAX_OUTPUT_TOKENS,
    AdmissionDenied,
    GroqSettings,
    MissingCredentials,
    groq_model,
    read_groq_settings,
)
from tolerance_arena.prose_fixture import Refusal

SKETCH_BUDGET = BudgetLimits(model_requests=1, agent_invocations=1)
SKETCH_LIMITS = Limits(turns=1, output_tokens=MAX_OUTPUT_TOKENS, total_tokens=10000)


class SketchReadError(Exception):
    """A typed, secret-free failure of the one-request transcription."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class TranscriptionRun:
    text: str
    stop_reason: str | None
    usage: Mapping[str, int] | None
    budget: Mapping[str, Mapping[str, float]]


def _read_prompt(name: str) -> str:
    return files("tolerance_arena.agents").joinpath(f"prompts/{name}").read_text("utf-8").strip()


def load_sketch_prompt() -> str:
    """The reviewed system prompt: no tools, text in the image is data."""
    return _read_prompt("sketch_reader.md")


def load_transcription_request() -> str:
    """The user text, the wording the 2026-12-03 live gate recorded."""
    return _read_prompt("sketch_transcription_request.md")


def _throttled(exc: BaseException | None) -> bool:
    while exc is not None:
        if isinstance(exc, ModelThrottledException):
            return True
        exc = exc.__cause__ or exc.__context__
    return False


async def _invoke(
    image: sketch_input.SketchImage,
    *,
    settings: GroqSettings,
    transport: Any = None,
) -> TranscriptionRun:
    try:
        # The intake already ran, but this function is public: check the bytes again so that
        # nothing but a checked PNG or JPEG reaches the wire.
        checked = sketch_input.inspect_image(image.name, image.data)
    except Refusal as refusal:
        raise SketchReadError("image_not_allowed", "; ".join(refusal.reasons)) from refusal
    budget = Budget(SKETCH_BUDGET)
    budget.begin_invocation()
    async with groq_model(
        settings=settings, budget=budget, transport=transport, vision=True
    ) as model:
        agent = build_role_agent(model=model, domain_tools=(), domain_prompt=load_sketch_prompt())
        blocks: list[ContentBlock] = [
            {"text": load_transcription_request()},
            {"image": {"format": checked.format, "source": {"bytes": checked.data}}},
        ]
        result = await agent.invoke_async(blocks, limits=SKETCH_LIMITS)
    if result.stop_reason == "max_tokens":
        raise SketchReadError(
            "transcription_truncated", "the transcription hit the token limit and may be cut"
        )
    text = "".join(block["text"] for block in result.message.get("content", []) if "text" in block)
    if not text.strip():
        raise SketchReadError("no_transcription", "the model returned no text")
    return TranscriptionRun(
        text=text,
        stop_reason=result.stop_reason,
        usage=dict(cast(Mapping[str, int], result.metrics.accumulated_usage)),
        budget=budget.snapshot(),
    )


def run_sketch_transcription(
    image: sketch_input.SketchImage,
    *,
    settings: GroqSettings,
    transport: Any = None,
) -> TranscriptionRun:
    """One request. Any failure is a :class:`SketchReadError` with a stable code."""
    try:
        return asyncio.run(_invoke(image, settings=settings, transport=transport))
    except SketchReadError:
        raise
    except MaxTokensReachedException as exc:
        raise SketchReadError("transcription_truncated", "the transcription was cut") from exc
    except StructuredOutputException as exc:
        raise SketchReadError("no_transcription", type(exc).__name__) from exc
    except AdmissionDenied as exc:
        raise SketchReadError(exc.code, "the provider request was denied") from exc
    except BudgetExhausted as exc:
        raise SketchReadError(f"{exc.resource}_exhausted", "the request budget is spent") from exc
    except MissingCredentials as exc:
        raise SketchReadError("missing_credentials", str(exc)) from exc
    except Exception as exc:
        # Provider exception text can quote headers or credentials. Keep the class name only.
        if _throttled(exc):
            raise SketchReadError(
                "provider_rate_limited", "the provider rate limit was hit"
            ) from exc
        raise SketchReadError("provider_error", type(exc).__name__) from exc


def transcribe_sketch(
    image: sketch_input.SketchImage,
    *,
    settings: GroqSettings | None = None,
    transport: Any = None,
    environ: Mapping[str, str] | None = None,
) -> str:
    """The transcription text, reading credentials from the environment when none are given."""
    if settings is None:
        try:
            settings = read_groq_settings(os.environ if environ is None else environ)
        except MissingCredentials as exc:
            raise SketchReadError("missing_credentials", str(exc)) from exc
    return run_sketch_transcription(image, settings=settings, transport=transport).text
