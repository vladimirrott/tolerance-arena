# SPDX-License-Identifier: EUPL-1.2
"""Read-only MCP server for the verifier (issue 5).

Two tools, ``verify_clearance(angle_deg, offset_mm)`` and
``sweep_clearance(angles_deg, offsets_mm)``, call the same ``verify`` functions as
``arena verify`` and ``arena sweep`` and return the same JSON documents. Invalid input carries
the CLI's ``InvalidScenario`` reason, and a failed kernel query stays an ``indeterminate``
result. The server writes no file, opens no connection and imports no analyst module: the
analyst server in ``agents/mcp_server.py`` is a separate server with its own budget and record.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from collections.abc import Mapping, Sequence
from typing import Any

from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

from tolerance_arena import verify as v
from tolerance_arena.cli import VERIFY_SCOPE

SERVER_NAME = "tolerance-arena-verify"
TOOL_NAMES = ("verify_clearance", "sweep_clearance")


def verify_clearance(angle_deg: object, offset_mm: object, measure: v.MeasureFn) -> dict[str, Any]:
    """The ``arena verify --json`` document for one pose."""
    scenario = v.validate_scenario(angle_deg, offset_mm)
    result = v.evaluate(scenario, measure)
    return result.model_dump(mode="json") | {
        "environment": v.environment(),
        "scope_statement": VERIFY_SCOPE,
    }


def _grid_values(value: object, name: str) -> list[object]:
    if not isinstance(value, (list, tuple)):
        raise v.InvalidScenario(f"{name}: Input should be a valid list")
    return list(value)


def sweep_clearance(angles_deg: object, offsets_mm: object, measure: v.MeasureFn) -> dict[str, Any]:
    """The ``arena sweep --json`` document for a finite grid."""
    angles = _grid_values(angles_deg, "angles_deg")
    offsets = _grid_values(offsets_mm, "offsets_mm")
    swept = v.sweep(angles, offsets, measure)
    return swept.model_dump(mode="json") | {"environment": v.environment()}


def _verify_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "angle_deg": {
                "type": "number",
                "description": "pin angle in degrees, 0 to 90",
            },
            "offset_mm": {
                "type": "number",
                "description": "obstacle offset in millimetres, -1.2 to 1.2",
            },
        },
        "required": ["angle_deg", "offset_mm"],
    }


def _sweep_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "angles_deg": {
                "type": "array",
                "items": {"type": "number"},
                "description": "pin angles in degrees, each 0 to 90",
            },
            "offsets_mm": {
                "type": "array",
                "items": {"type": "number"},
                "description": "obstacle offsets in millimetres, each -1.2 to 1.2",
            },
        },
        "required": ["angles_deg", "offsets_mm"],
    }


def tool_definitions() -> list[types.Tool]:
    """The two read-only tools. The analyst gateway's tools are not exposed here."""
    return [
        types.Tool(
            name="verify_clearance",
            description=(
                "Measure the pin/obstacle clearance at one angle and offset with the OCCT "
                "kernel and judge it against the 1.5 mm requirement. Returns the same JSON "
                "document as `arena verify --json`."
            ),
            input_schema=_verify_schema(),
        ),
        types.Tool(
            name="sweep_clearance",
            description=(
                "Measure every angle and offset combination of a finite grid and return the "
                "same JSON document as `arena sweep --json`. A finite grid says nothing about "
                "poses it did not sample."
            ),
            input_schema=_sweep_schema(),
        ),
    ]


def _ok(payload: Mapping[str, Any]) -> types.CallToolResult:
    return types.CallToolResult(
        content=[
            types.TextContent(type="text", text=json.dumps(payload, indent=2, allow_nan=False))
        ],
        is_error=False,
    )


def _error(text: str) -> types.CallToolResult:
    return types.CallToolResult(content=[types.TextContent(type="text", text=text)], is_error=True)


class VerifySession:
    """The two tool handlers. The MCP server and the tests call the same methods."""

    def __init__(self, *, measure: v.MeasureFn) -> None:
        self._measure = measure

    def list_tools(self) -> list[types.Tool]:
        return tool_definitions()

    def call_tool(self, name: str, arguments: Mapping[str, object] | None) -> types.CallToolResult:
        args: dict[str, object] = {} if arguments is None else dict(arguments)
        try:
            if name == "verify_clearance":
                return _ok(
                    verify_clearance(args.get("angle_deg"), args.get("offset_mm"), self._measure)
                )
            if name == "sweep_clearance":
                return _ok(
                    sweep_clearance(args.get("angles_deg"), args.get("offsets_mm"), self._measure)
                )
        except v.InvalidScenario as exc:
            return _error(f"invalid input: {exc}")
        except Exception:
            return _error("internal_error: the tool failed and no verdict was produced")
        return _error(f"unknown_tool: unknown tool {name}")


async def serve(*, measure: v.MeasureFn) -> VerifySession:
    """Serve the two tools over stdio until the client closes the connection."""
    session = VerifySession(measure=measure)

    async def on_list_tools(_ctx: Any, _params: Any) -> types.ListToolsResult:
        return types.ListToolsResult(tools=session.list_tools())

    async def on_call_tool(_ctx: Any, params: types.CallToolRequestParams) -> types.CallToolResult:
        return session.call_tool(params.name, params.arguments)

    server = Server(
        SERVER_NAME,
        version="0.1.0",
        on_list_tools=on_list_tools,
        on_call_tool=on_call_tool,
    )
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())
    return session


def main(argv: Sequence[str] | None = None, *, measure: v.MeasureFn | None = None) -> int:
    """Run one server. ``measure`` exists for tests; the real run uses the CAD worker."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.parse_args(argv)
    if measure is not None:
        asyncio.run(serve(measure=measure))
        return 0
    from tolerance_arena.worker import CadWorker

    with CadWorker() as worker:
        asyncio.run(serve(measure=worker.measure))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
