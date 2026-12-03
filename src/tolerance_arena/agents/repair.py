# SPDX-License-Identifier: EUPL-1.2
"""The restricted repair proposer role (issue 16). Needs the optional agent runtime.

The role receives the design note, allowed bindings, original values, fixed-policy summary,
advisory guard and approved source evidence. It can propose one candidate. It cannot evaluate
geometry, create the candidate revision, select it, apply it, search, read files or delegate.
The controller owns every one of those actions.
"""

from __future__ import annotations

import asyncio
import json
import threading
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal, cast, get_args

import httpx2
import openai
from strands.tools.tools import PythonAgentTool
from strands.types.exceptions import StructuredOutputException

from tolerance_arena import repair
from tolerance_arena.agents.analyst import (
    _BLOCKED,
    _SDK_CAPS,
    SDK_LIMITS,
    _cause_chain,
    _detail,
    _http_detail,
    _trace_of,
    load_prompt,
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
from tolerance_arena.agents.schemas import (
    FailureAnalysis,
    RepairSubmission,
    UnsupportedClaim,
    validate_analysis,
)
from tolerance_arena.agents.tools import _adapter, _spec

RepairStatus = Literal[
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
_STATUSES = frozenset(get_args(RepairStatus))
DEFAULT_REPAIR_TASK = (
    "Propose one permitted nominal design change that addresses the confirmed source case. "
    "Read the approved evidence, cite its result ids, and submit one proposal for user review."
)
MAX_RATIONALE_CHARS = 1000


def _exact(raw: object, keys: frozenset[str], tool: str) -> dict[str, Any]:
    if type(raw) is not dict:
        raise ToolRejected("invalid_request", f"{tool} takes a JSON object")
    unknown = sorted(set(raw) - keys)
    missing = sorted(keys - set(raw))
    if unknown or missing:
        raise ToolRejected(
            "invalid_request",
            f"{tool} arguments: unknown {unknown or 'none'}, missing {missing or 'none'}",
        )
    return raw


def _charge(budget: Budget) -> None:
    try:
        budget.charge_tool_dispatch()
    except BudgetExhausted as exc:
        raise ToolRejected("budget_exhausted", f"{exc.resource} exhausted") from exc


def _code(message: str) -> str:
    return message.split(":", 1)[0] if ":" in message else "invalid_proposal"


class RepairGateway:
    """The only path from the repair model to a proposal. It holds no evaluation authority."""

    def __init__(
        self,
        *,
        campaign: repair.RepairCampaign,
        budget: Budget,
        measure: object | None = None,
    ) -> None:
        if not isinstance(campaign, repair.RepairCampaign):
            raise TypeError(f"campaign must be a RepairCampaign, got {type(campaign).__name__}")
        if not isinstance(budget, Budget):
            raise TypeError(f"budget must be a Budget, got {type(budget).__name__}")
        self._campaign = campaign
        self._budget = budget
        # Accepted only to make the non-authority explicit: there is no evaluation method here.
        self._measure = measure
        self._lock = threading.Lock()
        self._attempted = False
        self._proposal: repair.RepairProposal | None = None
        self._review: repair.ProposalReview | None = None
        self._rejected: list[dict[str, str]] = []

    @property
    def budget(self) -> Budget:
        return self._budget

    @property
    def campaign(self) -> repair.RepairCampaign:
        return self._campaign

    @property
    def proposal(self) -> repair.RepairProposal | None:
        with self._lock:
            return self._proposal

    @property
    def review(self) -> repair.ProposalReview | None:
        with self._lock:
            return self._review

    def evidence_ids(self) -> frozenset[str]:
        return frozenset(result.result_id for result in self._campaign.approved_evidence())

    def _description(self) -> dict[str, Any]:
        policy = self._campaign.policy
        return {
            "fixture": "rotating_pin_v1",
            "units": {"length": "mm", "angle": "deg"},
            "design_note": policy.design_note,
            "allowed_bindings": [
                {
                    "binding_id": binding.binding_id,
                    "parameter": binding.parameter,
                    "unit": binding.unit,
                    "minimum": binding.minimum,
                    "maximum": binding.maximum,
                    "original_value_mm": self._campaign.original.value_of(binding.binding_id),
                }
                for binding in policy.allowed_bindings
            ],
            "fixed_policy": {
                "policy_hash": policy.policy_hash(),
                "checked_pair": list(policy.requirement.checked_pair),
                "minimum_clearance_mm": policy.requirement.minimum_clearance_mm,
                "angle_bounds_deg": list(policy.angle_bounds_deg),
                "offset_bounds_mm": list(policy.offset_bounds_mm),
                "base_design_revision_id": self._campaign.original.revision_id,
            },
            "advisory_guard_mm": repair.ADVISORY_GUARD_MM,
            "source_counterexample_id": self._campaign.source.counterexample_id,
            "source_result_ids": sorted(self.evidence_ids()),
            "budget": self._budget.snapshot(),
        }

    def describe_problem(self, raw: object) -> dict[str, Any]:
        _charge(self._budget)
        _exact(raw, frozenset(), "describe_problem")
        return self._description()

    def read_evidence(self, raw: object) -> dict[str, Any]:
        _charge(self._budget)
        body = _exact(raw, frozenset({"ids"}), "read_evidence")
        ids = body["ids"]
        if type(ids) is not list or not 1 <= len(ids) <= 8:
            raise ToolRejected("invalid_request", "ids must be a list of 1 to 8 strings")
        if any(type(key) is not str for key in ids):
            raise ToolRejected("invalid_request", "every id must be a string")
        known = {result.result_id: result for result in self._campaign.approved_evidence()}
        evidence = [
            {"id": key, "status": "not_found"}
            if key not in known
            else {"id": key, "status": "found", **repair.evidence_document(known[key])}
            for key in ids
        ]
        return {"evidence": evidence, "budget": self._budget.snapshot()}

    def validate_text(
        self, text: object, evidence_ids: Sequence[str], *, summary: bool = False
    ) -> None:
        if type(text) is not str or not text.strip() or len(text.strip()) > MAX_RATIONALE_CHARS:
            raise ToolRejected(
                "invalid_rationale",
                f"the explanation must be 1 to {MAX_RATIONALE_CHARS} characters",
            )
        try:
            repair.validate_explanation_numbers(
                text, evidence_ids, self._campaign.approved_evidence()
            )
        except repair.InvalidProposal as exc:
            raise ToolRejected(_code(str(exc)), str(exc)) from exc
        try:
            analysis = FailureAnalysis(
                summary=text.strip(),
                evidence_ids=tuple(evidence_ids),
                suggested_next_action="inspect_finding",
            )
            validate_analysis(analysis, self.evidence_ids())
        except UnsupportedClaim as exc:
            raise ToolRejected(exc.code, str(exc)) from exc
        except ValueError as exc:
            raise ToolRejected("unsupported_claim", str(exc)) from exc
        if summary and self._proposal is not None:
            expected = set(self._proposal.candidate.evidence_ids)
            if set(evidence_ids) != expected:
                raise ToolRejected(
                    "unknown_evidence_id", "the summary cites a different result set"
                )

    def propose_revision(self, raw: object) -> dict[str, Any]:
        _charge(self._budget)
        body = _exact(
            raw,
            frozenset({"binding_id", "new_nominal_value_mm", "rationale", "evidence_ids"}),
            "propose_revision",
        )
        with self._lock:
            if self._attempted:
                self._rejected.append(
                    {"code": "proposal_limit", "reason": "one AI proposal per invocation"}
                )
                raise ToolRejected(
                    "proposal_limit", "one AI proposal is allowed in this invocation"
                )
            self._attempted = True
        binding_id = body["binding_id"]
        value = body["new_nominal_value_mm"]
        rationale = body["rationale"]
        evidence_ids = body["evidence_ids"]
        if type(binding_id) is not str or not binding_id:
            raise ToolRejected("invalid_request", "binding_id must be a non-empty string")
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise ToolRejected("invalid_request", "new_nominal_value_mm must be a number")
        if type(evidence_ids) is not list or any(type(key) is not str for key in evidence_ids):
            raise ToolRejected("invalid_request", "evidence_ids must be a list of strings")
        self.validate_text(rationale, evidence_ids)
        try:
            proposal = repair.proposal_from_values(
                self._campaign,
                binding_id=binding_id,
                new_nominal_value_mm=value,
                rationale=rationale,
                evidence_ids=evidence_ids,
                provenance="model",
            )
            review = repair.review_proposal(proposal, self._campaign)
        except repair.RepairError as exc:
            message = str(exc)
            self._rejected.append({"code": _code(message), "reason": message})
            raise ToolRejected(_code(message), message) from exc
        except ValueError as exc:
            message = str(exc)
            self._rejected.append({"code": "invalid_proposal", "reason": message})
            raise ToolRejected("invalid_proposal", message) from exc
        with self._lock:
            self._proposal = proposal
            self._review = review
        return {
            "proposal_id": proposal.proposal_id,
            "review_state": "pending_user_review",
            "provenance": proposal.provenance,
            "change": review.changes[0].model_dump(mode="json"),
            "evidence_ids": list(review.evidence_ids),
            "geometry_evaluated": False,
            "active_revision_changed": False,
            "budget": self._budget.snapshot(),
        }

    def with_proposed(self) -> repair.RepairCampaign:
        """Attach the accepted proposal to the campaign. The model cannot call this."""
        proposal = self.proposal
        if proposal is None:
            raise repair.NotReady("no proposal was accepted")
        return repair.with_proposal(self._campaign, proposal)


def _proposal_tool_spec() -> dict[str, Any]:
    return _spec(
        "propose_revision",
        "Submit one nominal design change for user review. The controller validates it; it does "
        "not evaluate geometry or change the active revision. The rationale must cite approved "
        "result ids and may contain only numbers present in those stored results.",
        {
            "type": "object",
            "properties": {
                "binding_id": {
                    "type": "string",
                    "description": "One binding id returned by describe_problem.",
                },
                "new_nominal_value_mm": {
                    "type": "number",
                    "description": "The proposed nominal value in millimetres.",
                },
                "rationale": {
                    "type": "string",
                    "description": (
                        "Why this binding addresses the cited source case. Cite result ids in "
                        "evidence_ids. Do not state a number absent from those results."
                    ),
                },
                "evidence_ids": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 8,
                    "items": {"type": "string"},
                },
            },
            "required": [
                "binding_id",
                "new_nominal_value_mm",
                "rationale",
                "evidence_ids",
            ],
            "additionalProperties": False,
        },
    )


def build_repair_tools(gateway: RepairGateway) -> list[PythonAgentTool]:
    describe = _spec(
        "describe_problem",
        "Read the design note, allowed bindings and ranges, original values, fixed requirement, "
        "advisory guard and source result ids. Takes no arguments. Frozen validation cases are "
        "not available.",
        {"type": "object", "properties": {}, "additionalProperties": False},
    )
    read = _spec(
        "read_evidence",
        "Read approved source results by result id. Only ids returned by describe_problem exist.",
        {
            "type": "object",
            "properties": {
                "ids": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 8,
                    "items": {"type": "string"},
                }
            },
            "required": ["ids"],
            "additionalProperties": False,
        },
    )
    return [
        PythonAgentTool(
            "describe_problem", cast(Any, describe), cast(Any, _adapter(gateway.describe_problem))
        ),
        PythonAgentTool(
            "read_evidence", cast(Any, read), cast(Any, _adapter(gateway.read_evidence))
        ),
        PythonAgentTool(
            "propose_revision",
            cast(Any, _proposal_tool_spec()),
            cast(Any, _adapter(gateway.propose_revision)),
        ),
    ]


@dataclass(frozen=True)
class RepairRun:
    """One repair role invocation and its controller-validated outcome."""

    status: RepairStatus
    proposal: repair.RepairProposal | None
    review: repair.ProposalReview | None
    record: dict[str, Any]
    error_code: str | None = None
    detail: str | None = None

    def __post_init__(self) -> None:
        if self.status not in _STATUSES:
            raise ValueError(f"unknown status {self.status!r}")
        if self.record.get("status") != self.status:
            raise ValueError("the record status differs from the run status")
        if self.status == "completed":
            if (self.proposal is None) != (self.review is None):
                raise ValueError("a proposal and its review exist together")
        elif self.proposal is not None or self.review is not None:
            raise ValueError("only a completed run exposes a proposal")

    @property
    def admitted_tools(self) -> tuple[str, ...]:
        return tuple(self.record.get("admitted_tools", ()))


def _record(
    *,
    status: RepairStatus,
    gateway: RepairGateway,
    started_at: str,
    elapsed_s: float,
    usage: Mapping[str, int] | None,
    stop_reason: str | None,
    error_code: str | None,
    detail: str | None,
    trace: Sequence[Mapping[str, Any]],
    admitted_tools: Sequence[str],
    driver: str,
) -> dict[str, Any]:
    proposal = gateway.proposal if status == "completed" else None
    review = gateway.review if status == "completed" else None
    return {
        "schema_version": "1.0",
        "kind": "repair_proposal",
        "status": status,
        "driver": driver,
        "started_at": started_at,
        "elapsed_s": round(elapsed_s, 3),
        "versions": library_versions(),
        "admitted_tools": list(admitted_tools),
        "policy_hash": gateway.campaign.policy.policy_hash(),
        "base_design_revision_id": gateway.campaign.original.revision_id,
        "source_counterexample_id": gateway.campaign.source.counterexample_id,
        "design_note": gateway.campaign.policy.design_note,
        "proposal": proposal.model_dump(mode="json") if proposal is not None else None,
        "review": review.model_dump(mode="json") if review is not None else None,
        "usage": dict(usage) if usage is not None else None,
        "usage_known": usage is not None,
        "stop_reason": stop_reason,
        "error_code": error_code,
        "detail": detail,
        "budget": gateway.budget.snapshot(),
        "counters": gateway.budget.counters(),
        "trace": [dict(row) for row in trace],
    }


def _finish(
    status: RepairStatus,
    *,
    gateway: RepairGateway,
    started: str,
    clock: float,
    usage: Mapping[str, int] | None = None,
    stop_reason: str | None = None,
    error_code: str | None = None,
    detail: str | None = None,
    trace: Sequence[Mapping[str, Any]] = (),
    admitted: Sequence[str] = (),
    driver: str = "scripted",
) -> RepairRun:
    proposal = gateway.proposal if status == "completed" else None
    review = gateway.review if status == "completed" else None
    record = _record(
        status=status,
        gateway=gateway,
        started_at=started,
        elapsed_s=time.monotonic() - clock,
        usage=usage,
        stop_reason=stop_reason,
        error_code=error_code,
        detail=detail,
        trace=trace,
        admitted_tools=admitted,
        driver=driver,
    )
    return RepairRun(status, proposal, review, record, error_code, detail)


def _first_message(gateway: RepairGateway, task: str) -> str:
    description = gateway._description()
    return (
        "Declared repair scope for this run:\n"
        + json.dumps(description, sort_keys=True, allow_nan=False)
        + "\n\n"
        + task
    )


async def run_repair_proposal(
    *,
    model: Any,
    gateway: RepairGateway,
    budget: Budget | None = None,
    prompt: str = DEFAULT_REPAIR_TASK,
    cancel_signal: threading.Event | None = None,
) -> RepairRun:
    """Run the repair role once. A proposal exists only when the run completes."""
    if budget is not None and budget is not gateway.budget:
        raise ValueError("the budget must be the gateway's own budget")
    budget = gateway.budget
    cancel = cancel_signal or threading.Event()
    started = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    clock = time.monotonic()
    if cancel.is_set():
        return _finish(
            "cancelled",
            gateway=gateway,
            started=started,
            clock=clock,
            stop_reason="cancelled",
            error_code="cancelled",
        )
    try:
        budget.begin_invocation()
    except BudgetExhausted as exc:
        return _finish(
            "budget_exhausted",
            gateway=gateway,
            started=started,
            clock=clock,
            error_code=exc.resource,
        )
    try:
        agent = build_role_agent(
            model=model,
            domain_tools=build_repair_tools(gateway),
            domain_prompt=load_prompt("repair_proposer"),
        )
        admitted = tuple(sorted(agent.tool_registry.get_all_tools_config()))
    except Exception as exc:
        return _finish(
            "provider_error",
            gateway=gateway,
            started=started,
            clock=clock,
            error_code="agent_build_failed",
            detail=type(exc).__name__,
        )
    try:
        first = _first_message(gateway, prompt)
    except Exception as exc:
        trace, note = _trace_of(agent)
        return _finish(
            "provider_error",
            gateway=gateway,
            started=started,
            clock=clock,
            error_code=type(exc).__name__,
            detail=_detail(note),
            trace=trace,
            admitted=admitted,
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
                structured_output_model=RepairSubmission,
            )
    except asyncio.CancelledError:
        cancel.set()
        task = asyncio.current_task()
        if task is not None and task.cancelling() > 0:
            raise
        trace, note = _trace_of(agent)
        return _finish(
            "cancelled",
            gateway=gateway,
            started=started,
            clock=clock,
            stop_reason="cancelled",
            error_code="cancelled",
            detail=note,
            trace=trace,
            admitted=admitted,
        )
    except Exception as exc:
        trace, note = _trace_of(agent)
        status, code, detail = _failed_status(exc)
        if deadline.expired():
            cancel.set()
            status, code, detail = "budget_exhausted", "active_seconds", note
        return _finish(
            status,
            gateway=gateway,
            started=started,
            clock=clock,
            error_code=code,
            detail=_detail(detail, note),
            trace=trace,
            admitted=admitted,
        )

    usage = {
        str(key): int(str(value)) for key, value in dict(result.metrics.accumulated_usage).items()
    }
    reason = result.stop_reason
    trace, note = _trace_of(agent)
    if reason == "cancelled":
        return _finish(
            "cancelled",
            gateway=gateway,
            started=started,
            clock=clock,
            usage=usage,
            stop_reason=reason,
            error_code="cancelled",
            detail=note,
            trace=trace,
            admitted=admitted,
        )
    if reason in _SDK_CAPS:
        return _finish(
            "budget_exhausted",
            gateway=gateway,
            started=started,
            clock=clock,
            usage=usage,
            stop_reason=reason,
            error_code=reason,
            detail=note,
            trace=trace,
            admitted=admitted,
        )
    if reason in _BLOCKED:
        return _finish(
            "blocked_output",
            gateway=gateway,
            started=started,
            clock=clock,
            usage=usage,
            stop_reason=reason,
            error_code=reason,
            detail=note,
            trace=trace,
            admitted=admitted,
        )
    submission = result.structured_output
    if not isinstance(submission, RepairSubmission):
        return _finish(
            "no_structured_output",
            gateway=gateway,
            started=started,
            clock=clock,
            usage=usage,
            stop_reason=reason,
            error_code=reason,
            detail=note,
            trace=trace,
            admitted=admitted,
        )
    if usage.get("totalTokens", 0) <= 0:
        return _finish(
            "provider_error",
            gateway=gateway,
            started=started,
            clock=clock,
            usage=usage,
            stop_reason=reason,
            error_code="usage_not_reported",
            detail=note,
            trace=trace,
            admitted=admitted,
        )
    proposal = gateway.proposal
    evidence_ids = (
        proposal.candidate.evidence_ids
        if proposal is not None
        else (gateway.campaign.source.result.result_id,)
    )
    try:
        gateway.validate_text(submission.summary, evidence_ids, summary=True)
    except ToolRejected as exc:
        return _finish(
            "unsupported_claim",
            gateway=gateway,
            started=started,
            clock=clock,
            usage=usage,
            stop_reason=reason,
            error_code=exc.code,
            detail=_detail(str(exc), note),
            trace=trace,
            admitted=admitted,
        )
    return _finish(
        "completed",
        gateway=gateway,
        started=started,
        clock=clock,
        usage=usage,
        stop_reason=reason,
        detail=note,
        trace=trace,
        admitted=admitted,
    )


def _failed_status(exc: BaseException) -> tuple[RepairStatus, str | None, str | None]:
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


def _settings_failure(
    status: RepairStatus,
    code: str,
    detail: str,
    gateway: RepairGateway,
    started: str,
    clock: float,
) -> RepairRun:
    return _finish(
        status,
        gateway=gateway,
        started=started,
        clock=clock,
        error_code=code,
        detail=detail,
    )


async def propose_repair_with_groq(
    *,
    env: Mapping[str, str],
    campaign: repair.RepairCampaign,
    measure: object | None = None,
    budget: Budget | None = None,
    prompt: str = DEFAULT_REPAIR_TASK,
    cancel_signal: threading.Event | None = None,
    transport: httpx2.AsyncBaseTransport | None = None,
) -> RepairRun:
    """Read the provider settings and run the repair role. Missing settings turn it off."""
    budget = budget or Budget()
    gateway = RepairGateway(campaign=campaign, budget=budget, measure=measure)
    started = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    clock = time.monotonic()
    try:
        settings = read_groq_settings(env)
    except InvalidCredentials as exc:
        return _settings_failure(
            "missing_credentials", "invalid_credentials", str(exc), gateway, started, clock
        )
    except MissingCredentials as exc:
        return _settings_failure(
            "missing_credentials", "missing_credentials", str(exc), gateway, started, clock
        )
    async with groq_model(settings=settings, budget=budget, transport=transport) as model:
        run = await run_repair_proposal(
            model=model,
            gateway=gateway,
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
    return RepairRun(
        run.status,
        run.proposal,
        run.review,
        scrub(record, [settings.api_key]),
        run.error_code,
        run.detail,
    )
