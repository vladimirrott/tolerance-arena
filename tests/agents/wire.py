# SPDX-License-Identifier: EUPL-1.2
"""A fake Groq on the wire: an httpx2 mock transport that records every request it receives.

Nothing leaves the process. The tests count the requests that really reach the transport, which
is the only honest count of provider sends. Spec 8.8 fixes ``stream`` at false, so every scripted
answer is one non-streaming chat completion.
"""

from __future__ import annotations

import json
from typing import Any

import httpx2

USAGE = {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}


def _completion(message: dict[str, Any], finish: str) -> dict[str, Any]:
    return {
        "id": "chatcmpl-test",
        "object": "chat.completion",
        "created": 0,
        "model": "m",
        "choices": [{"index": 0, "message": message, "finish_reason": finish}],
        "usage": USAGE,
    }


def tool_call_response(
    name: str, arguments: Any, call_id: str = "call_1", *, reasoning: str | None = None
) -> dict[str, Any]:
    call = {
        "id": call_id,
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(arguments)},
    }
    message: dict[str, Any] = {"role": "assistant", "content": None, "tool_calls": [call]}
    if reasoning is not None:
        message["reasoning"] = reasoning  # a hidden-format answer has none; a model may send it
    return _completion(message, "tool_calls")


def text_response(text: str, *, reasoning: str | None = None) -> dict[str, Any]:
    message: dict[str, Any] = {"role": "assistant", "content": text}
    if reasoning is not None:
        message["reasoning"] = reasoning
    return _completion(message, "stop")


class Wire:
    """Replays scripted responses. An item is a completion dict, a Response or an exception."""

    def __init__(self, responses: list[Any]) -> None:
        self.responses = list(responses)
        self.requests: list[httpx2.Request] = []

    def transport(self) -> httpx2.MockTransport:
        return httpx2.MockTransport(self._handle)

    def _handle(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        if not self.responses:
            raise AssertionError("the client sent more requests than the test scripted")
        item = self.responses.pop(0)
        if isinstance(item, BaseException):
            raise item
        if isinstance(item, httpx2.Response):
            return item
        return httpx2.Response(200, json=item)

    def bodies(self) -> list[dict[str, Any]]:
        return [json.loads(r.content) for r in self.requests]
