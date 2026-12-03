# SPDX-License-Identifier: EUPL-1.2
"""The bounded search on an assembly: ledger, bounds, seed, confirmation (AP-03, AP-06)."""

from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pipeline_helpers import GapMeasure, dip_gap, make_context, measurement

from tolerance_arena import ledger as lg
from tolerance_arena import search, verify
from tolerance_arena.assembly import pipeline
from tolerance_arena.assembly.results import AssemblyClearanceResult


def run(measure, *, budget=30, seed=1, strategy="seeded", context=None, ledger=None, **kw):
    context = context or make_context()
    ledger = ledger or lg.SearchLedger.in_memory(budget)
    outcome = pipeline.run_search(
        context,
        None,
        measure,
        search.SearchBudget(max_evaluations=budget, seed=seed, strategy=strategy, **kw),
        ledger,
    )
    return outcome, ledger


def repeat_gap(q: float, d: float) -> float:
    return dip_gap(q, d)


def test_the_diagnostics_find_the_planted_dip_and_the_finding_is_confirmed() -> None:
    measure = GapMeasure(dip_gap, repeat=repeat_gap)
    outcome, ledger = run(measure, budget=30)
    assert outcome.conclusion == "failure_found"
    finding = outcome.findings[0]
    assert (finding.scenario.q, finding.scenario.delta_mm) == (45.0, -1.2)
    assert finding.confirmation.requirement_verdict == "violated"
    assert isinstance(finding.result, AssemblyClearanceResult)
    assert outcome.confirmation_queries == 1
    assert ledger.findings() and ledger.counters().findings == 1
    assert outcome.scope_statement.count("the pair arm/post.") == 1


def test_a_run_that_never_meets_the_dip_reports_only_its_sample() -> None:
    measure = GapMeasure(lambda q, d: 4.0, repeat=lambda q, d: 4.0)
    outcome, _ = run(measure, budget=20)
    assert outcome.conclusion == "no_failure_found" and outcome.findings == ()
    assert "says nothing about scenarios between or beyond" in outcome.scope_statement
    assert outcome.credits_spent == 20 == outcome.evaluations


def test_the_budget_is_never_exceeded_and_exhaustion_is_a_result() -> None:
    measure = GapMeasure(lambda q, d: 4.0, repeat=lambda q, d: 4.0)
    outcome, ledger = run(measure, budget=5)
    assert outcome.credits_spent <= 5 and ledger.counters().evaluation_credits <= 5
    assert outcome.status in {"completed", "exhausted"}
    assert len(measure.calls) == outcome.native_queries


def test_a_candidate_whose_confirmation_does_not_violate_is_not_a_finding() -> None:
    calls = {"n": 0}

    def gap(q: float, d: float) -> float:
        calls["n"] += 1
        return 1.0 if calls["n"] == 1 else 4.0  # violated once, then fine

    measure = GapMeasure(gap, repeat=lambda q, d: 1.0 if calls["n"] == 1 else 4.0)
    outcome, _ = run(measure, budget=12)
    assert outcome.findings == ()
    assert outcome.unconfirmed_violations >= 1
    assert outcome.conclusion == "inconclusive"


def test_every_candidate_lies_inside_the_declared_ranges_for_a_wide_prismatic_joint() -> None:
    context = make_context(kind="prismatic", q_range=(0.0, 150.0), delta_range=(-3.0, 0.5))
    measure = GapMeasure(lambda q, d: 4.0, repeat=lambda q, d: 4.0)
    outcome, _ = run(measure, budget=40, context=context)
    assert max(q for q, _d in outcome.scenarios) > 90.0  # past the pin range, inside this one
    for q, delta in outcome.scenarios:
        assert 0.0 <= q <= 150.0 and -3.0 <= delta <= 0.5


def test_the_same_seed_gives_the_same_candidates_and_another_seed_does_not() -> None:
    def candidates(seed: int, strategy: str = "seeded"):
        measure = GapMeasure(lambda q, d: 4.0, repeat=lambda q, d: 4.0)
        return run(measure, budget=25, seed=seed, strategy=strategy)[0].scenarios

    assert candidates(7) == candidates(7)
    assert candidates(7) != candidates(8)
    assert candidates(7, "sobol") == candidates(7, "sobol")


def test_the_evaluator_refuses_a_request_outside_the_range_without_a_credit() -> None:
    context = make_context()
    ledger = lg.SearchLedger.in_memory(5)
    evaluator = search.SearchEvaluator(
        ledger, GapMeasure(dip_gap), check=context.check, settings=context.settings()
    )
    forged = type(context.scenario(1.0, 0.0)).model_construct(q=500.0, delta_mm=0.0)
    with pytest.raises(verify.InvalidScenario):
        evaluator.evaluate(forged)
    counters = ledger.counters()
    assert (counters.rejected_requests, counters.evaluation_credits, counters.native_queries) == (
        1,
        0,
        0,
    )


def test_a_cache_hit_costs_a_credit_and_no_native_query() -> None:
    measure = GapMeasure(lambda q, d: 4.0, repeat=lambda q, d: 4.0)
    outcome, ledger = run(measure, budget=40, seed=3)
    counters = ledger.counters()
    assert counters.evaluation_credits == counters.native_queries + counters.cache_hits
    assert len(measure.calls) == counters.native_queries


@settings(max_examples=25, deadline=None)
@given(
    st.integers(min_value=1, max_value=40),
    st.integers(min_value=0, max_value=2**32 - 1),
    st.sampled_from(["seeded", "sobol"]),
)
def test_property_credits_stay_within_the_budget_and_native_queries_match_the_calls(
    budget: int, seed: int, strategy: str
) -> None:
    measure = GapMeasure(dip_gap, repeat=repeat_gap)
    outcome, ledger = run(measure, budget=budget, seed=seed, strategy=strategy)
    counters = ledger.counters()
    assert counters.evaluation_credits <= budget
    assert outcome.credits_spent == counters.evaluation_credits
    assert counters.native_queries == len(measure.calls)
    for q, delta in outcome.scenarios:
        assert 0.0 <= q <= 90.0 and -1.2 <= delta <= 1.2
    for finding in outcome.findings:
        again = pipeline_result(finding.scenario)
        assert again.requirement_verdict == "violated"


def pipeline_result(scenario):
    from tolerance_arena.assembly import results

    return results.evaluate(
        make_context(),
        scenario,
        GapMeasure(dip_gap, repeat=repeat_gap),
    )


def test_the_measurement_helper_builds_a_plain_finite_measurement() -> None:
    assert measurement(2.0).distance_mm == 2.0


def test_the_requirement_minimum_of_the_assembly_is_the_threshold_of_the_search() -> None:
    context = make_context(minimum_mm=2.5)
    measure = GapMeasure(lambda q, d: 2.0, repeat=lambda q, d: 2.0)
    outcome, _ = run(measure, budget=12, context=context)
    assert outcome.conclusion == "failure_found"
    for finding in outcome.findings:
        assert finding.confirmation.minimum_clearance_mm == 2.5
        assert finding.confirmation.requirement == "arm-post gap >= 2.5 mm"
