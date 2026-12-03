# SPDX-License-Identifier: EUPL-1.2
"""The sketch path builds and measures real solids (issue 24).

The transcription is the recorded gate text and the proposal is the recorded extraction. Only
the vision call is canned; the prose builder constructs the two cylinders and measures them.
"""

from __future__ import annotations

import pytest
from test_sketch_cli import S1_PNG, S1_TEXT, s1_proposal

from tolerance_arena import prose_fixture, sketch_input

pytestmark = pytest.mark.native


def test_a_gate_transcription_builds_real_solids_with_the_sketched_dimensions():
    outcome = sketch_input.sketch_echo(
        S1_PNG,
        transcribe=lambda _image: S1_TEXT,
        propose=lambda _description: s1_proposal(),
    )
    assert isinstance(outcome.result, prose_fixture.Echo)
    measured = outcome.result.measured
    assert measured.pin_radius_mm == pytest.approx(2.0)
    assert measured.pin_orbit_radius_mm == pytest.approx(40.0)
    assert measured.obstacle_radius_mm == pytest.approx(2.0)
    assert measured.cylinder_height_mm == pytest.approx(8.0)
    assert measured.obstacle_placement_radius_mm == pytest.approx(46.0)
    assert measured.obstacle_placement_angle_deg == pytest.approx(45.0)
    assert outcome.result.hash == prose_fixture.echo_hash(
        S1_TEXT, outcome.result.spec, outcome.result.measured
    )
