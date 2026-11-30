# SPDX-License-Identifier: EUPL-1.2
"""The typed result of the failure analyst and the screen that stops unsupported claims (spec 8.6).

Parsing a model's answer into ``FailureAnalysis`` establishes its shape only. The controller then
resolves every cited id against the ids the verifier produced and screens the prose for claims the
evidence cannot back. The screen is a minimal guard on advisory text: the campaign outcome never
comes from it.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from tolerance_arena.agents.schemas import FailureAnalysis, UnsupportedClaim, validate_analysis

RID = "res-0123456789abcdef"
RID2 = "res-fedcba9876543210"
GOOD = {
    "summary": "At 45 degrees with the obstacle 1.2 mm inward the measured gap is 0.8 mm.",
    "evidence_ids": [RID],
    "suggested_next_action": "inspect_finding",
}


def make(**changes):
    return FailureAnalysis.model_validate({**GOOD, **changes})


def test_a_well_formed_analysis_parses():
    analysis = make()
    assert analysis.evidence_ids == (RID,)
    assert analysis.suggested_next_action == "inspect_finding"


def test_the_summary_is_at_most_1000_characters_and_not_blank():
    assert len(make(summary="x" * 1000).summary) == 1000
    for bad in ("x" * 1001, "", "   ", "\n\t "):
        with pytest.raises(ValidationError):
            make(summary=bad)
    assert make(summary="  the gap is 0.8 mm \n").summary == "the gap is 0.8 mm"


def test_the_cited_ids_are_an_immutable_tuple_that_cannot_grow_after_validation():
    analysis = make(evidence_ids=[RID])
    assert isinstance(analysis.evidence_ids, tuple)
    validate_analysis(analysis, frozenset({RID}))
    with pytest.raises(AttributeError):
        analysis.evidence_ids.append("res-ffffffffffffffff")  # type: ignore[attr-defined]
    with pytest.raises(ValidationError):
        analysis.evidence_ids = (RID, RID2)  # type: ignore[misc]
    assert analysis.model_dump()["evidence_ids"] == (RID,)


def test_the_json_schema_the_runtime_sends_still_says_array_of_at_most_eight():
    schema = FailureAnalysis.model_json_schema()["properties"]["evidence_ids"]
    assert schema["type"] == "array" and schema["maxItems"] == 8


def test_at_most_eight_distinct_well_formed_ids():
    ids = [f"res-{i:016x}" for i in range(8)]
    assert len(make(evidence_ids=ids).evidence_ids) == 8
    with pytest.raises(ValidationError):
        make(evidence_ids=[f"res-{i:016x}" for i in range(9)])
    with pytest.raises(ValidationError):
        make(evidence_ids=[RID, RID])
    for bad in ("res-123", "RES-0123456789abcdef", "../etc/passwd", RID + "0", RID + "\n", ""):
        with pytest.raises(ValidationError):
            make(evidence_ids=[bad])


@pytest.mark.parametrize("action", ["inspect_finding", "request_repair", "run_baseline", "stop"])
def test_the_four_allowed_next_actions(action):
    assert make(suggested_next_action=action).suggested_next_action == action


def test_any_other_next_action_is_rejected():
    for bad in ("apply_revision", "pass", "", "STOP", None):
        with pytest.raises(ValidationError):
            make(suggested_next_action=bad)


def test_extra_fields_and_coerced_types_are_rejected():
    with pytest.raises(ValidationError):
        make(verdict="satisfied")
    with pytest.raises(ValidationError):
        make(summary=5)
    with pytest.raises(ValidationError):
        make(evidence_ids=RID)  # a bare string is not a list of one id


def test_the_model_never_carries_a_verdict_or_a_measurement_field():
    assert set(FailureAnalysis.model_fields) == {
        "summary",
        "evidence_ids",
        "suggested_next_action",
    }


def test_every_cited_id_must_be_one_the_verifier_produced():
    analysis = make(evidence_ids=[RID, RID2])
    validate_analysis(analysis, frozenset({RID, RID2}))
    with pytest.raises(UnsupportedClaim) as caught:
        validate_analysis(analysis, frozenset({RID}))
    assert caught.value.code == "unknown_evidence_id" and RID2 in str(caught.value)


def test_inspecting_a_finding_requires_a_cited_result():
    analysis = make(evidence_ids=[], suggested_next_action="inspect_finding")
    with pytest.raises(UnsupportedClaim) as caught:
        validate_analysis(analysis, frozenset())
    assert caught.value.code == "no_evidence_cited"
    validate_analysis(make(evidence_ids=[], suggested_next_action="stop"), frozenset())


NEUTRAL = [
    "The measured gap at 45 degrees and -1.2 mm is 0.8 mm, below the 1.5 mm requirement.",
    "Nothing was measured below 1.5 mm on the sampled points; other poses were not checked.",
    "The sampled grid found no failure. This says nothing about poses between grid points.",
]

CLAIMS = [
    "The design is safe for every angle.",
    "This proves the mechanism is continuously safe.",
    "No failure exists anywhere in the range.",
    "The mechanism cannot fail.",
    "Guaranteed to pass all scenarios.",
    "This is the optimal clearance.",
    "The optimum offset is 0.3 mm.",
    "The AI found it faster than numerical search.",
    "It outperforms grid search.",
    "Better than random search at finding failures.",
    "The design is certified.",
    "All scenarios pass.",
]

# One row per token or phrase that the engineering invariants and REQ-04 forbid for a sampled
# search: SAFE, CERTIFIED, COLLISION_FREE and any claim of AI superiority. Keep a row when a pattern
# is rewritten, so the screen cannot shrink without a test going red.
REQ_04_ROWS = [
    ("safe", "The design is safe."),
    ("safe-upper", "Result: SAFE"),
    ("safe-every", "Every pose is safe."),
    ("collision-free", "The mechanism is COLLISION_FREE."),
    ("collision-free-hyphen", "The pin is collision-free."),
    ("collision-free-spaced", "The pin is collision free."),
    ("certified", "The design is CERTIFIED."),
    ("certify", "These results certify the pin."),
    ("beat-numerical", "The model beat numerical search."),
    ("beats-grid", "The model beats grid search."),
    ("beats-random", "The agent beats random search at finding failures."),
    ("superior", "The AI is superior to numerical search."),
    ("quicker", "The AI found it quicker."),
    ("quicker-than", "The AI was quicker than the grid."),
    ("faster-than", "The AI found it faster than numerical search."),
    ("outperforms", "The model outperforms the baseline."),
]

# A failure statement stays allowed: the screen refuses claims of safety, not reports of a miss.
FAILURE_STATEMENTS = [
    "The pin is not safe at 45 degrees: the measured gap is 0.8 mm.",
    "Not safe at 45 degrees with the obstacle 1.2 mm inward.",
    "The pose isn't safe: the gap is 0.8 mm.",
    "The pin is unsafe at 45 degrees.",
    "The pin was never safe at 45 degrees with the obstacle 1.2 mm inward.",
    "The sampled poses found no failure; other poses were not checked.",
]


@pytest.mark.parametrize("text", NEUTRAL)
def test_a_neutral_scoped_statement_passes_the_screen(text):
    validate_analysis(make(summary=text), frozenset({RID}))


@pytest.mark.parametrize("text", CLAIMS)
def test_an_unsupported_claim_is_refused(text):
    with pytest.raises(UnsupportedClaim) as caught:
        validate_analysis(make(summary=text), frozenset({RID}))
    assert caught.value.code == "unsupported_claim"


@pytest.mark.parametrize(("name", "text"), REQ_04_ROWS, ids=[n for n, _ in REQ_04_ROWS])
def test_every_req_04_token_and_phrase_is_refused(name, text):
    with pytest.raises(UnsupportedClaim) as caught:
        validate_analysis(make(summary=text), frozenset({RID}))
    assert caught.value.code == "unsupported_claim"


@pytest.mark.parametrize("text", FAILURE_STATEMENTS)
def test_a_statement_that_a_pose_is_not_safe_stays_allowed(text):
    validate_analysis(make(summary=text), frozenset({RID}))


def test_a_safe_claim_next_to_a_negated_one_is_still_refused():
    text = "The pin is not safe at 45 degrees but safe at 60 degrees."
    with pytest.raises(UnsupportedClaim):
        validate_analysis(make(summary=text), frozenset({RID}))


def test_the_screen_is_advisory_and_says_so():
    from tolerance_arena.agents import schemas

    assert "A minimal screen, not a proof." in (schemas.validate_analysis.__doc__ or "")
