# SPDX-License-Identifier: EUPL-1.2
"""The omission role in the Strands factory (issue 22).

A scripted model and the fake Groq wire. The role proposes from the closed vocabulary, the
validator rejects anything outside it, and the verifier measures every accepted proposal. No
network, no provider key and no CAD kernel.
"""

from __future__ import annotations

import asyncio
import json

import pytest
from scripted import ScriptedModel, tool_call
from wire import Wire, tool_call_response

from tolerance_arena import omissions
from tolerance_arena.agents.analyst import load_prompt
from tolerance_arena.agents.budget import Budget
from tolerance_arena.agents.omission import (
    analyse_omissions_with_groq,
    run_omission_analysis,
)
from tolerance_arena.agents.schemas import OmissionSubmission
from tolerance_arena.bindings import Variation
from tolerance_arena.kernel_types import NativeMeasurement
from tolerance_arena.oracle import reference_clearance_mm
from tolerance_arena.verify import Scenario

pytestmark = pytest.mark.agents

KEY = "gsk-omission-SECRET-value"
ENV = {"GROQ_API_KEY": KEY, "TOLERANCE_ARENA_MODEL_ID": "qwen/qwen3.8-27b"}
PLANTED_BOX = {"angle_deg": (0.0, 90.0), "offset_mm": (-0.4, 0.4)}
COATING = {
    "contributor": "coating_mm",
    "lower": 0.0,
    "upper": 0.1,
    "rationale": "A coating may be left out of the problem.",
}
SUMMARY = {"summary": "Coating is one candidate assumption for the verifier to measure."}


class VariationOracle:
    def __init__(self) -> None:
        self.calls: list[tuple[Scenario, Variation]] = []

    def __call__(self, scenario: Scenario, variation: Variation | None = None) -> NativeMeasurement:
        variation = variation if variation is not None else Variation()
        self.calls.append((scenario, variation))
        gap = reference_clearance_mm(
            scenario.angle_deg,
            scenario.offset_mm,
            coating_mm=variation.coating_mm,
            orbit_growth_mm=variation.orbit_growth_mm,
            angular_play_deg=variation.angular_play_deg,
        )
        return NativeMeasurement(gap, (0.0, 0.0, 0.0), (gap, 0.0, 0.0), False, 1)


def box() -> omissions.SearchBox:
    return omissions.SearchBox(**PLANTED_BOX)


def run_scripted(turns, *, measure=None, budget=None, search_box=None):
    return asyncio.run(
        run_omission_analysis(
            model=ScriptedModel(turns),
            measure=measure or VariationOracle(),
            budget=budget or Budget(),
            box=search_box or box(),
        )
    )


def test_the_role_uses_the_factory_and_only_the_proposal_tool():
    run = run_scripted(
        [
            tool_call("propose_contributors", {"proposals": [COATING]}),
            tool_call("OmissionSubmission", SUMMARY),
        ]
    )
    assert run.status == "completed"
    assert run.record["admitted_tools"] == ["propose_contributors"]
    assert run.record["report"]["entries"][0]["contributor"] == "coating_mm"
    assert run.record["report"]["entries"][0]["augmented_gap_mm"] == pytest.approx(1.4, abs=1e-12)


def test_the_model_sees_the_problem_but_no_planted_ground_truth():
    model = ScriptedModel(
        [
            tool_call("propose_contributors", {"proposals": [COATING]}),
            tool_call("OmissionSubmission", SUMMARY),
        ]
    )
    asyncio.run(
        run_omission_analysis(
            model=model,
            measure=VariationOracle(),
            budget=Budget(),
            box=omissions.SearchBox(),
        )
    )
    prompt = model.requests[0]["system_prompt"]
    first = str(model.requests[0]["messages"][0])
    for planted in ("1.6", "1.4", "45", "-0.4"):
        assert planted not in prompt
        assert planted not in first
    assert "coating_mm" in prompt and "0.2" in prompt


def test_an_invalid_proposal_is_rejected_with_a_reason_and_the_request_is_counted():
    wire = Wire(
        [
            tool_call_response(
                "propose_contributors",
                {"proposals": [{**COATING, "contributor": "gasket_compression_mm"}]},
            ),
            tool_call_response("OmissionSubmission", SUMMARY),
        ]
    )
    run = asyncio.run(
        analyse_omissions_with_groq(
            env=ENV, measure=VariationOracle(), box=box(), transport=wire.transport()
        )
    )
    assert run.status == "completed"
    assert len(wire.requests) == 2  # the request that carried the bad proposal was sent and counted
    assert run.record["budget"]["model_requests"]["used"] == 2
    rejected = run.record["report"]["rejected"][0]
    assert rejected["code"] == "unknown_contributor"
    assert rejected["reason"]
    assert run.record["report"]["entries"] == []


def test_a_malformed_tool_payload_is_an_error_and_spends_a_dispatch():
    run = run_scripted(
        [
            tool_call("propose_contributors", {"wrong": []}),
            tool_call("OmissionSubmission", SUMMARY),
        ]
    )
    assert run.status == "completed"
    assert run.record["proposals"] == []
    assert run.record["budget"]["tool_dispatches"]["used"] == 1
    errors = [
        block
        for message in run.record["trace"]
        for block in message["content"]
        if block["kind"] == "tool_result" and block["status"] == "error"
    ]
    assert errors and "invalid_request" in errors[0]["text"]


def test_the_proposal_cap_is_enforced_across_calls():
    eight = [dict(COATING) for _ in range(8)]
    run = run_scripted(
        [
            tool_call("propose_contributors", {"proposals": eight}),
            tool_call("propose_contributors", {"proposals": [COATING]}),
            tool_call("OmissionSubmission", SUMMARY),
        ]
    )
    assert run.status == "completed"
    assert len(run.record["proposals"]) == 9
    assert run.record["proposals"][-1]["status"] == "rejected"
    assert run.record["proposals"][-1]["code"] == "proposal_limit"


def test_model_numbers_in_the_summary_never_reach_the_report():
    run = run_scripted(
        [
            tool_call("propose_contributors", {"proposals": [COATING]}),
            tool_call(
                "OmissionSubmission",
                {"summary": "The measured gap is 9.99 mm and the shift is 7.77 mm."},
            ),
        ]
    )
    text = omissions.render_text(run.record["report"])
    assert "9.99" not in text and "7.77" not in text
    assert "1.6" in text and "1.4" in text


def test_a_summary_that_claims_a_real_part_or_an_ai_advantage_is_withheld():
    run = run_scripted(
        [
            tool_call("propose_contributors", {"proposals": [COATING]}),
            tool_call(
                "OmissionSubmission",
                {"summary": "This coating exists in the real part and beats numerical search."},
            ),
        ]
    )
    assert run.status == "unsupported_claim"
    text = omissions.render_text(run.record["report"]).lower()
    assert "real part" not in text and "beats" not in text
    assert "assumption, not validated" in text


def test_a_run_with_no_proposal_measures_the_baseline_only():
    run = run_scripted([tool_call("OmissionSubmission", SUMMARY)])
    assert run.status == "completed"
    assert run.record["proposals"] == []
    assert run.record["report"]["entries"] == []
    assert run.record["report"]["baseline"]["gap_mm"] == pytest.approx(1.6, abs=1e-12)


def test_the_record_scrubs_the_key_and_replays_offline(tmp_path):
    wire = Wire(
        [
            tool_call_response("propose_contributors", {"proposals": [COATING]}),
            tool_call_response("OmissionSubmission", SUMMARY),
        ]
    )
    run = asyncio.run(
        analyse_omissions_with_groq(
            env=ENV, measure=VariationOracle(), box=box(), transport=wire.transport()
        )
    )
    assert run.status == "completed"
    assert KEY not in json.dumps(run.record)
    omissions.write_bundle(tmp_path / "bundle", run.record)
    replay = omissions.replay_record(omissions.load_bundle(tmp_path / "bundle"), VariationOracle())
    assert replay["reproduced"] is True, replay["mismatches"]


def test_a_second_invocation_on_one_budget_is_refused_without_a_model_call():
    budget = Budget()
    first = run_scripted(
        [
            tool_call("propose_contributors", {"proposals": [COATING]}),
            tool_call("OmissionSubmission", SUMMARY),
        ],
        budget=budget,
    )
    assert first.status == "completed"
    model = ScriptedModel([tool_call("OmissionSubmission", SUMMARY)])
    second = asyncio.run(
        run_omission_analysis(model=model, measure=VariationOracle(), budget=budget, box=box())
    )
    assert second.status == "budget_exhausted"
    assert model.requests == []


def test_the_submission_model_is_strict_about_extra_fields():
    with pytest.raises(ValueError):
        OmissionSubmission.model_validate({**SUMMARY, "gap_mm": 1.4})


GUARDED_PHRASES = {
    "real part": "a real part",
    "physical part": "a physical part",
    "actual part": "an actual part",
    "exist": "this exists",
    "beat": "beats numerical search",
    "outperform": "outperforms the search",
    "better than": "better than search",
    "faster than": "faster than a sweep",
    "certif": "certified",
}


@pytest.mark.parametrize("phrase", sorted(GUARDED_PHRASES))
def test_each_phrase_the_prompt_forbids_in_the_summary_is_one_the_check_rejects(phrase):
    assert omissions.summary_claim(f"The result is {GUARDED_PHRASES[phrase]}.") is not None


def test_the_omission_prompt_names_every_guarded_phrase_and_forbids_it_even_to_deny():
    prompt = " ".join(load_prompt("omission_analyst").split()).lower()
    summary_part = prompt.split("`omissionsubmission`", 1)[1]
    for phrase in GUARDED_PHRASES:
        assert phrase in summary_part, phrase
    assert "even to deny" in summary_part
    assert "a summary check rejects" in summary_part
