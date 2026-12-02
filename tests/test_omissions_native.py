# SPDX-License-Identifier: EUPL-1.2
"""The planted omission case on the real OCCT kernel (issue 22).

A declared problem whose worst case is a 1.6 mm pass. A 0.1 mm coating on both cylinders moves
it to 1.4 mm and the verdict to violated. The stored bundle replays offline, with no model.
"""

from __future__ import annotations

import pytest

from tolerance_arena import models as m
from tolerance_arena import omissions
from tolerance_arena import verify as v
from tolerance_arena.bindings import Variation
from tolerance_arena.kernel_types import NativeQueryError
from tolerance_arena.oracle import reference_clearance_mm
from tolerance_arena.worker import CadWorker

pytestmark = pytest.mark.native

PLANTED_BOX = {"angle_deg": (0.0, 90.0), "offset_mm": (-0.4, 0.4)}
COATING = {
    "contributor": "coating_mm",
    "lower": 0.0,
    "upper": 0.1,
    "rationale": "A coating may be left out of the problem.",
}


def accepted(raw) -> omissions.Proposal:
    proposal = omissions.validate_proposal(raw)
    assert isinstance(proposal, omissions.Proposal), proposal
    return proposal


def test_the_planted_coating_turns_a_1_6_mm_pass_into_a_1_4_mm_fail():
    box = omissions.SearchBox(**PLANTED_BOX)
    baseline = omissions.bounded_search(None, box=box)
    _, entries, _ = omissions.measure_proposals(
        [accepted(COATING)], None, box=box, baseline=baseline
    )
    entry = entries[0]
    assert entry["baseline_gap_mm"] == pytest.approx(1.6, abs=1e-9)
    assert entry["baseline_verdict"] == "satisfied"
    assert entry["augmented_gap_mm"] == pytest.approx(1.4, abs=1e-9)
    assert entry["augmented_verdict"] == "violated"
    assert entry["shift_mm"] == pytest.approx(0.2, abs=1e-9)
    assert entry["verdict_change"] == "satisfied -> violated"
    # Every stored kernel result agrees with the independent oracle.
    for row in baseline["results"]:
        assert row["gap_mm"] == pytest.approx(
            reference_clearance_mm(row["angle_deg"], row["offset_mm"]), abs=1e-9
        )


def test_the_worker_measures_a_contributor_through_the_supervised_path():
    scenario = v.validate_scenario(45.0, -0.4)
    with CadWorker() as worker:
        plain = worker.measure(scenario, Variation())
        coated = worker.measure(scenario, Variation(coating_mm=0.1))
    assert plain.distance_mm == pytest.approx(1.6, abs=1e-9)
    assert coated.distance_mm == pytest.approx(1.4, abs=1e-9)


def test_the_worker_refuses_a_variation_that_is_not_a_variation():
    scenario = v.validate_scenario(45.0, -0.4)
    with CadWorker() as worker:
        with pytest.raises(NativeQueryError) as caught:
            worker.measure(scenario, "coating_mm")  # type: ignore[arg-type]
    assert caught.value.reason_code == "worker_invalid_request"


def test_the_stored_bundle_replays_offline_with_the_model_disabled(tmp_path):
    box = omissions.SearchBox(**PLANTED_BOX)
    baseline, entries, rejected = omissions.measure_proposals([accepted(COATING)], None, box=box)
    spec = m.fixture_spec()
    design = m.DesignRevision.from_spec(spec)
    record = omissions.build_omission_record(
        box=box,
        proposals=[accepted(COATING)],
        baseline=baseline,
        entries=entries,
        rejected=rejected,
        policy_hash=spec.policy_hash(),
        design_hash=design.geometry_hash,
    )
    omissions.write_bundle(tmp_path / "bundle", record)
    loaded = omissions.load_bundle(tmp_path / "bundle")
    replay = omissions.replay_record(loaded, None)
    assert replay["reproduced"] is True, replay["mismatches"]
    assert replay["baseline"]["gap_mm"] == pytest.approx(1.6, abs=1e-9)
    assert replay["entries"][0]["augmented_gap_mm"] == pytest.approx(1.4, abs=1e-9)
