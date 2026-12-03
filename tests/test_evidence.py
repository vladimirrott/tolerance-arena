# SPDX-License-Identifier: EUPL-1.2
"""The counterexample bundle: frozen problem, scenario, result, environment and replay policy."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from kernel_stubs import perfect_kernel

from tolerance_arena import evidence, verify
from tolerance_arena import ledger as lg
from tolerance_arena import models as m
from tolerance_arena import search as s


def make_outcome(budget: int = 6, seed: int = 1):
    book = lg.SearchLedger.in_memory(budget)
    outcome = s.run_search(
        s.SearchBudget(max_evaluations=budget, seed=seed, strategy="seeded"),
        s.SearchSpace(),
        book,
        perfect_kernel,
    )
    assert outcome.findings
    return outcome


def write_fixture_bundle(tmp_path: Path, *, budget: int = 6):
    spec = m.fixture_spec()
    outcome = make_outcome(budget=budget)
    finding = outcome.findings[0]
    scenario_document = evidence.scenario_document_for(spec, finding.scenario)
    directory = tmp_path / "bundle"
    written = evidence.write_bundle(
        directory,
        spec=spec,
        scenario_document=scenario_document,
        clearance=finding.result,
        outcome=outcome,
        command="arena search --spec mechanism.yaml --budget 6 --seed 1",
    )
    return directory, written, spec, outcome, finding


def test_the_bundle_holds_the_frozen_problem_scenario_result_environment_and_replay_policy(
    tmp_path,
):
    directory, written, spec, outcome, finding = write_fixture_bundle(tmp_path)
    expected = {
        "manifest.json",
        "specification.json",
        "design.json",
        "scenario.json",
        "result.json",
        "counterexample.json",
        "events.jsonl",
        "report.md",
    }
    assert {path.name for path in directory.iterdir()} == expected
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    counterexample = json.loads((directory / "counterexample.json").read_text(encoding="utf-8"))
    result = json.loads((directory / "result.json").read_text(encoding="utf-8"))
    assert manifest["environment"]["python"]
    assert manifest["algorithm"]["strategy"] == "seeded"
    assert manifest["algorithm"]["seed"] == 1
    assert manifest["budget"]["max_evaluations"] == 6
    assert manifest["budget"]["native_queries"] == outcome.native_queries
    assert manifest["completion_reason"] == outcome.stop_reason
    assert counterexample["policy_hash"] == spec.policy_hash()
    assert counterexample["design_hash"] == m.DesignRevision.from_spec(spec).geometry_hash
    assert counterexample["scenario_id"] == result["scenario"]["scenario_id"]
    assert counterexample["result_id"] == result["result_id"]
    assert counterexample["replay"]["expected_verdict"] == "violated"
    assert counterexample["replay"]["expected_distance_mm"] == pytest.approx(0.8, abs=1e-12)
    assert counterexample["replay"]["distance_tolerance_mm"] == 1e-5
    assert counterexample["replay"]["minimum_clearance_mm"] == 1.5
    assert counterexample["replay"]["oracle_tolerance_mm"] == 1e-5
    assert counterexample["replay"]["ambiguity_band_mm"] == 1e-5
    assert result["constraints"][0]["verdict"] == "violated"
    assert result["execution"] == "completed"
    assert written.counterexample.counterexample_id.startswith("cx-")


def test_manifest_hashes_match_every_evidence_file(tmp_path):
    directory, _, _, _, _ = write_fixture_bundle(tmp_path)
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    assert set(manifest["files"]) == {
        "specification.json",
        "design.json",
        "scenario.json",
        "result.json",
        "counterexample.json",
        "events.jsonl",
        "report.md",
    }
    for name, expected in manifest["files"].items():
        digest = hashlib.sha256((directory / name).read_bytes()).hexdigest()
        assert digest == expected, name


def test_the_report_is_rendered_from_the_bundle_values(tmp_path):
    directory, _, _, _, _ = write_fixture_bundle(tmp_path)
    text = (directory / "report.md").read_text(encoding="utf-8")
    assert "measured distance \\(mm\\): 0.799999999999998" in text
    assert "verdict: violated" in text
    assert "Nothing else was checked" in text


def test_events_record_the_search_start_and_finish(tmp_path):
    directory, _, _, _, _ = write_fixture_bundle(tmp_path)
    events = [
        json.loads(line)
        for line in (directory / "events.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    kinds = [event["event"] for event in events]
    assert kinds[0] == "search_started"
    assert kinds[-1] == "search_finished"
    assert "finding_confirmed" in kinds


def test_a_non_violated_result_is_refused_as_a_counterexample(tmp_path):
    spec = m.fixture_spec()
    outcome = make_outcome()
    scenario = verify.validate_scenario(45.0, 0.0)
    satisfied = verify.evaluate(scenario, perfect_kernel)
    with pytest.raises(evidence.EvidenceError, match="confirmed violation"):
        evidence.write_bundle(
            tmp_path / "refused",
            spec=spec,
            scenario_document=evidence.scenario_document_for(spec, scenario),
            clearance=satisfied,
            outcome=outcome,
            command="arena search",
        )
    assert not (tmp_path / "refused").exists()


def test_a_bundle_does_not_overwrite_existing_evidence(tmp_path):
    directory, _, spec, outcome, finding = write_fixture_bundle(tmp_path)
    with pytest.raises(evidence.EvidenceError, match="exists"):
        evidence.write_bundle(
            directory,
            spec=spec,
            scenario_document=evidence.scenario_document_for(spec, finding.scenario),
            clearance=finding.result,
            outcome=outcome,
            command="arena search",
        )


def test_typed_verification_refuses_a_different_scenario(tmp_path):
    spec = m.fixture_spec()
    outcome = make_outcome()
    finding = outcome.findings[0]
    other = m.parse_scenario_document(
        spec,
        {"joint_positions_deg": {"arm_hinge": 45.0}, "deviations_mm": {"placement_error": 0.0}},
    )
    with pytest.raises(evidence.EvidenceError, match="different scenarios"):
        evidence.typed_verification(spec, other, finding.result)


@pytest.mark.parametrize("name", ["result.json", "events.jsonl", "report.md", "reduction.json"])
@pytest.mark.parametrize("replace", [False, True])
def test_a_bundle_refuses_a_symlinked_bundle_file(tmp_path, name, replace):
    spec = m.fixture_spec()
    outcome = make_outcome()
    finding = outcome.findings[0]
    victim = tmp_path / "victim.txt"
    victim.write_text("keep me", encoding="utf-8")
    directory = tmp_path / "bundle"
    directory.mkdir()
    (directory / name).symlink_to(victim)
    with pytest.raises(evidence.EvidenceError, match="symbolic link"):
        evidence.write_bundle(
            directory,
            spec=spec,
            scenario_document=evidence.scenario_document_for(spec, finding.scenario),
            clearance=finding.result,
            outcome=outcome,
            command="arena search",
            replace=replace,
        )
    assert victim.read_text(encoding="utf-8") == "keep me"


def test_a_bundle_refuses_a_dangling_symlink_too(tmp_path):
    spec = m.fixture_spec()
    outcome = make_outcome()
    finding = outcome.findings[0]
    target = tmp_path / "not-yet.txt"
    directory = tmp_path / "bundle"
    directory.mkdir()
    (directory / "result.json").symlink_to(target)
    with pytest.raises(evidence.EvidenceError, match="symbolic link"):
        evidence.write_bundle(
            directory,
            spec=spec,
            scenario_document=evidence.scenario_document_for(spec, finding.scenario),
            clearance=finding.result,
            outcome=outcome,
            command="arena search",
        )
    assert not target.exists()


# --- guard-level mutation coverage (issue 15) -------------------------------------------------


def test_scenario_document_requires_one_joint_and_one_uncertainty():
    document = m.fixture_document()
    second = dict(document["uncertainties"][0])
    second["id"] = "second"
    document["uncertainties"].append(second)
    spec = m.parse_spec_document(document)
    scenario = verify.validate_scenario(45.0, -1.2)
    with pytest.raises(evidence.EvidenceError, match="one joint and one uncertainty"):
        evidence.scenario_document_for(spec, scenario)


def test_typed_verification_marks_failed_kernel_queries():
    from tolerance_arena.kernel_types import NativeQueryError

    def broken(scenario):
        raise NativeQueryError("worker_timeout", "injected")

    spec = m.fixture_spec()
    scenario = verify.validate_scenario(45.0, -1.2)
    typed_scenario = m.parse_scenario_document(spec, m.fixture_scenario_document())
    failed = verify.evaluate(scenario, broken)
    result = evidence.typed_verification(spec, typed_scenario, failed)
    assert result.execution == "failed"
    assert result.query.kernel_status == "kernel_query_failed"
    assert result.query.native_error == "worker_timeout"


def test_typed_verification_distinguishes_fixture_failures():
    from tolerance_arena.kernel_types import NativeQueryError

    def broken(scenario):
        raise NativeQueryError("fixture_invalid", "injected")

    spec = m.fixture_spec()
    typed_scenario = m.parse_scenario_document(spec, m.fixture_scenario_document())
    failed = verify.evaluate(verify.validate_scenario(45.0, -1.2), broken)
    fixture_failed = failed.model_copy(
        update={
            "native_error": "fixture_check_failed",
            "reason_codes": ("fixture_check_failed",),
        }
    )
    result = evidence.typed_verification(spec, typed_scenario, fixture_failed)
    assert result.execution == "failed"
    assert result.query.kernel_status == "fixture_check_failed"


def test_a_bundle_path_that_is_a_file_is_refused(tmp_path):
    spec = m.fixture_spec()
    outcome = make_outcome()
    finding = outcome.findings[0]
    target = tmp_path / "bundle"
    target.write_text("not a directory", encoding="utf-8")
    with pytest.raises(evidence.EvidenceError, match="not a directory"):
        evidence.write_bundle(
            target,
            spec=spec,
            scenario_document=evidence.scenario_document_for(spec, finding.scenario),
            clearance=finding.result,
            outcome=outcome,
            command="arena search",
        )


def test_write_bundle_rechecks_the_typed_verdict(tmp_path, monkeypatch):
    spec = m.fixture_spec()
    outcome = make_outcome()
    finding = outcome.findings[0]
    satisfied = verify.evaluate(verify.validate_scenario(45.0, 0.0), perfect_kernel)
    satisfied_typed = evidence.typed_verification(
        spec,
        m.parse_scenario_document(
            spec,
            {
                "joint_positions_deg": {"arm_hinge": 45.0},
                "deviations_mm": {"placement_error": 0.0},
            },
        ),
        satisfied,
    )
    monkeypatch.setattr(evidence, "typed_verification", lambda *args, **kwargs: satisfied_typed)
    with pytest.raises(evidence.EvidenceError, match="confirmed violation"):
        evidence.write_bundle(
            tmp_path / "bundle",
            spec=spec,
            scenario_document=evidence.scenario_document_for(spec, finding.scenario),
            clearance=finding.result,
            outcome=outcome,
            command="arena search",
        )


@pytest.mark.parametrize("content", [None, b"{", b"\xff", b"[]"])
def test_load_json_fails_closed_for_missing_malformed_and_non_object_files(tmp_path, content):
    path = tmp_path / "document.json"
    if content is not None:
        path.write_bytes(content)
    with pytest.raises(evidence.EvidenceError):
        evidence.load_json(path)
