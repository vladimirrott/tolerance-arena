# SPDX-License-Identifier: EUPL-1.2
"""Bounded seeded search, its evaluator and the accounting around it (issue 9).

All tests inject a perfect analytic kernel, so they run in the fast gate. The real-kernel
regressions live in ``test_search_native.py``.
"""

from __future__ import annotations

import itertools

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from kernel_stubs import measurement, perfect_kernel

from tolerance_arena import ledger as lg
from tolerance_arena import models as m
from tolerance_arena import search as s
from tolerance_arena import verify
from tolerance_arena.kernel_types import NativeQueryError


class CountingKernel:
    """A perfect kernel that counts every native call."""

    def __init__(self, fn=perfect_kernel) -> None:
        self.calls = 0
        self._fn = fn

    def __call__(self, scenario):
        self.calls += 1
        return self._fn(scenario)


def run(
    budget,
    *,
    seed=7,
    strategy="seeded",
    kernel=None,
    ledger=None,
    should_stop=None,
    clock=None,
    space=None,
):
    book = ledger or lg.SearchLedger.in_memory(budget)
    outcome = s.run_search(
        s.SearchBudget(max_evaluations=budget, seed=seed, strategy=strategy),
        space or s.SearchSpace(),
        book,
        kernel or perfect_kernel,
        should_stop=should_stop,
        clock=clock,
    )
    return outcome, book


# --- budgets and spaces ----------------------------------------------------------------------


@pytest.mark.parametrize("budget", [0, -1, True, False, 1.5, float("nan"), "10"])
def test_invalid_budgets_are_rejected_before_any_work(budget):
    with pytest.raises(ValueError):
        s.SearchBudget(max_evaluations=budget, seed=1)


@pytest.mark.parametrize("seed", [-1, True, 1.5, "42"])
def test_invalid_seeds_are_rejected(seed):
    with pytest.raises(ValueError):
        s.SearchBudget(max_evaluations=10, seed=seed)


def test_unknown_strategy_wall_time_and_retry_count_are_rejected():
    with pytest.raises(ValueError):
        s.SearchBudget(max_evaluations=10, seed=1, strategy="random-forest")
    with pytest.raises(ValueError):
        s.SearchBudget(max_evaluations=10, seed=1, max_wall_time_s=0)
    with pytest.raises(ValueError):
        s.SearchBudget(max_evaluations=10, seed=1, max_wall_time_s=float("inf"))
    with pytest.raises(ValueError):
        s.SearchBudget(max_evaluations=10, seed=1, retries=-1)


def test_the_search_space_comes_from_the_frozen_spec():
    space = s.SearchSpace.from_spec(m.fixture_spec())
    assert (space.angle_min_deg, space.angle_max_deg) == (0.0, 90.0)
    assert (space.offset_min_mm, space.offset_max_mm) == (-1.2, 1.2)
    assert space.contains(verify.validate_scenario(45.0, -1.2))
    assert space.contains(verify.validate_scenario(45.0, 1.2))
    with pytest.raises(verify.InvalidScenario):
        space.scenario(91.0, 0.0)


# --- strategies ------------------------------------------------------------------------------


def test_one_seed_gives_one_candidate_sequence_for_each_strategy():
    for strategy in s.STRATEGIES:
        first, _ = run(25, seed=11, strategy=strategy)
        second, _ = run(25, seed=11, strategy=strategy)
        assert first.scenarios == second.scenarios
        assert first.conclusion == second.conclusion
        assert first.latency_s >= 0.0


def test_sobol_records_its_sequence_details():
    outcome, _ = run(24, seed=3, strategy="sobol")
    assert outcome.sequence["kind"] == "sobol"
    assert outcome.sequence["scramble"] is True
    assert outcome.sequence["drawn"] >= outcome.sequence["used"]
    assert outcome.sequence["seed"] == 3


def test_differential_evolution_runs_and_counts_its_polishing():
    kernel = CountingKernel()
    outcome, book = run(60, seed=5, strategy="differential-evolution", kernel=kernel)
    assert outcome.sequence["kind"] == "scipy_differential_evolution"
    assert outcome.polishing_evaluations > 0
    assert outcome.native_queries == kernel.calls
    assert book.counters().native_queries == kernel.calls


def test_seeded_search_finds_the_known_failure_and_confirms_it():
    outcome, _ = run(20, seed=1, strategy="seeded")
    assert outcome.conclusion == "failure_found"
    assert outcome.findings
    finding = outcome.findings[0]
    assert finding.scenario.angle_deg == pytest.approx(45.0)
    assert finding.scenario.offset_mm == pytest.approx(-1.2)
    assert finding.result.requirement_verdict == "violated"
    assert finding.confirmation.requirement_verdict == "violated"
    assert finding.confirmation.minimum_distance_mm == pytest.approx(0.8, abs=1e-12)


@pytest.mark.parametrize("strategy", list(s.STRATEGIES))
@pytest.mark.parametrize("seed", [0, 1, 2])
def test_every_reported_finding_remeasures_violated_inside_the_bounds(strategy, seed):
    outcome, _ = run(40, seed=seed, strategy=strategy)
    space = s.SearchSpace()
    for finding in outcome.findings:
        assert space.contains(finding.scenario)
        remeasured = verify.evaluate(finding.scenario, perfect_kernel)
        assert remeasured.requirement_verdict == "violated"


# --- evaluator accounting --------------------------------------------------------------------


def test_a_cache_hit_spends_a_credit_and_makes_no_native_call():
    book = lg.SearchLedger.in_memory(5)
    kernel = CountingKernel()
    evaluator = s.SearchEvaluator(book, kernel)
    scenario = verify.validate_scenario(45.0, -1.2)
    first = evaluator.evaluate(scenario)
    second = evaluator.evaluate(scenario)
    assert first.requirement_verdict == "violated"
    assert second.requirement_verdict == "violated"
    assert kernel.calls == 1
    assert evaluator.native_calls == 1
    counters = book.counters()
    assert counters.evaluation_credits == 2
    assert counters.native_queries == 1
    assert counters.cache_hits == 1


def test_confirmation_bypasses_the_cache_and_is_counted():
    book = lg.SearchLedger.in_memory(5)
    kernel = CountingKernel()
    evaluator = s.SearchEvaluator(book, kernel)
    scenario = verify.validate_scenario(45.0, -1.2)
    evaluator.evaluate(scenario)
    confirmation = evaluator.confirm(scenario)
    assert confirmation.requirement_verdict == "violated"
    assert kernel.calls == 2
    counters = book.counters()
    assert counters.evaluation_credits == 2
    assert counters.native_queries == 2
    assert counters.confirmation_queries == 1


def test_a_failed_query_is_retried_once_and_each_attempt_is_counted():
    attempts = {"count": 0}

    def flaky(scenario):
        attempts["count"] += 1
        if attempts["count"] == 1:
            raise NativeQueryError("worker_timeout", "injected")
        return perfect_kernel(scenario)

    book = lg.SearchLedger.in_memory(5)
    evaluator = s.SearchEvaluator(book, flaky, retries=1)
    result = evaluator.evaluate(verify.validate_scenario(45.0, 0.0))
    assert result.requirement_verdict == "satisfied"
    counters = book.counters()
    assert attempts["count"] == 2
    assert counters.evaluation_credits == 2
    assert counters.native_queries == 2
    assert counters.retries == 1


def test_an_invalid_scenario_is_rejected_and_spends_nothing():
    book = lg.SearchLedger.in_memory(2)
    evaluator = s.SearchEvaluator(book, perfect_kernel)
    bad = verify.Scenario.model_construct(angle_deg=120.0, offset_mm=0.0)
    with pytest.raises(verify.InvalidScenario):
        evaluator.evaluate(bad)
    counters = book.counters()
    assert counters.rejected_requests == 1
    assert counters.evaluation_credits == 0
    assert counters.native_queries == 0


@pytest.mark.parametrize("strategy", list(s.STRATEGIES))
@pytest.mark.parametrize("budget", [1, 2, 5, 10, 30])
def test_credits_never_exceed_the_budget_and_native_queries_match(strategy, budget):
    kernel = CountingKernel()
    outcome, book = run(budget, seed=4, strategy=strategy, kernel=kernel)
    counters = book.counters()
    assert counters.evaluation_credits <= budget
    assert outcome.credits_spent == counters.evaluation_credits
    assert outcome.native_queries == counters.native_queries == kernel.calls
    assert outcome.evaluations == counters.evaluations


# --- cancellation, exhaustion and restart ----------------------------------------------------


def test_cancellation_before_the_first_evaluation_is_inconclusive():
    outcome, book = run(10, should_stop=lambda: True)
    assert outcome.status == "cancelled"
    assert outcome.execution == "cancelled"
    assert outcome.conclusion == "inconclusive"
    assert outcome.findings == ()
    assert book.status == "cancelled"


def test_cancellation_after_a_satisfied_evaluation_is_inconclusive():
    stops = iter([False, True])
    outcome, book = run(10, seed=1, should_stop=lambda: next(stops))
    assert outcome.status == "cancelled"
    assert outcome.evaluations == 1
    assert outcome.unconfirmed_violations == 0
    assert outcome.conclusion == "inconclusive"
    assert book.status == "cancelled"


def test_a_cancelled_search_keeps_its_confirmed_findings(tmp_path):
    path = tmp_path / "ledger.json"
    book = lg.SearchLedger.create(path, 50)
    outcome, _ = run(50, seed=2, ledger=book, should_stop=lambda: bool(book.findings()))
    assert outcome.status == "cancelled"
    assert outcome.conclusion == "failure_found"
    assert outcome.findings
    reopened = lg.SearchLedger.open(path)
    assert reopened.status == "cancelled"
    assert reopened.findings()
    with pytest.raises(lg.SearchStopped):
        reopened.reserve_evaluation("after", native=True)


def test_an_exhausted_search_keeps_its_findings():
    outcome, book = run(6, seed=1, strategy="seeded")
    assert outcome.status == "exhausted"
    assert outcome.conclusion == "failure_found"
    assert outcome.findings
    assert book.counters().evaluation_credits == 6


def test_an_exhausted_search_without_a_finding_is_scoped_no_failure():
    outcome, _ = run(2, seed=1, strategy="seeded")
    assert outcome.status == "exhausted"
    assert outcome.conclusion == "no_failure_found"
    assert "Bounded search only" in outcome.scope_statement
    assert "between" in outcome.scope_statement
    assert "safe" not in outcome.scope_statement.lower()
    assert "certified" not in outcome.scope_statement.lower()


def test_wall_time_exhaustion_stops_the_search():
    ticks = itertools.count(0.0, 0.25)
    book = lg.SearchLedger.in_memory(100)
    outcome = s.run_search(
        s.SearchBudget(max_evaluations=100, seed=7, max_wall_time_s=0.5),
        s.SearchSpace(),
        book,
        perfect_kernel,
        clock=lambda: next(ticks),
    )
    assert outcome.status == "exhausted"
    assert outcome.stop_reason == "wall_time"
    assert book.status == "exhausted"


def test_latency_is_recorded_over_several_seeds():
    latencies = []
    for seed in (1, 2, 3):
        outcome, _ = run(12, seed=seed, strategy="seeded")
        latencies.append(outcome.latency_s)
        assert outcome.latency_s >= 0.0
        assert outcome.conclusion == "failure_found"
    assert len(latencies) == 3


# --- properties ------------------------------------------------------------------------------


@settings(max_examples=15, deadline=None)
@given(
    seed=st.integers(min_value=0, max_value=1000),
    budget=st.integers(min_value=1, max_value=20),
)
def test_property_one_seed_gives_one_candidate_sequence(seed, budget):
    first, _ = run(budget, seed=seed, strategy="seeded")
    second, _ = run(budget, seed=seed, strategy="seeded")
    assert first.scenarios == second.scenarios


@settings(max_examples=15, deadline=None)
@given(
    seed=st.integers(min_value=0, max_value=1000),
    budget=st.integers(min_value=1, max_value=25),
)
def test_property_every_finding_remeasures_violated(seed, budget):
    outcome, _ = run(budget, seed=seed, strategy="seeded")
    for finding in outcome.findings:
        assert 0.0 <= finding.scenario.angle_deg <= 90.0
        assert -1.2 <= finding.scenario.offset_mm <= 1.2
        assert verify.evaluate(finding.scenario, perfect_kernel).requirement_verdict == "violated"


def test_a_failed_candidate_gets_no_reward_as_a_discovery():
    def broken(scenario):
        raise NativeQueryError("worker_crashed", "injected")

    outcome, book = run(5, seed=1, kernel=broken)
    assert outcome.findings == ()
    assert outcome.conclusion == "inconclusive"
    assert book.counters().native_queries == book.counters().evaluation_credits


def test_the_ledger_budget_must_match_the_search_budget():
    book = lg.SearchLedger.in_memory(5)
    with pytest.raises(ValueError, match="does not match"):
        s.run_search(
            s.SearchBudget(max_evaluations=6, seed=1),
            s.SearchSpace(),
            book,
            perfect_kernel,
        )


def test_diagnostics_are_the_nominal_and_boundary_cases():
    outcome, _ = run(10, seed=1, strategy="seeded")
    assert outcome.scenarios[:9] == (
        (45.0, 0.0),
        (0.0, 0.0),
        (90.0, 0.0),
        (45.0, -1.2),
        (45.0, 1.2),
        (0.0, -1.2),
        (0.0, 1.2),
        (90.0, -1.2),
        (90.0, 1.2),
    )


def test_a_confirmation_conflict_is_not_a_finding():
    seen: dict[tuple[float, float], int] = {}

    def conflicting(scenario):
        key = (scenario.angle_deg, scenario.offset_mm)
        seen[key] = seen.get(key, 0) + 1
        if key == (45.0, -1.2) and seen[key] == 1:
            return measurement(0.8)
        if key == (45.0, -1.2) and seen[key] == 2:
            return measurement(2.0)
        return perfect_kernel(scenario)

    outcome, _ = run(10, seed=1, strategy="seeded", kernel=conflicting)
    assert outcome.findings == ()
    assert outcome.unconfirmed_violations == 1
    assert outcome.conclusion == "inconclusive"


def test_different_seeds_propose_different_sequences():
    for strategy in s.STRATEGIES:
        first, _ = run(30, seed=1, strategy=strategy)
        second, _ = run(30, seed=2, strategy=strategy)
        assert first.scenarios != second.scenarios, strategy


@pytest.mark.parametrize(
    "kwargs",
    [
        {"angle_min_deg": -1.0},
        {"angle_min_deg": 50.0, "angle_max_deg": 10.0},
        {"offset_min_mm": -2.0},
        {"angle_min_deg": float("nan")},
    ],
)
def test_invalid_search_spaces_are_rejected(kwargs):
    with pytest.raises(ValueError):
        s.SearchSpace(**kwargs)


def test_the_evaluator_rejects_a_negative_retry_count():
    book = lg.SearchLedger.in_memory(2)
    with pytest.raises(ValueError):
        s.SearchEvaluator(book, perfect_kernel, retries=-1)


def test_a_failed_query_score_is_not_rewarded():
    def broken(scenario):
        raise NativeQueryError("worker_crashed", "injected")

    failed = verify.evaluate(verify.validate_scenario(45.0, 0.0), broken)
    violated = verify.evaluate(verify.validate_scenario(45.0, -1.2), perfect_kernel)
    assert s._score(failed) == s.FAILED_QUERY_SCORE
    assert s._score(violated) < 0


@pytest.mark.parametrize("budget", [11, 12, 13])
def test_differential_evolution_budget_exhaustion_is_a_result_not_an_exception(budget):
    outcome, book = run(budget, seed=42, strategy="differential-evolution")
    assert outcome.status == "exhausted"
    assert book.counters().evaluation_credits <= budget
    assert outcome.conclusion in {"failure_found", "inconclusive", "no_failure_found"}


def test_cancellation_inside_scipy_is_a_result_not_an_exception():
    checks = {"count": 0}

    def stop_after_diagnostics():
        checks["count"] += 1
        return checks["count"] > 9

    outcome, _ = run(
        12,
        seed=42,
        strategy="differential-evolution",
        should_stop=stop_after_diagnostics,
    )
    assert outcome.status == "cancelled"
    assert outcome.stop_reason == "cancelled"


def test_wall_time_inside_scipy_is_a_result_not_an_exception():
    ticks = itertools.count(0.0, 0.25)
    book = lg.SearchLedger.in_memory(12)
    outcome = s.run_search(
        s.SearchBudget(
            max_evaluations=12,
            seed=42,
            strategy="differential-evolution",
            max_wall_time_s=2.5,
        ),
        s.SearchSpace(),
        book,
        perfect_kernel,
        clock=lambda: next(ticks),
    )
    assert outcome.status == "exhausted"
    assert outcome.stop_reason == "wall_time"


# --- guard-level mutation coverage (issue 15) -------------------------------------------------


@pytest.mark.parametrize("seconds", [True, False, "1", object()])
def test_wall_time_must_be_a_non_boolean_number(seconds):
    with pytest.raises(ValueError, match="must be a number"):
        s.SearchBudget(max_evaluations=10, seed=1, max_wall_time_s=seconds)


def test_polish_must_be_a_boolean():
    with pytest.raises(ValueError, match="polish"):
        s.SearchBudget(max_evaluations=10, seed=1, polish=1)


def test_seed_and_retry_upper_bounds_are_inclusive():
    assert s.SearchBudget(max_evaluations=10, seed=0xFFFFFFFF).seed == 0xFFFFFFFF
    assert (
        s.SearchBudget(max_evaluations=10, seed=1, retries=s.MAX_RETRIES).retries == s.MAX_RETRIES
    )
    with pytest.raises(ValueError):
        s.SearchBudget(max_evaluations=10, seed=0x100000000)
    with pytest.raises(ValueError):
        s.SearchBudget(max_evaluations=10, seed=1, retries=s.MAX_RETRIES + 1)


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"angle_min_deg": True}, "must be numbers"),
        ({"angle_min_deg": "0"}, "must be numbers"),
        ({"offset_max_mm": float("inf")}, "must be finite"),
        ({"offset_min_mm": float("nan")}, "must be finite"),
        ({"offset_min_mm": "-1"}, "must be numbers"),
    ],
)
def test_search_space_rejects_non_numeric_and_non_finite_bounds(kwargs, message):
    with pytest.raises(ValueError, match=message):
        s.SearchSpace(**kwargs)


def test_search_space_needs_a_mechanism_spec_with_one_joint_and_uncertainty():
    with pytest.raises(ValueError, match="MechanismSpec"):
        s.SearchSpace.from_spec(object())
    document = m.fixture_document()
    second = dict(document["uncertainties"][0])
    second["id"] = "second"
    document["uncertainties"].append(second)
    spec = m.parse_spec_document(document)
    with pytest.raises(ValueError, match="exactly one"):
        s.SearchSpace.from_spec(spec)


def test_scenario_checks_declared_space_bounds_after_global_validation():
    space = s.SearchSpace(angle_min_deg=10.0, angle_max_deg=20.0)
    with pytest.raises(verify.InvalidScenario, match="outside the search bounds"):
        space.scenario(45.0, 0.0)


def test_contains_accepts_only_a_validated_scenario_instance():
    space = s.SearchSpace()
    scenario = verify.validate_scenario(45.0, -1.2)
    assert space.contains(scenario)
    assert not space.contains(scenario.model_dump())
    invalid = scenario.model_copy(update={"angle_deg": float("nan")})
    assert isinstance(invalid, verify.Scenario)
    assert not space.contains(invalid)


def test_the_evaluator_and_search_require_a_callable_measure():
    book = lg.SearchLedger.in_memory(2)
    with pytest.raises(ValueError, match="callable"):
        s.SearchEvaluator(book, object())
    with pytest.raises(ValueError, match="callable"):
        s.run_search(s.SearchBudget(max_evaluations=2, seed=1), s.SearchSpace(), book, object())


def test_an_unknown_evaluation_phase_is_refused_before_a_charge():
    book = lg.SearchLedger.in_memory(2)
    evaluator = s.SearchEvaluator(book, perfect_kernel)
    with pytest.raises(ValueError, match="phase"):
        evaluator.evaluate(verify.validate_scenario(45.0, 0.0), phase="unknown")
    assert book.counters().evaluation_credits == 0


def test_degenerate_diagnostics_still_fill_the_proposed_scope_once():
    space = s.SearchSpace(
        angle_min_deg=45.0,
        angle_max_deg=45.0,
        offset_min_mm=0.0,
        offset_max_mm=1.2,
    )
    outcome, _ = run(10, seed=1, strategy="seeded", space=space)
    assert len(outcome.scenarios) == len(set(outcome.scenarios)) == 10


def test_a_repeated_unconfirmed_candidate_is_not_confirmed_twice(monkeypatch):
    calls = {"count": 0}
    space = s.SearchSpace(
        angle_min_deg=45.0,
        angle_max_deg=45.0,
        offset_min_mm=-1.2,
        offset_max_mm=-1.2,
    )

    def conflicting(scenario):
        calls["count"] += 1
        return measurement(0.8 if calls["count"] % 2 else 2.0)

    book = lg.SearchLedger.in_memory(6)
    # A normal cache hit returns the later confirmation. Force a miss so the candidate repeats.
    monkeypatch.setattr(book, "cached_result", lambda key: None)
    outcome, _ = run(6, seed=1, strategy="seeded", kernel=conflicting, ledger=book, space=space)
    assert outcome.findings == ()
    assert outcome.unconfirmed_violations == 1
    assert book.counters().confirmation_queries == 1


def test_a_confirmation_refused_by_the_budget_counts_as_unconfirmed():
    space = s.SearchSpace(
        angle_min_deg=45.0,
        angle_max_deg=45.0,
        offset_min_mm=-1.2,
        offset_max_mm=-1.2,
    )
    outcome, book = run(1, seed=1, strategy="seeded", kernel=perfect_kernel, space=space)
    assert outcome.status == "exhausted"
    assert outcome.unconfirmed_violations == 1
    assert outcome.conclusion == "inconclusive"
    assert book.counters().confirmation_queries == 0


def test_polish_false_disables_the_polishing_phase():
    book = lg.SearchLedger.in_memory(60)
    outcome = s.run_search(
        s.SearchBudget(max_evaluations=60, seed=5, strategy="differential-evolution", polish=False),
        s.SearchSpace(),
        book,
        perfect_kernel,
    )
    assert outcome.polishing_evaluations == 0
    assert outcome.sequence["polish"] == "none"


def test_exhausted_and_completed_searches_persist_their_terminal_status():
    exhausted, exhausted_book = run(2, seed=1)
    assert exhausted.status == "exhausted"
    assert exhausted_book.status == "exhausted"
    completed, completed_book = run(
        5,
        seed=1,
        space=s.SearchSpace(
            angle_min_deg=0.0,
            angle_max_deg=0.0,
            offset_min_mm=0.0,
            offset_max_mm=0.0,
        ),
    )
    assert completed.status == "completed"
    assert completed_book.status == "completed"


def test_an_already_terminal_ledger_is_not_overwritten_by_cancellation():
    book = lg.SearchLedger.in_memory(10)

    def stop_and_terminate():
        if book.status == "running":
            book.set_status("exhausted")
        return True

    outcome, _ = run(10, seed=1, ledger=book, should_stop=stop_and_terminate)
    assert outcome.status == "cancelled"
    assert book.status == "exhausted"


def test_an_unrelated_scipy_runtime_error_is_not_swallowed(monkeypatch):
    def fail(*args, **kwargs):
        raise RuntimeError("unrelated optimizer failure")

    monkeypatch.setattr("scipy.optimize.differential_evolution", fail)
    with pytest.raises(RuntimeError, match="unrelated optimizer failure"):
        run(20, seed=1, strategy="differential-evolution")


def test_latency_is_never_negative_when_a_clock_moves_backwards():
    ticks = iter([10.0, 9.0, 8.0, 7.0, 6.0, 5.0, 4.0, 3.0, 2.0, 1.0, 0.0])
    book = lg.SearchLedger.in_memory(2)
    outcome = s.run_search(
        s.SearchBudget(max_evaluations=2, seed=1),
        s.SearchSpace(),
        book,
        perfect_kernel,
        clock=lambda: next(ticks),
    )
    assert outcome.latency_s == 0.0


def test_zero_planned_sobol_points_use_a_defined_empty_draw():
    space = s.SearchSpace(
        angle_min_deg=0.0,
        angle_max_deg=0.0,
        offset_min_mm=0.0,
        offset_max_mm=0.0,
    )
    book = lg.SearchLedger.in_memory(1)
    outcome = s.run_search(
        s.SearchBudget(max_evaluations=1, seed=1, strategy="sobol"),
        space,
        book,
        perfect_kernel,
    )
    assert outcome.sequence["base2"] == 0
    assert outcome.sequence["drawn"] == 1
    assert outcome.sequence["used"] == 0


def test_differential_evolution_does_not_start_after_diagnostics_fill_the_budget():
    book = lg.SearchLedger.in_memory(10)
    outcome = s.run_search(
        s.SearchBudget(max_evaluations=10, seed=1, strategy="differential-evolution"),
        s.SearchSpace(),
        book,
        perfect_kernel,
    )
    assert book.counters().evaluation_credits == 10
    assert outcome.sequence == {"kind": "python_random", "seed": 1}


def test_only_a_violated_candidate_gets_a_confirmation():
    outcome, book = run(1, seed=1)
    assert outcome.unconfirmed_violations == 0
    assert book.counters().confirmation_queries == 0


def test_a_repeated_candidate_appears_once_in_the_proposed_scope():
    space = s.SearchSpace(
        angle_min_deg=45.0,
        angle_max_deg=45.0,
        offset_min_mm=-1.2,
        offset_max_mm=-1.2,
    )
    outcome, _ = run(6, seed=1, strategy="seeded", space=space)
    assert outcome.scenarios == ((45.0, -1.2),)


def test_a_confirmed_finding_does_not_use_the_aggregate_fallback(monkeypatch):
    monkeypatch.setattr(s.verify, "aggregate_conclusion", lambda verdicts: "no_failure_found")
    outcome, _ = run(6, seed=1, strategy="seeded")
    assert outcome.findings
    assert outcome.conclusion == "failure_found"
