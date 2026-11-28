# SPDX-License-Identifier: EUPL-1.2
"""Stand-ins shared by the agent tests. Nothing here touches the CAD kernel or the network."""

from __future__ import annotations

from tolerance_arena.kernel_types import NativeMeasurement
from tolerance_arena.oracle import reference_clearance_mm
from tolerance_arena.verify import Scenario


class OracleMeasure:
    """Answers each scenario with the analytic gap, and records every call it receives."""

    def __init__(self) -> None:
        self.calls: list[Scenario] = []

    def __call__(self, scenario: Scenario) -> NativeMeasurement:
        self.calls.append(scenario)
        gap = reference_clearance_mm(scenario.angle_deg, scenario.offset_mm)
        return NativeMeasurement(gap, (0.0, 0.0, 0.0), (gap, 0.0, 0.0), False, 1)
