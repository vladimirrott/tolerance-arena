# SPDX-License-Identifier: EUPL-1.2
"""Small assemblies and stand-in measure functions for the assembly pipeline tests."""

from __future__ import annotations

from collections.abc import Callable

from tolerance_arena.assembly import types as t
from tolerance_arena.assembly.context import AssemblyContext, AssemblyScenario
from tolerance_arena.assembly.results import AssemblyMeasurement

MINIMUM_MM = 1.5


def make_assembly(
    *,
    kind: str = "revolute",
    q_range: tuple[float, float] = (0.0, 90.0),
    delta_range: tuple[float, float] = (-1.2, 1.2),
    minimum_mm: float = MINIMUM_MM,
    assembly_id: str = "stub-assembly",
) -> t.Assembly:
    return t.Assembly(
        id=assembly_id,
        parts={"arm": object(), "post": object()},
        joint=t.JointSpec(
            id="hinge",
            kind=kind,
            fixed_part="post",
            moving_part="arm",
            axis=(0.0, 0.0, 1.0),
            origin_mm=(0.0, 0.0, 0.0),
            range=q_range,
        ),
        deviation=t.DeviationSpec(
            id="shift", part="post", direction=(1.0, 0.0, 0.0), range_mm=delta_range
        ),
        requirement=t.RequirementSpec(
            id="gap", type="minimum_clearance", parts=("arm", "post"), minimum_mm=minimum_mm
        ),
        source="stub",
    )


def make_context(**kwargs: object) -> AssemblyContext:
    return AssemblyContext.from_assembly(make_assembly(**kwargs))  # type: ignore[arg-type]


def measurement(
    gap_mm: float, *, overlap: bool = False, repeat_mm: float | None = None
) -> AssemblyMeasurement:
    return AssemblyMeasurement(
        distance_mm=gap_mm,
        point_on_first_mm=(0.0, 0.0, 0.0),
        point_on_second_mm=(gap_mm, 0.0, 0.0),
        overlap=overlap,
        repeat_distance_mm=repeat_mm,
    )


class GapMeasure:
    """A measure function that returns ``gap(q, delta)`` and counts its calls."""

    def __init__(
        self,
        gap: Callable[[float, float], float],
        *,
        repeat: Callable[[float, float], float] | None = None,
    ) -> None:
        self.gap = gap
        self.repeat = repeat
        self.calls: list[tuple[float, float]] = []

    def __call__(self, scenario: AssemblyScenario) -> AssemblyMeasurement:
        self.calls.append((scenario.q, scenario.delta_mm))
        gap = self.gap(scenario.q, scenario.delta_mm)
        again = None if self.repeat is None else self.repeat(scenario.q, scenario.delta_mm)
        return measurement(gap, overlap=gap == 0.0, repeat_mm=again)


def dip_gap(q: float, delta: float) -> float:
    """4 mm everywhere except a narrow dip near q = 45 at the adverse deviation."""
    if delta <= -1.0 and abs(q - 45.0) <= 3.0:
        return 1.0
    return 4.0


# --- a sidecar assembly with a planted dip, and a bundle written from a search over it ----------


def sidecar_gap(q: float, delta: float) -> float:
    """4 mm everywhere except a dip near q = 45 at the adverse end of the sidecar deviation."""
    return 1.0 if delta <= -0.4 and abs(q - 45.0) <= 3.0 else 4.0


def sidecar_measure() -> GapMeasure:
    return GapMeasure(sidecar_gap, repeat=sidecar_gap)


def write_sidecar_bundle(tmp_path, *, name: str = "bundle"):
    """A real sidecar on disk, a seeded search with a stand-in measure, and the bundle it wrote.

    Returns ``(sidecar_path, handle, outcome, written)``.
    """
    from assembly_world import FakeReader, named_solids, write_world

    from tolerance_arena import ledger as lg
    from tolerance_arena import search
    from tolerance_arena.assembly import bundle, pipeline

    path = write_world(tmp_path / "world")
    handle = pipeline.open_sidecar(path, FakeReader(named_solids()))
    measure = sidecar_measure()
    ledger = lg.SearchLedger.in_memory(30)
    outcome = pipeline.run_search(
        handle.context, handle.reference, measure, search.SearchBudget(30, 1), ledger
    )
    assert outcome.findings, "the planted dip must be found"
    written = bundle.write_bundle(
        tmp_path / name,
        handle=handle,
        result=outcome.findings[0].confirmation,
        outcome=outcome,
        command="arena assembly search",
    )
    return path, handle, outcome, written


def family_handle(kind: str = "revolute", *, q_range=(0.0, 90.0), gap=None):
    """A handle with a family provenance and an analytic reference made from ``gap(q, delta)``."""
    from tolerance_arena.assembly import pipeline, provenance

    assembly = make_assembly(kind=kind, q_range=q_range, assembly_id="lever-stop")
    function = gap or dip_gap
    return pipeline.Handle(
        assembly=assembly,
        provenance=provenance.capture_family("lever-stop", "lever-stop", "1", {"swing_deg": 90.0}),
        context=AssemblyContext.from_assembly(assembly),
        reference=lambda s: function(s.q, s.delta_mm),
    )


def write_family_bundle(tmp_path, *, kind: str = "revolute", q_range=(0.0, 90.0), name="fb"):
    from tolerance_arena import ledger as lg
    from tolerance_arena import search
    from tolerance_arena.assembly import bundle, pipeline

    handle = family_handle(kind, q_range=q_range)

    def measure(scenario):
        value = dip_gap(scenario.q, scenario.delta_mm)
        return measurement(value, overlap=value == 0.0)

    outcome = pipeline.run_search(
        handle.context,
        handle.reference,
        measure,
        search.SearchBudget(30, 1),
        lg.SearchLedger.in_memory(30),
    )
    assert outcome.findings
    written = bundle.write_bundle(
        tmp_path / name,
        handle=handle,
        result=outcome.findings[0].confirmation,
        outcome=outcome,
        command="arena assembly search",
    )
    return handle, outcome, written


class StubFactory:
    """A ``measurer_factory`` for the commands: one stand-in measure function per handle."""

    def __init__(self, gap=None, *, use_reference: bool = False) -> None:
        self.gap = gap or sidecar_gap
        self.use_reference = use_reference
        self.made = 0
        self.measures: list[GapMeasure] = []

    def __call__(self, handle):
        self.made += 1
        if self.use_reference and handle.reference is not None:
            reference = handle.reference

            def analytic(scenario):
                value = float(reference(scenario))
                return measurement(value, overlap=value == 0.0)

            measure: object = analytic
        else:
            measure = GapMeasure(self.gap, repeat=self.gap)
            self.measures.append(measure)  # type: ignore[arg-type]
        holder = type("Stub", (), {})()
        holder.context = handle.context
        holder.close = lambda: None
        holder.__class__.__call__ = lambda self_, scenario: measure(scenario)  # type: ignore[method-assign]
        return holder
