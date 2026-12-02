# SPDX-License-Identifier: EUPL-1.2
"""The role-agent factory (spec 8.3). Needs the optional agent runtime.

The agent is built directly from the core Strands SDK: no assembled harness and no tool bundle.
Every keyword below was checked against the installed ``strands.Agent`` signature. The caller's
domain tools are the only tools the model sees, plus the SDK's own structured-output tool when an
invocation asks for a structured answer. Persistence, plugins, context management and tool-directory
loading are switched off, and the system prompt is the caller's alone, so no project file can reach
the model.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from strands import Agent, ModelRetryStrategy
from strands.tools.executors import SequentialToolExecutor


def build_role_agent(*, model: Any, domain_tools: Sequence[Any], domain_prompt: str) -> Agent:
    """A fresh agent for one role invocation. ``model`` is an explicit, preconfigured model."""
    return Agent(
        model=model,
        tools=list(domain_tools),
        system_prompt=domain_prompt,
        callback_handler=None,
        tool_executor=SequentialToolExecutor(),
        retry_strategy=ModelRetryStrategy(max_attempts=1),
        load_tools_from_directory=False,
        context_manager=False,
        plugins=[],
        session_manager=None,
    )
