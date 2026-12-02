# SPDX-License-Identifier: EUPL-1.2
"""The persisted credit ledger: reserve before work, count queries apart, reconcile on reopen."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from tolerance_arena import hashing
from tolerance_arena import ledger as lg


def make_ledger(tmp_path: Path, budget: int = 3) -> lg.SearchLedger:
    return lg.SearchLedger.create(tmp_path / "ledger.json", budget)


# --- budgets ---------------------------------------------------------------------------------


@pytest.mark.parametrize("budget", [0, -1, True, False, 1.5, "3", None])
def test_zero_and_invalid_budgets_are_rejected_before_any_entry(tmp_path, budget):
    with pytest.raises(ValueError):
        lg.SearchLedger.create(tmp_path / "ledger.json", budget)
    assert not (tmp_path / "ledger.json").exists()


def test_in_memory_ledger_still_needs_a_valid_budget():
    with pytest.raises(ValueError):
        lg.SearchLedger.in_memory(0)


# --- accounting ------------------------------------------------------------------------------


def test_reservation_precedes_the_native_query_and_the_budget_is_a_hard_stop(tmp_path):
    book = make_ledger(tmp_path, budget=2)
    first = book.reserve_evaluation("a", native=True)
    assert book.counters().evaluation_credits == 1
    assert book.counters().native_queries == 1  # reserved before the call, never refunded
    book.complete(first, {"verdict": "satisfied"})
    assert book.counters().native_queries == 1
    second = book.reserve_evaluation("b", native=True)
    book.complete(second, {"verdict": "satisfied"})
    with pytest.raises(lg.BudgetExhausted):
        book.reserve_evaluation("c", native=True)
    counters = book.counters()
    assert counters.evaluation_credits == 2
    assert counters.native_queries == 2
    assert book.status == "exhausted"
    with pytest.raises(lg.SearchStopped):
        book.reserve_evaluation("d", native=True)


def test_a_cache_hit_spends_a_credit_and_no_native_query(tmp_path):
    book = make_ledger(tmp_path, budget=5)
    seq = book.reserve_evaluation("same", native=True)
    book.complete(seq, {"verdict": "violated", "distance": 0.8})
    cached = book.cached_result("same")
    assert cached == {"verdict": "violated", "distance": 0.8}
    hit = book.reserve_evaluation("same", native=False, cache_hit=True)
    book.complete(hit, cached)
    counters = book.counters()
    assert counters.evaluation_credits == 2
    assert counters.native_queries == 1
    assert counters.cache_hits == 1


def test_rejected_requests_spend_neither_credit_nor_query(tmp_path):
    book = make_ledger(tmp_path, budget=1)
    book.reject("bad", "outside declared bounds")
    counters = book.counters()
    assert counters.rejected_requests == 1
    assert counters.evaluation_credits == 0
    assert counters.native_queries == 0
    assert book.remaining() == 1


def test_retries_confirmations_and_polishing_are_separate_entries(tmp_path):
    book = make_ledger(tmp_path, budget=10)
    for flags in (
        {"retry": True},
        {"confirmation": True},
        {"polishing": True},
        {"polishing": True, "cache_hit": True, "native": False},
    ):
        seq = book.reserve_evaluation("k" + str(len(book.entries())), **flags)
        book.complete(seq, {"ok": True})
    counters = book.counters()
    assert counters.retries == 1
    assert counters.confirmation_queries == 1
    assert counters.polishing_evaluations == 2
    assert counters.cache_hits == 1
    assert counters.native_queries == 3
    assert counters.evaluation_credits == 4


def test_a_failed_native_query_is_not_refunded(tmp_path):
    book = make_ledger(tmp_path, budget=2)
    seq = book.reserve_evaluation("failure", native=True)
    book.complete(seq, {"native_error": "worker_timeout"})
    assert book.counters().evaluation_credits == 1
    assert book.counters().native_queries == 1
    assert book.remaining() == 1


# --- persistence and restart -----------------------------------------------------------------


def test_restart_reconciles_totals_and_keeps_findings(tmp_path):
    path = tmp_path / "ledger.json"
    book = lg.SearchLedger.create(path, 4)
    seq = book.reserve_evaluation("a", native=True)
    book.complete(seq, {"verdict": "violated"})
    book.record_finding({"scenario_key": "a", "scenario": {"angle_deg": 45.0}})
    book.set_status("cancelled")

    reopened = lg.SearchLedger.open(path)
    assert reopened.status == "cancelled"
    assert reopened.counters().evaluation_credits == 1
    assert reopened.counters().native_queries == 1
    assert reopened.findings() == ({"scenario_key": "a", "scenario": {"angle_deg": 45.0}},)
    with pytest.raises(lg.SearchStopped):
        reopened.reserve_evaluation("b", native=True)


def test_restart_continues_with_the_remaining_budget_not_a_fresh_one(tmp_path):
    path = tmp_path / "ledger.json"
    book = lg.SearchLedger.create(path, 3)
    for key in ("a", "b"):
        seq = book.reserve_evaluation(key, native=True)
        book.complete(seq, {"key": key})
    reopened = lg.SearchLedger.open(path)
    assert reopened.remaining() == 1
    seq = reopened.reserve_evaluation("c", native=True)
    reopened.complete(seq, {"key": "c"})
    with pytest.raises(lg.BudgetExhausted):
        reopened.reserve_evaluation("d", native=True)
    assert reopened.counters().evaluation_credits == 3


def test_reopen_refuses_a_different_budget(tmp_path):
    path = tmp_path / "ledger.json"
    lg.SearchLedger.create(path, 3)
    with pytest.raises(lg.LedgerError, match="budget"):
        lg.SearchLedger.open(path, budget=4)


def test_a_tampered_ledger_is_rejected_by_its_seal(tmp_path):
    path = tmp_path / "ledger.json"
    book = lg.SearchLedger.create(path, 3)
    seq = book.reserve_evaluation("a", native=True)
    book.complete(seq, {"verdict": "satisfied"})
    document = json.loads(path.read_text(encoding="utf-8"))
    document["budget"] = 100
    path.write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(lg.LedgerError):
        lg.SearchLedger.open(path)


def test_a_broken_entry_sequence_is_rejected(tmp_path):
    path = tmp_path / "ledger.json"
    book = lg.SearchLedger.create(path, 3)
    seq = book.reserve_evaluation("a", native=True)
    book.complete(seq, {"verdict": "satisfied"})
    document = json.loads(path.read_text(encoding="utf-8"))
    document["entries"][0]["seq"] = 7
    document["seal"] = hashing.canonical_sha256(
        {key: value for key, value in document.items() if key != "seal"}
    )
    path.write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(lg.LedgerError):
        lg.SearchLedger.open(path)


def test_a_duplicate_finding_is_recorded_once(tmp_path):
    book = make_ledger(tmp_path, budget=2)
    finding = {"scenario_key": "a", "scenario": {"angle_deg": 45.0}}
    book.record_finding(finding)
    book.record_finding(finding)
    assert book.findings() == (finding,)


# --- properties ------------------------------------------------------------------------------


@settings(max_examples=40, deadline=None)
@given(
    budget=st.integers(min_value=1, max_value=8),
    attempts=st.lists(st.booleans(), min_size=0, max_size=15),
)
def test_property_credits_never_exceed_the_budget(budget, attempts):
    with tempfile.TemporaryDirectory() as directory:
        book = lg.SearchLedger.create(Path(directory) / "ledger.json", budget)
        made = 0
        for native in attempts:
            try:
                seq = book.reserve_evaluation(f"k{made}", native=native, cache_hit=not native)
            except lg.BudgetExhausted:
                break
            book.complete(seq, {"n": made})
            made += 1
        counters = book.counters()
        assert counters.evaluation_credits <= budget
        assert counters.evaluation_credits == made
        assert counters.native_queries == sum(1 for flag in attempts[:made] if flag)
        reopened = lg.SearchLedger.open(Path(directory) / "ledger.json")
        assert reopened.counters() == counters


@settings(max_examples=25, deadline=None)
@given(
    budget=st.integers(min_value=1, max_value=6),
    kinds=st.lists(
        st.sampled_from(["candidate", "cache", "reject", "retry", "confirm", "polish"]),
        min_size=0,
        max_size=12,
    ),
)
def test_property_ledger_native_queries_equal_native_calls(budget, kinds):
    with tempfile.TemporaryDirectory() as directory:
        book = lg.SearchLedger.create(Path(directory) / "ledger.json", budget)
        native_calls = 0
        for index, kind in enumerate(kinds):
            if kind == "reject":
                book.reject(f"bad{index}", "invalid")
                continue
            cache_hit = kind == "cache"
            try:
                seq = book.reserve_evaluation(
                    f"k{index}",
                    native=not cache_hit,
                    cache_hit=cache_hit,
                    retry=kind == "retry",
                    confirmation=kind == "confirm",
                    polishing=kind == "polish",
                )
            except lg.BudgetExhausted:
                break
            if not cache_hit:
                native_calls += 1
            book.complete(seq, {"index": index})
        assert book.counters().native_queries == native_calls
        assert book.counters().evaluation_credits <= budget


def test_completing_the_same_reservation_twice_is_refused(tmp_path):
    book = make_ledger(tmp_path, budget=2)
    seq = book.reserve_evaluation("a", native=True)
    book.complete(seq, {"verdict": "satisfied"})
    with pytest.raises(lg.LedgerError, match="not an open evaluation"):
        book.complete(seq, {"verdict": "satisfied"})


def test_a_terminal_status_must_be_the_last_entry(tmp_path):
    from tolerance_arena import hashing

    path = tmp_path / "ledger.json"
    book = lg.SearchLedger.create(path, 2)
    seq = book.reserve_evaluation("a", native=True)
    book.complete(seq, {"verdict": "satisfied"})
    book.set_status("completed")
    document = json.loads(path.read_text(encoding="utf-8"))
    entries = document["entries"]
    status_entry = entries.pop()
    entries.insert(0, status_entry)
    for index, entry in enumerate(entries, start=1):
        entry["seq"] = index
    document["seal"] = hashing.canonical_sha256(
        {key: value for key, value in document.items() if key != "seal"}
    )
    path.write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(lg.LedgerError, match="terminal status"):
        lg.SearchLedger.open(path)


def test_a_terminal_status_cannot_be_changed(tmp_path):
    book = make_ledger(tmp_path, budget=2)
    book.set_status("completed")
    with pytest.raises(lg.SearchStopped):
        book.set_status("cancelled")
