# SPDX-License-Identifier: EUPL-1.2
"""A scripted model for the agent tests: no network, no provider, fully deterministic.

It replays prepared turns and records everything it was asked, so a test can inspect the system
prompt, the tool declarations and the messages the runtime sent.
"""

from __future__ import annotations

import copy
import json
from collections.abc import AsyncIterator
from typing import Any

from strands.models.model import Model


class ScriptedModel(Model):
    """Yields one prepared turn per ``stream`` call. A turn is a list of events or an exception."""

    def __init__(self, turns: list[Any]) -> None:
        self.turns = list(turns)
        self.requests: list[dict[str, Any]] = []

    def update_config(self, **model_config: Any) -> None:
        return None

    def get_config(self) -> dict[str, Any]:
        return {"model_id": "scripted"}

    async def structured_output(self, output_model, prompt, system_prompt=None, **kwargs):
        raise NotImplementedError("the scripted model answers through tool calls only")
        yield  # pragma: no cover - marks this function as an async generator

    async def stream(
        self, messages, tool_specs=None, system_prompt=None, **kwargs: Any
    ) -> AsyncIterator[dict[str, Any]]:
        self.requests.append(
            {
                "messages": copy.deepcopy(messages),
                "tool_specs": copy.deepcopy(tool_specs),
                "system_prompt": system_prompt,
            }
        )
        if not self.turns:
            raise AssertionError("the runtime asked for more model turns than the test scripted")
        turn = self.turns.pop(0)
        if isinstance(turn, BaseException):
            raise turn
        for event in turn:
            yield event


USAGE = {"inputTokens": 10, "outputTokens": 5, "totalTokens": 15}


def tool_call(name: str, arguments: Any, tool_use_id: str = "call-1") -> list[dict[str, Any]]:
    """One assistant turn that calls a single tool with ``arguments`` (any JSON value)."""
    return [
        {"messageStart": {"role": "assistant"}},
        {"contentBlockStart": {"start": {"toolUse": {"toolUseId": tool_use_id, "name": name}}}},
        {"contentBlockDelta": {"delta": {"toolUse": {"input": json.dumps(arguments)}}}},
        {"contentBlockStop": {}},
        {"messageStop": {"stopReason": "tool_use"}},
        {"metadata": {"usage": USAGE, "metrics": {"latencyMs": 1}}},
    ]


def say(text: str) -> list[dict[str, Any]]:
    """One assistant turn that ends the conversation with plain text."""
    return [
        {"messageStart": {"role": "assistant"}},
        {"contentBlockStart": {"start": {}}},
        {"contentBlockDelta": {"delta": {"text": text}}},
        {"contentBlockStop": {}},
        {"messageStop": {"stopReason": "end_turn"}},
        {"metadata": {"usage": USAGE, "metrics": {"latencyMs": 1}}},
    ]


def refused(stop_reason: str) -> list[dict[str, Any]]:
    """One assistant turn the provider cut off, for example ``content_filtered``."""
    return [
        {"messageStart": {"role": "assistant"}},
        {"contentBlockStart": {"start": {}}},
        {"contentBlockDelta": {"delta": {"text": ""}}},
        {"contentBlockStop": {}},
        {"messageStop": {"stopReason": stop_reason}},
        {"metadata": {"usage": USAGE, "metrics": {"latencyMs": 1}}},
    ]
