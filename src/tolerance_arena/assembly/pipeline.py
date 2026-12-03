# SPDX-License-Identifier: EUPL-1.2
"""The adapter: a sidecar or a family becomes the measure function, domain and pair of the pipeline.

``open_sidecar`` and ``open_family`` return a ``Handle`` with the ``Assembly``, its provenance, its
``AssemblyContext`` and an analytic reference when the family has one. ``Measurer`` turns a handle
into the measure function that ``results.evaluate`` and the search call: one supervised child
process per ``PoseMeter``, and a second independent child when there is no analytic reference, so
that a sidecar assembly is judged against a second measurement instead of a lone kernel value.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tolerance_arena import ledger as ledger_mod
from tolerance_arena import search
from tolerance_arena.assembly import families, provenance, results, sidecar, step_import
from tolerance_arena.assembly.context import AssemblyContext, AssemblyScenario
from tolerance_arena.assembly.results import AssemblyMeasurement, MeasureFn, ReferenceFn
from tolerance_arena.assembly.types import Assembly, AssemblyError


class SourceError(ValueError):
    """The sidecar or the family cannot be opened. It is an input refusal, not a measurement."""


@dataclass(frozen=True)
class Handle:
    """An opened assembly with the facts the pipeline needs about it."""

    assembly: Assembly
    provenance: provenance.Provenance
    context: AssemblyContext
    reference: ReferenceFn | None


def open_sidecar(path: str | Path, reader: sidecar.Reader | None = None) -> Handle:
    """Load the sidecar at ``path``, or raise ``SourceError`` naming the field."""
    try:
        loaded = sidecar.load_assembly_detailed(path, reader)
    except (sidecar.SidecarError, step_import.StepImportError, OSError) as exc:
        raise SourceError(f"refused: {exc}") from None
    return Handle(
        assembly=loaded.assembly,
        provenance=provenance.capture_sidecar(path, loaded),
        context=AssemblyContext.from_assembly(loaded.assembly),
        reference=None,
    )


def open_family(family_id: str, params: dict[str, float]) -> Handle:
    """Build the family at ``params``, or raise ``SourceError`` before any solid exists."""
    try:
        chosen = families.family(family_id)
        values = families.validate_params(family_id, params)
        assembly = families.build(family_id, values)
    except (families.FamilyError, AssemblyError) as exc:
        raise SourceError(f"refused: {exc}") from None

    def reference(scenario: AssemblyScenario) -> float:
        return families.reference_distance(family_id, values, scenario.q, scenario.delta_mm)

    return Handle(
        assembly=assembly,
        provenance=provenance.capture_family(assembly.id, chosen.id, chosen.version, values),
        context=AssemblyContext.from_assembly(assembly),
        reference=reference,
    )


DEFAULT_BUDGET = 100


def search_space(context: AssemblyContext) -> search.SearchSpace:
    """The declared joint and deviation ranges as a search space whose domain is the context."""
    return search.SearchSpace(
        angle_min_deg=context.q_range[0],
        angle_max_deg=context.q_range[1],
        offset_min_mm=context.delta_range[0],
        offset_max_mm=context.delta_range[1],
        limits=(context.q_range, context.delta_range),
        domain=context,
    )


def run_search(
    context: AssemblyContext,
    reference: ReferenceFn | None,
    measure: MeasureFn,
    budget: search.SearchBudget,
    ledger: ledger_mod.SearchLedger,
    **extra: Any,
) -> search.SearchOutcome:
    """The shared bounded search over this assembly's ranges, pair and requirement."""
    return search.run_search(
        budget,
        search_space(context),
        ledger,
        measure,  # type: ignore[arg-type]  # the hook below calls it with an AssemblyScenario
        settings=context.settings(),
        check=context.check,
        evaluate=results.evaluator_for(context, reference),
        result_type=results.AssemblyClearanceResult,
        pair_label=context.pair_label(),
        **extra,
    )


def parse_params(items: Sequence[str]) -> dict[str, float]:
    """``NAME=NUMBER`` pairs as a mapping. A repeated name, a missing number or NaN is refused."""
    out: dict[str, float] = {}
    for item in items:
        name, separator, text = item.partition("=")
        if not separator or not name:
            raise SourceError(f"parameter {item!r} must be NAME=NUMBER")
        if name in out:
            raise SourceError(f"parameter {name} is given twice")
        try:
            value = float(text)
        except ValueError:
            raise SourceError(f"parameter {name} must be a number, got {text!r}") from None
        if not math.isfinite(value) or text.strip().lower() in {"true", "false"}:
            raise SourceError(f"parameter {name} must be a finite number, got {text!r}")
        out[name] = value
    return out


class Measurer:
    """The measure function of one handle. Children start at the first call, stop on ``close``."""

    def __init__(
        self, handle: Handle, *, meter_factory: Callable[[Assembly], Any] | None = None
    ) -> None:
        self.context = handle.context
        self._assembly = handle.assembly
        self._independent = handle.reference is None
        self._factory = meter_factory
        self._primary: Any = None
        self._second: Any = None

    def _meter(self) -> Any:
        factory = self._factory
        if factory is None:
            from tolerance_arena.assembly.measure import PoseMeter

            factory = PoseMeter
        return factory(self._assembly)

    def __call__(self, scenario: AssemblyScenario) -> AssemblyMeasurement:
        if self._primary is None:
            self._primary = self._meter()
        first = self._primary.measure(scenario.q, scenario.delta_mm)
        repeat: float | None = None
        if self._independent:
            if self._second is None:
                self._second = self._meter()
            repeat = float(self._second.measure(scenario.q, scenario.delta_mm).distance_mm)
        return AssemblyMeasurement(
            distance_mm=first.distance_mm,
            point_on_first_mm=first.point_on_first_mm,
            point_on_second_mm=first.point_on_second_mm,
            overlap=first.overlap,
            repeat_distance_mm=repeat,
        )

    def close(self) -> None:
        for meter in (self._primary, self._second):
            if meter is not None:
                meter.close()
        self._primary = self._second = None

    def __enter__(self) -> Measurer:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()
