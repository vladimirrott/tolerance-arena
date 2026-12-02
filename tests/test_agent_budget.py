# SPDX-License-Identifier: EUPL-1.2
"""The in-memory budget ledger for one agent phase (issue 4, spec section 8.5).

This is a shim: the persisted ledger from the search issue replaces it. The rules stay the same
and every limit is checked here without a model, a network or the CAD kernel.
"""

from __future__ import annotations

import threading
import time

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from tolerance_arena.agents.budget import Budget, BudgetExhausted, BudgetLimits


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_the_defaults_are_the_discovery_phase_of_the_spec():
    limits = BudgetLimits()
    assert (limits.evaluation_credits, limits.model_requests, limits.tool_dispatches) == (500, 4, 8)
    assert (limits.active_seconds, limits.agent_invocations, limits.max_batch) == (120.0, 1, 8)


@pytest.mark.parametrize(
    "field", ["evaluation_credits", "model_requests", "tool_dispatches", "agent_invocations"]
)
def test_a_limit_must_be_a_positive_integer(field):
    for bad in (0, -1, 1.5, True):
        with pytest.raises(ValueError, match=field):
            BudgetLimits(**{field: bad})


def test_the_time_limit_must_be_positive_and_finite():
    for bad in (0, -1.0, float("inf"), float("nan")):
        with pytest.raises(ValueError, match="active_seconds"):
            BudgetLimits(active_seconds=bad)


def test_the_fifth_model_request_is_denied_before_it_is_sent():
    budget = Budget()
    for _ in range(4):
        budget.reserve_model_request()
    with pytest.raises(BudgetExhausted) as caught:
        budget.reserve_model_request()
    assert caught.value.resource == "model_requests"
    assert budget.snapshot()["model_requests"] == {"used": 4, "limit": 4}


def test_the_ninth_tool_dispatch_is_denied():
    budget = Budget()
    for _ in range(8):
        budget.charge_tool_dispatch()
    with pytest.raises(BudgetExhausted) as caught:
        budget.charge_tool_dispatch()
    assert caught.value.resource == "tool_dispatches"
    assert budget.snapshot()["tool_dispatches"]["used"] == 8


def test_the_second_agent_invocation_is_denied():
    budget = Budget()
    budget.begin_invocation()
    with pytest.raises(BudgetExhausted) as caught:
        budget.begin_invocation()
    assert caught.value.resource == "agent_invocations"


def test_credits_are_reserved_all_or_nothing():
    budget = Budget(BudgetLimits(evaluation_credits=5))
    budget.reserve_credits(3)
    with pytest.raises(BudgetExhausted) as caught:
        budget.reserve_credits(3)
    assert caught.value.resource == "evaluation_credits"
    assert budget.snapshot()["evaluation_credits"] == {"used": 3, "limit": 5}
    budget.reserve_credits(2)  # the refused request took nothing, so these two still fit
    assert budget.snapshot()["evaluation_credits"]["used"] == 5


@pytest.mark.parametrize("bad", [0, -1, 1.5, True, "2"])
def test_a_credit_request_must_be_a_positive_integer(bad):
    with pytest.raises(ValueError):
        Budget().reserve_credits(bad)


def test_time_runs_from_the_start_of_the_phase_on_a_monotonic_clock():
    clock = FakeClock()
    budget = Budget(clock=clock)
    clock.now += 119.9
    budget.check_time()
    clock.now += 0.2
    with pytest.raises(BudgetExhausted) as caught:
        budget.check_time()
    assert caught.value.resource == "active_seconds"


def test_an_expired_phase_denies_every_kind_of_new_work():
    clock = FakeClock()
    budget = Budget(clock=clock)
    clock.now += 121.0
    for action in (
        budget.begin_invocation,
        budget.charge_tool_dispatch,
        budget.reserve_model_request,
        lambda: budget.reserve_credits(1),
    ):
        with pytest.raises(BudgetExhausted) as caught:
            action()
        assert caught.value.resource == "active_seconds"
    assert budget.snapshot()["tool_dispatches"]["used"] == 0


def test_the_snapshot_reports_used_and_limit_for_every_resource():
    clock = FakeClock()
    budget = Budget(clock=clock)
    budget.begin_invocation()
    budget.charge_tool_dispatch()
    budget.reserve_credits(7)
    budget.reserve_model_request()
    clock.now += 12.5
    snap = budget.snapshot()
    assert snap["evaluation_credits"] == {"used": 7, "limit": 500}
    assert snap["tool_dispatches"] == {"used": 1, "limit": 8}
    assert snap["model_requests"] == {"used": 1, "limit": 4}
    assert snap["agent_invocations"] == {"used": 1, "limit": 1}
    assert snap["active_seconds"] == {"used": 12.5, "limit": 120.0}


def test_the_work_counters_stay_separate_from_the_credits():
    budget = Budget()
    budget.note_cache_hit()
    budget.note_invalid_proposal()
    budget.note_native_call()
    budget.note_native_call()
    assert budget.counters() == {
        "requested_evaluations": 0,
        "cache_hits": 1,
        "invalid_proposals": 1,
        "native_cad_calls": 2,
    }


def test_requested_evaluations_follow_the_credits_reserved():
    budget = Budget()
    budget.reserve_credits(3)
    assert budget.counters()["requested_evaluations"] == 3


def test_concurrent_callers_cannot_overspend_a_limit():
    budget = Budget(BudgetLimits(evaluation_credits=10))
    granted: list[int] = []
    gate = threading.Barrier(16)

    def worker() -> None:
        gate.wait()
        try:
            budget.reserve_credits(1)
        except BudgetExhausted:
            return
        granted.append(1)

    threads = [threading.Thread(target=worker) for _ in range(16)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)
    assert len(granted) == 10
    assert budget.snapshot()["evaluation_credits"]["used"] == 10


_CEILING = {
    "evaluation_credits": 500,
    "model_requests": 4,
    "tool_dispatches": 8,
    "active_seconds": 120.0,
    "agent_invocations": 1,
    "max_batch": 8,
}


@pytest.mark.parametrize("field", sorted(_CEILING))
def test_a_limit_may_be_lowered_to_the_ceiling_but_never_raised_above_it(field):
    at_ceiling = BudgetLimits(**{field: _CEILING[field]})
    assert getattr(at_ceiling, field) == _CEILING[field]
    with pytest.raises(ValueError, match=field):
        BudgetLimits(**{field: _CEILING[field] + 1})


def test_the_limits_of_a_running_budget_cannot_be_replaced():
    clock = FakeClock()
    budget = Budget(clock=clock)
    clock.now += 500.0
    with pytest.raises(AttributeError):
        budget.limits = BudgetLimits(evaluation_credits=10)  # type: ignore[misc]
    with pytest.raises(BudgetExhausted):
        budget.check_time()
    assert budget.limits.evaluation_credits == 500


def test_a_read_that_is_slow_cannot_let_two_callers_take_the_last_credit():
    # A read that yields the CPU inside the critical section makes a missing lock overspend.
    class SlowRead(dict):
        def __getitem__(self, key):
            value = super().__getitem__(key)
            time.sleep(0.002)
            return value

    budget = Budget(BudgetLimits(evaluation_credits=10))
    budget._used = SlowRead(budget._used)
    granted: list[int] = []
    gate = threading.Barrier(16)

    def take() -> None:
        gate.wait()
        try:
            budget.reserve_credits(1)
        except BudgetExhausted:
            return
        granted.append(1)

    threads = [threading.Thread(target=take) for _ in range(16)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)
    assert len(granted) == 10


# --- issue 27 property: counters never decrease, and a refusal charges nothing -----------------

_COUNT_RESOURCES = (
    "evaluation_credits",
    "model_requests",
    "tool_dispatches",
    "agent_invocations",
)
_SPEND_OPS = ("credits", "dispatch", "model", "invocation")
_NOTE_OPS = {"cache": "cache_hits", "invalid": "invalid_proposals", "native": "native_cad_calls"}


def _counts(budget):
    snapshot = budget.snapshot()
    counts = {name: snapshot[name]["used"] for name in _COUNT_RESOURCES}
    counts.update(budget.counters())
    return counts


@st.composite
def budget_runs(draw):
    limits = BudgetLimits(
        evaluation_credits=draw(st.integers(1, 30)),
        model_requests=draw(st.integers(1, 4)),
        tool_dispatches=draw(st.integers(1, 8)),
        active_seconds=draw(st.integers(1, 120)),
        agent_invocations=1,
        max_batch=draw(st.integers(1, 8)),
    )
    steps = draw(
        st.lists(
            st.tuples(
                st.sampled_from([*_SPEND_OPS, *_NOTE_OPS, "tick"]),
                st.integers(1, 4),
                st.floats(0.0, 30.0, allow_nan=False, allow_infinity=False),
            ),
            max_size=30,
        )
    )
    return limits, steps


@settings(max_examples=100, deadline=None)
@given(run=budget_runs())
def test_property_budget_counters_never_decrease_and_a_refusal_charges_nothing(run):
    limits, steps = run
    clock = FakeClock()
    budget = Budget(limits, clock=clock)
    previous = _counts(budget)
    for op, amount, advance in steps:
        clock.now += advance
        before = _counts(budget)
        assert all(before[key] >= previous[key] for key in before)
        if op in _SPEND_OPS:
            resource = {
                "credits": "evaluation_credits",
                "dispatch": "tool_dispatches",
                "model": "model_requests",
                "invocation": "agent_invocations",
            }[op]
            spend = amount if op == "credits" else 1
            should_refuse = clock.now - 1000.0 > limits.active_seconds or before[
                resource
            ] + spend > getattr(limits, resource)
            try:
                if op == "credits":
                    budget.reserve_credits(amount)
                elif op == "dispatch":
                    budget.charge_tool_dispatch()
                elif op == "model":
                    budget.reserve_model_request()
                else:
                    budget.begin_invocation()
            except BudgetExhausted:
                assert should_refuse
            else:
                assert not should_refuse
            after = _counts(budget)
            if should_refuse:
                assert after == before
            else:
                assert after[resource] == before[resource] + spend
        elif op in _NOTE_OPS:
            {
                "cache": budget.note_cache_hit,
                "invalid": budget.note_invalid_proposal,
                "native": budget.note_native_call,
            }[op]()
            after = _counts(budget)
            assert after[_NOTE_OPS[op]] == before[_NOTE_OPS[op]] + 1
        else:
            after = _counts(budget)
            assert after == before
        assert all(after[key] >= before[key] for key in before)
        previous = after
