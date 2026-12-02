# SPDX-License-Identifier: EUPL-1.2
"""The verifier MCP server and the read-only reviewer agent (issue 5).

`verify_clearance` and `sweep_clearance` run the same `verify` functions as `arena verify` and
`arena sweep`, so the tests compare their JSON documents with the CLI's own output for the same
inputs, with the analytic oracle standing in for the kernel. Invalid input must carry the CLI's
reason, and a failed kernel query must stay an `indeterminate` result. The server writes no file
and opens no connection. The reviewer agent is read-only and loads the repository contract.
"""

from __future__ import annotations

import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import pytest
from agent_helpers import OracleMeasure
from mcp import types

from tolerance_arena import cli
from tolerance_arena import verify as v
from tolerance_arena.kernel_types import NativeQueryError
from tolerance_arena.mcp_server import (
    SERVER_NAME,
    TOOL_NAMES,
    VerifySession,
    sweep_clearance,
    tool_definitions,
    verify_clearance,
)

tests_dir = Path(__file__).resolve().parents[1]
ROOT = tests_dir.parent


def text_of(result: types.CallToolResult) -> str:
    return "".join(block.text for block in result.content if getattr(block, "text", None))


def run_cli(argv: list[str], measure: v.MeasureFn) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(argv, measure=measure)
    return code, out.getvalue(), err.getvalue()


def cli_verify_json(angle: object, offset: object, measure: v.MeasureFn) -> dict[str, object]:
    code, out, err = run_cli(
        ["verify", "--angle-deg", str(angle), "--offset-mm", str(offset), "--json"], measure
    )
    assert code in (0, 1, 2), err
    return json.loads(out)


def cli_sweep_json(
    angles: list[float], offsets: list[float], measure: v.MeasureFn
) -> dict[str, object]:
    angle_arg = ",".join(str(a) for a in angles)
    offset_arg = ",".join(str(o) for o in offsets)
    code, out, err = run_cli(
        ["sweep", "--angles-deg", angle_arg, f"--offsets-mm={offset_arg}", "--json"], measure
    )
    assert code in (0, 1, 2), err
    return json.loads(out)


class FailingMeasure:
    """A kernel query that fails, so the result must be indeterminate and carry the code."""

    def __call__(self, scenario: v.Scenario) -> object:
        raise NativeQueryError("worker_timeout", "no reply within 10 s")


# --- tool declarations ------------------------------------------------------------------------


def test_the_server_lists_exactly_the_two_verifier_tools():
    tools = {tool.name: tool for tool in tool_definitions()}
    assert set(tools) == set(TOOL_NAMES) == {"verify_clearance", "sweep_clearance"}
    verify = tools["verify_clearance"].input_schema
    assert verify["required"] == ["angle_deg", "offset_mm"]
    assert verify["properties"]["angle_deg"]["type"] == "number"
    assert verify["properties"]["offset_mm"]["type"] == "number"
    sweep = tools["sweep_clearance"].input_schema
    assert sweep["required"] == ["angles_deg", "offsets_mm"]
    assert sweep["properties"]["angles_deg"]["type"] == "array"
    assert sweep["properties"]["offsets_mm"]["type"] == "array"


# --- verify_clearance -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("angle", "offset", "verdict"),
    [(45, -1.2, "violated"), (45, 0, "satisfied"), (45, -0.5, "indeterminate")],
)
def test_verify_clearance_returns_the_cli_document(angle, offset, verdict):
    document = verify_clearance(angle, offset, OracleMeasure())
    assert document == cli_verify_json(angle, offset, OracleMeasure())
    assert document["requirement_verdict"] == verdict
    assert document["scenario"] == {"angle_deg": float(angle), "offset_mm": float(offset)}
    assert document["minimum_distance_mm"] == pytest.approx(v.reference_clearance_mm(angle, offset))
    assert document["scope_statement"].startswith("Checked the pair pin/obstacle")


def test_the_verify_handler_wraps_the_same_document():
    session = VerifySession(measure=OracleMeasure())
    result = session.call_tool("verify_clearance", {"angle_deg": 45, "offset_mm": -1.2})
    assert not result.is_error, text_of(result)
    assert json.loads(text_of(result)) == cli_verify_json(45, -1.2, OracleMeasure())


@pytest.mark.parametrize(
    ("angle", "offset"),
    [(91, 0), (45, 1.3), ("45", 0), (True, 0), (float("nan"), 0), (45, None)],
)
def test_invalid_verify_input_carries_the_cli_reason(angle, offset):
    session = VerifySession(measure=OracleMeasure())
    with pytest.raises(v.InvalidScenario) as caught:
        v.validate_scenario(angle, offset)
    result = session.call_tool("verify_clearance", {"angle_deg": angle, "offset_mm": offset})
    assert result.is_error
    assert text_of(result) == f"invalid input: {caught.value}"


def test_an_out_of_range_verify_input_matches_the_cli_stderr():
    code, out, err = run_cli(["verify", "--angle-deg", "91", "--offset-mm", "0"], OracleMeasure())
    assert code == 2 and out == ""
    session = VerifySession(measure=OracleMeasure())
    result = session.call_tool("verify_clearance", {"angle_deg": 91, "offset_mm": 0})
    assert result.is_error
    assert text_of(result) == err.strip()


def test_a_failed_query_is_an_indeterminate_result_like_the_cli():
    expected = cli_verify_json(45, 0, FailingMeasure())
    assert expected["requirement_verdict"] == "indeterminate"
    assert expected["reason_codes"] == ["kernel_query_failed"]
    assert expected["native_error"] == "worker_timeout"
    assert expected["minimum_distance_mm"] is None
    session = VerifySession(measure=FailingMeasure())
    result = session.call_tool("verify_clearance", {"angle_deg": 45, "offset_mm": 0})
    assert not result.is_error, text_of(result)
    assert json.loads(text_of(result)) == expected


# --- sweep_clearance --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("angles", "offsets", "conclusion"),
    [
        ([0, 30, 60, 90], [-1.2], "no_failure_found"),
        ([0, 30, 45, 60, 90], [-1.2], "failure_found"),
        ([45], [-0.5], "inconclusive"),
    ],
)
def test_sweep_clearance_returns_the_cli_document(angles, offsets, conclusion):
    document = sweep_clearance(angles, offsets, OracleMeasure())
    assert document == cli_sweep_json(angles, offsets, OracleMeasure())
    assert document["campaign_conclusion"] == conclusion
    assert document["points_evaluated"] == len(angles) * len(offsets)
    assert document["scope_statement"].startswith("Sampled grid only")


def test_the_sweep_handler_wraps_the_same_document():
    session = VerifySession(measure=OracleMeasure())
    result = session.call_tool(
        "sweep_clearance", {"angles_deg": [0, 30, 45, 60, 90], "offsets_mm": [-1.2]}
    )
    assert not result.is_error, text_of(result)
    assert json.loads(text_of(result)) == cli_sweep_json(
        [0, 30, 45, 60, 90], [-1.2], OracleMeasure()
    )


@pytest.mark.parametrize(
    ("angles", "offsets"),
    [([], [0]), ([0], []), ([0, 91], [0]), ([0], [0, 1.3]), (["0", 30], [0]), ("0,30", [0])],
)
def test_invalid_sweep_input_carries_the_cli_reason(angles, offsets):
    session = VerifySession(measure=OracleMeasure())
    result = session.call_tool("sweep_clearance", {"angles_deg": angles, "offsets_mm": offsets})
    assert result.is_error
    assert text_of(result).startswith("invalid input: ")
    if isinstance(angles, list) and isinstance(offsets, list) and angles and offsets:
        with pytest.raises(v.InvalidScenario) as caught:
            v.sweep(angles, offsets, OracleMeasure())
        assert text_of(result) == f"invalid input: {caught.value}"


def test_an_empty_sweep_matches_the_sweep_reason():
    with pytest.raises(v.InvalidScenario) as caught:
        v.sweep([], [0], OracleMeasure())
    session = VerifySession(measure=OracleMeasure())
    result = session.call_tool("sweep_clearance", {"angles_deg": [], "offsets_mm": [0]})
    assert result.is_error
    assert text_of(result) == f"invalid input: {caught.value}"
    assert text_of(result) == (
        "invalid input: the grid is empty: give at least one angle and one offset"
    )


def test_a_failed_sweep_query_is_inconclusive_like_the_cli():
    expected = cli_sweep_json([45], [0], FailingMeasure())
    assert expected["campaign_conclusion"] == "inconclusive"
    assert expected["indeterminate"] == 1
    assert expected["minimum_measured_distance_mm"] is None
    assert sweep_clearance([45], [0], FailingMeasure()) == expected


# --- tool errors and no side effects ----------------------------------------------------------


def test_an_unknown_tool_is_an_error():
    session = VerifySession(measure=OracleMeasure())
    result = session.call_tool("submit_analysis", {})
    assert result.is_error
    assert text_of(result).startswith("unknown_tool")


def test_a_tool_call_writes_no_file(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    session = VerifySession(measure=OracleMeasure())
    assert not session.call_tool("verify_clearance", {"angle_deg": 45, "offset_mm": 0}).is_error
    assert not session.call_tool(
        "sweep_clearance", {"angles_deg": [0, 45], "offsets_mm": [0]}
    ).is_error
    assert list(tmp_path.iterdir()) == []


def test_the_verify_server_shares_no_module_with_the_analyst_server():
    source = (ROOT / "src/tolerance_arena/mcp_server.py").read_text(encoding="utf-8")
    imports = [line for line in source.splitlines() if line.startswith(("import ", "from "))]
    assert not [line for line in imports if "tolerance_arena.agents" in line]
    for forbidden in ("import socket", "urllib", "httpx", "requests", "urlopen"):
        assert forbidden not in source


# --- the reviewer agent and the MCP configuration ---------------------------------------------


def test_the_reviewer_agent_is_read_only_and_loads_the_contract():
    agent = json.loads((ROOT / ".kiro/agents/reviewer.json").read_text(encoding="utf-8"))
    assert agent["name"] == "reviewer"
    assert agent["tools"] == ["read"]
    assert not {"shell", "write", "*", "@builtin"} & set(agent["tools"])
    assert agent["model"] == "amazon-ergo"
    assert "file://.kiro/steering/**/*.md" in agent["resources"]
    assert "file://AGENTS.md" in agent["resources"]
    prompt = agent["prompt"]
    assert prompt.startswith("file://")
    prompt_path = (ROOT / ".kiro/agents" / prompt.removeprefix("file://")).resolve()
    assert prompt_path.is_file()
    assert prompt_path.suffix == ".md"
    assert (ROOT / ".kiro/agents") not in prompt_path.parents
    for path in (ROOT / ".kiro/agents").iterdir():
        if path.is_file():
            assert path.suffix == ".json", f"{path.name} would load as an agent"


def test_the_mcp_config_exposes_the_verify_server_and_keeps_the_analyst_server():
    config = json.loads((ROOT / ".kiro/settings/mcp.json").read_text(encoding="utf-8"))
    server = config["mcpServers"][SERVER_NAME]
    assert server["command"] == ".venv/bin/python"
    assert server["args"] == ["-m", "tolerance_arena.mcp_server"]
    assert server["env"] == {"PYTHONPATH": "src"}
    assert server["disabled"] is False
    assert server["autoApprove"] == ["verify_clearance", "sweep_clearance"]
    analyst = config["mcpServers"]["tolerance-arena-analyst"]
    assert analyst["args"] == ["-m", "tolerance_arena.agents.mcp_server"]
    assert set(analyst["autoApprove"]) == {
        "describe_problem",
        "evaluate_scenarios",
        "read_evidence",
        "submit_analysis",
    }
