# SPDX-License-Identifier: EUPL-1.2
"""Offline replay of an assembly bundle: match, mismatch and refusal before measurement (AP-08)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from assembly_world import FakeReader, named_solids
from pipeline_helpers import (
    GapMeasure,
    make_assembly,
    measurement,
    sidecar_gap,
    write_sidecar_bundle,
)

from tolerance_arena import ledger as lg
from tolerance_arena import search
from tolerance_arena.assembly import bundle, families, pipeline, replay


class Counting:
    """A measurer factory that records whether it was asked for, and what it measured."""

    def __init__(self, gap) -> None:
        self.gap = gap
        self.made = 0
        self.measure: GapMeasure | None = None

    def __call__(self, handle: pipeline.Handle):
        self.made += 1
        measure = GapMeasure(self.gap, repeat=self.gap)
        measure.context = handle.context  # type: ignore[attr-defined]
        measure.close = lambda: None  # type: ignore[attr-defined]
        self.measure = measure
        return measure


def run_replay(path: Path, factory: Counting, **kwargs: object) -> replay.ReplayComparison:
    return replay.replay_bundle(
        path, reader=FakeReader(named_solids()), measurer_factory=factory, **kwargs
    )


def test_an_unchanged_bundle_replays_to_the_same_verdict_and_distance(tmp_path: Path) -> None:
    _, _, _, written = write_sidecar_bundle(tmp_path)
    factory = Counting(sidecar_gap)
    comparison = run_replay(written.directory, factory)
    assert comparison.matched and comparison.reason == "match"
    assert (comparison.stored_verdict, comparison.replayed_verdict) == ("violated", "violated")
    assert comparison.stored_distance_mm == 1.0 == comparison.replayed_distance_mm
    assert comparison.distance_difference_mm == 0.0 and comparison.tolerance_mm == 1e-5
    assert factory.made == 1 and factory.measure is not None and len(factory.measure.calls) == 1


def test_the_comparison_document_holds_the_stored_and_replayed_values_and_the_scope(
    tmp_path: Path,
) -> None:
    _, _, _, written = write_sidecar_bundle(tmp_path)
    document = replay.comparison_document(run_replay(written.directory, Counting(sidecar_gap)))
    assert document["replay"] == "match" and document["matched"] is True
    assert document["checked_pair"] == ["pin", "block"]
    assert document["stored_distance_mm"] == document["replayed_distance_mm"] == 1.0
    assert "pin/block only" in str(document["scope"]) and "Nothing else" in str(document["scope"])
    json.dumps(document, allow_nan=False)


def test_a_different_verdict_and_a_different_distance_are_mismatches_never_replaced(
    tmp_path: Path,
) -> None:
    _, _, _, written = write_sidecar_bundle(tmp_path)
    fine = run_replay(written.directory, Counting(lambda q, d: 4.0))
    assert not fine.matched and fine.reason == "verdict and numerical mismatch"
    assert fine.stored_verdict == "violated" and fine.replayed_verdict == "satisfied"
    assert fine.stored_distance_mm == 1.0 and fine.replayed_distance_mm == 4.0
    drift = run_replay(written.directory, Counting(lambda q, d: 1.00002))
    assert drift.reason == "numerical mismatch" and drift.verdict_match
    near = run_replay(written.directory, Counting(lambda q, d: 1.000005))
    assert near.matched


def flip(path: Path, index: int = 0) -> None:
    data = bytearray(path.read_bytes())
    data[index % len(data)] ^= 0x01
    path.write_bytes(bytes(data))


def test_a_changed_step_file_refuses_the_replay_with_the_reason_before_any_measurement(
    tmp_path: Path,
) -> None:
    sidecar_path, _, _, written = write_sidecar_bundle(tmp_path)
    flip(sidecar_path.parent / "pin.step")
    factory = Counting(sidecar_gap)
    with pytest.raises(replay.ReplayError, match=r"STEP file pin\.step of part pin changed"):
        run_replay(written.directory, factory)
    assert factory.made == 0


def test_a_changed_sidecar_refuses_the_replay_with_the_reason_before_any_measurement(
    tmp_path: Path,
) -> None:
    sidecar_path, _, _, written = write_sidecar_bundle(tmp_path)
    flip(sidecar_path, 7)
    factory = Counting(sidecar_gap)
    with pytest.raises(replay.ReplayError, match=r"sidecar hinge\.assembly\.yaml changed"):
        run_replay(written.directory, factory)
    assert factory.made == 0


def test_a_missing_source_file_refuses_the_replay(tmp_path: Path) -> None:
    sidecar_path, _, _, written = write_sidecar_bundle(tmp_path)
    (sidecar_path.parent / "block.step").unlink()
    factory = Counting(sidecar_gap)
    with pytest.raises(replay.ReplayError, match=r"block\.step.*missing"):
        run_replay(written.directory, factory)
    assert factory.made == 0


def test_the_sidecar_can_be_given_again_from_another_place_and_is_still_checked(
    tmp_path: Path,
) -> None:
    sidecar_path, _, _, written = write_sidecar_bundle(tmp_path)
    moved = tmp_path / "moved"
    moved.mkdir()
    for item in sidecar_path.parent.iterdir():
        (moved / item.name).write_bytes(item.read_bytes())
    sidecar_path.unlink()
    assert run_replay(
        written.directory, Counting(sidecar_gap), sidecar_path=moved / "hinge.assembly.yaml"
    ).matched
    flip(moved / "block.step", 3)
    with pytest.raises(replay.ReplayError, match=r"block\.step"):
        run_replay(
            written.directory, Counting(sidecar_gap), sidecar_path=moved / "hinge.assembly.yaml"
        )


def test_a_changed_bundle_file_refuses_the_replay_before_any_measurement(tmp_path: Path) -> None:
    _, _, _, written = write_sidecar_bundle(tmp_path)
    flip(written.directory / "result.json", 9)
    factory = Counting(sidecar_gap)
    with pytest.raises(replay.ReplayError):
        run_replay(written.directory, factory)
    assert factory.made == 0


# --- a family bundle --------------------------------------------------------------------------


@pytest.fixture
def family_world(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(families, "build", lambda fid, params: make_assembly(assembly_id=fid))
    planted = families.planted("lever-stop")
    handle = pipeline.open_family("lever-stop", dict(planted.params))

    def analytic(scenario):
        value = float(handle.reference(scenario))  # type: ignore[misc]
        return measurement(value, overlap=value == 0.0)

    ledger = lg.SearchLedger.in_memory(30)
    outcome = pipeline.run_search(
        handle.context, handle.reference, analytic, search.SearchBudget(30, 1), ledger
    )
    assert outcome.findings, "the planted lever violation must be found"
    return handle, outcome, analytic


def test_a_family_bundle_replays_with_the_analytic_reference(
    tmp_path: Path, family_world, monkeypatch: pytest.MonkeyPatch
) -> None:
    handle, outcome, analytic = family_world
    written = bundle.write_bundle(
        tmp_path / "fam",
        handle=handle,
        result=outcome.findings[0].confirmation,
        outcome=outcome,
        command="arena assembly search",
    )
    stored = json.loads((written.directory / "provenance.json").read_text(encoding="utf-8"))
    assert stored["kind"] == "family" and stored["family"]["version"] == "1"

    class Factory:
        made = 0

        def __call__(self, h):
            Factory.made += 1

            class M:
                context = h.context

                def __call__(self, scenario):
                    return analytic(scenario)

                def close(self):
                    return None

            return M()

    assert replay.replay_bundle(written.directory, measurer_factory=Factory()).matched
    assert Factory.made == 1


def test_a_changed_family_version_refuses_the_replay_naming_both_versions(
    tmp_path: Path, family_world, monkeypatch: pytest.MonkeyPatch
) -> None:
    import dataclasses

    handle, outcome, _ = family_world
    written = bundle.write_bundle(
        tmp_path / "fam",
        handle=handle,
        result=outcome.findings[0].confirmation,
        outcome=outcome,
        command="x",
    )
    real = families.family("lever-stop")
    monkeypatch.setattr(families, "family", lambda fid: dataclasses.replace(real, version="2"))
    factory = Counting(sidecar_gap)
    with pytest.raises(replay.ReplayError, match="recorded 1, current 2"):
        replay.replay_bundle(written.directory, measurer_factory=factory)
    assert factory.made == 0


def test_an_assembly_that_no_longer_matches_the_stored_specification_is_refused(
    tmp_path: Path, family_world, monkeypatch: pytest.MonkeyPatch
) -> None:
    handle, outcome, _ = family_world
    written = bundle.write_bundle(
        tmp_path / "fam",
        handle=handle,
        result=outcome.findings[0].confirmation,
        outcome=outcome,
        command="x",
    )
    monkeypatch.setattr(
        families, "build", lambda fid, params: make_assembly(assembly_id=fid, q_range=(0.0, 120.0))
    )
    factory = Counting(sidecar_gap)
    with pytest.raises(replay.ReplayError, match="stored specification"):
        replay.replay_bundle(written.directory, measurer_factory=factory)
    assert factory.made == 0


def test_the_measurer_is_closed_even_when_the_comparison_ends_in_an_exception(
    tmp_path: Path,
) -> None:
    _, _, _, written = write_sidecar_bundle(tmp_path)
    closed: list[bool] = []

    def factory(handle):
        class Boom:
            context = handle.context

            def __call__(self, scenario):
                raise RuntimeError("unexpected")

            def close(self):
                closed.append(True)

        return Boom()

    with pytest.raises(RuntimeError):
        replay.replay_bundle(
            written.directory, reader=FakeReader(named_solids()), measurer_factory=factory
        )
    assert closed == [True]
