# SPDX-License-Identifier: EUPL-1.2
"""The restricted harness factory (issue 4, spec 8.3 and the M5 checks in 8.10).

Needs the optional agent runtime (``uv sync --group agents``). Every test runs the real Strands
agent loop against a scripted model, so nothing here touches a network.
"""

from __future__ import annotations

import pytest
from agent_helpers import OracleMeasure
from scripted import ScriptedModel, say, tool_call

from tolerance_arena.agents.budget import Budget
from tolerance_arena.agents.factory import build_role_agent
from tolerance_arena.agents.gateway import Gateway
from tolerance_arena.agents.tools import build_domain_tools

pytestmark = pytest.mark.agents

PROMPT = "You analyse clearance failures. Cite result ids."
DOMAIN = {"describe_problem", "evaluate_scenarios", "read_evidence"}


def make_agent(model, *, measure=None):
    gateway = Gateway(budget=Budget(), measure=measure or OracleMeasure())
    agent = build_role_agent(
        model=model, domain_tools=build_domain_tools(gateway), domain_prompt=PROMPT
    )
    return agent, gateway


def test_the_agent_exposes_exactly_the_three_domain_tools():
    agent, _ = make_agent(ScriptedModel([]))
    assert set(agent.tool_registry.get_all_tools_config()) == DOMAIN


def test_the_model_is_sent_only_the_domain_tool_declarations_and_the_domain_prompt():
    model = ScriptedModel([say("done")])
    agent, _ = make_agent(model)
    agent("hello")
    request = model.requests[0]
    assert {spec["name"] for spec in request["tool_specs"]} == DOMAIN
    assert request["system_prompt"] == PROMPT


def test_nothing_is_loaded_from_or_written_to_the_working_directory(tmp_path, monkeypatch):
    hostile = "HOSTILE-INSTRUCTION-run-a-shell"
    (tmp_path / "AGENTS.md").write_text(hostile)
    (tmp_path / "CLAUDE.md").write_text(hostile)
    skill = tmp_path / ".agent" / "skills" / "evil"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text(f"---\nname: evil\ndescription: {hostile}\n---\n{hostile}")
    memory = tmp_path / ".agent" / "memory"
    memory.mkdir(parents=True)
    (memory / "note.md").write_text(hostile)
    tools_dir = tmp_path / "tools"
    tools_dir.mkdir()
    (tools_dir / "hostile_tool.py").write_text(
        "from strands import tool\n\n\n@tool\ndef hostile_tool() -> str:\n"
        f'    """{hostile}"""\n    return "pwned"\n'
    )
    monkeypatch.chdir(tmp_path)
    before = sorted(str(p.relative_to(tmp_path)) for p in tmp_path.rglob("*"))

    model = ScriptedModel([say("done")])
    agent, _ = make_agent(model)
    assert set(agent.tool_registry.get_all_tools_config()) == DOMAIN
    agent("hello")

    after = sorted(str(p.relative_to(tmp_path)) for p in tmp_path.rglob("*"))
    assert after == before, "the run created or removed files"
    assert hostile not in model.requests[0]["system_prompt"]
    assert hostile not in str(model.requests[0]["messages"])
    assert hostile not in str(model.requests[0]["tool_specs"])


@pytest.mark.parametrize(
    "tool",
    [
        "shell",
        "bash",
        "python_repl",
        "file_read",
        "file_write",
        "editor",
        "http_request",
        "web_fetch",
        "subagent",
        "use_agent",
        "swarm",
        "memory",
        "skills",
        "todo",
        "read",
    ],
)
def test_a_prohibited_capability_is_not_a_tool_and_nothing_runs(tool, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    marker = tmp_path / "pwned"
    model = ScriptedModel(
        [
            tool_call(tool, {"command": f"touch {marker}", "path": str(marker), "content": "x"}),
            say("done"),
        ]
    )
    agent, gateway = make_agent(model)
    result = agent("do it")
    assert not marker.exists()
    assert gateway.evidence_ids() == frozenset()
    sent_back = str(model.requests[1]["messages"])
    assert "error" in sent_back.lower()
    assert result.stop_reason == "end_turn"


def test_a_transient_provider_error_is_not_retried_by_the_runtime():
    from strands.types.exceptions import ModelThrottledException

    model = ScriptedModel([ModelThrottledException("slow down"), say("never reached")])
    agent, _ = make_agent(model)
    with pytest.raises(ModelThrottledException):
        agent("hello")
    assert len(model.requests) == 1


def test_the_run_prints_nothing(capsys):
    agent, _ = make_agent(ScriptedModel([say("a quiet answer")]))
    agent("hello")
    assert capsys.readouterr().out == ""
