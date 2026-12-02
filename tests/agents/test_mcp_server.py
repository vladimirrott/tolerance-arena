# SPDX-License-Identifier: EUPL-1.2
"""Kiro as the failure analyst through the MCP server (issue 41).

The server wraps the existing ``Gateway`` and ``Budget``. Its first three tools carry the
input schemas of the Strands tools, and ``submit_analysis`` ends the session and writes the
same record keys as a Groq run. The stdio tests spawn the real server module with the
oracle-backed stand-in for the kernel, so they need the MCP SDK but no CAD and no network.
"""

from __future__ import annotations

import asyncio
import json
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path

import pytest
from agent_helpers import OracleMeasure
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.types import CallToolResult

from tolerance_arena.agents.budget import Budget
from tolerance_arena.agents.gateway import Gateway, ParameterBox, result_id
from tolerance_arena.agents.mcp_server import (
    SERVER_NAME,
    TOOL_NAMES,
    KiroAnalystSession,
    record_path,
    tool_definitions,
    write_record,
)
from tolerance_arena.agents.record import execute
from tolerance_arena.agents.schemas import FailureAnalysis
from tolerance_arena.agents.tools import build_domain_tools
from tolerance_arena.verify import Scenario

pytestmark = pytest.mark.agents

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
TESTS = ROOT / "tests"
ADVERSE_ID = result_id(Scenario(angle_deg=45, offset_mm=-1.2))
NARROW = {"angle_deg": [0.0, 60.0], "offset_mm": [-1.2, 0.6]}
ANALYSIS = {
    "summary": "At 45 degrees with the obstacle 1.2 mm inward the measured gap is 0.8 mm.",
    "evidence_ids": [ADVERSE_ID],
    "suggested_next_action": "inspect_finding",
}


def text_of(result: CallToolResult) -> str:
    return "".join(block.text for block in result.content if getattr(block, "text", None))


def server_params(tmp_path: Path, env: dict[str, str] | None = None) -> StdioServerParameters:
    # The stub kernel is the analytic oracle, so the server measures without OCCT. The working
    # directory is a scratch folder, which is also where the record's runs/ directory appears.
    code = (
        "from agent_helpers import OracleMeasure; "
        "from tolerance_arena.agents.mcp_server import main; "
        "main(measure=OracleMeasure())"
    )
    return StdioServerParameters(
        command=sys.executable,
        args=[
            "-c",
            code,
            "--angle-range",
            "0",
            "60",
            "--offset-range",
            "-1.2",
            "0.6",
        ],
        env={"PYTHONPATH": f"{SRC}:{TESTS}", **(env or {})},
        cwd=tmp_path,
    )


def run_client(tmp_path: Path, body, env: dict[str, str] | None = None):
    """Run ``body(session)`` in one real MCP stdio session, then close it."""

    async def runner():
        with tempfile.TemporaryFile(mode="w+", encoding="utf-8") as errors:
            async with stdio_client(server_params(tmp_path, env), errlog=errors) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    result = await body(session)
            errors.seek(0)
            return result, errors.read()

    return asyncio.run(runner())


def one_record_path(tmp_path: Path) -> Path:
    paths = sorted((tmp_path / "runs").glob("kiro-analyst-*.json"))
    assert len(paths) == 1, paths
    return paths[0]


def one_record(tmp_path: Path) -> dict:
    return json.loads(one_record_path(tmp_path).read_text(encoding="utf-8"))


# --- tool declarations ------------------------------------------------------------------------


def test_the_four_tools_carry_the_names_and_input_schemas_of_the_strands_tools():
    gateway = Gateway(budget=Budget(), measure=OracleMeasure())
    strands = {tool.tool_spec["name"]: tool.tool_spec for tool in build_domain_tools(gateway)}
    tools = {tool.name: tool for tool in tool_definitions()}
    assert set(tools) == set(TOOL_NAMES) == {*strands, "submit_analysis"}
    for name, spec in strands.items():
        assert tools[name].description == spec["description"]
        assert tools[name].input_schema == spec["inputSchema"]["json"]
    submit = tools["submit_analysis"]
    assert submit.input_schema == FailureAnalysis.model_json_schema()
    assert set(submit.input_schema["properties"]) == {
        "summary",
        "evidence_ids",
        "suggested_next_action",
    }


# --- one full session over stdio --------------------------------------------------------------


def test_a_full_session_describes_measures_reads_and_submits_a_record(tmp_path):
    async def body(session: ClientSession):
        listed = await session.list_tools()
        assert {tool.name for tool in listed.tools} == set(TOOL_NAMES)

        described = await session.call_tool("describe_problem", {})
        assert not described.is_error, text_of(described)
        problem = json.loads(text_of(described))
        assert problem["parameters"]["angle_deg"]["range"] == [0.0, 60.0]
        assert problem["parameters"]["offset_mm"]["range"] == [-1.2, 0.6]

        measured = await session.call_tool(
            "evaluate_scenarios",
            {
                "scenarios": [
                    {"angle_deg": 45, "offset_mm": -1.2},
                    {"angle_deg": "45", "offset_mm": True},
                    {"angle_deg": 75, "offset_mm": 0},
                ]
            },
        )
        assert not measured.is_error, text_of(measured)
        rows = json.loads(text_of(measured))["results"]
        assert [row["status"] for row in rows] == ["evaluated", "invalid", "invalid"]
        assert rows[0]["result_id"] == ADVERSE_ID and rows[0]["verdict"] == "violated"
        assert "outside the declared box" in rows[2]["problem"]

        read = await session.call_tool("read_evidence", {"ids": [ADVERSE_ID]})
        assert json.loads(text_of(read))["evidence"][0]["status"] == "found"

        unknown = await session.call_tool(
            "submit_analysis",
            {**ANALYSIS, "evidence_ids": ["res-0000000000000000"]},
        )
        assert unknown.is_error and text_of(unknown).startswith("unknown_evidence_id")

        submitted = await session.call_tool("submit_analysis", ANALYSIS)
        assert not submitted.is_error, text_of(submitted)
        receipt = json.loads(text_of(submitted))
        assert receipt["status"] == "completed" and receipt["outcome"] == "failure_found"

        again = await session.call_tool("submit_analysis", ANALYSIS)
        assert again.is_error and text_of(again).startswith("session_closed")
        after = await session.call_tool("describe_problem", {})
        assert after.is_error and text_of(after).startswith("session_closed")
        return receipt

    receipt, errors = run_client(tmp_path, body)
    assert "Traceback" not in errors
    record = one_record(tmp_path)
    assert receipt["record"] == str(Path("runs") / one_record_path(tmp_path).name)
    assert record["driver"] == "kiro-mcp"
    assert record["status"] == "completed" and record["stop_reason"] == "submit_analysis"
    assert record["outcome"] == "failure_found"
    assert record["outcome_scope"] == (
        "Sampled: 1 poses measured in this run (1 completed). Nothing else was checked."
    )
    assert record["analysis"]["evidence_ids"] == [ADVERSE_ID]
    assert record["measured"] == [
        {
            "result_id": ADVERSE_ID,
            "angle_deg": 45,
            "offset_mm": -1.2,
            "verdict": "violated",
            "gap_mm": pytest.approx(0.8),
        }
    ]
    assert record["parameter_box"] == NARROW
    assert record["baseline"]["evaluations"] == 21
    assert record["baseline"]["angles_deg"] == pytest.approx([0, 10, 20, 30, 40, 50, 60])
    assert record["baseline"]["offsets_mm"] == pytest.approx([-1.2, -0.3, 0.6])
    assert record["baseline"]["conclusion"] == "no_failure_found"
    assert record["admitted_tools"] == list(TOOL_NAMES)
    assert record["budget"]["model_requests"] is None
    assert record["budget"]["tool_dispatches"] == {"used": 5, "limit": 8}
    assert record["budget"]["evaluation_credits"] == {"used": 3, "limit": 500}
    assert record["budget"]["agent_invocations"] == {"used": 1, "limit": 1}
    assert record["counters"] == {
        "requested_evaluations": 3,
        "cache_hits": 0,
        "invalid_proposals": 2,
        "native_cad_calls": 1,
    }
    assert record["comparison"]["agent_evaluations_requested"] == 3
    assert record["comparison"]["baseline_evaluations"] == 21
    for key in ("provider", "base_url", "model_id", "reasoning_effort", "sampling", "usage"):
        assert record[key] is None, key
    assert record["usage_known"] is False
    assert record["trace"]
    json.dumps(record, allow_nan=False)


def test_the_record_has_the_same_keys_as_a_groq_run(tmp_path):
    async def body(session: ClientSession):
        return await session.call_tool(
            "submit_analysis",
            {
                "summary": "No scenario was measured in this session.",
                "evidence_ids": [],
                "suggested_next_action": "stop",
            },
        )

    submitted, _ = run_client(tmp_path, body)
    assert not submitted.is_error, text_of(submitted)
    kiro = one_record(tmp_path)
    groq = asyncio.run(execute(env={}, measure=OracleMeasure()))
    assert set(kiro) == set(groq)
    assert kiro["driver"] == "kiro-mcp" and groq["driver"] == "groq"
    assert kiro["status"] == "completed" and kiro["outcome"] == "inconclusive"


# --- budget and session rules -----------------------------------------------------------------


def test_the_ninth_dispatch_returns_the_budget_error_code(tmp_path):
    async def body(session: ClientSession):
        return [await session.call_tool("describe_problem", {}) for _ in range(9)]

    results, _ = run_client(tmp_path, body)
    assert all(not result.is_error for result in results[:8])
    assert results[8].is_error
    assert text_of(results[8]).startswith("budget_exhausted")
    assert "tool_dispatches" in text_of(results[8])


def test_a_batch_of_nine_scenarios_is_refused(tmp_path):
    async def body(session: ClientSession):
        return await session.call_tool(
            "evaluate_scenarios",
            {"scenarios": [{"angle_deg": 45, "offset_mm": 0}] * 9},
        )

    result, _ = run_client(tmp_path, body)
    assert result.is_error and text_of(result).startswith("invalid_request")
    assert "1 to 8" in text_of(result)


def test_a_batch_that_would_take_the_credits_past_500_is_refused():
    session = KiroAnalystSession(measure=OracleMeasure(), budget=Budget())
    session.budget.reserve_credits(497)
    result = session.call_tool(
        "evaluate_scenarios", {"scenarios": [{"angle_deg": 45, "offset_mm": 0}] * 4}
    )
    assert result.is_error and text_of(result).startswith("budget_exhausted")
    assert "evaluation_credits" in text_of(result)
    assert session.budget.snapshot()["evaluation_credits"] == {"used": 497, "limit": 500}


def test_a_submission_with_an_unknown_id_leaves_the_session_open(tmp_path):
    async def body(session: ClientSession):
        bad = await session.call_tool(
            "submit_analysis", {**ANALYSIS, "evidence_ids": ["res-0000000000000000"]}
        )
        measured = await session.call_tool(
            "evaluate_scenarios", {"scenarios": [{"angle_deg": 45, "offset_mm": -1.2}]}
        )
        good = await session.call_tool("submit_analysis", ANALYSIS)
        return bad, measured, good

    bad, measured, good = run_client(tmp_path, body)[0]
    assert bad.is_error and text_of(bad).startswith("unknown_evidence_id")
    assert not measured.is_error and not good.is_error
    assert one_record(tmp_path)["analysis"]["evidence_ids"] == [ADVERSE_ID]


# --- the record file --------------------------------------------------------------------------


def test_the_record_path_is_a_utc_stamp_and_an_existing_file_is_refused(tmp_path):
    path = record_path(tmp_path, datetime(2026, 12, 2, 3, 4, 5, tzinfo=UTC))
    assert path.name == "kiro-analyst-20261202T030405Z.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{}\n", encoding="utf-8")
    with pytest.raises(FileExistsError):
        write_record(path, {"new": True})
    assert path.read_text(encoding="utf-8") == "{}\n"


# --- the agent and MCP configuration ----------------------------------------------------------


def test_the_agent_file_lists_only_the_four_server_tools_and_the_mcp_server_auto_approves_them():
    agent = json.loads((ROOT / ".kiro/agents/analyst.json").read_text(encoding="utf-8"))
    assert agent["name"] == "analyst"
    expected = {f"@{SERVER_NAME}/{name}" for name in TOOL_NAMES}
    assert set(agent["tools"]) == expected
    assert set(agent["allowedTools"]) == expected
    assert not {"shell", "write", "read", "*", "@builtin"} & set(agent["tools"])
    assert "file://src/tolerance_arena/agents/prompts/failure_analyst.md" in agent["resources"]
    line = "the model-request count is not enforced here"
    assert line in agent["prompt"]
    assert "4 model requests" in (
        ROOT / "src/tolerance_arena/agents/prompts/failure_analyst.md"
    ).read_text(encoding="utf-8")

    config = json.loads((ROOT / ".kiro/settings/mcp.json").read_text(encoding="utf-8"))
    server = config["mcpServers"][SERVER_NAME]
    assert server["autoApprove"] == list(TOOL_NAMES)
    assert server["args"] == ["-m", "tolerance_arena.agents.mcp_server"]
    assert not set(server["autoApprove"]) & {"shell", "write", "read", "*", "@builtin"}


CONTRACT_PATHS = ("AGENTS.md", ".kiro/steering", ".kiro/specs", "docs")


def reaches_contract(entry: str) -> bool:
    """True when a ``file://`` resource reads the contract that states the planted pose."""
    path = entry.removeprefix("file://")
    return any(path == root or path.startswith(f"{root}/") for root in CONTRACT_PATHS)


def test_the_agent_resources_cannot_reach_the_repository_contract():
    # The steering files, the spec and docs/progress.md name the planted angle and offset. An
    # analyst that loads them answers from repository text, so the run proves recall, not analysis.
    agent = json.loads((ROOT / ".kiro/agents/analyst.json").read_text(encoding="utf-8"))
    reached = [entry for entry in agent["resources"] if reaches_contract(entry)]
    assert not reached, f"agent resources reach the repository contract: {reached}"


# --- the provider environment -----------------------------------------------------------------


def test_the_server_source_never_reads_the_provider_environment():
    source = (SRC / "tolerance_arena/agents/mcp_server.py").read_text(encoding="utf-8")
    assert "GROQ_API_KEY" not in source
    assert "os.environ" not in source
    assert "getenv" not in source


def test_a_sentinel_provider_key_appears_in_no_output_and_no_record(tmp_path):
    sentinel = "gsk-sentinel-K41-never-read-this-value"

    async def body(session: ClientSession):
        await session.call_tool("describe_problem", {})
        return await session.call_tool(
            "submit_analysis",
            {
                "summary": "No scenario was measured in this session.",
                "evidence_ids": [],
                "suggested_next_action": "stop",
            },
        )

    submitted, errors = run_client(tmp_path, body, env={"GROQ_API_KEY": sentinel})
    assert not submitted.is_error, text_of(submitted)
    assert sentinel not in errors
    for path in tmp_path.rglob("*"):
        if path.is_file():
            assert sentinel not in path.read_text(encoding="utf-8", errors="ignore")


def test_the_session_object_exposes_the_gateway_for_the_controller():
    session = KiroAnalystSession(measure=OracleMeasure(), box=ParameterBox(angle_deg=(0, 60)))
    assert session.budget.snapshot()["tool_dispatches"] == {"used": 0, "limit": 8}
    assert session.box.angle_deg == (0.0, 60.0)
    assert session.gateway.box is session.box
    assert session.closed is False
