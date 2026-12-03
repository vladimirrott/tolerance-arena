# SPDX-License-Identifier: EUPL-1.2
"""The keyword seams that let the assembly path reuse search and report (AP-01, AP-03, AP-06).

Each seam has a default that is the pin path. The tests show both: the default still refuses what
it refused, and a caller who passes its own domain, checks and result type gets the generic path.
"""

from __future__ import annotations

import pytest

from tolerance_arena import ledger as lg
from tolerance_arena import report, search
from tolerance_arena import verify as v
from tolerance_arena.kernel_types import NativeMeasurement
from tolerance_arena.oracle import ANGLE_RANGE_DEG, OFFSET_RANGE_MM

WIDE = ((0.0, 200.0), (-5.0, 5.0))


class Domain:
    """A caller's domain: two ranges and the scenario type it hands back."""

    def __init__(self, q_range: tuple[float, float], d_range: tuple[float, float]) -> None:
        self.q_range, self.d_range = q_range, d_range

    def scenario(self, q: float, d: float) -> tuple[float, float]:
        if not self.contains((q, d)):
            raise v.InvalidScenario(f"({q}, {d}) is outside the domain")
        return (q, d)

    def contains(self, scenario: object) -> bool:
        if not isinstance(scenario, tuple) or len(scenario) != 2:
            return False
        q, d = scenario
        return self.q_range[0] <= q <= self.q_range[1] and self.d_range[0] <= d <= self.d_range[1]


def test_the_default_space_still_refuses_bounds_outside_the_fixture_domain() -> None:
    with pytest.raises(ValueError, match="leave the fixture domain"):
        search.SearchSpace(0.0, 120.0, -1.2, 1.2)
    with pytest.raises(ValueError, match="leave the fixture domain"):
        search.SearchSpace(0.0, 90.0, -2.0, 1.2)
    space = search.SearchSpace()
    assert (space.angle_min_deg, space.angle_max_deg) == ANGLE_RANGE_DEG
    assert (space.offset_min_mm, space.offset_max_mm) == OFFSET_RANGE_MM


def test_a_space_with_its_own_limits_accepts_a_wider_range_and_still_refuses_beyond_it() -> None:
    domain = Domain((0.0, 120.0), (-2.0, 2.0))
    space = search.SearchSpace(0.0, 120.0, -2.0, 2.0, limits=WIDE, domain=domain)
    assert space.angle_max_deg == 120.0
    assert space.scenario(100.0, 1.0) == (100.0, 1.0)
    with pytest.raises(v.InvalidScenario):
        space.scenario(130.0, 0.0)
    with pytest.raises(ValueError, match="leave the fixture domain"):
        search.SearchSpace(0.0, 201.0, -2.0, 2.0, limits=WIDE, domain=domain)


def test_a_space_never_widens_the_fixture_domain_for_another_space() -> None:
    search.SearchSpace(0.0, 120.0, -2.0, 2.0, limits=WIDE, domain=Domain((0, 120), (-2, 2)))
    with pytest.raises(ValueError):
        search.SearchSpace(0.0, 120.0, -2.0, 2.0)


def test_contains_asks_the_domain_when_there_is_one() -> None:
    domain = Domain((0.0, 120.0), (-2.0, 2.0))
    space = search.SearchSpace(0.0, 120.0, -2.0, 2.0, limits=WIDE, domain=domain)
    assert space.contains((10.0, 0.0)) is True
    assert space.contains((10.0, 3.0)) is False
    assert space.contains(v.validate_scenario(10.0, 0.0)) is False


class StubResult:
    def __init__(self, verdict: str) -> None:
        self.requirement_verdict = verdict
        self.native_error = None

    def model_dump(self, mode: str = "python") -> dict[str, object]:
        return {"verdict": self.requirement_verdict}

    @classmethod
    def model_validate(cls, value: dict[str, object]) -> StubResult:
        return cls(str(value["verdict"]))


def test_an_evaluator_with_its_own_check_and_evaluate_never_calls_the_pin_verifier(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def forbidden(*_a: object, **_k: object) -> object:
        raise AssertionError("the pin verifier was called")

    monkeypatch.setattr(v, "evaluate", forbidden)
    calls: list[object] = []

    def evaluate(scenario: object, measure: object, settings: object, variation: object) -> object:
        calls.append(scenario)
        return StubResult("satisfied")

    ledger = lg.SearchLedger.in_memory(5)
    evaluator = search.SearchEvaluator(
        ledger,
        lambda s: NativeMeasurement(2.0, (0.0, 0.0, 0.0), (2.0, 0.0, 0.0), False, 1),
        check=lambda s: s,
        evaluate=evaluate,
        result_type=StubResult,
    )
    assert evaluator.evaluate((10.0, 0.5)).requirement_verdict == "satisfied"
    assert evaluator.evaluate((10.0, 0.5)).requirement_verdict == "satisfied"  # cache hit
    assert calls == [(10.0, 0.5)]
    assert evaluator.native_calls == 1
    assert ledger.counters().evaluation_credits == 2


def test_an_evaluator_check_that_refuses_is_a_rejected_entry_without_credit() -> None:
    def check(scenario: object) -> object:
        raise v.InvalidScenario("outside the declared range")

    ledger = lg.SearchLedger.in_memory(5)
    evaluator = search.SearchEvaluator(ledger, lambda s: None, check=check)  # type: ignore[arg-type,return-value]
    with pytest.raises(v.InvalidScenario):
        evaluator.evaluate((1.0, 1.0))
    counters = ledger.counters()
    assert (counters.rejected_requests, counters.evaluation_credits, counters.native_queries) == (
        1,
        0,
        0,
    )


def test_the_default_evaluator_still_validates_a_pin_scenario() -> None:
    ledger = lg.SearchLedger.in_memory(3)
    evaluator = search.SearchEvaluator(
        ledger, lambda s: NativeMeasurement(2.0, (0.0, 0.0, 0.0), (2.0, 0.0, 0.0), False, 1)
    )
    result = evaluator.evaluate(v.validate_scenario(10.0, 0.0))
    assert isinstance(result, v.ClearanceResult)
    with pytest.raises(v.InvalidScenario):
        evaluator.evaluate(v.Scenario.model_construct(angle_deg=999.0, offset_mm=0.0))


def test_the_scope_names_the_pair_the_caller_gives_and_the_default_names_the_pin() -> None:
    def run(**extra: object) -> search.SearchOutcome:
        ledger = lg.SearchLedger.in_memory(9)
        measure = lambda s: NativeMeasurement(3.0, (0.0, 0.0, 0.0), (3.0, 0.0, 0.0), False, 1)  # noqa: E731
        return search.run_search(
            search.SearchBudget(9, 1), search.SearchSpace(), ledger, measure, **extra
        )  # type: ignore[arg-type]

    assert "the pair pin/obstacle." in run().scope_statement
    assert "the pair flap/post." in run(pair_label="flap/post").scope_statement


def test_report_renders_a_document_from_sections_and_the_pin_page_is_that_rendering() -> None:
    sections = (report.Section("One", rows=(report.Row("a", "1"),), text="text", command="cmd"),)
    page = report.render_document_markdown("Title", sections)
    assert page.startswith("# Title\n") and "- a: 1" in page and "```\ncmd\n```" in page
    html_page = report.render_document_html("Title", sections)
    assert "<h1>Title</h1>" in html_page and "<td>1</td>" in html_page
