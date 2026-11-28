# SPDX-License-Identifier: EUPL-1.2
"""Measure how far the OCCT distance strays from the analytic oracle over a dense grid.

Prints the number of queries and the largest absolute difference, so the 1e-5 mm comparison
tolerance in the specification can be checked against an observed value.

    .venv/bin/python scripts/kernel_error_survey.py
"""

from __future__ import annotations

import sys
import time

from tolerance_arena.fixture import build_obstacle, build_pin
from tolerance_arena.native import measure_distance
from tolerance_arena.oracle import reference_clearance_mm

ANGLE_STEP_DEG = 2.5
OFFSET_STEP_MM = 0.1
TOLERANCE_MM = 1e-5


def main() -> int:
    angles = [i * ANGLE_STEP_DEG for i in range(round(90 / ANGLE_STEP_DEG) + 1)]
    offsets = [round(-1.2 + i * OFFSET_STEP_MM, 10) for i in range(round(2.4 / OFFSET_STEP_MM) + 1)]
    if angles[-1] != 90 or offsets[0] != -1.2 or offsets[-1] != 1.2:
        raise SystemExit(f"grid does not span the fixture domain: {angles[-1]}, {offsets[::24]}")
    worst, worst_at, queries = 0.0, (0.0, 0.0), 0
    started = time.perf_counter()
    for angle in angles:
        pin = build_pin(angle)
        for offset in offsets:
            native = measure_distance(pin, build_obstacle(offset)).distance_mm
            gap = abs(native - reference_clearance_mm(angle, offset))
            queries += 1
            if gap > worst:
                worst, worst_at = gap, (angle, offset)
    seconds = time.perf_counter() - started
    print(f"grid: {len(angles)} angles x {len(offsets)} offsets = {queries} queries")
    print(
        f"largest |native - oracle|: {worst:.3e} mm "
        f"at angle {worst_at[0]} deg, offset {worst_at[1]} mm"
    )
    print(
        f"comparison tolerance: {TOLERANCE_MM:.0e} mm; ratio tolerance / largest: "
        f"{(TOLERANCE_MM / worst) if worst else float('inf'):.3g}"
    )
    print(
        f"elapsed: {seconds:.2f} s ({1000 * seconds / queries:.1f} ms per query including builds)"
    )
    return 0 if worst <= TOLERANCE_MM else 1


if __name__ == "__main__":
    sys.exit(main())
