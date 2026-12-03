# SPDX-License-Identifier: EUPL-1.2
"""Offline replay: validate the bundle, re-measure, and report a mismatch (issue 9)."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest
from kernel_stubs import measurement, perfect_kernel

from tolerance_arena import cli, evidence, hashing, replay, verify
from tolerance_arena import ledger as lg
from tolerance_arena import models as m
from tolerance_arena import search as s

SRC = Path(__file__).resolve().parents[1] / "src"


def make_bundle(
    tmp_path: Path,
    *,
    clearance=None,
    budget: int = 6,
) -> Path:
    spec = m.fixture_spec()
    book = lg.SearchLedger.in_memory(budget)
    outcome = s.run_search(
        s.SearchBudget(max_evaluations=budget, seed=1, strategy="seeded"),
        s.SearchSpace(),
        book,
        perfect_kernel,
    )
    finding = outcome.findings[0]
    scenario_document = evidence.scenario_document_for(spec, finding.scenario)
    directory = tmp_path / "bundle"
    evidence.write_bundle(
        directory,
        spec=spec,
        scenario_document=scenario_document,
        clearance=clearance or finding.result,
        outcome=outcome,
        command="arena search --spec mechanism.yaml --budget 6 --seed 1",
    )
    return directory


def reseal_manifest(directory: Path, **changes: object) -> None:
    path = directory / evidence.MANIFEST_FILE
    document = json.loads(path.read_text(encoding="utf-8"))
    document.update(changes)
    manifest = evidence.Manifest.model_validate({**document, "seal": ""})
    path.write_bytes(hashing.canonical_bytes(manifest))


def no_kernel(scenario):
    raise AssertionError("the kernel ran before the bundle was validated")


# --- matching replay -------------------------------------------------------------------------


def test_replay_reproduces_verdict_and_distance(tmp_path):
    bundle = make_bundle(tmp_path)
    comparison = replay.replay_bundle(bundle, perfect_kernel)
    assert comparison.matched
    assert comparison.reason == "match"
    assert comparison.stored_verdict == "violated"
    assert comparison.replayed_verdict == "violated"
    assert comparison.stored_distance_mm == pytest.approx(0.8, abs=1e-12)
    assert comparison.replayed_distance_mm == pytest.approx(0.8, abs=1e-12)
    assert comparison.distance_difference_mm == pytest.approx(0.0, abs=1e-12)
    assert comparison.tolerance_mm == 1e-5


def test_cli_replay_prints_the_comparison_and_exits_one_for_a_confirmed_violation(tmp_path, capsys):
    bundle = make_bundle(tmp_path)
    assert cli.main(["replay", str(bundle)], measure=perfect_kernel) == 1
    out = capsys.readouterr().out
    for text in (
        "replay: match",
        "stored_verdict: violated",
        "replayed_verdict: violated",
        "verdict_match: true",
        "numerical_match: true",
        "stored_distance_mm: 0.799999999999998",
        "replayed_distance_mm: 0.799999999999998",
        "distance_tolerance_mm: 1e-05",
        "checked_pair: pin, obstacle",
    ):
        assert text in out, text
    assert "nothing else was checked" in out.lower()


def test_cli_replay_json_carries_both_results(tmp_path, capsys):
    bundle = make_bundle(tmp_path)
    assert cli.main(["replay", str(bundle), "--json"], measure=perfect_kernel) == 1
    document = json.loads(capsys.readouterr().out)
    assert document["matched"] is True
    assert document["stored_verdict"] == "violated"
    assert document["replayed_verdict"] == "violated"
    assert document["distance_difference_mm"] == 0.0


def test_replay_of_a_satisfied_result_exits_zero(tmp_path, capsys, monkeypatch):
    from dataclasses import replace

    bundle = make_bundle(tmp_path)
    real = replay.replay_bundle(bundle, perfect_kernel)
    satisfied = replace(
        real,
        stored_verdict="satisfied",
        replayed_verdict="satisfied",
        stored_distance_mm=2.0,
        replayed_distance_mm=2.0,
        distance_difference_mm=0.0,
        verdict_match=True,
        numerical_match=True,
    )
    monkeypatch.setattr(replay, "replay_bundle", lambda *args, **kwargs: satisfied)
    assert cli.main(["replay", str(bundle)], measure=perfect_kernel) == 0
    assert "replay: match" in capsys.readouterr().out


# --- mismatches ------------------------------------------------------------------------------


def test_replay_reports_a_numerical_mismatch_with_the_same_verdict(tmp_path):
    spec = m.fixture_spec()
    scenario = verify.validate_scenario(45.0, -1.2)
    stored = verify.evaluate(scenario, lambda s: measurement(0.800009))
    book = lg.SearchLedger.in_memory(6)
    outcome = s.run_search(
        s.SearchBudget(max_evaluations=6, seed=1), s.SearchSpace(), book, perfect_kernel
    )
    directory = tmp_path / "bundle"
    evidence.write_bundle(
        directory,
        spec=spec,
        scenario_document=evidence.scenario_document_for(spec, scenario),
        clearance=stored,
        outcome=outcome,
        command="arena search",
    )
    comparison = replay.replay_bundle(directory, lambda s: measurement(0.799991))
    assert comparison.verdict_match
    assert not comparison.numerical_match
    assert comparison.reason == "numerical mismatch"
    assert comparison.distance_difference_mm == pytest.approx(1.8e-5, abs=1e-12)


def test_replay_reports_a_verdict_mismatch(tmp_path, capsys):
    bundle = make_bundle(tmp_path)
    comparison = replay.replay_bundle(bundle, lambda s: measurement(2.0))
    assert not comparison.verdict_match
    assert comparison.replayed_verdict == "indeterminate"
    assert comparison.reason in {"verdict mismatch", "verdict and numerical mismatch"}
    assert cli.main(["replay", str(bundle)], measure=lambda s: measurement(2.0)) == 2
    out = capsys.readouterr().out
    assert "replay: mismatch" in out
    assert "verdict_match: false" in out


def test_cli_replay_reports_a_numerical_mismatch_and_exits_two(tmp_path, capsys):
    spec = m.fixture_spec()
    scenario = verify.validate_scenario(45.0, -1.2)
    stored = verify.evaluate(scenario, lambda s: measurement(0.800009))
    book = lg.SearchLedger.in_memory(6)
    outcome = s.run_search(
        s.SearchBudget(max_evaluations=6, seed=1), s.SearchSpace(), book, perfect_kernel
    )
    directory = tmp_path / "bundle"
    evidence.write_bundle(
        directory,
        spec=spec,
        scenario_document=evidence.scenario_document_for(spec, scenario),
        clearance=stored,
        outcome=outcome,
        command="arena search",
    )
    assert cli.main(["replay", str(directory)], measure=lambda s: measurement(0.799991)) == 2
    out = capsys.readouterr().out
    assert "numerical_match: false" in out
    assert "verdict_match: true" in out


# --- tamper and stale rejection --------------------------------------------------------------


@pytest.mark.parametrize(
    "name",
    [
        evidence.SPECIFICATION_FILE,
        evidence.DESIGN_FILE,
        evidence.SCENARIO_FILE,
        evidence.RESULT_FILE,
        evidence.COUNTEREXAMPLE_FILE,
        evidence.EVENTS_FILE,
        evidence.REPORT_FILE,
    ],
)
def test_any_changed_evidence_file_is_rejected_before_a_query(tmp_path, name):
    bundle = make_bundle(tmp_path)
    target = bundle / name
    target.write_bytes(target.read_bytes() + b"\n")
    with pytest.raises(replay.ReplayError, match="hash"):
        replay.replay_bundle(bundle, no_kernel)


def test_a_changed_manifest_is_rejected_by_its_seal(tmp_path):
    bundle = make_bundle(tmp_path)
    path = bundle / evidence.MANIFEST_FILE
    document = json.loads(path.read_text(encoding="utf-8"))
    document["budget"]["max_evaluations"] = 999
    path.write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(replay.ReplayError, match="seal"):
        replay.replay_bundle(bundle, no_kernel)


def test_a_resealed_manifest_with_a_stale_file_hash_is_rejected(tmp_path):
    bundle = make_bundle(tmp_path)
    (bundle / evidence.SCENARIO_FILE).write_bytes(b'{"joint_positions_deg": {}}')
    reseal_manifest(bundle)
    with pytest.raises(replay.ReplayError, match="hash"):
        replay.replay_bundle(bundle, no_kernel)


def test_a_resealed_counterexample_with_a_stale_replay_policy_is_rejected(tmp_path):
    bundle = make_bundle(tmp_path)
    path = bundle / evidence.COUNTEREXAMPLE_FILE
    document = json.loads(path.read_text(encoding="utf-8"))
    document["replay"]["distance_tolerance_mm"] = 0.5
    counterexample = evidence.Counterexample.model_validate({**document, "counterexample_id": ""})
    path.write_bytes(hashing.canonical_bytes(counterexample))
    manifest_path = bundle / evidence.MANIFEST_FILE
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["files"][evidence.COUNTEREXAMPLE_FILE] = hashlib.sha256(path.read_bytes()).hexdigest()
    manifest["counterexample_id"] = counterexample.counterexample_id
    reseal_manifest(bundle, **manifest)
    with pytest.raises(replay.ReplayError, match="stale replay policy"):
        replay.replay_bundle(bundle, no_kernel)


def test_a_resealed_result_with_a_new_id_is_rejected_by_the_references(tmp_path):
    bundle = make_bundle(tmp_path)
    path = bundle / evidence.RESULT_FILE
    document = json.loads(path.read_text(encoding="utf-8"))
    document["verifier"][0]["version"] = "tampered"
    result = m.VerificationResult.model_validate({**document, "result_id": ""})
    path.write_bytes(hashing.canonical_bytes(result))
    manifest_path = bundle / evidence.MANIFEST_FILE
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["files"][evidence.RESULT_FILE] = hashlib.sha256(path.read_bytes()).hexdigest()
    reseal_manifest(bundle, **manifest)
    with pytest.raises(replay.ReplayError, match="counterexample result id"):
        replay.replay_bundle(bundle, no_kernel)


def test_a_scenario_outside_the_declared_bounds_is_rejected(tmp_path):
    bundle = make_bundle(tmp_path)
    path = bundle / evidence.SCENARIO_FILE
    document = json.loads(path.read_text(encoding="utf-8"))
    document["deviations_mm"]["placement_error"] = -9.0
    path.write_bytes(hashing.canonical_bytes(document))
    manifest_path = bundle / evidence.MANIFEST_FILE
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["files"][evidence.SCENARIO_FILE] = hashlib.sha256(path.read_bytes()).hexdigest()
    reseal_manifest(bundle, **manifest)
    with pytest.raises(replay.ReplayError):
        replay.replay_bundle(bundle, no_kernel)


def test_a_missing_bundle_file_is_rejected(tmp_path):
    bundle = make_bundle(tmp_path)
    (bundle / evidence.RESULT_FILE).unlink()
    with pytest.raises(replay.ReplayError, match="missing"):
        replay.replay_bundle(bundle, no_kernel)


def test_a_missing_bundle_directory_is_rejected(tmp_path):
    with pytest.raises(replay.ReplayError, match="not a bundle"):
        replay.replay_bundle(tmp_path / "absent", no_kernel)


# --- offline ---------------------------------------------------------------------------------


def test_replay_imports_no_agent_runtime_and_opens_no_socket():
    code = (
        "import socket, sys; "
        "socket.socket.connect = lambda *a, **k: (_ for _ in ()).throw(AssertionError('network')); "
        "import tolerance_arena.replay; "
        "assert 'strands' not in sys.modules; "
        "assert 'openai' not in sys.modules; "
        "assert 'httpx2' not in sys.modules; "
        "print('offline')"
    )
    done = subprocess.run(
        [sys.executable, "-c", code],
        cwd=SRC.parent,
        env={"PYTHONPATH": str(SRC), "PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "offline"


def test_a_manifest_must_list_every_evidence_file(tmp_path):
    bundle = make_bundle(tmp_path)
    manifest_path = bundle / evidence.MANIFEST_FILE
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    del manifest["files"][evidence.EVENTS_FILE]
    reseal_manifest(bundle, **manifest)
    with pytest.raises(replay.ReplayError, match="exactly"):
        replay.replay_bundle(bundle, no_kernel)


def test_a_resealed_manifest_with_wrong_references_is_rejected(tmp_path):
    bundle = make_bundle(tmp_path)
    manifest_path = bundle / evidence.MANIFEST_FILE
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["result_id"] = "0" * 64
    reseal_manifest(bundle, **manifest)
    with pytest.raises(replay.ReplayError, match="references"):
        replay.replay_bundle(bundle, no_kernel)


def test_a_resealed_bundle_with_a_different_problem_is_rejected(tmp_path):
    bundle = make_bundle(tmp_path)
    spec_path = bundle / evidence.SPECIFICATION_FILE
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    spec["requirements"][0]["minimum_mm"] = 2.0
    spec_path.write_bytes(hashing.canonical_bytes(spec))
    manifest_path = bundle / evidence.MANIFEST_FILE
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["files"][evidence.SPECIFICATION_FILE] = hashlib.sha256(
        spec_path.read_bytes()
    ).hexdigest()
    reseal_manifest(bundle, **manifest)
    with pytest.raises(replay.ReplayError, match="policy hash"):
        replay.replay_bundle(bundle, no_kernel)


def test_a_resealed_manifest_does_not_hide_a_bad_counterexample_seal(tmp_path):
    bundle = make_bundle(tmp_path)
    path = bundle / evidence.COUNTEREXAMPLE_FILE
    document = json.loads(path.read_text(encoding="utf-8"))
    document["replay"]["expected_distance_mm"] = 0.9
    path.write_bytes(hashing.canonical_bytes(document))
    manifest_path = bundle / evidence.MANIFEST_FILE
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["files"][evidence.COUNTEREXAMPLE_FILE] = hashlib.sha256(path.read_bytes()).hexdigest()
    reseal_manifest(bundle, **manifest)
    with pytest.raises(replay.ReplayError, match="counterexample_id"):
        replay.replay_bundle(bundle, no_kernel)


def test_a_resealed_counterexample_with_a_stale_policy_hash_is_rejected(tmp_path):
    bundle = make_bundle(tmp_path)
    path = bundle / evidence.COUNTEREXAMPLE_FILE
    document = json.loads(path.read_text(encoding="utf-8"))
    document["policy_hash"] = "0" * 64
    counterexample = evidence.Counterexample.model_validate({**document, "counterexample_id": ""})
    path.write_bytes(hashing.canonical_bytes(counterexample))
    manifest_path = bundle / evidence.MANIFEST_FILE
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["files"][evidence.COUNTEREXAMPLE_FILE] = hashlib.sha256(path.read_bytes()).hexdigest()
    manifest["counterexample_id"] = counterexample.counterexample_id
    reseal_manifest(bundle, **manifest)
    with pytest.raises(replay.ReplayError, match="counterexample policy hash"):
        replay.replay_bundle(bundle, no_kernel)


def test_a_replay_policy_that_moves_the_requirement_is_rejected(tmp_path):
    spec_document = m.fixture_document()
    spec_document["requirements"][0]["minimum_mm"] = 2.0
    spec = m.parse_spec_document(spec_document)
    scenario_document = m.fixture_scenario_document()
    clearance = verify.evaluate(
        verify.validate_scenario(45.0, -1.2),
        perfect_kernel,
        verify.Settings(minimum_clearance_mm=2.0),
    )
    book = lg.SearchLedger.in_memory(6)
    outcome = s.run_search(
        s.SearchBudget(max_evaluations=6, seed=1), s.SearchSpace(), book, perfect_kernel
    )
    directory = tmp_path / "bundle"
    evidence.write_bundle(
        directory,
        spec=spec,
        scenario_document=scenario_document,
        clearance=clearance,
        outcome=outcome,
        command="arena search",
    )
    path = directory / evidence.COUNTEREXAMPLE_FILE
    document = json.loads(path.read_text(encoding="utf-8"))
    document["replay"]["minimum_clearance_mm"] = 1.5
    counterexample = evidence.Counterexample.model_validate({**document, "counterexample_id": ""})
    path.write_bytes(hashing.canonical_bytes(counterexample))
    manifest_path = directory / evidence.MANIFEST_FILE
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["files"][evidence.COUNTEREXAMPLE_FILE] = hashlib.sha256(path.read_bytes()).hexdigest()
    manifest["counterexample_id"] = counterexample.counterexample_id
    reseal_manifest(directory, **manifest)
    with pytest.raises(replay.ReplayError, match="specification requirement changed"):
        replay.replay_bundle(directory, no_kernel)


# --- guard-level mutation coverage (issue 15) -------------------------------------------------


def reseal_counterexample(directory: Path, change) -> None:
    path = directory / evidence.COUNTEREXAMPLE_FILE
    document = json.loads(path.read_text(encoding="utf-8"))
    change(document)
    counterexample = evidence.Counterexample.model_validate({**document, "counterexample_id": ""})
    path.write_bytes(hashing.canonical_bytes(counterexample))
    manifest_path = directory / evidence.MANIFEST_FILE
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["files"][evidence.COUNTEREXAMPLE_FILE] = hashlib.sha256(path.read_bytes()).hexdigest()
    manifest["counterexample_id"] = counterexample.counterexample_id
    reseal_manifest(directory, **manifest)


def reseal_result(directory: Path, change) -> None:
    path = directory / evidence.RESULT_FILE
    document = json.loads(path.read_text(encoding="utf-8"))
    change(document)
    result = m.VerificationResult.model_validate({**document, "result_id": ""})
    path.write_bytes(hashing.canonical_bytes(result))
    manifest_path = directory / evidence.MANIFEST_FILE
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["files"][evidence.RESULT_FILE] = hashlib.sha256(path.read_bytes()).hexdigest()
    reseal_manifest(directory, **manifest)


def test_a_missing_or_malformed_manifest_is_rejected(tmp_path):
    bundle = make_bundle(tmp_path)
    manifest_path = bundle / evidence.MANIFEST_FILE
    manifest_path.unlink()
    with pytest.raises(replay.ReplayError, match="is missing from the bundle"):
        replay.replay_bundle(bundle, no_kernel)

    bundle = make_bundle(tmp_path / "second")
    (bundle / evidence.MANIFEST_FILE).write_text("[]", encoding="utf-8")
    with pytest.raises(replay.ReplayError, match="manifest.json"):
        replay.replay_bundle(bundle, no_kernel)


def test_result_design_scenario_and_constraint_count_are_bound_to_the_bundle(tmp_path):
    bundle = make_bundle(tmp_path / "design")
    reseal_result(bundle, lambda document: document.update({"design_hash": "0" * 64}))
    with pytest.raises(replay.ReplayError, match="result.json design hash"):
        replay.replay_bundle(bundle, no_kernel)

    bundle = make_bundle(tmp_path / "scenario")
    other = m.parse_scenario_document(
        m.fixture_spec(),
        {
            "joint_positions_deg": {"arm_hinge": 45.0},
            "deviations_mm": {"placement_error": 0.0},
        },
    )
    reseal_result(
        bundle, lambda document: document.update({"scenario": other.model_dump(mode="json")})
    )
    with pytest.raises(replay.ReplayError, match="result.json scenario"):
        replay.replay_bundle(bundle, no_kernel)

    bundle = make_bundle(tmp_path / "constraints")

    def add_constraint(document):
        extra = dict(document["constraints"][0])
        extra["requirement_id"] = "extra"
        document["constraints"].append(extra)

    reseal_result(bundle, add_constraint)
    with pytest.raises(replay.ReplayError, match="exactly one constraint"):
        replay.replay_bundle(bundle, no_kernel)


def test_verification_replay_refuses_a_result_with_two_constraints(tmp_path):
    bundle = make_bundle(tmp_path / "verification")
    result = replay.load_bundle(bundle).result
    document = result.model_dump(mode="json")
    extra = dict(document["constraints"][0])
    extra["requirement_id"] = "extra"
    document["constraints"].append(extra)
    multi = m.VerificationResult.model_validate({**document, "result_id": ""})
    with pytest.raises(replay.ReplayError, match="exactly one constraint"):
        replay.replay_verification_result(multi, no_kernel)


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("design_hash", "0" * 64, "counterexample design hash"),
        ("scenario_id", "scenario-other", "counterexample scenario id"),
        ("specification_sha256", "0" * 64, "counterexample specification hash"),
        ("scenario_sha256", "0" * 64, "counterexample scenario hash"),
    ],
)
def test_counterexample_cross_references_are_bound(tmp_path, field, value, message):
    bundle = make_bundle(tmp_path)
    reseal_counterexample(bundle, lambda document: document.update({field: value}))
    with pytest.raises(replay.ReplayError, match=message):
        replay.replay_bundle(bundle, no_kernel)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("policy_hash", "0" * 64),
        ("design_hash", "0" * 64),
        ("scenario_id", "scenario-other"),
        ("result_id", "0" * 64),
        ("counterexample_id", "cx-other"),
    ],
)
def test_every_manifest_reference_is_bound_to_the_bundle(tmp_path, field, value):
    bundle = make_bundle(tmp_path)
    manifest_path = bundle / evidence.MANIFEST_FILE
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest[field] = value
    reseal_manifest(bundle, **manifest)
    with pytest.raises(replay.ReplayError, match="references"):
        replay.replay_bundle(bundle, no_kernel)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("command", "arena verify"),
        ("fixture", "another_fixture"),
        ("template_id", "another-template"),
        ("template_version", "0.0"),
        ("policy_hash", "0" * 64),
        ("design_hash", "0" * 64),
        ("scenario_id", "scenario-other"),
        ("result_id", "0" * 64),
        ("minimum_clearance_mm", 2.0),
        ("oracle_tolerance_mm", 2e-5),
        ("ambiguity_band_mm", 2e-5),
        ("distance_tolerance_mm", 2e-5),
    ],
)
def test_every_replay_policy_field_is_checked_against_this_build(tmp_path, field, value):
    bundle = make_bundle(tmp_path)

    def change(document):
        document["replay"][field] = value

    reseal_counterexample(bundle, change)
    with pytest.raises(replay.ReplayError, match="stale replay policy"):
        replay.replay_bundle(bundle, no_kernel)


def test_expected_verdict_is_bound_to_the_result(tmp_path):
    bundle = make_bundle(tmp_path)
    reseal_counterexample(
        bundle, lambda document: document["replay"].update({"expected_verdict": "satisfied"})
    )
    with pytest.raises(replay.ReplayError, match="expected verdict"):
        replay.replay_bundle(bundle, no_kernel)


def test_expected_distance_is_bound_to_the_result(tmp_path):
    bundle = make_bundle(tmp_path)
    reseal_counterexample(
        bundle, lambda document: document["replay"].update({"expected_distance_mm": 0.9})
    )
    with pytest.raises(replay.ReplayError, match="expected distance"):
        replay.replay_bundle(bundle, no_kernel)


def test_replay_reason_and_matched_cover_each_mismatch_combination(tmp_path):
    from dataclasses import replace

    real = replay.replay_bundle(make_bundle(tmp_path), perfect_kernel)
    cases = [
        (True, True, True, "match"),
        (False, True, False, "verdict mismatch"),
        (True, False, False, "numerical mismatch"),
        (False, False, False, "verdict and numerical mismatch"),
    ]
    for verdict_match, numerical_match, matched, reason in cases:
        comparison = replace(
            real,
            verdict_match=verdict_match,
            numerical_match=numerical_match,
        )
        assert comparison.matched is matched
        assert comparison.reason == reason


def test_a_replayed_failed_query_has_no_numerical_match(tmp_path):
    from tolerance_arena.kernel_types import NativeQueryError

    def broken(scenario):
        raise NativeQueryError("worker_timeout", "injected")

    comparison = replay.replay_bundle(make_bundle(tmp_path), broken)
    assert comparison.replayed_distance_mm is None
    assert comparison.distance_difference_mm is None
    assert not comparison.numerical_match
    assert not comparison.matched
