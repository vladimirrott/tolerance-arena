# SPDX-License-Identifier: EUPL-1.2
"""Counterexample reduction: the smallest failing offset, charged to the ledger (issue 13)."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st
from kernel_stubs import measurement, perfect_kernel

from tolerance_arena import cli, evidence, hashing, replay, verify
from tolerance_arena import ledger as lg
from tolerance_arena import models as m
from tolerance_arena import reduce as red
from tolerance_arena import search as s
from tolerance_arena.kernel_types import NativeQueryError

BASE_FILES = {
    "specification.json",
    "design.json",
    "scenario.json",
    "result.json",
    "counterexample.json",
    "events.jsonl",
    "report.md",
}


def make_outcome(budget: int = 12, seed: int = 42):
    book = lg.SearchLedger.in_memory(budget)
    outcome = s.run_search(
        s.SearchBudget(max_evaluations=budget, seed=seed, strategy="seeded"),
        s.SearchSpace(),
        book,
        perfect_kernel,
    )
    assert outcome.findings
    return outcome


def make_bundle(tmp_path: Path, *, offset_mm: float = -1.2, budget: int = 12) -> Path:
    spec = m.fixture_spec()
    outcome = make_outcome(budget=budget)
    scenario = verify.validate_scenario(45.0, offset_mm)
    clearance = verify.evaluate(scenario, perfect_kernel)
    assert clearance.requirement_verdict == "violated"
    directory = tmp_path / "bundle"
    evidence.write_bundle(
        directory,
        spec=spec,
        scenario_document=evidence.scenario_document_for(spec, scenario),
        clearance=clearance,
        outcome=outcome,
        command="arena search --spec mechanism.yaml --budget 12 --seed 42",
    )
    return directory


def reduce_fixture(tmp_path: Path, **kwargs: object) -> red.ReductionOutcome:
    bundle = make_bundle(tmp_path, offset_mm=float(kwargs.pop("offset_mm", -1.2)))
    return red.reduce_bundle(
        bundle,
        perfect_kernel,
        step_mm=float(kwargs.pop("step_mm", 0.1)),
        max_steps=int(kwargs.pop("max_steps", 12)),
    )


def reseal_manifest(directory: Path, **changes: object) -> None:
    path = directory / evidence.MANIFEST_FILE
    document = json.loads(path.read_text(encoding="utf-8"))
    document.update(changes)
    manifest = evidence.Manifest.model_validate({**document, "seal": ""})
    path.write_bytes(hashing.canonical_bytes(manifest))


def no_kernel(scenario):
    raise AssertionError("the kernel ran before the bundle was validated")


# --- the grid ---------------------------------------------------------------------------------


def test_the_grid_starts_at_zero_and_ends_at_the_original_magnitude():
    assert red.magnitudes(1.2, 0.1) == pytest.approx(
        (0.0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0, 1.1, 1.2)
    )
    assert red.magnitudes(0.55, 0.1) == pytest.approx((0.0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.55))
    assert red.magnitudes(0.05, 0.1) == pytest.approx((0.0, 0.05))
    assert red.magnitudes(0.0, 0.1) == (0.0,)


@given(
    original=st.floats(min_value=0.0, max_value=1.2, allow_nan=False, allow_infinity=False),
    step=st.floats(min_value=0.001, max_value=0.5, allow_nan=False, allow_infinity=False),
)
def test_property_the_grid_is_repeatable_ordered_and_ends_at_the_original(original, step):
    first = red.magnitudes(original, step)
    second = red.magnitudes(original, step)
    assert first == second
    assert first[0] == 0.0
    assert first[-1] == pytest.approx(original)
    assert all(later > earlier for earlier, later in zip(first, first[1:], strict=False))
    assert all(0.0 <= value <= original for value in first)


@pytest.mark.parametrize("step", [0.0, -0.1, True, float("nan"), float("inf"), "0.1"])
def test_an_invalid_step_is_refused_before_any_measurement(step):
    with pytest.raises(ValueError):
        red.ReductionBudget(step_mm=step, max_steps=12)


@pytest.mark.parametrize("budget", [0, -1, True, 1.5, float("nan"), "12"])
def test_an_invalid_step_budget_is_refused_before_any_measurement(budget):
    with pytest.raises(ValueError):
        red.ReductionBudget(step_mm=0.1, max_steps=budget)


# --- the reduction ----------------------------------------------------------------------------


def test_the_planted_counterexample_reduces_to_the_smallest_failing_step(tmp_path):
    outcome = reduce_fixture(tmp_path)
    assert outcome.already_minimal is False
    assert outcome.record.angle_deg == pytest.approx(45.0)
    assert outcome.record.original_offset_mm == pytest.approx(-1.2)
    assert outcome.record.reduced_offset_mm == pytest.approx(-0.6)
    assert outcome.record.reduced_distance_mm == pytest.approx(1.4, abs=1e-12)
    assert outcome.record.next_smaller_offset_mm == pytest.approx(-0.5)
    assert outcome.record.next_smaller_distance_mm == pytest.approx(1.5, abs=1e-12)
    assert outcome.record.next_smaller_verdict == "indeterminate"
    assert [step.offset_mm for step in outcome.steps] == pytest.approx(
        [0.0, -0.1, -0.2, -0.3, -0.4, -0.5, -0.6]
    )
    assert [step.verdict for step in outcome.steps] == [
        "satisfied",
        "satisfied",
        "satisfied",
        "satisfied",
        "satisfied",
        "indeterminate",
        "violated",
    ]
    assert outcome.steps[-1].measured_distance_mm == pytest.approx(1.4, abs=1e-12)
    assert outcome.steps[-1].scenario_id == outcome.record.reduced_scenario_id


@given(step=st.sampled_from([0.1, 0.2, 0.25, 0.3]))
def test_property_the_reduced_case_violates_and_the_next_smaller_does_not(tmp_path_factory, step):
    directory = tmp_path_factory.mktemp("reduce")
    bundle = make_bundle(directory)
    outcome = red.reduce_bundle(bundle, perfect_kernel, step_mm=step, max_steps=30)
    remeasured = verify.evaluate(outcome.reduced_scenario, perfect_kernel)
    assert remeasured.requirement_verdict == "violated"
    assert remeasured.minimum_distance_mm == pytest.approx(
        outcome.record.reduced_distance_mm, abs=1e-12
    )
    assert remeasured.minimum_distance_mm < verify.MINIMUM_CLEARANCE_MM - verify.AMBIGUITY_BAND_MM
    assert outcome.steps[-1].verdict == "violated"
    if outcome.record.next_smaller_verdict is not None:
        assert outcome.record.next_smaller_verdict != "violated"
        assert abs(outcome.record.next_smaller_offset_mm) < abs(outcome.record.reduced_offset_mm)
        smaller = verify.validate_scenario(45.0, outcome.record.next_smaller_offset_mm)
        assert verify.evaluate(smaller, perfect_kernel).requirement_verdict != "violated"


def test_every_step_is_charged_one_credit_and_one_native_query(tmp_path):
    outcome = reduce_fixture(tmp_path)
    book = lg.SearchLedger.open(
        outcome.bundle.directory / evidence.REDUCTION_LEDGER_FILE,
        budget=outcome.record.step_budget,
    )
    counters = book.counters()
    assert counters.evaluation_credits == len(outcome.steps)
    assert counters.native_queries == len(outcome.steps)
    assert counters.evaluation_credits == outcome.credits_spent
    assert counters.native_queries == outcome.native_queries
    entries = [entry for entry in book.entries() if entry.kind == "evaluation"]
    assert len(entries) == len(outcome.steps)
    for entry, step in zip(entries, outcome.steps, strict=True):
        assert entry.credits == 1
        assert entry.native_queries == 1
        assert entry.result is not None
        assert entry.result["requirement_verdict"] == step.verdict
        assert entry.result["minimum_distance_mm"] == pytest.approx(step.measured_distance_mm)


@given(budget=st.integers(min_value=1, max_value=3))
def test_property_a_budget_stop_writes_no_reduced_case(tmp_path_factory, budget):
    directory = tmp_path_factory.mktemp("budget")
    bundle = make_bundle(directory)
    before = {name: (bundle / name).read_bytes() for name in BASE_FILES | {"manifest.json"}}
    with pytest.raises(red.ReductionError, match="budget") as caught:
        red.reduce_bundle(bundle, perfect_kernel, step_mm=0.1, max_steps=budget)
    assert len(caught.value.steps) == budget
    assert not (bundle / evidence.REDUCTION_FILE).exists()
    assert not (bundle / evidence.REDUCTION_LEDGER_FILE).exists()
    for name, content in before.items():
        assert (bundle / name).read_bytes() == content, name


def test_a_kernel_failure_fails_closed_and_names_the_step(tmp_path):
    bundle = make_bundle(tmp_path)
    before = (bundle / evidence.SCENARIO_FILE).read_bytes()

    def failing(scenario):
        raise NativeQueryError("worker_crashed", "boom")

    with pytest.raises(red.ReductionError, match="kernel") as caught:
        red.reduce_bundle(bundle, failing, step_mm=0.1, max_steps=12)
    assert caught.value.steps == ()
    assert not (bundle / evidence.REDUCTION_FILE).exists()
    assert (bundle / evidence.SCENARIO_FILE).read_bytes() == before


def test_a_counterexample_that_does_not_reproduce_fails_closed(tmp_path):
    bundle = make_bundle(tmp_path)
    with pytest.raises(red.ReductionError, match="does not reproduce"):
        red.reduce_bundle(
            bundle,
            lambda scenario: measurement(2.0),
            step_mm=0.2,
            max_steps=12,
        )
    assert not (bundle / evidence.REDUCTION_FILE).exists()


def test_an_already_minimal_counterexample_is_reported_as_such(tmp_path):
    outcome = reduce_fixture(tmp_path, offset_mm=-0.6)
    assert outcome.already_minimal is True
    assert outcome.record.reduced_offset_mm == pytest.approx(-0.6)
    assert outcome.record.original_offset_mm == pytest.approx(-0.6)
    assert outcome.record.next_smaller_offset_mm == pytest.approx(-0.5)
    assert outcome.record.next_smaller_verdict == "indeterminate"
    assert outcome.steps[-1].verdict == "violated"


def test_the_stored_offset_below_one_step_can_still_be_already_minimal(tmp_path):
    outcome = reduce_fixture(tmp_path, offset_mm=-0.55, step_mm=0.6)
    assert outcome.already_minimal is True
    assert [step.offset_mm for step in outcome.steps] == pytest.approx([0.0, -0.55])
    assert outcome.steps[-1].verdict == "violated"


# --- the bundle -------------------------------------------------------------------------------


def test_the_reduced_bundle_records_steps_and_hashes_the_new_files(tmp_path):
    outcome = reduce_fixture(tmp_path)
    directory = outcome.bundle.directory
    names = {path.name for path in directory.iterdir()}
    assert names == BASE_FILES | {"manifest.json", "reduction.json", "reduction-ledger.json"}
    manifest = json.loads((directory / evidence.MANIFEST_FILE).read_text(encoding="utf-8"))
    assert set(manifest["files"]) == BASE_FILES | {
        evidence.REDUCTION_FILE,
        evidence.REDUCTION_LEDGER_FILE,
    }
    for name, expected in manifest["files"].items():
        assert hashlib.sha256((directory / name).read_bytes()).hexdigest() == expected, name
    record = evidence.ReductionRecord.model_validate(
        json.loads((directory / evidence.REDUCTION_FILE).read_text(encoding="utf-8"))
    )
    assert record.reduction_id.startswith("reduction-")
    assert record.original_scenario["deviations_mm"] == {"placement_error": -1.2}
    assert record.reduced_scenario["deviations_mm"] == {"placement_error": -0.6}
    assert record.original_result["constraints"][0]["verdict"] == "violated"  # type: ignore[index]
    assert record.ledger_file == evidence.REDUCTION_LEDGER_FILE


def test_the_reduction_record_seal_refuses_an_edit(tmp_path):
    outcome = reduce_fixture(tmp_path)
    document = json.loads(
        (outcome.bundle.directory / evidence.REDUCTION_FILE).read_text(encoding="utf-8")
    )
    with pytest.raises(ValueError, match="reduction_id"):
        evidence.ReductionRecord.model_validate({**document, "reduction_id": "reduction-bad"})


def test_the_reduced_bundle_replays_with_the_reduced_scenario(tmp_path):
    outcome = reduce_fixture(tmp_path)
    comparison = replay.replay_bundle(outcome.bundle.directory, perfect_kernel)
    assert comparison.matched
    assert comparison.stored_verdict == "violated"
    assert comparison.replayed_verdict == "violated"
    assert comparison.stored_distance_mm == pytest.approx(1.4, abs=1e-12)
    assert comparison.replayed_distance_mm == pytest.approx(1.4, abs=1e-12)


def test_a_bundle_written_before_reduction_is_still_valid(tmp_path):
    bundle = make_bundle(tmp_path)
    manifest = json.loads((bundle / evidence.MANIFEST_FILE).read_text(encoding="utf-8"))
    assert set(manifest["files"]) == BASE_FILES
    comparison = replay.replay_bundle(bundle, perfect_kernel)
    assert comparison.matched
    assert comparison.stored_distance_mm == pytest.approx(0.8, abs=1e-12)


def test_a_tampered_reduction_file_is_rejected_before_the_kernel(tmp_path):
    outcome = reduce_fixture(tmp_path)
    target = outcome.bundle.directory / evidence.REDUCTION_FILE
    target.write_bytes(target.read_bytes() + b"\n")
    with pytest.raises(replay.ReplayError, match="hash"):
        replay.replay_bundle(outcome.bundle.directory, no_kernel)


def test_a_tampered_reduction_ledger_is_rejected_before_the_kernel(tmp_path):
    outcome = reduce_fixture(tmp_path)
    target = outcome.bundle.directory / evidence.REDUCTION_LEDGER_FILE
    target.write_bytes(target.read_bytes() + b"\n")
    with pytest.raises(replay.ReplayError, match="hash"):
        replay.replay_bundle(outcome.bundle.directory, no_kernel)


def test_a_manifest_with_an_unknown_extra_file_is_rejected(tmp_path):
    outcome = reduce_fixture(tmp_path)
    manifest = json.loads(
        (outcome.bundle.directory / evidence.MANIFEST_FILE).read_text(encoding="utf-8")
    )
    manifest["files"]["surprise.json"] = "0" * 64
    reseal_manifest(outcome.bundle.directory, **manifest)
    with pytest.raises(replay.ReplayError, match="exactly"):
        replay.replay_bundle(outcome.bundle.directory, no_kernel)


def test_a_second_reduction_is_refused(tmp_path):
    outcome = reduce_fixture(tmp_path)
    with pytest.raises(red.ReductionError, match="already"):
        red.reduce_bundle(outcome.bundle.directory, perfect_kernel, step_mm=0.1, max_steps=12)


# --- the CLI ----------------------------------------------------------------------------------


def test_cli_reduce_prints_the_reduced_case_and_exits_one(tmp_path, capsys):
    bundle = make_bundle(tmp_path)
    code = cli.main(
        ["reduce", str(bundle), "--step-mm", "0.1", "--budget", "12"],
        measure=perfect_kernel,
    )
    out = capsys.readouterr().out
    assert code == 1
    for text in (
        "angle_deg: 45",
        "original_offset_mm: -1.2",
        "reduced_offset_mm: -0.6",
        "reduced_verdict: violated",
        "next_smaller_offset_mm: -0.5",
        "next_smaller_verdict: indeterminate",
        "already_minimal: false",
        "credits_spent: 7",
        "native_queries: 7",
        "reduction_steps:",
    ):
        assert text in out, text
    assert cli.main(["replay", str(bundle)], measure=perfect_kernel) == 1
    assert "replay: match" in capsys.readouterr().out


def test_cli_reduce_json_carries_the_steps(tmp_path, capsys):
    bundle = make_bundle(tmp_path)
    assert cli.main(["reduce", str(bundle), "--json"], measure=perfect_kernel) == 1
    document = json.loads(capsys.readouterr().out)
    assert document["reduction"] == "reduced"
    assert document["reduced_offset_mm"] == pytest.approx(-0.6)
    assert document["next_smaller_offset_mm"] == pytest.approx(-0.5)
    assert document["already_minimal"] is False
    assert len(document["steps"]) == 7
    assert document["steps"][-1]["verdict"] == "violated"


def test_cli_reduce_fails_closed_with_an_invalid_budget(tmp_path, capsys):
    bundle = make_bundle(tmp_path)
    assert cli.main(["reduce", str(bundle), "--budget", "0"], measure=no_kernel) == 2
    assert "invalid input" in capsys.readouterr().err
    assert not (bundle / evidence.REDUCTION_FILE).exists()


def test_the_reduction_module_imports_no_agent_runtime():
    code = (
        "import sys; "
        "import tolerance_arena.reduce; "
        "assert 'strands' not in sys.modules; "
        "assert 'openai' not in sys.modules; "
        "assert 'httpx2' not in sys.modules; "
        "print('offline')"
    )
    src = Path(__file__).resolve().parents[1] / "src"
    done = subprocess.run(
        [sys.executable, "-c", code],
        cwd=src.parent,
        env={"PYTHONPATH": str(src), "PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "offline"


# end of reduction tests


@pytest.mark.parametrize(
    ("original", "step"),
    [
        (True, 0.1),
        (-0.1, 0.1),
        (float("nan"), 0.1),
        (1.0, 0.0),
        (1.0, -0.1),
        (1.0, float("inf")),
        (1.0, True),
        ("1.0", 0.1),
    ],
)
def test_the_grid_refuses_invalid_values(original, step):
    with pytest.raises(ValueError):
        red.magnitudes(original, step)


def test_a_non_callable_measure_is_refused(tmp_path):
    with pytest.raises(ValueError, match="measure must be callable"):
        red.reduce_bundle(tmp_path / "absent", None, step_mm=0.1, max_steps=12)  # type: ignore[arg-type]


def test_the_reduction_record_needs_at_least_one_step(tmp_path):
    outcome = reduce_fixture(tmp_path)
    document = outcome.record.model_dump(mode="json")
    document.update({"steps": (), "credits_spent": 0, "native_queries": 0})
    with pytest.raises(ValueError, match="at least one"):
        evidence.ReductionRecord.model_validate({**document, "reduction_id": ""})


def test_the_reduction_record_needs_a_violating_last_step(tmp_path):
    outcome = reduce_fixture(tmp_path)
    document = outcome.record.model_dump(mode="json")
    steps = [dict(step) for step in document["steps"]]  # type: ignore[index]
    steps[-1]["verdict"] = "satisfied"
    document["steps"] = steps
    with pytest.raises(ValueError, match="last reduction step"):
        evidence.ReductionRecord.model_validate({**document, "reduction_id": ""})


def test_the_reduction_record_binds_the_reduced_offset_and_distance(tmp_path):
    outcome = reduce_fixture(tmp_path)
    document = outcome.record.model_dump(mode="json")
    with pytest.raises(ValueError, match="reduced_offset_mm"):
        evidence.ReductionRecord.model_validate(
            {**document, "reduced_offset_mm": -0.5, "reduction_id": ""}
        )
    with pytest.raises(ValueError, match="reduced_distance_mm"):
        evidence.ReductionRecord.model_validate(
            {**document, "reduced_distance_mm": 1.41, "reduction_id": ""}
        )


def test_the_reduction_record_refuses_more_steps_than_the_budget(tmp_path):
    outcome = reduce_fixture(tmp_path)
    document = outcome.record.model_dump(mode="json")
    with pytest.raises(ValueError, match="more steps"):
        evidence.ReductionRecord.model_validate({**document, "step_budget": 1, "reduction_id": ""})


@pytest.mark.parametrize(
    "change",
    [{"credits_spent": 0}, {"native_queries": 0}, {"credits_spent": 99, "native_queries": 99}],
)
def test_the_reduction_record_needs_one_credit_and_query_per_step(tmp_path, change):
    outcome = reduce_fixture(tmp_path)
    document = outcome.record.model_dump(mode="json")
    with pytest.raises(ValueError, match="one credit"):
        evidence.ReductionRecord.model_validate({**document, **change, "reduction_id": ""})


def test_the_reduction_record_checks_the_next_smaller_step(tmp_path):
    outcome = reduce_fixture(tmp_path)
    document = outcome.record.model_dump(mode="json")
    with pytest.raises(ValueError, match="missing next smaller"):
        evidence.ReductionRecord.model_validate(
            {**document, "next_smaller_offset_mm": None, "reduction_id": ""}
        )
    with pytest.raises(ValueError, match="must not be violated"):
        evidence.ReductionRecord.model_validate(
            {**document, "next_smaller_verdict": "violated", "reduction_id": ""}
        )
    with pytest.raises(ValueError, match="not smaller"):
        evidence.ReductionRecord.model_validate(
            {**document, "next_smaller_offset_mm": -0.7, "reduction_id": ""}
        )


def test_the_reduction_record_checks_already_minimal(tmp_path):
    outcome = reduce_fixture(tmp_path)
    document = outcome.record.model_dump(mode="json")
    with pytest.raises(ValueError, match="already minimal"):
        evidence.ReductionRecord.model_validate(
            {**document, "already_minimal": True, "reduction_id": ""}
        )


def _writer_arguments(tmp_path: Path) -> dict[str, object]:
    spec = m.fixture_spec()
    scenario = verify.validate_scenario(45.0, -1.2)
    return {
        "spec": spec,
        "scenario_document": evidence.scenario_document_for(spec, scenario),
        "clearance": verify.evaluate(scenario, perfect_kernel),
        "command": "arena search",
    }


def test_the_writer_needs_exactly_one_provenance_source(tmp_path):
    arguments = _writer_arguments(tmp_path)
    with pytest.raises(evidence.EvidenceError, match="exactly one"):
        evidence.write_bundle(tmp_path / "neither", **arguments)  # type: ignore[arg-type]
    provenance = evidence.BundleProvenance(algorithm={}, budget={}, completion_reason="done")
    with pytest.raises(evidence.EvidenceError, match="exactly one"):
        evidence.write_bundle(
            tmp_path / "both",
            outcome=make_outcome(),
            provenance=provenance,
            **arguments,  # type: ignore[arg-type]
        )


def test_the_writer_refuses_unknown_extra_documents(tmp_path):
    arguments = _writer_arguments(tmp_path)
    with pytest.raises(evidence.EvidenceError, match="unknown bundle document"):
        evidence.write_bundle(
            tmp_path / "unknown",
            outcome=make_outcome(),
            extra_documents={"surprise.json": {}},
            **arguments,  # type: ignore[arg-type]
        )
    with pytest.raises(evidence.EvidenceError, match="pass the reduction"):
        evidence.write_bundle(
            tmp_path / "record",
            outcome=make_outcome(),
            extra_documents={evidence.REDUCTION_FILE: {}},
            **arguments,  # type: ignore[arg-type]
        )


# end of reduction tests


def test_cli_reduce_fails_closed_when_the_budget_stops(tmp_path, capsys):
    bundle = make_bundle(tmp_path)
    assert cli.main(["reduce", str(bundle), "--budget", "3"], measure=perfect_kernel) == 2
    assert "reduction failed" in capsys.readouterr().err
    assert not (bundle / evidence.REDUCTION_FILE).exists()


def test_the_grid_does_not_repeat_the_original_when_rounding_reaches_it():
    assert red.magnitudes(1.0, 0.49999999999999994) == (0.0, 0.5, 1.0)


# end of reduction tests


def test_a_bundle_whose_search_space_is_unsupported_fails_closed(tmp_path, monkeypatch):
    bundle = make_bundle(tmp_path)

    def refuse(spec):
        raise ValueError("two uncertainties")

    monkeypatch.setattr(red.search_mod.SearchSpace, "from_spec", lambda spec: refuse(spec))
    with pytest.raises(red.ReductionError, match="cannot be reduced"):
        red.reduce_bundle(bundle, perfect_kernel)


# end of reduction tests
