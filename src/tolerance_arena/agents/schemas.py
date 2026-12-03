# SPDX-License-Identifier: EUPL-1.2
"""The typed result of the failure analyst, and the controller's check on what it claims (spec 8.6).

Parsing a model answer into ``FailureAnalysis`` establishes its shape only. ``validate_analysis``
then resolves every cited id against the ids the verifier produced and screens the prose for
claims the evidence cannot back. The screen is a minimal guard on advisory text. The campaign
outcome never comes from it: the gateway derives that from stored verdicts.
"""

from __future__ import annotations

import re
from collections.abc import Collection
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

EvidenceId = Annotated[str, StringConstraints(strict=True, pattern=r"^res-[0-9a-f]{16}$")]
NextAction = Literal["inspect_finding", "request_repair", "run_baseline", "stop"]
AnalysisSource = Literal["model", "harness"]


class OmissionSubmission(BaseModel):
    """The omission role's terminal answer. It carries no measurement and no verdict.

    Proposals arrive through the ``propose_contributors`` tool, where the gateway validates the
    raw JSON. This summary is advisory text and is never rendered as an engineering number.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    summary: Annotated[
        str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=1000)
    ]


class FailureAnalysis(BaseModel):
    """What the analyst may say. It carries no verdict and no measurement field on purpose."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    summary: Annotated[
        str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=1000)
    ]
    # A tuple: a list on a frozen model could still grow after validate_analysis passed.
    evidence_ids: Annotated[tuple[EvidenceId, ...], Field(max_length=8)]
    suggested_next_action: NextAction

    @field_validator("evidence_ids")
    @classmethod
    def _distinct(cls, ids: tuple[str, ...]) -> tuple[str, ...]:
        if len(set(ids)) != len(ids):
            raise ValueError("evidence ids must be distinct")
        return ids


class RepairSubmission(BaseModel):
    """The repair role's terminal answer. The proposal itself is controller-validated."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    summary: Annotated[
        str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=1000)
    ]


class GapAtPose(BaseModel):
    """The smallest measured gap of a run and the pose and result id it came from."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    result_id: EvidenceId
    angle_deg: float
    offset_mm: float
    gap_mm: float


class HarnessSummary(BaseModel):
    """The terminal analysis code writes from stored results when the model gives none (AT-03).

    It holds no model text. Only completed queries appear: a failed query has no gap and no id
    here. ``poses_measured`` counts distinct poses, so a repeated pose counts once.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    poses_measured: Annotated[int, Field(ge=0)]
    smallest_gap: GapAtPose | None
    violated_result_ids: tuple[EvidenceId, ...]
    parameter_box: dict[str, list[float]]


class TerminalAnalysis(BaseModel):
    """Who wrote the terminal analysis of a run, and the summary when code wrote it (AT-03)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    analysis_source: AnalysisSource | None = None
    harness_summary: HarnessSummary | None = None

    @model_validator(mode="after")
    def _summary_matches_source(self) -> TerminalAnalysis:
        if (self.analysis_source == "harness") != (self.harness_summary is not None):
            raise ValueError("a harness summary exists exactly when analysis_source is harness")
        return self


class UnsupportedClaim(Exception):
    """The analysis cites evidence that does not exist or claims more than the evidence shows."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


_CLAIM_PATTERNS = (
    r"\bno\s+failures?\s+(?:exists?|anywhere|at\s+all|can\s+occur)\b",
    r"\bcannot\s+fail\b|\bnever\s+fails?\b|\bwill\s+never\s+fail\b",
    r"\bguarantee[sd]?\b",
    r"\boptim(?:al|um|ised|ized)\b",
    r"\b(?:faster|quicker|more\s+efficient)\s+than\b",
    r"\bquicker\b",
    r"\bsuperior\s+to\b",
    r"\bbeat(?:s)?\b[^.]{0,40}\b(?:numerical|grid|random|bayesian)?\s*search\b",
    r"\boutperform(?:s|ed)?\b",
    r"\bbetter\s+than\s+(?:random\s+|grid\s+|numerical\s+|classical\s+)?"
    r"(?:search|sampling|optimi[sz]ation)\b",
    r"\bcertif(?:y|ies|ied|ication)\b",
    # SAFE and COLLISION_FREE are labels the invariants forbid for a sampled search. A negated
    # report of a measured failure ("the pin is not safe at 45 degrees") stays allowed.
    r"(?<!not )(?<!n't )(?<!never )\bsafe\b",
    r"\bcollision[\s_-]*free\b",
    r"\b(?:all|every)\s+(?:scenarios?|poses?|cases?|angles?)\s+(?:pass|passes|satisf(?:y|ies))\b",
)
_CLAIMS = re.compile("|".join(f"(?:{p})" for p in _CLAIM_PATTERNS), re.IGNORECASE)


def validate_analysis(analysis: FailureAnalysis, allowed_ids: Collection[str]) -> None:
    """Raise ``UnsupportedClaim`` unless every cited id is known and the prose stays in scope.

    The prose check is a pattern list over advisory text. A minimal screen, not a proof.
    """
    unknown = [i for i in analysis.evidence_ids if i not in allowed_ids]
    if unknown:
        raise UnsupportedClaim(
            "unknown_evidence_id", f"cited ids that no verifier result carries: {unknown}"
        )
    if analysis.suggested_next_action == "inspect_finding" and not analysis.evidence_ids:
        raise UnsupportedClaim("no_evidence_cited", "inspect_finding needs a cited result id")
    match = _CLAIMS.search(analysis.summary)
    if match:
        raise UnsupportedClaim(
            "unsupported_claim", f"the summary claims more than a sampled measurement: {match[0]!r}"
        )
