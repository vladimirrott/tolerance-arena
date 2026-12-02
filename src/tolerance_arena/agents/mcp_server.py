# SPDX-License-Identifier: EUPL-1.2
"""One Kiro failure-analyst run as an MCP stdio server (issue 41).

One server process is one run. The server wraps the existing ``Gateway`` and ``Budget`` and
adds only ``submit_analysis``: the three measuring tools use the input schemas of
``agents/tools.py``, and the submission is checked by ``validate_analysis`` against the ids the
session measured. ``submit_analysis`` ends the session and writes the record, which carries the
same keys as a Groq run, ``driver: "kiro-mcp"`` and ``null`` for the model-request counters the
server cannot see.

The server reads no provider environment, makes no network call and writes nothing to stdout:
stdout carries protocol messages only. Logs, when any, belong on stderr.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server
from pydantic import ValidationError

from tolerance_arena import verify as v
from tolerance_arena.agents.analyst import AnalysisRun
from tolerance_arena.agents.budget import Budget, BudgetExhausted
from tolerance_arena.agents.gateway import (
    Gateway,
    InvalidBox,
    ParameterBox,
    ToolRejected,
    compact_json,
)
from tolerance_arena.agents.record import (
    baseline_grid,
    numerical_baseline,
    run_record,
)
from tolerance_arena.agents.schemas import FailureAnalysis, UnsupportedClaim, validate_analysis
from tolerance_arena.agents.tools import _specs

SERVER_NAME = "tolerance-arena-analyst"
TOOL_NAMES = ("describe_problem", "evaluate_scenarios", "read_evidence", "submit_analysis")
KIRO_LABEL = (
    "RECORDED KIRO MCP RUN: Kiro CLI drove the analyst through the MCP server. "
    "No provider or model is recorded here. It is a recording, not a replay."
)
DEFAULT_RECORD_DIR = Path("runs")


def record_path(directory: Path, started: datetime) -> Path:
    """``runs/kiro-analyst-<UTC stamp>.json`` for the start of the run."""
    stamp = started.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
    return directory / f"kiro-analyst-{stamp}.json"


def write_record(path: Path, record: Mapping[str, Any]) -> None:
    """Create ``path`` exclusively and write the record. An existing file is refused."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as handle:
        json.dump(record, handle, indent=2, allow_nan=False)
        handle.write("\n")


def _submit_schema() -> dict[str, Any]:
    """The ``FailureAnalysis`` fields, generated from the model so they cannot drift."""
    return FailureAnalysis.model_json_schema()


def tool_definitions() -> list[types.Tool]:
    """The four MCP tools. The first three reuse the Strands tool specs, never a copy."""
    specs = _specs()
    tools = [
        types.Tool(
            name=name,
            description=specs[name]["description"],
            input_schema=specs[name]["inputSchema"]["json"],
        )
        for name in TOOL_NAMES
        if name in specs
    ]
    tools.append(
        types.Tool(
            name="submit_analysis",
            description=(
                "Submit the final analysis and end the session. Cite only result ids returned "
                "by evaluate_scenarios in this run. Writes the run record."
            ),
            input_schema=_submit_schema(),
        )
    )
    return tools


def _error(code: str, message: str) -> types.CallToolResult:
    return types.CallToolResult(
        content=[types.TextContent(type="text", text=f"{code}: {message}")], is_error=True
    )


def _ok(payload: Mapping[str, Any]) -> types.CallToolResult:
    return types.CallToolResult(
        content=[types.TextContent(type="text", text=compact_json(payload))], is_error=False
    )


class KiroAnalystSession:
    """The state of one run. The MCP handler and the tests call the same methods."""

    def __init__(
        self,
        *,
        measure: v.MeasureFn,
        box: ParameterBox | None = None,
        budget: Budget | None = None,
        record_dir: Path = DEFAULT_RECORD_DIR,
        started: datetime | None = None,
    ) -> None:
        self._budget = budget or Budget()
        self._box = box or ParameterBox()
        self._gateway = Gateway(budget=self._budget, measure=measure, box=self._box)
        self._measure = measure
        self._record_dir = record_dir
        self._started = started or datetime.now(UTC)
        self._started_at = self._started.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        self._clock = time.monotonic()
        self._closed = False
        self._trace: list[dict[str, Any]] = []
        self._budget.begin_invocation()

    @property
    def budget(self) -> Budget:
        return self._budget

    @property
    def box(self) -> ParameterBox:
        return self._box

    @property
    def gateway(self) -> Gateway:
        return self._gateway

    @property
    def closed(self) -> bool:
        return self._closed

    def list_tools(self) -> list[types.Tool]:
        return tool_definitions()

    # --- tool calls ---------------------------------------------------------------------------

    def call_tool(self, name: str, arguments: Mapping[str, Any] | None) -> types.CallToolResult:
        args: object = {} if arguments is None else dict(arguments)
        if name not in TOOL_NAMES:
            return _error("unknown_tool", f"unknown tool {name}")
        if self._closed:
            return _error("session_closed", "the session ended with submit_analysis")
        if name == "submit_analysis":
            return self._submit(args)
        try:
            if name == "describe_problem":
                payload = self._gateway.describe_problem(args)
            elif name == "evaluate_scenarios":
                payload = self._gateway.evaluate_scenarios(args)
            else:
                payload = self._gateway.read_evidence(args)
        except ToolRejected as exc:
            self._note(name, args, "error", f"{exc.code}: {exc}")
            return _error(exc.code, str(exc))
        except Exception:
            self._note(name, args, "error", "internal_error")
            return _error("internal_error", "the tool failed and nothing was measured")
        text = compact_json(payload)
        self._note(name, args, "success", text)
        return _ok(payload)

    def _submit(self, args: object) -> types.CallToolResult:
        try:
            self._budget.charge_tool_dispatch()
        except BudgetExhausted as exc:
            return _error("budget_exhausted", f"{exc.resource} exhausted")
        try:
            analysis = FailureAnalysis.model_validate(args)
            validate_analysis(analysis, self._gateway.evidence_ids())
        except ValidationError:
            self._note("submit_analysis", args, "error", "invalid_analysis")
            return _error("invalid_analysis", "the analysis does not match its fields")
        except UnsupportedClaim as exc:
            self._note("submit_analysis", args, "error", f"{exc.code}: {exc}")
            return _error(exc.code, str(exc))
        baseline = self._baseline()
        record = self._record(analysis, baseline)
        path = record_path(self._record_dir, self._started)
        try:
            write_record(path, record)
        except FileExistsError:
            return _error("record_exists", f"{path} exists: refusing to overwrite a recording")
        except OSError as exc:
            return _error("record_unwritable", type(exc).__name__)
        self._closed = True
        payload = {
            "status": "completed",
            "outcome": record["outcome"],
            "record": str(path),
            "analysis": record["analysis"],
        }
        self._note("submit_analysis", args, "success", compact_json(payload))
        return _ok(payload)

    # --- the record ---------------------------------------------------------------------------

    def _baseline(self) -> dict[str, Any]:
        try:
            return numerical_baseline(self._measure, *baseline_grid(self._box))
        except Exception as exc:  # the run record must survive a baseline that cannot be measured
            return {"error": type(exc).__name__}

    def _record(self, analysis: FailureAnalysis, baseline: Mapping[str, Any]) -> dict[str, Any]:
        """The Groq record builder with the Kiro-only fields changed, so the keys stay equal."""
        measured = self._gateway.measured()
        run = AnalysisRun(
            status="completed",
            analysis=analysis,
            outcome=self._gateway.outcome(),
            evidence_ids=tuple(sorted(self._gateway.evidence_ids())),
            stop_reason="submit_analysis",
            usage={"inputTokens": 0, "outputTokens": 0, "totalTokens": 0},
            budget=self._budget.snapshot(),
            counters=self._budget.counters(),
            trace=tuple(self._trace),
            admitted_tools=TOOL_NAMES,
        )
        record = run_record(
            run,
            settings=None,
            measured=measured,
            baseline=baseline,
            box=self._box,
            started_at=self._started_at,
            elapsed_s=time.monotonic() - self._clock,
        )
        record.update(
            {
                "label": KIRO_LABEL,
                "driver": "kiro-mcp",
                "provider": None,
                "base_url": None,
                "model_id": None,
                "reasoning_effort": None,
                "sampling": None,
                "usage": None,
                "usage_known": False,
            }
        )
        record["budget"]["model_requests"] = None
        return record

    def _note(self, name: str, arguments: object, status: str, text: str) -> None:
        self._trace.append({"kind": "tool_use", "name": name, "input": arguments})
        self._trace.append({"kind": "tool_result", "name": name, "status": status, "text": text})


# --- the stdio process ------------------------------------------------------------------------


async def serve(
    *,
    measure: v.MeasureFn,
    box: ParameterBox,
    budget: Budget | None = None,
    record_dir: Path = DEFAULT_RECORD_DIR,
) -> KiroAnalystSession:
    """Serve one run over stdio until the client closes the connection."""
    session = KiroAnalystSession(measure=measure, box=box, budget=budget, record_dir=record_dir)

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


def _box(angle: Sequence[float] | None, offset: Sequence[float] | None) -> ParameterBox:
    values: dict[str, tuple[float, float]] = {}
    if angle is not None:
        values["angle_deg"] = (float(angle[0]), float(angle[1]))
    if offset is not None:
        values["offset_mm"] = (float(offset[0]), float(offset[1]))
    return ParameterBox(**values)


def main(argv: Sequence[str] | None = None, *, measure: v.MeasureFn | None = None) -> int:
    """Run one server. ``measure`` exists for tests; the real run uses the CAD worker."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--angle-range", nargs=2, type=float, metavar=("LOW", "HIGH"))
    parser.add_argument("--offset-range", nargs=2, type=float, metavar=("LOW", "HIGH"))
    args = parser.parse_args(argv)
    try:
        box = _box(
            cast(Sequence[float] | None, args.angle_range),
            cast(Sequence[float] | None, args.offset_range),
        )
    except InvalidBox as exc:
        print(f"!! unusable box: {exc}", file=sys.stderr)
        return 2
    if measure is not None:
        asyncio.run(serve(measure=measure, box=box))
        return 0
    from tolerance_arena.worker import CadWorker

    with CadWorker() as worker:
        asyncio.run(serve(measure=worker.measure, box=box))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
