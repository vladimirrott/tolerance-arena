# SPDX-License-Identifier: EUPL-1.2
"""M0: the five relation fixtures against the real kernel (spec M0, second bullet).

B0 advertises one relation, ``separated``. Everything else the kernel can report (touching,
overlap, inclusion) is ``unknown``, and a shape the kernel calls invalid is a failed query. None of
them may ever reach ``satisfied``. The distances below are measured values from the M0 probe on
2026-11-28 (build123d 0.13.0, OCP 8.0.1.1), and the expected relations follow from the rule in
``verify.evaluate``: separated only above the comparison tolerance with no inclusion flag.
"""

from __future__ import annotations

import pytest
from build123d import Location, Plane, Solid

from tolerance_arena import verify as v
from tolerance_arena.native import NativeQueryError, measure_distance

pytestmark = pytest.mark.native

NOMINAL = v.Scenario(angle_deg=45.0, offset_mm=0.0)


def cylinder(x: float, *, radius: float = 2.0, height: float = 8.0, z: float = 0.0) -> Solid:
    return Solid.make_cylinder(radius, height, Plane.XY).moved(Location((x, 0.0, z)))


def judge(first: Solid, second: Solid):
    """Raw measurement, the relation ``evaluate`` assigns, and the verdict if the oracle agreed."""
    measurement = measure_distance(first, second)
    result = v.evaluate(NOMINAL, measure=lambda _scenario: measurement)
    verdict, reasons = v.classify_clearance(
        measurement.distance_mm, agrees=True, relation=result.relation
    )
    return measurement, result.relation, verdict, reasons


def test_separation_is_the_only_relation_that_can_satisfy_the_requirement():
    measurement, relation, verdict, reasons = judge(cylinder(0.0), cylinder(6.0))
    assert measurement.distance_mm == pytest.approx(2.0, abs=1e-9)
    assert (relation, verdict, reasons) == ("separated", "satisfied", ())


def test_touching_cylinders_have_no_gap_and_an_unknown_relation():
    measurement, relation, verdict, reasons = judge(cylinder(0.0), cylinder(4.0))
    assert measurement.distance_mm < 1e-9
    assert measurement.inner_solution is False
    assert (relation, verdict) == ("unknown", "violated")
    assert reasons == ("clearance_below_minimum", "relation_unclassified")


def test_overlapping_cylinders_report_zero_and_an_unknown_relation():
    measurement, relation, verdict, reasons = judge(cylinder(0.0), cylinder(3.0))
    assert measurement.distance_mm == 0.0
    assert measurement.inner_solution is False, "overlap does not set the inclusion flag"
    assert (relation, verdict) == ("unknown", "violated")
    assert "relation_unclassified" in reasons


def test_inclusion_sets_the_kernel_flag_and_gives_an_unknown_relation():
    inner = cylinder(0.0, radius=0.5, height=2.0, z=3.0)
    measurement, relation, verdict, reasons = judge(cylinder(0.0, radius=5.0), inner)
    assert measurement.distance_mm == 0.0
    assert measurement.inner_solution is True
    assert (relation, verdict) == ("unknown", "violated")
    assert "relation_unclassified" in reasons


def test_an_invalid_shape_is_an_indeterminate_failed_query_never_a_pass():
    invalid = Solid.make_cylinder(0.0, 8.0, Plane.XY)  # the kernel itself calls this invalid
    assert invalid.is_valid is False, "positive control"

    def measure(_scenario):
        return measure_distance(invalid, cylinder(6.0))

    result = v.evaluate(NOMINAL, measure=measure)
    assert result.requirement_verdict == "indeterminate"
    assert result.reason_codes == ("kernel_query_failed",)
    assert result.native_error == "invalid_shape"
    assert result.minimum_distance_mm is None
    with pytest.raises(NativeQueryError):
        measure(NOMINAL)
