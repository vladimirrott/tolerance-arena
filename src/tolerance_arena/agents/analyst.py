# SPDX-License-Identifier: EUPL-1.2
"""One failure-analyst run (spec 8.2, 8.5 and 8.6). Needs the optional agent runtime.

A run ends in exactly one typed status. The campaign outcome and the evidence ids always come
from the gateway's stored verifier results, never from what the model wrote, so a failed summary
cannot erase a measured counterexample and an empty answer cannot make a clean campaign. Error
details carry codes, class names and the controller's own messages (a missing variable name, the
refused parameter, the matched phrase). The text of a provider exception is never copied: it can
quote headers or credentials.
"""

from __future__ import annotations

import asyncio
import re
import threading
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from importlib.resources import files
from types import MappingProxyType
from typing import Any, Literal, get_args

import httpx2
import openai
from strands.types.exceptions import StructuredOutputException

from tolerance_arena.agents.budget import Budget, BudgetExhausted
from tolerance_arena.agents.factory import build_role_agent
from tolerance_arena.agents.gateway import Gateway, ParameterBox
from tolerance_arena.agents.provider import (
    MAX_OUTPUT_TOKENS,
    AdmissionDenied,
    InvalidCredentials,
    MissingCredentials,
    groq_model,
    read_groq_settings,
)
from tolerance_arena.agents.schemas import (
    FailureAnalysis,
    GapAtPose,
    HarnessSummary,
    TerminalAnalysis,
    UnsupportedClaim,
    validate_analysis,
)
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
    "provider_rate_limited",
]

DEFAULT_TASK = (
    "Look for poses where the declared clearance requirement fails. Measure scenarios with the "
    "tools, then report what the verifier measured."
)
# Secondary SDK caps (spec 8.5). They are checked between iterations, not a hard budget.
SDK_LIMITS = MappingProxyType(
    {
        "turns": 4,
        "output_tokens": MAX_OUTPUT_TOKENS,
        "total_tokens": 10000,
        "structured_output_attempts": 2,
    }
)
_BLOCKED = frozenset({"content_filtered", "guardrail_intervened"})
_SDK_CAPS = frozenset({"limit_turns", "limit_output_tokens", "limit_total_tokens"})
_STATUSES = frozenset(get_args(Status))
_ZERO_USAGE = {"inputTokens": 0, "outputTokens": 0, "totalTokens": 0}
# A 429 keeps only the timing headers Groq sends with it (spec 8.8), and only when the value is
# a plain duration ("7", "2m59.56s", "250ms") or an HTTP date. Anything else is dropped, never cut
# down, so no header can carry a credential or free text into the record.
_RATE_LIMIT_NAME = re.compile(r"retry-after|x-ratelimit-reset-[a-z]{1,16}")
_DURATION = re.compile(r"(?:\d+(?:\.\d+)?(?:ms|s|m|h|d)?)+")
_HTTP_DATE = re.compile(r"[A-Z][a-z]{2}, \d{2} [A-Z][a-z]{2} \d{4} \d{2}:\d{2}:\d{2} GMT")
_RATE_LIMIT_MAX_VALUE = 32
_RATE_LIMIT_MAX_ENTRIES = 4


def rate_limit_metadata(headers: Mapping[str, str]) -> dict[str, str]:
    """The retry and reset headers of a 429, sanitised: lowercase names, bounded timing values."""
    kept: dict[str, str] = {}
    for raw_name, value in headers.items():
        name = raw_name.lower()
        if not _RATE_LIMIT_NAME.fullmatch(name) or len(value) > _RATE_LIMIT_MAX_VALUE:
            continue
        if _DURATION.fullmatch(value) or _HTTP_DATE.fullmatch(value):
            kept[name] = value
    return dict(sorted(kept.items())[:_RATE_LIMIT_MAX_ENTRIES])


def _freeze(value: Any) -> Any:
    """A deep, read-only copy of nested mappings. Other values are returned as they are."""
    if isinstance(value, Mapping):
        return MappingProxyType({key: _freeze(item) for key, item in value.items()})
    return value


@dataclass(frozen=True)
class AnalysisRun:
    """One run, in exactly one status. The constructor refuses a combination that cannot happen.

    ``usage`` is ``None`` when the model was asked and reported no usage. It is a real zero
    mapping when no model request was sent. ``usage``, ``budget`` and ``counters`` are read-only.
    """

    status: Status
    analysis: FailureAnalysis | None
    outcome: Conclusion
    evidence_ids: tuple[str, ...]
    stop_reason: str | None
    usage: Mapping[str, int] | None
    budget: Mapping[str, Mapping[str, float]]
    counters: Mapping[str, int]
    error_code: str | None = None
    detail: str | None = None
    trace: tuple[dict[str, Any], ...] = ()
    admitted_tools: tuple[str, ...] = ()
    rate_limit: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        completed = self.status == "completed"
        if self.status not in _STATUSES:
            raise ValueError(f"unknown status {self.status!r}")
        if completed != (self.analysis is not None):
            raise ValueError("a run carries an analysis exactly when its status is completed")
        if completed != (self.error_code is None):
            raise ValueError("a completed run has no error code and every other status has one")
        if self.rate_limit and self.status != "provider_rate_limited":
            raise ValueError("only a provider_rate_limited run carries rate limit metadata")
        if completed and self.usage is None:
            raise ValueError("a completed run needs known usage")
        if self.outcome == "no_failure_found" and not self.evidence_ids:
            raise ValueError("no_failure_found needs the measured results it rests on")
        if self.analysis is not None and not set(self.analysis.evidence_ids) <= set(
            self.evidence_ids
        ):
            raise ValueError("the analysis cites an id that no completed measurement carries")
        for name in ("usage", "budget", "counters", "rate_limit"):
            value = getattr(self, name)
            if value is not None:
                object.__setattr__(self, name, _freeze(value))


def load_prompt(role: str = "failure_analyst") -> str:
    return files("tolerance_arena.agents").joinpath(f"prompts/{role}.md").read_text("utf-8")


def render_problem_message(description: Mapping[str, Any]) -> str:
    """The declared ranges, requirement and budget limits of one gateway, and no result."""
    parameters = description["parameters"]
    requirement = description["requirement"]
    budget = description["budget"]
    angle = parameters["angle_deg"]["range"]
    offset = parameters["offset_mm"]["range"]
    lines = [
        "Declared problem for this run:",
        f"- angle_deg: {angle[0]} to {angle[1]} degrees",
        f"- offset_mm: {offset[0]} to {offset[1]} mm, written as signed decimal text",
        f"- minimum_clearance_mm: {requirement['minimum_clearance_mm']} mm",
        "Budget limits:",
    ]
    lines.extend(
        f"- {name}: {budget[name]['limit']}"
        for name in (
            "evaluation_credits",
            "model_requests",
            "tool_dispatches",
            "active_seconds",
            "agent_invocations",
        )
    )
    lines.append("Use these declared values for the ranges, the requirement and the budget limits.")
    return "\n".join(lines)


def _first_message(gateway: Gateway, task: str) -> str:
    """The task plus the gateway's own problem description, rendered before the first request."""
    return f"{render_problem_message(gateway.describe_problem({}))}\n\n{task}"


def _trace_block(block: Mapping[str, Any]) -> dict[str, Any] | None:
    """One content block as a plain row, or None for reasoning and unknown blocks."""
    if "text" in block:
        return {"kind": "text", "text": block["text"]}
    if "toolUse" in block:
        use = block["toolUse"]
        return {"kind": "tool_use", "name": use["name"], "input": use["input"]}
    if "toolResult" in block:
        result = block["toolResult"]
        text = "".join(part.get("text", "") for part in result["content"])
        return {"kind": "tool_result", "status": result["status"], "text": text}
    return None


def _trace(messages: list[Any]) -> tuple[dict[str, Any], ...]:
    """The conversation as plain rows. Reasoning blocks and unknown blocks are dropped.

    A message without ``role`` or ``content`` raises KeyError: ``_trace_of`` is the caller that
    keeps such a message from hiding the error that ended the run.
    """
    return tuple(
        {
            "role": message["role"],
            "content": [row for block in message["content"] if (row := _trace_block(block))],
        }
        for message in messages
    )


def _trace_of(agent: Any) -> tuple[tuple[dict[str, Any], ...], str | None]:
    """The trace, or an empty one and a note when a malformed message defeats ``_trace``.

    It runs inside exception handlers, so it must never raise: a failure here would hide the
    error that ended the run.
    """
    try:
        return _trace(agent.messages), None
    except Exception:
        return (), "trace_unavailable"


def _detail(*parts: str | None) -> str | None:
    kept = [part for part in parts if part]
    return "; ".join(kept) if kept else None


def _cause_chain(exc: BaseException | None) -> Iterator[BaseException]:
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
    rate_limit: Mapping[str, str] | None = None,
) -> AnalysisRun:
    snapshot = gateway.budget.snapshot()
    return AnalysisRun(
        status=status,
        analysis=analysis,
        outcome=gateway.outcome(),
        evidence_ids=tuple(sorted(gateway.evidence_ids())),
        stop_reason=stop_reason,
        usage=_known_usage(usage, asked=snapshot["model_requests"]["used"] > 0),
        budget=snapshot,
        counters=gateway.budget.counters(),
        error_code=error_code,
        detail=detail,
        trace=trace,
        rate_limit=rate_limit or {},
    )


def _known_usage(usage: Mapping[str, int] | None, *, asked: bool) -> dict[str, int] | None:
    """Usage as reported, a zero mapping when no request was sent, ``None`` when it is unknown."""
    if usage is not None and usage.get("totalTokens", 0) > 0:
        return dict(usage)
    return None if asked else dict(_ZERO_USAGE)


def harness_summary(measured: Sequence[Mapping[str, Any]], box: ParameterBox) -> HarnessSummary:
    """The terminal analysis written by code from stored results (AT-03).

    Only rows with a measured gap count. A repeated pose counts once, and no model text enters.
    ``smallest_gap`` is ``None`` when no query completed.
    """
    completed = [row for row in measured if row.get("gap_mm") is not None]
    smallest = (
        min(completed, key=lambda row: (row["gap_mm"], row["result_id"])) if completed else None
    )
    return HarnessSummary(
        poses_measured=len({(row["angle_deg"], row["offset_mm"]) for row in completed}),
        smallest_gap=(
            None
            if smallest is None
            else GapAtPose(
                result_id=smallest["result_id"],
                angle_deg=smallest["angle_deg"],
                offset_mm=smallest["offset_mm"],
                gap_mm=smallest["gap_mm"],
            )
        ),
        violated_result_ids=tuple(
            sorted(row["result_id"] for row in completed if row["verdict"] == "violated")
        ),
        parameter_box=box.as_json(),
    )


def terminal_analysis(
    run: AnalysisRun, measured: Sequence[Mapping[str, Any]], box: ParameterBox
) -> TerminalAnalysis:
    """Who wrote the run's terminal analysis, and the summary when code wrote it (AT-03).

    A model answer is the model's. Otherwise a run with at least one completed evaluation gets a
    summary computed from the stored results. A run that measured nothing gets neither, and its
    status stays whatever it was: nothing measured is never a pass.
    """
    if run.analysis is not None:
        return TerminalAnalysis(analysis_source="model")
    summary = harness_summary(measured, box)
    if summary.poses_measured == 0:
        return TerminalAnalysis()
    return TerminalAnalysis(analysis_source="harness", harness_summary=summary)


_PROVIDER_MESSAGE_LIMIT = 300


def _http_detail(exc: BaseException) -> str | None:
    """The provider's HTTP status, error code and a bounded message, so a 4xx is diagnosable."""
    for link in _cause_chain(exc):
        if isinstance(link, openai.APIStatusError):
            body = link.body if isinstance(link.body, Mapping) else {}
            code = body.get("code")
            message = str(body.get("message") or "")[:_PROVIDER_MESSAGE_LIMIT]
            return _detail(f"http_{link.status_code}", f"code={code}" if code else None, message)
    return None


def _failed(
    gateway: Gateway,
    exc: BaseException,
    trace: tuple[dict[str, Any], ...],
    detail: str | None = None,
) -> AnalysisRun:
    for link in _cause_chain(exc):
        if isinstance(link, AdmissionDenied):
            exhausted = link.budget_resource is not None
            return _run(
                gateway,
                "budget_exhausted" if exhausted else "request_denied",
                error_code=link.code,
                detail=_detail(str(link), detail),
                trace=trace,
            )
        if isinstance(link, BudgetExhausted):
            return _run(
                gateway, "budget_exhausted", error_code=link.resource, detail=detail, trace=trace
            )
    for link in _cause_chain(exc):
        # Only the HTTP status counts: a message that mentions a rate limit is not a 429.
        if isinstance(link, openai.APIStatusError) and link.status_code == 429:
            return _run(
                gateway,
                "provider_rate_limited",
                error_code="http_429",
                detail=detail,
                trace=trace,
                rate_limit=rate_limit_metadata(link.response.headers),
            )
    if any(isinstance(link, StructuredOutputException) for link in _cause_chain(exc)):
        return _run(
            gateway,
            "no_structured_output",
            error_code="StructuredOutputException",
            detail=detail,
            trace=trace,
        )
    return _run(
        gateway,
        "provider_error",
        error_code=type(exc).__name__,
        detail=_detail(_http_detail(exc), detail),
        trace=trace,
    )


def _gateway_budget(gateway: Gateway, budget: Budget | None) -> Budget:
    """The budget of the run. A different one would let the run spend what the record omits."""
    if budget is not None and budget is not gateway.budget:
        raise ValueError("the budget must be the gateway's own budget")
    return gateway.budget


async def run_failure_analysis(
    *,
    model: Any,
    gateway: Gateway,
    budget: Budget | None = None,
    prompt: str = DEFAULT_TASK,
    cancel_signal: threading.Event | None = None,
    limits: Mapping[str, int] | None = None,
) -> AnalysisRun:
    """Run the failure analyst once. ``cancel_signal`` is the controller's Stop for this run.

    ``limits`` replaces the secondary SDK caps of ``SDK_LIMITS`` for this run. Rung v7 passes a cap
    of one turn so that the loop ends after the first model request.
    """
    budget = _gateway_budget(gateway, budget)
    cancel = cancel_signal or threading.Event()
    if cancel.is_set():
        return _run(gateway, "cancelled", stop_reason="cancelled", error_code="cancelled")
    try:
        budget.begin_invocation()
    except BudgetExhausted as exc:
        return _run(gateway, "budget_exhausted", error_code=exc.resource)

    try:
        agent = build_role_agent(
            model=model, domain_tools=build_domain_tools(gateway), domain_prompt=load_prompt()
        )
        admitted = tuple(sorted(agent.tool_registry.get_all_tools_config()))
    except Exception as exc:  # the invocation is spent: say so instead of raising
        return _run(
            gateway, "provider_error", error_code="agent_build_failed", detail=type(exc).__name__
        )
    try:
        first_message = _first_message(gateway, prompt)
    except Exception as exc:
        trace, note = _trace_of(agent)
        return replace(_failed(gateway, exc, trace, note), admitted_tools=admitted)
    run = await _invoke(agent, gateway, first_message, cancel, limits or SDK_LIMITS)
    return replace(run, admitted_tools=admitted)


def _own_task_is_cancelling() -> bool:
    task = asyncio.current_task()
    return task is not None and task.cancelling() > 0


async def _invoke(
    agent: Any,
    gateway: Gateway,
    prompt: str,
    cancel: threading.Event,
    limits: Mapping[str, int] = SDK_LIMITS,
) -> AnalysisRun:
    clock = gateway.budget.snapshot()["active_seconds"]
    remaining = max(clock["limit"] - clock["used"], 0.001)
    deadline = asyncio.timeout(remaining)
    try:
        async with deadline:
            result = await agent.invoke_async(
                prompt,
                limits=dict(limits),
                cancel_signal=cancel,
                structured_output_model=FailureAnalysis,
            )
    except asyncio.CancelledError:
        cancel.set()
        if _own_task_is_cancelling():
            raise  # the caller cancelled this task: let it stop
        trace, note = _trace_of(agent)
        return _run(
            gateway,
            "cancelled",
            stop_reason="cancelled",
            error_code="cancelled",
            detail=note,
            trace=trace,
        )
    except Exception as exc:
        trace, note = _trace_of(agent)
        if deadline.expired():
            # Ask a running tool to stop. This deadline bounds the wait for the model; a tool
            # thread is not cancelled, and the gateway checks the deadline between scenarios.
            cancel.set()
            return _run(
                gateway, "budget_exhausted", error_code="active_seconds", detail=note, trace=trace
            )
        return _failed(gateway, exc, trace, note)

    usage = dict(result.metrics.accumulated_usage)
    reason = result.stop_reason
    trace, note = _trace_of(agent)
    common = {"stop_reason": reason, "usage": usage, "trace": trace}
    if reason == "cancelled":
        return _run(gateway, "cancelled", error_code="cancelled", detail=note, **common)
    if reason in _SDK_CAPS:
        return _run(gateway, "budget_exhausted", error_code=reason, detail=note, **common)
    if reason in _BLOCKED:
        return _run(gateway, "blocked_output", error_code=reason, detail=note, **common)
    analysis = result.structured_output
    if not isinstance(analysis, FailureAnalysis):
        return _run(gateway, "no_structured_output", error_code=reason, detail=note, **common)
    try:
        validate_analysis(analysis, gateway.evidence_ids())
    except UnsupportedClaim as exc:
        return _run(
            gateway,
            "unsupported_claim",
            error_code=exc.code,
            detail=_detail(str(exc), note),
            **common,
        )
    if usage.get("totalTokens", 0) <= 0:
        # The record would not say what the run cost, so the answer is not reported as completed.
        return _run(
            gateway, "provider_error", error_code="usage_not_reported", detail=note, **common
        )
    return _run(gateway, "completed", analysis=analysis, detail=note, **common)


async def analyse_with_groq(
    *,
    env: Mapping[str, str],
    gateway: Gateway,
    budget: Budget | None = None,
    prompt: str = DEFAULT_TASK,
    cancel_signal: threading.Event | None = None,
    transport: httpx2.AsyncBaseTransport | None = None,
    limits: Mapping[str, int] | None = None,
) -> AnalysisRun:
    """Read the Groq settings from ``env`` and run the analyst. Missing settings turn it off."""
    budget = _gateway_budget(gateway, budget)
    try:
        settings = read_groq_settings(env)
    except InvalidCredentials as exc:
        return _run(
            gateway, "missing_credentials", error_code="invalid_credentials", detail=str(exc)
        )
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
            limits=limits,
        )
