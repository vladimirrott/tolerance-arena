# SPDX-License-Identifier: EUPL-1.2
"""The restricted harness factory (spec 8.3). Needs the optional agent runtime.

``create_harness`` ships general tools, persistence, skills and memory by default. Every one of
them is switched off here, and the caller's domain tools are the only tools the model sees. The
system prompt is replaced, not appended to, so no project file can reach the model.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from strands import Agent, ModelRetryStrategy
from strands.tools.executors import SequentialToolExecutor
from strands_harness import create_harness


def build_role_agent(*, model: Any, domain_tools: Sequence[Any], domain_prompt: str) -> Agent:
    """A fresh agent for one role invocation. ``model`` is an explicit, preconfigured model."""
    return create_harness(
        model=model,
        tools=list(domain_tools),
        builtin_tools=[],
        builtin_plugins=[],
        background_tasks=False,
        session=False,
        skills=False,
        memory=False,
        context_manager=False,
        # Redundant today: a pre-built model instance gets no prompt caching. Kept so a default
        # change cannot turn it on.
        caching=False,
        system_prompt=domain_prompt,
        callback_handler=None,
        tool_executor=SequentialToolExecutor(),
        retry_strategy=ModelRetryStrategy(max_attempts=1),
        load_tools_from_directory=False,
    )
