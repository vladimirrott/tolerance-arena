# SPDX-License-Identifier: EUPL-1.2
"""The scenario domain and the checked pair of one assembly, passed to the shared pipeline.

The pin path keeps its domain (0 to 90 degrees, plus or minus 1.2 mm) and its pair in constants.
An assembly declares its own joint range, deviation range and requirement pair, so they travel in
an ``AssemblyContext`` instead. The context refuses a joint value or a deviation outside its range,
and a value that is not a plain finite number, and never clamps one (AP-03).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from tolerance_arena import verify
from tolerance_arena.assembly.types import Assembly


class AssemblyScenario(BaseModel):
    """One joint value ``q`` (degrees or millimetres) and one deviation in millimetres.

    ``angle_deg`` and ``offset_mm`` are read-only aliases: the shared search code reads those
    names. The range is checked by ``AssemblyContext``, which knows it.
    """

    model_config = ConfigDict(
        frozen=True, extra="forbid", revalidate_instances="always", strict=True
    )

    q: float = Field(allow_inf_nan=False)
    delta_mm: float = Field(allow_inf_nan=False)

    @property
    def angle_deg(self) -> float:
        return self.q

    @property
    def offset_mm(self) -> float:
        return self.delta_mm


def _plain_number(label: str, value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise verify.InvalidScenario(f"{label} must be a number, got {value!r}")
    number = float(value)
    if not math.isfinite(number):
        raise verify.InvalidScenario(f"{label} must be finite, got {value!r}")
    return number


@dataclass(frozen=True)
class AssemblyContext:
    """Pair, requirement, unit and ranges of one assembly, with the checks that use them."""

    assembly_id: str
    pair: tuple[str, str]
    requirement_id: str
    minimum_mm: float
    joint_id: str
    joint_kind: str
    joint_unit: str
    q_range: tuple[float, float]
    deviation_id: str
    delta_range: tuple[float, float]

    @classmethod
    def from_assembly(cls, assembly: Assembly) -> AssemblyContext:
        if not isinstance(assembly, Assembly):
            raise verify.InvalidScenario(f"expected an Assembly, got {type(assembly).__name__}")
        joint, deviation, requirement = assembly.joint, assembly.deviation, assembly.requirement
        return cls(
            assembly_id=assembly.id,
            pair=requirement.parts,
            requirement_id=requirement.id,
            minimum_mm=requirement.minimum_mm,
            joint_id=joint.id,
            joint_kind=joint.kind,
            joint_unit="deg" if joint.kind == "revolute" else "mm",
            q_range=joint.range,
            deviation_id=deviation.id,
            delta_range=deviation.range_mm,
        )

    def scenario(self, q: object, delta: object) -> AssemblyScenario:
        """The scenario at ``(q, delta)``, or ``InvalidScenario``. Nothing is clamped."""
        q_value = _plain_number("joint value q", q)
        delta_value = _plain_number("deviation delta", delta)
        if not self.q_range[0] <= q_value <= self.q_range[1]:
            raise verify.InvalidScenario(
                f"joint value {q_value:g} {self.joint_unit} is outside the declared range "
                f"{self.q_range[0]:g} to {self.q_range[1]:g} {self.joint_unit}"
            )
        if not self.delta_range[0] <= delta_value <= self.delta_range[1]:
            raise verify.InvalidScenario(
                f"deviation {delta_value:g} mm is outside the declared range "
                f"{self.delta_range[0]:g} to {self.delta_range[1]:g} mm"
            )
        return AssemblyScenario(q=q_value, delta_mm=delta_value)

    def check(self, scenario: object) -> AssemblyScenario:
        """``scenario`` validated again against the ranges, or ``InvalidScenario``."""
        if not isinstance(scenario, AssemblyScenario):
            raise verify.InvalidScenario(
                f"expected an AssemblyScenario, got {type(scenario).__name__}"
            )
        try:
            checked = AssemblyScenario.model_validate(scenario)
        except ValidationError as exc:
            raise verify.InvalidScenario(str(exc)) from exc
        return self.scenario(checked.q, checked.delta_mm)

    def contains(self, scenario: object) -> bool:
        try:
            self.check(scenario)
        except verify.InvalidScenario:
            return False
        return True

    def requirement_text(self) -> str:
        return f"{self.pair[0]}-{self.pair[1]} gap >= {self.minimum_mm:g} mm"

    def pair_label(self) -> str:
        return f"{self.pair[0]}/{self.pair[1]}"

    def settings(self) -> verify.Settings:
        """The three numerical settings, with this assembly's requirement as the minimum."""
        return verify.Settings(minimum_clearance_mm=self.minimum_mm)

    def document(self) -> dict[str, object]:
        """The assembly's declared problem as plain data (``specification.json``)."""
        return {
            "assembly_id": self.assembly_id,
            "joint": {
                "id": self.joint_id,
                "kind": self.joint_kind,
                "unit": self.joint_unit,
                "range": list(self.q_range),
            },
            "deviation": {"id": self.deviation_id, "range_mm": list(self.delta_range)},
            "requirement": {
                "id": self.requirement_id,
                "type": "minimum_clearance",
                "parts": list(self.pair),
                "minimum_mm": self.minimum_mm,
            },
        }
