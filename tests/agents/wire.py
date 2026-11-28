# SPDX-License-Identifier: EUPL-1.2
"""A fake Groq on the wire: an httpx2 mock transport that records every request it receives.

Nothing leaves the process. The tests count the requests that really reach the transport, which
is the only honest count of provider sends.
"""

from __future__ import annotations

import json
from typing import Any

import httpx2

_BASE = {"id": "chatcmpl-test", "object": "chat.completion.chunk", "created": 0, "model": "m"}


def _chunk(delta: dict[str, Any], finish: str | None = None) -> dict[str, Any]:
    return {**_BASE, "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}


def _usage() -> dict[str, Any]:
    usage = {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}
    return {**_BASE, "choices": [], "usage": usage}


def tool_call_chunks(name: str, arguments: Any, call_id: str = "call_1") -> list[dict[str, Any]]:
    call = {
        "index": 0,
        "id": call_id,
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(arguments)},
    }
    return [
        _chunk({"role": "assistant", "tool_calls": [call]}),
        _chunk({}, "tool_calls"),
        _usage(),
    ]


def text_chunks(text: str) -> list[dict[str, Any]]:
    return [_chunk({"role": "assistant", "content": text}), _chunk({}, "stop"), _usage()]


def sse(chunks: list[dict[str, Any]]) -> bytes:
    body = "".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n"
    return body.encode()


class Wire:
    """Replays scripted responses. An item is chunks (a 200 stream), a Response or an exception."""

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
        return httpx2.Response(
            200, headers={"content-type": "text/event-stream"}, content=sse(item)
        )

    def bodies(self) -> list[dict[str, Any]]:
        return [json.loads(r.content) for r in self.requests]
