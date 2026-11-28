# SPDX-License-Identifier: EUPL-1.2
"""One failure-analyst run (spec 8.2, 8.5 and 8.6). Needs the optional agent runtime.

A run ends in exactly one typed status. The campaign outcome and the evidence ids always come
from the gateway's stored verifier results, never from what the model wrote, so a failed summary
cannot erase a measured counterexample and an empty answer cannot make a clean campaign. Error
details carry codes and class names only: an exception message from a provider can quote headers
or credentials.
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Mapping
from dataclasses import dataclass, replace
from importlib.resources import files
from typing import Any, Literal

import httpx2
from strands.types.exceptions import StructuredOutputException

from tolerance_arena.agents.budget import Budget, BudgetExhausted
from tolerance_arena.agents.factory import build_role_agent
from tolerance_arena.agents.gateway import Gateway
from tolerance_arena.agents.provider import (
    AdmissionDenied,
    MissingCredentials,
    groq_model,
    read_groq_settings,
)
from tolerance_arena.agents.schemas import FailureAnalysis, UnsupportedClaim, validate_analysis
from tolerance_arena.agents.tools import build_domain_tools
from tolerance_arena.verify import Conclusion

Status = Literal[
    "completed",
    "missing_credentials",
    "budget_exhausted",
    "request_denied",
    "cancelled",
    "blocked_output",
    "no_structured_output",
    "unsupported_claim",
    "provider_error",
]

DEFAULT_TASK = (
    "Look for poses where the 1.5 mm clearance requirement fails. Read the problem, measure "
    "scenarios with the tools, then report what the verifier measured."
)
# Secondary SDK caps (spec 8.5). They are checked between iterations, not a hard budget.
SDK_LIMITS = {
    "turns": 4,
    "output_tokens": 2000,
    "total_tokens": 10000,
    "structured_output_attempts": 2,
}
_BLOCKED = {"content_filtered", "guardrail_intervened"}
_SDK_CAPS = {"limit_turns", "limit_output_tokens", "limit_total_tokens"}


@dataclass(frozen=True)
class AnalysisRun:
    status: Status
    analysis: FailureAnalysis | None
    outcome: Conclusion
    evidence_ids: tuple[str, ...]
    stop_reason: str | None
    usage: dict[str, int]
    budget: dict[str, dict[str, float]]
    counters: dict[str, int]
    error_code: str | None = None
    detail: str | None = None
    trace: tuple[dict[str, Any], ...] = ()
    admitted_tools: tuple[str, ...] = ()


def load_prompt(role: str = "failure_analyst") -> str:
    return files("tolerance_arena.agents").joinpath(f"prompts/{role}.md").read_text("utf-8")


def _trace(messages: list[Any]) -> tuple[dict[str, Any], ...]:
    """The conversation as plain rows. Reasoning blocks and unknown blocks are dropped."""
    rows: list[dict[str, Any]] = []
    for message in messages:
        blocks: list[dict[str, Any]] = []
        for block in message["content"]:
            if "text" in block:
                blocks.append({"kind": "text", "text": block["text"]})
            elif "toolUse" in block:
                use = block["toolUse"]
                blocks.append({"kind": "tool_use", "name": use["name"], "input": use["input"]})
            elif "toolResult" in block:
                result = block["toolResult"]
                text = "".join(part.get("text", "") for part in result["content"])
                blocks.append({"kind": "tool_result", "status": result["status"], "text": text})
        rows.append({"role": message["role"], "content": blocks})
    return tuple(rows)


def _cause_chain(exc: BaseException | None):
    seen: set[int] = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        yield exc
        exc = exc.__cause__ or exc.__context__


def _run(
    gateway: Gateway,
    status: Status,
    *,
    analysis: FailureAnalysis | None = None,
    stop_reason: str | None = None,
    usage: Mapping[str, int] | None = None,
    error_code: str | None = None,
    detail: str | None = None,
    trace: tuple[dict[str, Any], ...] = (),
) -> AnalysisRun:
    return AnalysisRun(
        status=status,
        analysis=analysis,
        outcome=gateway.outcome(),
        evidence_ids=tuple(sorted(gateway.evidence_ids())),
        stop_reason=stop_reason,
        usage=dict(usage or {}),
        budget=gateway.budget.snapshot(),
        counters=gateway.budget.counters(),
        error_code=error_code,
        detail=detail,
        trace=trace,
    )


def _failed(gateway: Gateway, exc: BaseException, trace) -> AnalysisRun:
    for link in _cause_chain(exc):
        if isinstance(link, AdmissionDenied):
            exhausted = link.code.endswith("_exhausted")
            return _run(
                gateway,
                "budget_exhausted" if exhausted else "request_denied",
                error_code=link.code,
                detail=str(link),
                trace=trace,
            )
        if isinstance(link, BudgetExhausted):
            return _run(gateway, "budget_exhausted", error_code=link.resource, trace=trace)
    if any(isinstance(link, StructuredOutputException) for link in _cause_chain(exc)):
        return _run(
            gateway, "no_structured_output", error_code="StructuredOutputException", trace=trace
        )
    return _run(gateway, "provider_error", error_code=type(exc).__name__, trace=trace)


async def run_failure_analysis(
    *,
    model: Any,
    gateway: Gateway,
    budget: Budget | None = None,
    prompt: str = DEFAULT_TASK,
    cancel_signal: threading.Event | None = None,
) -> AnalysisRun:
    """Run the failure analyst once. ``cancel_signal`` is the controller's Stop for this run."""
    budget = budget or gateway.budget
    cancel = cancel_signal or threading.Event()
    if cancel.is_set():
        return _run(gateway, "cancelled", stop_reason="cancelled")
    try:
        budget.begin_invocation()
    except BudgetExhausted as exc:
        return _run(gateway, "budget_exhausted", error_code=exc.resource)

    agent = build_role_agent(
        model=model, domain_tools=build_domain_tools(gateway), domain_prompt=load_prompt()
    )
    admitted = tuple(sorted(agent.tool_registry.get_all_tools_config()))
    run = await _invoke(agent, gateway, budget, prompt, cancel)
    return replace(run, admitted_tools=admitted)


async def _invoke(
    agent: Any, gateway: Gateway, budget: Budget, prompt: str, cancel: threading.Event
) -> AnalysisRun:
    clock = budget.snapshot()["active_seconds"]
    remaining = max(clock["limit"] - clock["used"], 0.001)
    try:
        result = await asyncio.wait_for(
            agent.invoke_async(
                prompt,
                limits=SDK_LIMITS,
                cancel_signal=cancel,
                structured_output_model=FailureAnalysis,
            ),
            timeout=remaining,
        )
    except TimeoutError:
        cancel.set()  # ask a running tool to stop; the deadline itself is enforced here
        return _run(
            gateway, "budget_exhausted", error_code="active_seconds", trace=_trace(agent.messages)
        )
    except Exception as exc:
        return _failed(gateway, exc, _trace(agent.messages))

    usage = dict(result.metrics.accumulated_usage)
    reason = result.stop_reason
    common = {"stop_reason": reason, "usage": usage, "trace": _trace(agent.messages)}
    if reason == "cancelled":
        return _run(gateway, "cancelled", **common)
    if reason in _SDK_CAPS:
        return _run(gateway, "budget_exhausted", error_code=reason, **common)
    if reason in _BLOCKED:
        return _run(gateway, "blocked_output", error_code=reason, **common)
    analysis = result.structured_output
    if not isinstance(analysis, FailureAnalysis):
        return _run(gateway, "no_structured_output", error_code=reason, **common)
    try:
        validate_analysis(analysis, gateway.evidence_ids())
    except UnsupportedClaim as exc:
        return _run(gateway, "unsupported_claim", error_code=exc.code, detail=str(exc), **common)
    return _run(gateway, "completed", analysis=analysis, **common)


async def analyse_with_groq(
    *,
    env: Mapping[str, str],
    gateway: Gateway,
    budget: Budget | None = None,
    prompt: str = DEFAULT_TASK,
    cancel_signal: threading.Event | None = None,
    transport: httpx2.AsyncBaseTransport | None = None,
) -> AnalysisRun:
    """Read the Groq settings from ``env`` and run the analyst. Missing settings turn it off."""
    budget = budget or gateway.budget
    try:
        settings = read_groq_settings(env)
    except MissingCredentials as exc:
        return _run(
            gateway, "missing_credentials", error_code="missing_credentials", detail=str(exc)
        )
    async with groq_model(settings=settings, budget=budget, transport=transport) as model:
        return await run_failure_analysis(
            model=model,
            gateway=gateway,
            budget=budget,
            prompt=prompt,
            cancel_signal=cancel_signal,
        )
