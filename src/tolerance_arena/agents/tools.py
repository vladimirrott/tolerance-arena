# SPDX-License-Identifier: EUPL-1.2
"""The domain tools as Strands tools (spec 8.4). Needs the optional agent runtime.

Each tool is a ``PythonAgentTool`` over one gateway method. A hand-written tool spec and the raw
``tool_use["input"]`` keep the model's JSON away from any coercion: the gateway checks every key
and type itself. A refused call comes back as an error result with a stable code. An unexpected
failure comes back as ``internal_error`` with no exception text, because the text may name a path
or a value that must not reach a provider.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any, cast

from strands.tools.tools import PythonAgentTool

from tolerance_arena.agents.budget import BudgetLimits
from tolerance_arena.agents.gateway import (
    MAX_EVIDENCE_IDS,
    OFFSET_TEXT_PATTERN,
    Gateway,
    ToolRejected,
    compact_json,
)
from tolerance_arena.oracle import ANGLE_RANGE_DEG, OFFSET_RANGE_MM

_log = logging.getLogger(__name__)
# The declared bound is the default batch size. A budget built with a lower max_batch is enforced
# by the gateway, which rejects the longer batch with invalid_request.
_MAX_BATCH = BudgetLimits().max_batch


def _result(tool_use_id: str, status: str, text: str) -> dict[str, Any]:
    return {"toolUseId": tool_use_id, "status": status, "content": [{"text": text}]}


def _adapter(handler: Callable[[object], dict[str, Any]]) -> Callable[..., dict[str, Any]]:
    def call(tool_use: dict[str, Any], **_invocation_state: Any) -> dict[str, Any]:
        tool_use_id = str(tool_use.get("toolUseId", ""))
        try:
            payload = handler(tool_use.get("input"))
        except ToolRejected as exc:
            return _result(tool_use_id, "error", f"{exc.code}: {exc}")
        except Exception:
            _log.exception("tool %s failed", tool_use.get("name"))
            return _result(
                tool_use_id, "error", "internal_error: the tool failed and nothing was measured"
            )
        return _result(tool_use_id, "success", compact_json(payload))

    return call


def _spec(name: str, description: str, schema: dict[str, Any]) -> dict[str, Any]:
    return {"name": name, "description": description, "inputSchema": {"json": schema}}


def _specs() -> dict[str, dict[str, Any]]:
    scenario = {
        "type": "object",
        "properties": {
            "angle_deg": {
                "type": "number",
                "minimum": ANGLE_RANGE_DEG[0],
                "maximum": ANGLE_RANGE_DEG[1],
                "description": "Arm angle of the pin in degrees.",
            },
            "offset_mm": {
                "type": "string",
                "pattern": OFFSET_TEXT_PATTERN,
                "description": (
                    "Radial shift of the obstacle in millimetres, written as signed decimal "
                    f"text from {OFFSET_RANGE_MM[0]} to {OFFSET_RANGE_MM[1]}: an optional minus "
                    'sign, digits and an optional fraction, for example "-1.2". No exponent, '
                    "space, plus sign or unit."
                ),
            },
        },
        "required": ["angle_deg", "offset_mm"],
        "additionalProperties": False,
    }
    return {
        "describe_problem": _spec(
            "describe_problem",
            "Read the fixture: units, parameter bounds, the clearance requirement and the "
            "remaining budget. Takes no arguments. Write offset_mm as signed decimal text in "
            "evaluate_scenarios.",
            {"type": "object", "properties": {}, "additionalProperties": False},
        ),
        "evaluate_scenarios": _spec(
            "evaluate_scenarios",
            f"Measure 1 to {_MAX_BATCH} scenarios with the CAD verifier. Each scenario costs one "
            "evaluation credit, including invalid ones. Returns a result id and the measured gap "
            "for each, plus a coverage block computed from the stored results: distinct measured "
            "poses, the sampled minimum and maximum of each parameter, counts in each third of "
            "the declared range, the smallest gap with its pose and result id, and the declared "
            "range ends no measured pose has reached. Only these measured values count as "
            "engineering facts.",
            {
                "type": "object",
                "properties": {
                    "scenarios": {
                        "type": "array",
                        "minItems": 1,
                        "maxItems": _MAX_BATCH,
                        "items": scenario,
                    }
                },
                "required": ["scenarios"],
                "additionalProperties": False,
            },
        ),
        "read_evidence": _spec(
            "read_evidence",
            f"Read stored results by result id (at most {MAX_EVIDENCE_IDS}). Only ids returned by "
            "evaluate_scenarios in this run exist.",
            {
                "type": "object",
                "properties": {
                    "ids": {
                        "type": "array",
                        "minItems": 1,
                        "maxItems": MAX_EVIDENCE_IDS,
                        "items": {"type": "string"},
                    }
                },
                "required": ["ids"],
                "additionalProperties": False,
            },
        ),
    }


def build_domain_tools(gateway: Gateway) -> list[PythonAgentTool]:
    """The failure analyst's two tools, bound to one gateway.

    ``_specs`` keeps ``describe_problem`` for the MCP and repair roles. The failure analyst gets
    that declaration in its first message instead, so its manifest does not spend a request on it.
    """
    specs = _specs()
    handlers: dict[str, Callable[[object], dict[str, Any]]] = {
        "evaluate_scenarios": gateway.evaluate_scenarios,
        "read_evidence": gateway.read_evidence,
    }
    return [
        PythonAgentTool(name, cast(Any, specs[name]), cast(Any, _adapter(handler)))
        for name, handler in handlers.items()
    ]
