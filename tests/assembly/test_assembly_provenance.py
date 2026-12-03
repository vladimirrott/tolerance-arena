# SPDX-License-Identifier: EUPL-1.2
"""Provenance of a sidecar or a family, the source adapter and the measurer (AP-07, AP-08)."""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest
from assembly_world import FakeReader, named_solids, write_world
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from pipeline_helpers import make_assembly

from tolerance_arena.assembly import families, pipeline, provenance
from tolerance_arena.assembly import measure as measure_mod
from tolerance_arena.assembly.context import AssemblyContext
from tolerance_arena.kernel_types import NativeQueryError


def opened(tmp_path: Path) -> tuple[Path, pipeline.Handle]:
    path = write_world(tmp_path / "world")
    return path, pipeline.open_sidecar(path, FakeReader(named_solids()))


def test_a_sidecar_handle_records_the_hash_of_the_sidecar_and_of_every_step_file(
    tmp_path: Path,
) -> None:
    path, handle = opened(tmp_path)
    prov = handle.provenance
    assert prov.kind == "sidecar" and prov.family is None
    assert prov.assembly_id == "hinge.assembly" == handle.assembly.id
    assert prov.sidecar is not None and prov.sidecar.path == str(path)
    import hashlib

    assert prov.sidecar.sha256 == hashlib.sha256(path.read_bytes()).hexdigest()
    assert prov.step_files is not None and sorted(prov.step_files) == ["block", "pin"]
    assert prov.step_files["pin"].file == "pin.step"
    assert prov.step_files["pin"].sha256 == hashlib.sha256(b"pin step bytes").hexdigest()
    assert handle.reference is None and handle.context.pair == ("pin", "block")


def test_an_unchanged_sidecar_world_passes_the_recheck(tmp_path: Path) -> None:
    path, handle = opened(tmp_path)
    provenance.recheck(handle.provenance)
    provenance.recheck(handle.provenance, sidecar_path=path)


def flip(path: Path, index: int) -> None:
    data = bytearray(path.read_bytes())
    data[index % len(data)] ^= 0x01
    path.write_bytes(bytes(data))


def test_a_changed_step_file_is_refused_naming_the_file_the_part_and_both_hashes(
    tmp_path: Path,
) -> None:
    path, handle = opened(tmp_path)
    flip(path.parent / "pin.step", 0)
    with pytest.raises(provenance.ProvenanceError) as caught:
        provenance.recheck(handle.provenance)
    text = str(caught.value)
    assert "pin.step" in text and "part pin" in text and "changed" in text
    assert handle.provenance.step_files["pin"].sha256 in text  # type: ignore[index]
    assert "current" in text


def test_a_changed_sidecar_is_refused_naming_the_sidecar(tmp_path: Path) -> None:
    path, handle = opened(tmp_path)
    flip(path, 3)
    with pytest.raises(provenance.ProvenanceError, match=r"sidecar hinge\.assembly\.yaml changed"):
        provenance.recheck(handle.provenance)


def test_a_missing_step_file_or_sidecar_is_refused_not_replaced(tmp_path: Path) -> None:
    path, handle = opened(tmp_path)
    (path.parent / "block.step").unlink()
    with pytest.raises(provenance.ProvenanceError, match=r"block\.step.*missing"):
        provenance.recheck(handle.provenance)
    path.unlink()
    with pytest.raises(provenance.ProvenanceError, match=r"sidecar .*missing"):
        provenance.recheck(handle.provenance)


def test_the_sidecar_can_be_found_elsewhere_but_its_files_must_still_match(
    tmp_path: Path,
) -> None:
    path, handle = opened(tmp_path)
    moved = tmp_path / "moved"
    moved.mkdir()
    for item in path.parent.iterdir():
        (moved / item.name).write_bytes(item.read_bytes())
    provenance.recheck(handle.provenance, sidecar_path=moved / path.name)
    flip(moved / "block.step", 2)
    with pytest.raises(provenance.ProvenanceError, match=r"block\.step"):
        provenance.recheck(handle.provenance, sidecar_path=moved / path.name)


@settings(
    max_examples=40, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(st.sampled_from(["hinge.assembly.yaml", "pin.step", "block.step"]), st.integers(0, 10_000))
def test_property_one_changed_byte_of_any_source_file_is_refused(
    tmp_path_factory: pytest.TempPathFactory, name: str, index: int
) -> None:
    path = write_world(tmp_path_factory.mktemp("world"))
    handle = pipeline.open_sidecar(path, FakeReader(named_solids()))
    flip(path.parent / name, index)
    with pytest.raises(provenance.ProvenanceError):
        provenance.recheck(handle.provenance)


def test_the_provenance_round_trips_through_json_and_refuses_a_mixed_kind(tmp_path: Path) -> None:
    _, handle = opened(tmp_path)
    document = handle.provenance.model_dump(mode="json")
    assert provenance.Provenance.model_validate(document) == handle.provenance
    with pytest.raises(ValueError):
        provenance.Provenance.model_validate({**document, "kind": "family"})
    with pytest.raises(ValueError):
        provenance.Provenance.model_validate({**document, "sidecar": None})
    with pytest.raises(ValueError):
        provenance.Provenance.model_validate({**document, "extra": 1})


def test_a_refused_sidecar_is_a_source_error_naming_the_field(tmp_path: Path) -> None:
    path = write_world(tmp_path / "w")
    (path.parent / "pin.step").write_bytes(b"changed")
    with pytest.raises(pipeline.SourceError, match=r"parts\[0\]\.step\.sha256"):
        pipeline.open_sidecar(path, FakeReader(named_solids()))
    with pytest.raises(pipeline.SourceError, match="sidecar"):
        pipeline.open_sidecar(tmp_path / "absent.yaml", FakeReader())


# --- families ---------------------------------------------------------------------------------


@pytest.fixture
def stub_build(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(families, "build", lambda fid, params: make_assembly(assembly_id=fid))


def test_a_family_handle_records_id_version_and_parameters_and_has_an_analytic_reference(
    stub_build: None,
) -> None:
    planted = families.planted("hinged-flap-post")
    handle = pipeline.open_family("hinged-flap-post", dict(planted.params))
    prov = handle.provenance
    assert prov.kind == "family" and prov.sidecar is None and prov.step_files is None
    assert prov.family is not None
    assert (prov.family.id, prov.family.version) == ("hinged-flap-post", "1")
    assert prov.family.parameters == dict(planted.params)
    scenario = handle.context.scenario(45.0, -1.2)
    assert handle.reference is not None
    assert handle.reference(scenario) == families.reference_distance(
        "hinged-flap-post", planted.params, 45.0, -1.2
    )


def test_family_refusals_are_source_errors_before_any_solid_exists(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def forbidden(*args: object) -> object:
        raise AssertionError("a solid was built")

    monkeypatch.setattr(families, "build", forbidden)
    with pytest.raises(pipeline.SourceError, match="unknown family"):
        pipeline.open_family("no-such", {})
    with pytest.raises(pipeline.SourceError, match="missing parameters"):
        pipeline.open_family("lever-stop", {})
    bad = dict(families.planted("lever-stop").params, swing_deg=999.0)
    with pytest.raises(pipeline.SourceError, match="swing_deg"):
        pipeline.open_family("lever-stop", bad)


def test_a_changed_family_version_is_refused_with_the_recorded_and_the_current_version(
    stub_build: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    planted = families.planted("lever-stop")
    handle = pipeline.open_family("lever-stop", dict(planted.params))
    provenance.recheck(handle.provenance)
    real = families.family("lever-stop")
    monkeypatch.setattr(families, "family", lambda fid: dataclasses.replace(real, version="2"))
    with pytest.raises(provenance.ProvenanceError) as caught:
        provenance.recheck(handle.provenance)
    assert "family lever-stop version changed: recorded 1, current 2" in str(caught.value)


def test_a_family_provenance_with_an_unknown_id_or_a_bad_parameter_is_refused(
    stub_build: None,
) -> None:
    handle = pipeline.open_family("lever-stop", dict(families.planted("lever-stop").params))
    document = handle.provenance.model_dump(mode="json")
    unknown = {**document, "family": {**document["family"], "id": "gone"}}
    with pytest.raises(provenance.ProvenanceError, match="unknown"):
        provenance.recheck(provenance.Provenance.model_validate(unknown))
    params = {**document["family"]["parameters"], "swing_deg": 999.0}
    bad = {**document, "family": {**document["family"], "parameters": params}}
    with pytest.raises(provenance.ProvenanceError, match="swing_deg"):
        provenance.recheck(provenance.Provenance.model_validate(bad))


# --- parameters on the command line -----------------------------------------------------------


def test_parameters_are_name_equals_number_pairs() -> None:
    assert pipeline.parse_params(["a_mm=1.5", "b_deg=-2"]) == {"a_mm": 1.5, "b_deg": -2.0}
    for bad in (["a"], ["=1"], ["a=x"], ["a=nan"], ["a=inf"], ["a=1", "a=2"], ["a=true"]):
        with pytest.raises(pipeline.SourceError):
            pipeline.parse_params(bad)


# --- the measurer -----------------------------------------------------------------------------


class FakeMeter:
    instances: list[FakeMeter] = []

    def __init__(self, assembly: object, gap: float = 3.0) -> None:
        self.gap = gap + 0.001 * len(FakeMeter.instances)
        self.calls: list[tuple[float, float]] = []
        self.closed = False
        FakeMeter.instances.append(self)

    def measure(self, q: float, delta: float) -> measure_mod.PoseMeasurement:
        if self.closed:
            raise NativeQueryError("worker_closed", "closed")
        self.calls.append((q, delta))
        return measure_mod.PoseMeasurement(
            parts=("arm", "post"),
            q=q,
            delta_mm=delta,
            distance_mm=self.gap,
            point_on_first_mm=(0.0, 0.0, 0.0),
            point_on_second_mm=(self.gap, 0.0, 0.0),
            overlap=False,
        )

    def close(self) -> None:
        self.closed = True


def handle_for(reference: bool) -> pipeline.Handle:
    assembly = make_assembly()
    prov = provenance.Provenance(
        kind="family",
        assembly_id=assembly.id,
        family=provenance.FamilyRef(id="lever-stop", version="1", parameters={}),
    )
    return pipeline.Handle(
        assembly=assembly,
        provenance=prov,
        context=AssemblyContext.from_assembly(assembly),
        reference=(lambda s: 3.0) if reference else None,
    )


def test_without_an_analytic_reference_the_measurer_asks_a_second_independent_child() -> None:
    FakeMeter.instances = []
    measurer = pipeline.Measurer(handle_for(reference=False), meter_factory=FakeMeter)
    scenario = measurer.context.scenario(10.0, 0.5)
    result = measurer(scenario)
    assert len(FakeMeter.instances) == 2
    first, second = FakeMeter.instances
    assert first is not second and first.calls == [(10.0, 0.5)] == second.calls
    assert result.distance_mm == first.gap and result.repeat_distance_mm == second.gap
    measurer.close()
    assert first.closed and second.closed


def test_with_an_analytic_reference_one_child_answers_and_no_repeat_is_made() -> None:
    FakeMeter.instances = []
    measurer = pipeline.Measurer(handle_for(reference=True), meter_factory=FakeMeter)
    result = measurer(measurer.context.scenario(10.0, 0.5))
    assert len(FakeMeter.instances) == 1 and result.repeat_distance_mm is None
    measurer.close()


def test_the_measurer_starts_no_child_until_it_is_asked() -> None:
    FakeMeter.instances = []
    measurer = pipeline.Measurer(handle_for(reference=False), meter_factory=FakeMeter)
    assert FakeMeter.instances == []
    measurer.close()
    assert FakeMeter.instances == []


def test_a_failed_second_query_is_a_failed_measurement_not_a_passing_one() -> None:
    class Flaky(FakeMeter):
        def measure(self, q: float, delta: float) -> measure_mod.PoseMeasurement:
            if len(FakeMeter.instances) > 1 and self is FakeMeter.instances[1]:
                raise NativeQueryError("worker_timeout", "no reply")
            return super().measure(q, delta)

    FakeMeter.instances = []
    measurer = pipeline.Measurer(handle_for(reference=False), meter_factory=Flaky)
    with pytest.raises(NativeQueryError):
        measurer(measurer.context.scenario(10.0, 0.5))
    measurer.close()


def test_a_sidecar_provenance_with_a_family_or_without_files_is_refused(tmp_path: Path) -> None:
    _, handle = opened(tmp_path)
    document = handle.provenance.model_dump(mode="json")
    family = {"id": "lever-stop", "version": "1", "parameters": {}}
    with pytest.raises(ValueError):
        provenance.Provenance.model_validate({**document, "family": family})
    with pytest.raises(ValueError):
        provenance.Provenance.model_validate({**document, "step_files": {}})
    with pytest.raises(ValueError):
        provenance.Provenance.model_validate({**document, "kind": "family", "family": family})


def test_a_recorded_step_path_that_leaves_the_sidecar_folder_is_refused(tmp_path: Path) -> None:
    path, handle = opened(tmp_path)
    document = handle.provenance.model_dump(mode="json")
    document["step_files"]["pin"]["file"] = "../pin.step"
    forged = provenance.Provenance.model_validate(document)
    with pytest.raises(provenance.ProvenanceError, match="segment"):
        provenance.recheck(forged)
