# SPDX-License-Identifier: EUPL-1.2
"""The assembly evidence bundle: files, seals, binding and tamper refusal (AP-07, AP-08.3)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from pipeline_helpers import (
    GapMeasure,
    make_context,
    measurement,
    sidecar_gap,
    write_sidecar_bundle,
)

from tolerance_arena import evidence
from tolerance_arena import replay as pin_replay
from tolerance_arena.assembly import bundle, results
from tolerance_arena.assembly import pipeline as pl

EXPECTED_FILES = {
    "specification.json",
    "scenario.json",
    "result.json",
    "provenance.json",
    "counterexample.json",
    "events.jsonl",
    "report.md",
}


def test_the_bundle_holds_the_seven_evidence_files_and_a_manifest_that_names_them(
    tmp_path: Path,
) -> None:
    _, handle, outcome, written = write_sidecar_bundle(tmp_path)
    root = written.directory
    assert {p.name for p in root.iterdir()} == EXPECTED_FILES | {"manifest.json"}
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["kind"] == "assembly"
    assert set(manifest["files"]) == EXPECTED_FILES
    for name, digest in manifest["files"].items():
        assert evidence.file_sha256(root / name) == digest
    assert manifest["command"] == "arena assembly search"
    assert manifest["algorithm"]["strategy"] == "seeded" and manifest["algorithm"]["seed"] == 1
    assert manifest["budget"]["max_evaluations"] == outcome.budget == 30
    assert manifest["budget"]["credits_spent"] == outcome.credits_spent
    assert manifest["policy_hash"] == manifest["files"]["specification.json"]
    assert manifest["design_hash"] == manifest["files"]["provenance.json"]
    assert (root / "events.jsonl").read_text(encoding="utf-8").count("\n") == len(outcome.events)


def test_the_counterexample_binds_every_evidence_file_hash(tmp_path: Path) -> None:
    _, _, _, written = write_sidecar_bundle(tmp_path)
    manifest, cx = written.manifest, written.counterexample
    assert set(cx.files) == EXPECTED_FILES - {"counterexample.json"}
    assert all(cx.files[name] == manifest.files[name] for name in cx.files)
    assert cx.counterexample_id.startswith("cx-")
    assert manifest.counterexample_id == cx.counterexample_id
    assert cx.replay.command == "arena assembly replay"
    assert (cx.replay.minimum_clearance_mm, cx.replay.distance_tolerance_mm) == (1.5, 1e-5)


def test_the_provenance_file_records_the_sidecar_and_every_step_hash(tmp_path: Path) -> None:
    sidecar_path, handle, _, written = write_sidecar_bundle(tmp_path)
    stored = json.loads((written.directory / "provenance.json").read_text(encoding="utf-8"))
    assert stored["kind"] == "sidecar" and stored["sidecar"]["path"] == str(sidecar_path)
    assert stored["sidecar"]["sha256"] == handle.provenance.sidecar.sha256  # type: ignore[union-attr]
    assert set(stored["step_files"]) == {"pin", "block"}


def test_a_bundle_of_a_result_that_is_not_a_confirmed_violation_is_refused(
    tmp_path: Path,
) -> None:
    _, handle, outcome, _ = write_sidecar_bundle(tmp_path)
    context = handle.context
    fine = results.evaluate(
        context, context.scenario(0.0, 0.0), GapMeasure(sidecar_gap, repeat=sidecar_gap)
    )

    def failing(scenario):
        raise results.NativeQueryError("worker_timeout", "x")

    failed = results.evaluate(context, context.scenario(45.0, -0.5), failing)
    for result in (fine, failed):
        with pytest.raises(bundle.BundleError, match="confirmed violation"):
            bundle.write_bundle(
                tmp_path / "refused", handle=handle, result=result, outcome=outcome, command="x"
            )
        assert not (tmp_path / "refused").exists()


def test_a_bundle_is_never_written_over_an_existing_one(tmp_path: Path) -> None:
    _, handle, outcome, written = write_sidecar_bundle(tmp_path)
    with pytest.raises(bundle.BundleError, match="already exists"):
        bundle.write_bundle(
            written.directory,
            handle=handle,
            result=outcome.findings[0].confirmation,
            outcome=outcome,
            command="x",
        )


def test_an_unchanged_bundle_loads_with_every_document(tmp_path: Path) -> None:
    _, handle, outcome, written = write_sidecar_bundle(tmp_path)
    loaded = bundle.load_bundle(written.directory)
    assert loaded.result.requirement_verdict == "violated"
    assert loaded.provenance == handle.provenance
    assert loaded.counterexample == written.counterexample
    assert (loaded.scenario["q"], loaded.scenario["delta_mm"]) == (
        outcome.findings[0].scenario.q,
        outcome.findings[0].scenario.delta_mm,
    )
    assert loaded.specification == handle.context.document()
    assert bundle.load_bundle(written.directory / "manifest.json").directory == written.directory


def flip(path: Path, index: int) -> None:
    data = bytearray(path.read_bytes())
    data[index % len(data)] ^= 0x01
    path.write_bytes(bytes(data))


def reseal_manifest(root: Path) -> None:
    """Recompute the manifest file hashes and its seal after a file changed."""
    document = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    document["files"] = {n: evidence.file_sha256(root / n) for n in document["files"]}
    files = document["files"]
    document["policy_hash"] = files["specification.json"]
    document["design_hash"] = files["provenance.json"]
    document["scenario_id"] = files["scenario.json"]
    document["result_id"] = files["result.json"]
    document["seal"] = ""
    manifest = bundle.AssemblyManifest.model_validate(document)
    (root / "manifest.json").write_bytes(bundle.canonical(manifest))


@settings(
    max_examples=40, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(st.sampled_from(sorted(EXPECTED_FILES | {"manifest.json"})), st.integers(0, 100_000))
def test_property_one_changed_byte_of_any_bundle_file_is_refused(
    tmp_path_factory: pytest.TempPathFactory, name: str, index: int
) -> None:
    _, _, _, written = write_sidecar_bundle(tmp_path_factory.mktemp("b"))
    flip(written.directory / name, index)
    with pytest.raises(bundle.BundleError):
        bundle.load_bundle(written.directory)


@pytest.mark.parametrize("name", sorted(EXPECTED_FILES - {"counterexample.json"}))
def test_a_changed_file_with_only_the_manifest_recomputed_is_still_refused(
    tmp_path: Path, name: str
) -> None:
    _, _, _, written = write_sidecar_bundle(tmp_path)
    flip(written.directory / name, 5)
    reseal_manifest(written.directory)
    with pytest.raises(bundle.BundleError):
        bundle.load_bundle(written.directory)


def test_a_missing_file_is_refused_with_its_name(tmp_path: Path) -> None:
    _, _, _, written = write_sidecar_bundle(tmp_path)
    (written.directory / "provenance.json").unlink()
    with pytest.raises(bundle.BundleError, match=r"provenance\.json is missing"):
        bundle.load_bundle(written.directory)
    with pytest.raises(bundle.BundleError, match="not a bundle"):
        bundle.load_bundle(tmp_path / "nowhere")


def edit_json(root: Path, name: str, change) -> None:
    document = json.loads((root / name).read_text(encoding="utf-8"))
    change(document)
    (root / name).write_bytes(bundle.canonical(document))


def test_a_result_that_names_another_reference_source_than_its_provenance_is_refused(
    tmp_path: Path,
) -> None:
    _, _, _, written = write_sidecar_bundle(tmp_path)
    root = written.directory
    edit_json(root, "result.json", lambda d: d.update(reference_source="analytic"))
    with pytest.raises(bundle.BundleError):
        bundle.load_bundle(root)


def test_a_consistently_resealed_forgery_loads_and_is_left_to_the_replay_comparison(
    tmp_path: Path,
) -> None:
    """Hashes cannot tell it from a genuine bundle (AP-08.3). Replay then re-measures."""
    from tolerance_arena.assembly import replay

    sidecar_path, handle, _, written = write_sidecar_bundle(tmp_path)
    root = written.directory

    def forge_result(document):
        document["minimum_distance_mm"] = 0.9
        document["reference_distance_mm"] = 0.9
        document["witness_points_mm"] = [[0.0, 0.0, 0.0], [0.9, 0.0, 0.0]]

    edit_json(root, "result.json", forge_result)
    from tolerance_arena.assembly import report

    def raw(name):
        return json.loads((root / name).read_text(encoding="utf-8"))

    documents = report.Documents(
        specification=raw("specification.json"),
        scenario=raw("scenario.json"),
        result=raw("result.json"),
        provenance=raw("provenance.json"),
    )
    (root / "report.md").write_text(report.render(documents, "markdown"), encoding="utf-8")
    stored = json.loads((root / "counterexample.json").read_text(encoding="utf-8"))
    stored["replay"]["expected_distance_mm"] = 0.9
    for name in ("result.json", "report.md"):
        stored["files"][name] = evidence.file_sha256(root / name)
    stored["counterexample_id"] = ""
    forged = bundle.AssemblyCounterexample.model_validate(stored)
    (root / "counterexample.json").write_bytes(bundle.canonical(forged))
    reseal_manifest(root)
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    manifest["counterexample_id"] = forged.counterexample_id
    manifest["seal"] = ""
    (root / "manifest.json").write_bytes(
        bundle.canonical(bundle.AssemblyManifest.model_validate(manifest))
    )
    assert bundle.load_bundle(root).result.minimum_distance_mm == 0.9
    from assembly_world import FakeReader, named_solids

    comparison = replay.replay_bundle(
        root, reader=FakeReader(named_solids()), measurer_factory=lambda h: _stub_measurer(h)
    )
    assert comparison.matched is False and comparison.reason == "numerical mismatch"


def _stub_measurer(handle: pl.Handle):
    measure = GapMeasure(sidecar_gap, repeat=sidecar_gap)
    measure.context = handle.context  # type: ignore[attr-defined]
    measure.close = lambda: None  # type: ignore[attr-defined]
    return measure


def test_the_pin_loader_refuses_an_assembly_bundle_and_the_assembly_loader_a_pin_bundle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace

    from test_pin_output_golden import oracle_measure

    from tolerance_arena import cli as arena_cli
    from tolerance_arena import search as search_mod

    _, _, _, written = write_sidecar_bundle(tmp_path)
    with pytest.raises(pin_replay.ReplayError):
        pin_replay.load_bundle(written.directory)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(search_mod, "time", SimpleNamespace(monotonic=lambda: 0.0))
    assert arena_cli.main(["fixture", "rotating-pin", "--output", "."]) == 0
    code = arena_cli.main(
        ["search", "--spec", "mechanism.yaml", "--budget", "12", "--seed", "1", "--output", "pin"],
        measure=oracle_measure,
    )
    assert code == 1 and (tmp_path / "pin" / "manifest.json").is_file()
    with pytest.raises(bundle.BundleError, match="not an assembly bundle"):
        bundle.load_bundle(tmp_path / "pin")


def test_the_unused_helpers_stay_importable() -> None:
    assert make_context().pair == ("arm", "post") and measurement(1.0).distance_mm == 1.0


# --- documents that are consistent with their hashes but not with each other -------------------


def reforge(root: Path, **edits) -> None:
    """Edit documents and reseal the report, the counterexample and the manifest consistently."""
    from tolerance_arena.assembly import report

    def raw(name):
        return json.loads((root / name).read_text(encoding="utf-8"))

    files = {
        "specification": "specification.json",
        "scenario": "scenario.json",
        "result": "result.json",
        "provenance": "provenance.json",
    }
    for key, change in edits.items():
        if key in files:
            edit_json(root, files[key], change)
    documents = report.Documents(**{key: raw(name) for key, name in files.items()})
    (root / "report.md").write_text(report.render(documents, "markdown"), encoding="utf-8")
    stored = raw("counterexample.json")
    if "policy" in edits:
        edits["policy"](stored["replay"])
    if "cx" in edits:
        edits["cx"](stored)
    for name in (
        "specification.json",
        "scenario.json",
        "result.json",
        "provenance.json",
        "events.jsonl",
        "report.md",
    ):
        stored["files"][name] = evidence.file_sha256(root / name)
    stored["counterexample_id"] = ""
    forged = bundle.AssemblyCounterexample.model_validate(stored)
    (root / "counterexample.json").write_bytes(bundle.canonical(forged))
    manifest = raw("manifest.json")
    manifest["counterexample_id"] = forged.counterexample_id
    manifest["seal"] = ""
    (root / "manifest.json").write_bytes(
        bundle.canonical(bundle.AssemblyManifest.model_validate(manifest))
    )
    reseal_manifest(root)


def test_the_reforge_helper_itself_leaves_a_genuine_bundle_loadable(tmp_path: Path) -> None:
    _, _, _, written = write_sidecar_bundle(tmp_path)
    reforge(written.directory)
    assert bundle.load_bundle(written.directory).result.requirement_verdict == "violated"


def satisfied_result(document: dict) -> None:
    document.update(
        minimum_distance_mm=4.0,
        reference_distance_mm=4.0,
        abs_difference_mm=0.0,
        relation="separated",
        requirement_verdict="satisfied",
        reason_codes=[],
        witness_points_mm=[[0.0, 0.0, 0.0], [4.0, 0.0, 0.0]],
    )


FORGERIES = {
    "the assembly id differs": (
        {"specification": lambda d: d.update(assembly_id="other")},
        "assembly id differs",
    ),
    "the pair differs": (
        {"specification": lambda d: d["requirement"].update(parts=["block", "pin"])},
        "does not belong to specification.json",
    ),
    "the minimum differs": (
        {"specification": lambda d: d["requirement"].update(minimum_mm=2.0)},
        "does not belong to specification.json",
    ),
    "the joint unit differs": (
        {"specification": lambda d: d["joint"].update(unit="mm")},
        "does not belong to specification.json",
    ),
    "the requirement id differs": (
        {"specification": lambda d: d["requirement"].update(id="other")},
        "does not belong to specification.json",
    ),
    "the stored q differs": (
        {"scenario": lambda d: d.update(q=44.0)},
        "scenario.json does not match",
    ),
    "the stored deviation differs": (
        {"scenario": lambda d: d.update(delta_mm=-0.4)},
        "scenario.json does not match",
    ),
    "the stored unit differs": (
        {"scenario": lambda d: d.update(joint_unit="mm")},
        "scenario.json does not match",
    ),
    "the counterexample pose differs": (
        {"cx": lambda d: d.update(scenario_q=44.0)},
        "scenario.json does not match",
    ),
    "the result is not a violation": (
        {
            "result": satisfied_result,
            "policy": lambda p: p.update(expected_verdict="satisfied", expected_distance_mm=4.0),
        },
        "confirmed violation",
    ),
    "the reference source contradicts the provenance": (
        {
            "result": lambda d: d.update(reference_source="analytic"),
            "policy": lambda p: p.update(reference_source="analytic"),
        },
        "a sidecar bundle uses remeasure",
    ),
    "the tolerance of the policy is stale": (
        {"policy": lambda p: p.update(distance_tolerance_mm=1e-3)},
        "stale replay policy: distance_tolerance_mm",
    ),
    "the oracle tolerance of the policy is stale": (
        {"policy": lambda p: p.update(oracle_tolerance_mm=1e-3)},
        "stale replay policy: oracle_tolerance_mm",
    ),
    "the band of the policy is stale": (
        {"policy": lambda p: p.update(ambiguity_band_mm=1e-3)},
        "stale replay policy: ambiguity_band_mm",
    ),
    "the policy command differs": (
        {"policy": lambda p: p.update(command="arena replay")},
        "stale replay policy: command",
    ),
    "the policy expects another distance": (
        {"policy": lambda p: p.update(expected_distance_mm=0.5)},
        "stale replay policy: expected_distance_mm",
    ),
    "the policy expects another minimum": (
        {"policy": lambda p: p.update(minimum_clearance_mm=2.0)},
        "stale replay policy: minimum_clearance_mm",
    ),
    "the policy names another source": (
        {"policy": lambda p: p.update(reference_source="analytic")},
        "stale replay policy: reference_source",
    ),
}


@pytest.mark.parametrize("name", sorted(FORGERIES))
def test_a_bundle_that_is_consistent_with_its_hashes_but_not_with_itself_is_refused(
    tmp_path: Path, name: str
) -> None:
    edits, message = FORGERIES[name]
    _, _, _, written = write_sidecar_bundle(tmp_path)
    reforge(written.directory, **edits)
    with pytest.raises(bundle.BundleError, match=message):
        bundle.load_bundle(written.directory)


def test_a_report_that_is_not_the_report_of_the_records_is_refused(tmp_path: Path) -> None:
    _, _, _, written = write_sidecar_bundle(tmp_path)
    root = written.directory
    (root / "report.md").write_text("# edited\n", encoding="utf-8")
    stored = json.loads((root / "counterexample.json").read_text(encoding="utf-8"))
    stored["files"]["report.md"] = evidence.file_sha256(root / "report.md")
    stored["counterexample_id"] = ""
    forged = bundle.AssemblyCounterexample.model_validate(stored)
    (root / "counterexample.json").write_bytes(bundle.canonical(forged))
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    manifest["counterexample_id"] = forged.counterexample_id
    manifest["seal"] = ""
    (root / "manifest.json").write_bytes(
        bundle.canonical(bundle.AssemblyManifest.model_validate(manifest))
    )
    reseal_manifest(root)
    with pytest.raises(bundle.BundleError, match="not the report of the stored records"):
        bundle.load_bundle(root)


@pytest.mark.parametrize("name", sorted(EXPECTED_FILES | {"manifest.json"}))
def test_a_changed_byte_in_each_bundle_file_is_refused(tmp_path: Path, name: str) -> None:
    _, _, _, written = write_sidecar_bundle(tmp_path)
    flip(written.directory / name, 11)
    with pytest.raises(bundle.BundleError):
        bundle.load_bundle(written.directory)


def test_manifest_references_that_do_not_name_the_bundle_documents_are_refused(
    tmp_path: Path,
) -> None:
    for field in ("policy_hash", "design_hash", "scenario_id", "result_id", "counterexample_id"):
        _, _, _, written = write_sidecar_bundle(tmp_path, name=f"b-{field}")
        root = written.directory
        manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
        manifest[field] = "0" * 64
        manifest["seal"] = ""
        (root / "manifest.json").write_bytes(
            bundle.canonical(bundle.AssemblyManifest.model_validate(manifest))
        )
        with pytest.raises(bundle.BundleError, match="references do not match"):
            bundle.load_bundle(root)


def test_a_manifest_that_lists_other_files_is_refused(tmp_path: Path) -> None:
    _, _, _, written = write_sidecar_bundle(tmp_path)
    root = written.directory
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    manifest["files"]["extra.json"] = "0" * 64
    manifest["seal"] = ""
    (root / "manifest.json").write_bytes(
        bundle.canonical(bundle.AssemblyManifest.model_validate(manifest))
    )
    with pytest.raises(bundle.BundleError, match="exactly the evidence files"):
        bundle.load_bundle(root)
