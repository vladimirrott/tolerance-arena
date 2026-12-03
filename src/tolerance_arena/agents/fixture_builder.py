# SPDX-License-Identifier: EUPL-1.2
"""One tool-less structured-output request that turns prose into a FixtureProposal (issue 23).

The model extracts; it does not measure, verify or approve anything. The request carries no
domain tools. Strands adds only the ``FixtureProposal`` structured-output tool, which the
provider allowlist admits. The budget is one model request and one agent invocation, so a text
answer or a retry cannot become a second send. Provider admission, the allowlisted model and the
approved sampling parameters come from :mod:`tolerance_arena.agents.provider`.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import Mapping
from dataclasses import dataclass
from importlib.resources import files
from typing import Any, cast

from strands.types import Limits
from strands.types.exceptions import StructuredOutputException

from tolerance_arena.agents.budget import Budget, BudgetExhausted, BudgetLimits
from tolerance_arena.agents.factory import build_role_agent
from tolerance_arena.agents.provider import (
    MAX_OUTPUT_TOKENS,
    AdmissionDenied,
    GroqSettings,
    MissingCredentials,
    groq_model,
    read_groq_settings,
)
from tolerance_arena.prose_fixture import FixtureProposal

FIXTURE_LIMITS = Limits(
    turns=1,
    output_tokens=MAX_OUTPUT_TOKENS,
    total_tokens=10000,
    structured_output_attempts=1,
)


class FixtureBuildError(Exception):
    """A typed, secret-free failure of the one-request extraction."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class ProposalRun:
    proposal: FixtureProposal
    stop_reason: str | None
    usage: Mapping[str, int] | None
    budget: Mapping[str, Mapping[str, float]]


def load_fixture_prompt() -> str:
    return files("tolerance_arena.agents").joinpath("prompts/fixture_builder.md").read_text("utf-8")


async def _invoke(
    description: str,
    *,
    settings: GroqSettings,
    transport: Any = None,
) -> ProposalRun:
    budget = Budget(BudgetLimits(model_requests=1, agent_invocations=1))
    budget.begin_invocation()
    async with groq_model(settings=settings, budget=budget, transport=transport) as model:
        agent = build_role_agent(
            model=model,
            domain_tools=(),
            domain_prompt=load_fixture_prompt(),
        )
        result = await agent.invoke_async(
            description,
            limits=FIXTURE_LIMITS,
            structured_output_model=FixtureProposal,
        )
    proposal = result.structured_output
    if not isinstance(proposal, FixtureProposal):
        raise FixtureBuildError(
            "no_structured_output",
            f"the model returned no FixtureProposal (stop reason {result.stop_reason})",
        )
    return ProposalRun(
        proposal=proposal,
        stop_reason=result.stop_reason,
        usage=dict(cast(Mapping[str, int], result.metrics.accumulated_usage)),
        budget=budget.snapshot(),
    )


def run_fixture_proposal(
    description: str,
    *,
    settings: GroqSettings,
    transport: Any = None,
) -> ProposalRun:
    """One request. Any failure is a :class:`FixtureBuildError` with a stable code."""
    try:
        return asyncio.run(_invoke(description, settings=settings, transport=transport))
    except FixtureBuildError:
        raise
    except StructuredOutputException as exc:
        raise FixtureBuildError("no_structured_output", type(exc).__name__) from exc
    except AdmissionDenied as exc:
        raise FixtureBuildError(exc.code, "the provider request was denied") from exc
    except BudgetExhausted as exc:
        raise FixtureBuildError(f"{exc.resource}_exhausted", "the request budget is spent") from exc
    except MissingCredentials as exc:
        raise FixtureBuildError("missing_credentials", str(exc)) from exc
    except Exception as exc:
        # Provider exception text can quote headers or credentials. Keep the class name only.
        raise FixtureBuildError("provider_error", type(exc).__name__) from exc


def propose_fixture(
    description: str,
    *,
    settings: GroqSettings | None = None,
    transport: Any = None,
    environ: Mapping[str, str] | None = None,
) -> FixtureProposal:
    """The typed proposal, reading credentials from the environment when none are given."""
    if settings is None:
        try:
            settings = read_groq_settings(os.environ if environ is None else environ)
        except MissingCredentials as exc:
            raise FixtureBuildError("missing_credentials", str(exc)) from exc
    return run_fixture_proposal(description, settings=settings, transport=transport).proposal
