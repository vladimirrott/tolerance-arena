# SPDX-License-Identifier: EUPL-1.2
"""Real-kernel regressions for the bounded search (SR-01, SR-06).

The known 45 degree, -1.2 mm failure must be found within budget. Every reported finding is
re-measured with the real kernel. Latency is recorded for several seeds; no AI claim is made.
"""

from __future__ import annotations

import pytest

from tolerance_arena import ledger as lg
from tolerance_arena import search as s
from tolerance_arena import verify

pytestmark = pytest.mark.native

TOLERANCE_MM = 1e-5


def run(budget: int, seed: int, strategy: str = "seeded") -> s.SearchOutcome:
    book = lg.SearchLedger.in_memory(budget)
    return s.run_search(
        s.SearchBudget(max_evaluations=budget, seed=seed, strategy=strategy),
        s.SearchSpace(),
        book,
        verify.measure_scenario,
    )


def test_a_fixed_seed_search_finds_the_known_failure_with_the_real_kernel():
    outcome = run(12, 42)
    assert outcome.conclusion == "failure_found"
    assert outcome.findings
    finding = outcome.findings[0]
    assert finding.scenario.angle_deg == pytest.approx(45.0)
    assert finding.scenario.offset_mm == pytest.approx(-1.2)
    assert finding.confirmation.minimum_distance_mm == pytest.approx(0.8, abs=TOLERANCE_MM)
    assert outcome.native_queries == outcome.credits_spent
    assert outcome.latency_s > 0.0


@pytest.mark.parametrize(
    ("strategy", "budget"),
    [("seeded", 12), ("sobol", 30), ("differential-evolution", 60)],
)
def test_each_strategy_finds_the_known_failure_with_the_real_kernel(strategy, budget):
    outcome = run(budget, 7, strategy)
    assert outcome.conclusion == "failure_found"
    assert any(
        finding.scenario.angle_deg == pytest.approx(45.0)
        and finding.scenario.offset_mm == pytest.approx(-1.2)
        for finding in outcome.findings
    )


def test_property_every_real_kernel_finding_remeasures_violated_inside_the_bounds():
    outcome = run(12, 3)
    assert outcome.findings
    for finding in outcome.findings:
        assert 0.0 <= finding.scenario.angle_deg <= 90.0
        assert -1.2 <= finding.scenario.offset_mm <= 1.2
        remeasured = verify.evaluate(finding.scenario)
        assert remeasured.requirement_verdict == "violated"
        assert remeasured.minimum_distance_mm == pytest.approx(
            finding.confirmation.minimum_distance_mm, abs=TOLERANCE_MM
        )


def test_latency_is_recorded_over_several_real_kernel_seeds():
    latencies = []
    for seed in (1, 2, 3):
        outcome = run(12, seed)
        assert outcome.conclusion == "failure_found"
        assert outcome.latency_s > 0.0
        latencies.append(outcome.latency_s)
    assert len(latencies) == 3
    assert all(latency > 0.0 for latency in latencies)
