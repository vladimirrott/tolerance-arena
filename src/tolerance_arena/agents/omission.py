# SPDX-License-Identifier: EUPL-1.2
"""The omission role in the Strands factory (issue 22). Needs the optional agent runtime.

The model proposes contributors from the closed vocabulary through one domain tool. The
validator rejects anything outside the vocabulary or caps, and the controller measures every
accepted proposal with the verifier after the model has finished. The model never sees the
planted answer, a measured gap or a verdict before it proposes, and no number it writes reaches
the report.
"""

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal, get_args

import httpx2
import openai
from strands.tools.tools import PythonAgentTool
from strands.types.exceptions import StructuredOutputException

from tolerance_arena import models as m
from tolerance_arena import omissions
from tolerance_arena import verify as v
from tolerance_arena.agents.analyst import (
    _BLOCKED,
    _SDK_CAPS,
    SDK_LIMITS,
    _cause_chain,
    _detail,
    _http_detail,
    _trace_of,
    load_prompt,
    rate_limit_metadata,
    render_problem_message,
)
from tolerance_arena.agents.budget import Budget, BudgetExhausted
from tolerance_arena.agents.factory import build_role_agent
from tolerance_arena.agents.gateway import ToolRejected
from tolerance_arena.agents.provider import (
    GROQ_BASE_URL,
    AdmissionDenied,
    InvalidCredentials,
    MissingCredentials,
    groq_model,
    read_groq_settings,
    sampling_for,
)
from tolerance_arena.agents.record import library_versions, scrub
from tolerance_arena.agents.schemas import OmissionSubmission
from tolerance_arena.agents.tools import _adapter, _spec
from tolerance_arena.bindings import CONTRIBUTOR_BOUNDS
from tolerance_arena.omissions import (
    MAX_PROPOSALS,
    SEARCH_CREDIT_BUDGET,
    Proposal,
    RejectedProposal,
    SearchBox,
    validate_proposal,
)

OmissionStatus = Literal[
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
_STATUSES = frozenset(get_args(OmissionStatus))
DEFAULT_OMISSION_TASK = (
    "Propose the manufacturing contributors this problem may leave out. Use the closed "
    "vocabulary, then finish with the structured summary."
)
LABEL = (
    "OMISSION ANALYSIS: the model proposed contributors and the verifier measured each one. "
    "Every contributor is an assumption, not validated."
)


@dataclass(frozen=True)
class OmissionRun:
    """One omission run: a typed status and the stored record."""

    status: OmissionStatus
    record: dict[str, Any]
    error_code: str | None = None
    detail: str | None = None

    def __post_init__(self) -> None:
        if self.status not in _STATUSES:
            raise ValueError(f"unknown status {self.status!r}")
        if self.record.get("status") != self.status:
            raise ValueError("the record status differs from the run status")


class OmissionCollector:
    """The proposals of one run. Validation is per proposal and never clamps."""

    def __init__(self, *, budget: Budget, box: SearchBox) -> None:
        self._budget = budget
        self._box = box
        self._lock = threading.Lock()
        self._proposals: list[Proposal | RejectedProposal] = []

    @property
    def box(self) -> SearchBox:
        return self._box

    def proposals(self) -> tuple[Proposal | RejectedProposal, ...]:
        with self._lock:
            return tuple(self._proposals)

    def propose(self, raw: object) -> dict[str, Any]:
        try:
            self._budget.charge_tool_dispatch()
        except BudgetExhausted as exc:
            raise ToolRejected("budget_exhausted", f"{exc.resource} exhausted") from exc
        if type(raw) is not dict or set(raw) != {"proposals"}:
            raise ToolRejected(
                "invalid_request", "propose_contributors takes exactly one proposals list"
            )
        items = raw["proposals"]
        if type(items) is not list or not 1 <= len(items) <= MAX_PROPOSALS:
            raise ToolRejected(
                "invalid_request", f"proposals must be a list of 1 to {MAX_PROPOSALS} objects"
            )
        accepted: list[dict[str, Any]] = []
        rejected: list[dict[str, Any]] = []
        for item in items:
            with self._lock:
                if len(self._proposals) >= MAX_PROPOSALS:
                    outcome: Proposal | RejectedProposal = RejectedProposal(
                        "proposal_limit",
                        f"at most {MAX_PROPOSALS} proposals are measured in one run",
                    )
                else:
                    outcome = validate_proposal(item)
                self._proposals.append(outcome)
            if isinstance(outcome, Proposal):
                accepted.append(outcome.as_json())
            else:
                rejected.append(outcome.as_json())
        return {
            "accepted": accepted,
            "rejected": rejected,
            "budget": self._budget.snapshot(),
        }


def _proposal_tool_spec() -> dict[str, Any]:
    proposal = {
        "type": "object",
        "properties": {
            "contributor": {
                "type": "string",
                "enum": sorted(CONTRIBUTOR_BOUNDS),
                "description": "One member of the closed contributor vocabulary.",
            },
            "lower": {"type": "number", "description": "Inclusive lower bound."},
            "upper": {"type": "number", "description": "Inclusive upper bound."},
            "rationale": {
                "type": "string",
                "description": "Why the problem may omit this contributor. Advisory only.",
            },
        },
        "required": ["contributor", "lower", "upper", "rationale"],
        "additionalProperties": False,
    }
    return _spec(
        "propose_contributors",
        f"Propose 1 to {MAX_PROPOSALS} unmodelled contributors from the closed vocabulary. "
        "Each proposal is validated against its cap and measured later by the verifier. "
        "A rejected proposal is returned with a reason and is not measured.",
        {
            "type": "object",
            "properties": {
                "proposals": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": MAX_PROPOSALS,
                    "items": proposal,
                }
            },
            "required": ["proposals"],
            "additionalProperties": False,
        },
    )


def build_omission_tools(collector: OmissionCollector) -> list[PythonAgentTool]:
    return [
        PythonAgentTool(
            "propose_contributors",
            _proposal_tool_spec(),  # type: ignore[arg-type]
            _adapter(collector.propose),  # type: ignore[arg-type]
        )
    ]


def _description(box: SearchBox, budget: Budget) -> dict[str, Any]:
    return {
        "parameters": {
            "angle_deg": {"range": list(box.angle_deg)},
            "offset_mm": {"range": list(box.offset_mm)},
        },
        "requirement": {"minimum_clearance_mm": v.MINIMUM_CLEARANCE_MM},
        "budget": budget.snapshot(),
    }


def _first_message(box: SearchBox, budget: Budget, task: str) -> str:
    return f"{render_problem_message(_description(box, budget))}\n\n{task}"


def _unmeasured_baseline() -> dict[str, Any]:
    return {
        "method": "bounded_grid",
        "angles_deg": [],
        "offsets_mm": [],
        "variation": {"coating_mm": 0.0, "orbit_growth_mm": 0.0, "angular_play_deg": 0.0},
        "credits_budget": SEARCH_CREDIT_BUDGET,
        "credits_spent": 0,
        "results": [],
        "worst": None,
        "scope": "No contributor search ran: the run ended before measurement.",
    }


def _problem_hashes() -> tuple[str, str]:
    spec = m.fixture_spec()
    return spec.policy_hash(), m.DesignRevision.from_spec(spec).geometry_hash


def _record(
    *,
    status: OmissionStatus,
    box: SearchBox,
    collector: OmissionCollector,
    baseline: Mapping[str, Any],
    entries: Sequence[Mapping[str, Any]],
    rejected: Sequence[Mapping[str, Any]],
    started_at: str,
    elapsed_s: float,
    budget: Budget,
    usage: Mapping[str, int] | None,
    stop_reason: str | None,
    error_code: str | None,
    detail: str | None,
    trace: Sequence[Mapping[str, Any]],
    admitted_tools: Sequence[str],
    summary: str | None,
) -> dict[str, Any]:
    policy_hash, design_hash = _problem_hashes()
    record = omissions.build_omission_record(
        box=box,
        proposals=collector.proposals(),
        baseline=baseline,
        entries=entries,
        rejected=rejected,
        policy_hash=policy_hash,
        design_hash=design_hash,
        extra={
            "label": LABEL,
            "driver": "scripted",
            "provider": None,
            "base_url": None,
            "model_id": None,
            "reasoning_effort": None,
            "sampling": None,
            "started_at": started_at,
            "elapsed_s": round(elapsed_s, 3),
            "versions": library_versions(),
            "status": status,
            "stop_reason": stop_reason,
            "error_code": error_code,
            "detail": detail,
            "usage": dict(usage) if usage is not None else None,
            "usage_known": usage is not None,
            "budget": budget.snapshot(),
            "counters": budget.counters(),
            "admitted_tools": list(admitted_tools),
            "trace": [dict(row) for row in trace],
            "summary": summary,
        },
    )
    return record


def _failed_status(exc: BaseException) -> tuple[OmissionStatus, str | None, str | None]:
    for link in _cause_chain(exc):
        if isinstance(link, AdmissionDenied):
            exhausted = link.budget_resource is not None
            return (
                "budget_exhausted" if exhausted else "request_denied",
                link.code,
                str(link),
            )
        if isinstance(link, BudgetExhausted):
            return "budget_exhausted", link.resource, None
    for link in _cause_chain(exc):
        if isinstance(link, openai.APIStatusError) and link.status_code == 429:
            return "provider_rate_limited", "http_429", None
    if any(isinstance(link, StructuredOutputException) for link in _cause_chain(exc)):
        return "no_structured_output", "StructuredOutputException", None
    return "provider_error", type(exc).__name__, _http_detail(exc)


def _rate_limit(exc: BaseException) -> dict[str, str]:
    for link in _cause_chain(exc):
        if isinstance(link, openai.APIStatusError) and link.status_code == 429:
            return rate_limit_metadata(link.response.headers)
    return {}


async def run_omission_analysis(
    *,
    model: Any,
    measure: Any,
    box: SearchBox | None = None,
    budget: Budget | None = None,
    prompt: str = DEFAULT_OMISSION_TASK,
    cancel_signal: threading.Event | None = None,
) -> OmissionRun:
    """Run the omission role once, then measure the accepted proposals."""
    box = box or SearchBox()
    budget = budget or Budget()
    collector = OmissionCollector(budget=budget, box=box)
    cancel = cancel_signal or threading.Event()
    started = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    clock = time.monotonic()
    if cancel.is_set():
        return _finish(
            "cancelled",
            box=box,
            collector=collector,
            measure=measure,
            started=started,
            clock=clock,
            budget=budget,
            stop_reason="cancelled",
            error_code="cancelled",
            detail=None,
            trace=(),
            admitted=(),
            summary=None,
        )
    try:
        budget.begin_invocation()
    except BudgetExhausted as exc:
        return _finish(
            "budget_exhausted",
            box=box,
            collector=collector,
            measure=measure,
            started=started,
            clock=clock,
            budget=budget,
            stop_reason=None,
            error_code=exc.resource,
            detail=None,
            trace=(),
            admitted=(),
            summary=None,
        )
    try:
        agent = build_role_agent(
            model=model,
            domain_tools=build_omission_tools(collector),
            domain_prompt=load_prompt("omission_analyst"),
        )
        admitted = tuple(sorted(agent.tool_registry.get_all_tools_config()))
    except Exception as exc:
        return _finish(
            "provider_error",
            box=box,
            collector=collector,
            measure=measure,
            started=started,
            clock=clock,
            budget=budget,
            stop_reason=None,
            error_code="agent_build_failed",
            detail=type(exc).__name__,
            trace=(),
            admitted=(),
            summary=None,
        )
    try:
        first = _first_message(box, budget, prompt)
    except Exception as exc:
        trace, note = _trace_of(agent)
        return _finish(
            "provider_error",
            box=box,
            collector=collector,
            measure=measure,
            started=started,
            clock=clock,
            budget=budget,
            stop_reason=None,
            error_code=type(exc).__name__,
            detail=note,
            trace=trace,
            admitted=admitted,
            summary=None,
        )

    remaining = max(
        budget.snapshot()["active_seconds"]["limit"] - budget.snapshot()["active_seconds"]["used"],
        0.001,
    )
    deadline = asyncio.timeout(remaining)
    try:
        async with deadline:
            result = await agent.invoke_async(
                first,
                limits=dict(SDK_LIMITS),  # type: ignore[arg-type]
                cancel_signal=cancel,
                structured_output_model=OmissionSubmission,
            )
    except asyncio.CancelledError:
        cancel.set()
        task = asyncio.current_task()
        if task is not None and task.cancelling() > 0:
            raise
        trace, note = _trace_of(agent)
        return _finish(
            "cancelled",
            box=box,
            collector=collector,
            measure=measure,
            started=started,
            clock=clock,
            budget=budget,
            stop_reason="cancelled",
            error_code="cancelled",
            detail=note,
            trace=trace,
            admitted=admitted,
            summary=None,
        )
    except Exception as exc:
        trace, note = _trace_of(agent)
        failed_status, code, detail = _failed_status(exc)
        if deadline.expired():
            cancel.set()
            failed_status, code, detail = "budget_exhausted", "active_seconds", note
        return _finish(
            failed_status,
            box=box,
            collector=collector,
            measure=measure,
            started=started,
            clock=clock,
            budget=budget,
            stop_reason=None,
            error_code=code,
            detail=_detail(detail, note),
            trace=trace,
            admitted=admitted,
            summary=None,
            rate_limit=_rate_limit(exc),
        )

    usage: dict[str, int] = {
        str(key): int(str(value)) for key, value in dict(result.metrics.accumulated_usage).items()
    }
    reason = result.stop_reason
    trace, note = _trace_of(agent)
    status: OmissionStatus = "completed"
    error_code: str | None = None
    detail = note
    summary: str | None = None
    if reason == "cancelled":
        status, error_code = "cancelled", "cancelled"
    elif reason in _SDK_CAPS:
        status, error_code = "budget_exhausted", reason
    elif reason in _BLOCKED:
        status, error_code = "blocked_output", reason
    else:
        submission = result.structured_output
        if not isinstance(submission, OmissionSubmission):
            status, error_code = "no_structured_output", reason
        elif omissions.summary_claim(submission.summary) is not None:
            status, error_code = "unsupported_claim", "unsupported_claim"
            detail = _detail(
                f"the summary claims more than an assumption: "
                f"{omissions.summary_claim(submission.summary)!r}",
                note,
            )
        elif usage.get("totalTokens", 0) <= 0:
            status, error_code = "provider_error", "usage_not_reported"
        else:
            summary = submission.summary
    return _finish(
        status,
        box=box,
        collector=collector,
        measure=measure,
        started=started,
        clock=clock,
        budget=budget,
        stop_reason=reason,
        error_code=error_code,
        detail=detail,
        trace=trace,
        admitted=admitted,
        summary=summary,
        usage=usage,
    )


def _finish(
    status: OmissionStatus,
    *,
    box: SearchBox,
    collector: OmissionCollector,
    measure: Any,
    started: str,
    clock: float,
    budget: Budget,
    stop_reason: str | None,
    error_code: str | None,
    detail: str | None,
    trace: Sequence[Mapping[str, Any]],
    admitted: Sequence[str],
    summary: str | None,
    usage: Mapping[str, int] | None = None,
    rate_limit: Mapping[str, str] | None = None,
) -> OmissionRun:
    measured = status in {"completed", "unsupported_claim"}
    if measured:
        baseline, entries, rejected = omissions.measure_proposals(
            collector.proposals(), measure, box=box
        )
    else:
        baseline, entries, rejected = (
            _unmeasured_baseline(),
            [],
            [
                proposal.as_json()
                for proposal in collector.proposals()
                if isinstance(proposal, RejectedProposal)
            ],
        )
    record = _record(
        status=status,
        box=box,
        collector=collector,
        baseline=baseline,
        entries=entries,
        rejected=rejected,
        started_at=started,
        elapsed_s=time.monotonic() - clock,
        budget=budget,
        usage=usage,
        stop_reason=stop_reason,
        error_code=error_code,
        detail=detail,
        trace=trace,
        admitted_tools=admitted,
        summary=summary,
    )
    if rate_limit:
        record["rate_limit"] = dict(rate_limit)
    return OmissionRun(status, record, error_code, detail)


async def analyse_omissions_with_groq(
    *,
    env: Mapping[str, str],
    measure: Any,
    box: SearchBox | None = None,
    budget: Budget | None = None,
    prompt: str = DEFAULT_OMISSION_TASK,
    cancel_signal: threading.Event | None = None,
    transport: httpx2.AsyncBaseTransport | None = None,
) -> OmissionRun:
    """Read the Groq settings and run the omission role. Missing settings turn it off."""
    budget = budget or Budget()
    box = box or SearchBox()
    started = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    clock = time.monotonic()
    try:
        settings = read_groq_settings(env)
    except InvalidCredentials as exc:
        return _settings_failure(
            "missing_credentials", "invalid_credentials", str(exc), box, budget, started, clock
        )
    except MissingCredentials as exc:
        return _settings_failure(
            "missing_credentials", "missing_credentials", str(exc), box, budget, started, clock
        )
    async with groq_model(settings=settings, budget=budget, transport=transport) as model:
        run = await run_omission_analysis(
            model=model,
            measure=measure,
            box=box,
            budget=budget,
            prompt=prompt,
            cancel_signal=cancel_signal,
        )
    record = dict(run.record)
    record.update(
        {
            "driver": "groq",
            "provider": "groq",
            "base_url": GROQ_BASE_URL,
            "model_id": settings.model_id,
            "reasoning_effort": settings.reasoning_effort,
            "sampling": sampling_for(settings),
        }
    )
    return OmissionRun(run.status, scrub(record, [settings.api_key]), run.error_code, run.detail)


def _settings_failure(
    status: OmissionStatus,
    code: str,
    detail: str,
    box: SearchBox,
    budget: Budget,
    started: str,
    clock: float,
) -> OmissionRun:
    collector = OmissionCollector(budget=budget, box=box)
    return _finish(
        status,
        box=box,
        collector=collector,
        measure=None,
        started=started,
        clock=clock,
        budget=budget,
        stop_reason=None,
        error_code=code,
        detail=detail,
        trace=(),
        admitted=(),
        summary=None,
    )
