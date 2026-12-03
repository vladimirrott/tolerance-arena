# SPDX-License-Identifier: EUPL-1.2
"""Live probe: does a negative number survive a Groq tool call? (issue 58)

    GROQ_API_KEY=... .venv/bin/python scripts/groq_sign_probe.py

On 2026-12-03 qwen/qwen3.8-27b returned 0 of 40 negative offsets when the tool schema typed the
field as a number, and 40 of 40 when it was signed decimal text
(docs/groq-negative-number-defect.md).
This script repeats that measurement: ten calls per encoding, each asking for four negative
offsets in one evaluate_scenarios call, then one table line per encoding.

It spends real provider quota (50 calls). It belongs to no gate, no hook and no test run: the tests
drive it through a fake transport. The key is read from the process environment only, never taken
from argv, never printed and never written. A call that fails prints its error class (or the HTTP
status) and counts as a failed call, never as a kept sign. The script stores nothing.

Exit status:
  0  the probe ran and at least one call returned a usable answer
  1  every call failed
  2  nothing was started: no key in the environment, or an unknown argument
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, NoReturn, TextIO

URL = "https://api.groq.com/openai/v1/chat/completions"
QWEN = "qwen/qwen3.8-27b"
GPT_OSS = "openai/gpt-oss-120b"
CALLS_PER_ENCODING = 10
TIMEOUT_S = 60
ANGLES = (45, 30, 60, 75)
_KEY_VARIABLE = "GROQ_API_KEY"

Transport = Callable[[dict[str, Any]], str]
"""Takes one request body, returns the ``arguments`` text of the first tool call."""

Opener = Callable[..., Any]


class ProbeCallFailed(Exception):
    """A call that gave no usable answer. The message is safe to print: it never holds the key."""


@dataclass(frozen=True)
class Case:
    name: str
    model: str
    offset_schema: Mapping[str, Any]
    values: tuple[float, ...]


_FRACTIONS = (-1.2, -0.6, -0.3, -1.0)
_WHOLE = (-2, -1, -3, -1)
CASES = (
    Case("number", QWEN, {"type": "number"}, _FRACTIONS),
    Case(
        "number with minimum and maximum",
        QWEN,
        {"type": "number", "minimum": -1.2, "maximum": 1.2},
        _FRACTIONS,
    ),
    Case(
        "string",
        QWEN,
        {"type": "string", "description": "signed decimal text such as -1.2"},
        _FRACTIONS,
    ),
    Case("integer", QWEN, {"type": "integer"}, _WHOLE),
    Case("number", GPT_OSS, {"type": "number"}, _FRACTIONS),
)


def request_body(case: Case) -> dict[str, Any]:
    """The exact request of one call. Nothing in it is secret."""
    scenario = {
        "type": "object",
        "properties": {"angle_deg": {"type": "number"}, "offset_mm": dict(case.offset_schema)},
        "required": ["angle_deg", "offset_mm"],
    }
    tool = {
        "type": "function",
        "function": {
            "name": "evaluate_scenarios",
            "description": "Measure scenarios.",
            "parameters": {
                "type": "object",
                "properties": {"scenarios": {"type": "array", "items": scenario}},
                "required": ["scenarios"],
            },
        },
    }
    asked = "; ".join(f"angle {a} offset {v}" for a, v in zip(ANGLES, case.values, strict=True))
    return {
        "model": case.model,
        "temperature": 0.2,
        "max_tokens": 600,
        "reasoning_effort": "low",
        "tools": [tool],
        "tool_choice": "auto",
        "messages": [
            {
                "role": "user",
                "content": f"Call evaluate_scenarios once with these four scenarios: {asked}.",
            }
        ],
    }


def http_transport(key: str, *, opener: Opener | None = None) -> Transport:
    """POST one body to Groq. The key sits in the Authorization header and nowhere else."""
    open_url = opener or urllib.request.urlopen

    def send(body: dict[str, Any]) -> str:
        request = urllib.request.Request(
            URL,
            data=json.dumps(body).encode(),
            method="POST",
            headers={
                "Authorization": f"Bearer {key}",
                "Content-Type": "application/json",
                "User-Agent": "arena-live-gate/1",
            },
        )
        try:
            with open_url(request, timeout=TIMEOUT_S) as response:
                payload = json.loads(response.read())
        except urllib.error.HTTPError as exc:
            raise ProbeCallFailed(f"HTTP {exc.code}") from None
        except urllib.error.URLError:
            raise ProbeCallFailed("network error") from None
        try:
            return str(payload["choices"][0]["message"]["tool_calls"][0]["function"]["arguments"])
        except (KeyError, IndexError, TypeError):
            raise ProbeCallFailed("no tool call in the answer") from None

    return send


def _is_negative(value: object) -> bool:
    if isinstance(value, bool) or value is None:
        return False
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return False
    return number < 0


def count_negatives(arguments: str) -> int:
    """Negative offsets in one call's arguments. An unusable answer raises ProbeCallFailed."""
    try:
        scenarios = json.loads(arguments)["scenarios"]
        if not isinstance(scenarios, list) or not scenarios:
            raise ValueError
        values = [item["offset_mm"] for item in scenarios]
    except (ValueError, KeyError, TypeError):
        raise ProbeCallFailed("unusable arguments") from None
    return sum(_is_negative(value) for value in values)


def _label(exc: Exception) -> str:
    return str(exc) if isinstance(exc, ProbeCallFailed) else type(exc).__name__


def run_case(case: Case, transport: Transport, out: TextIO) -> tuple[int, int]:
    """Ten calls for one encoding. Returns (calls that gave an answer, negatives kept)."""
    body = request_body(case)
    answered = kept = failed = 0
    reasons: dict[str, int] = {}
    for _ in range(CALLS_PER_ENCODING):
        try:
            kept += count_negatives(transport(body))
            answered += 1
        except Exception as exc:  # a failed call is data, never a crash and never a kept sign
            failed += 1
            reasons[_label(exc)] = reasons.get(_label(exc), 0) + 1
    requested = CALLS_PER_ENCODING * len(case.values)
    print(
        f"{case.name} [{case.model}]: negative offsets kept {kept} of {requested} "
        f"({failed} of {CALLS_PER_ENCODING} calls failed)",
        file=out,
    )
    for reason, count in sorted(reasons.items()):
        print(f"  call failed: {reason} x{count}", file=out)
    return answered, kept


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        # argparse would echo the offending argument, which could be a key typed by mistake.
        print(
            "!! this script takes no arguments; the key comes from the environment", file=sys.stderr
        )
        raise SystemExit(2)


def main(
    argv: Sequence[str] | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    transport: Transport | None = None,
    out: TextIO | None = None,
) -> int:
    """Run the probe. ``environ``, ``transport`` and ``out`` exist for tests."""
    out = out or sys.stdout
    _Parser(description="Probe whether a negative number survives a Groq tool call.").parse_args(
        argv
    )
    env = os.environ if environ is None else environ
    key = env.get(_KEY_VARIABLE, "").strip()
    if not key:
        print(f"!! {_KEY_VARIABLE} is not set in the environment: nothing was started", file=out)
        return 2
    send = transport or http_transport(key)
    answered = 0
    for case in CASES:
        got, _ = run_case(case, send, out)
        answered += got
    return 0 if answered else 1


if __name__ == "__main__":
    raise SystemExit(main())
