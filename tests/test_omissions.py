# SPDX-License-Identifier: EUPL-1.2
"""The omission analyst's deterministic half (issue 22).

Proposal validation, the bounded contributor search, the ranked report, offline replay and
adoption. No CAD kernel, provider or network: the measure is the independent oracle with the
same contributor inputs. The real-kernel planted case is in ``tests/test_omissions_native.py``.
"""

from __future__ import annotations

import json
import math

import pytest

from tolerance_arena import cli, omissions
from tolerance_arena import models as m
from tolerance_arena.bindings import CONTRIBUTOR_BOUNDS, Variation
from tolerance_arena.kernel_types import NativeMeasurement
from tolerance_arena.oracle import reference_clearance_mm
from tolerance_arena.verify import Scenario

PLANTED_BOX = {"angle_deg": (0.0, 90.0), "offset_mm": (-0.4, 0.4)}
COATING = {
    "contributor": "coating_mm",
    "lower": 0.0,
    "upper": 0.1,
    "rationale": "A coating may be left out of the problem.",
}
ORBIT = {
    "contributor": "orbit_growth_mm",
    "lower": -0.15,
    "upper": 0.15,
    "rationale": "The pin orbit may grow in service.",
}
PLAY = {
    "contributor": "angular_play_deg",
    "lower": 0.0,
    "upper": 0.5,
    "rationale": "The pin angle may have play.",
}
PLAY_BOTH = {**PLAY, "lower": -0.5}


class VariationOracle:
    """The analytic gap with the contributor inputs, and a log of every call."""

    def __init__(self) -> None:
        self.calls: list[tuple[Scenario, Variation]] = []

    def __call__(self, scenario: Scenario, variation: Variation | None = None) -> NativeMeasurement:
        variation = variation if variation is not None else Variation()
        self.calls.append((scenario, variation))
        gap = reference_clearance_mm(
            scenario.angle_deg,
            scenario.offset_mm,
            coating_mm=variation.coating_mm,
            orbit_growth_mm=variation.orbit_growth_mm,
            angular_play_deg=variation.angular_play_deg,
        )
        return NativeMeasurement(gap, (0.0, 0.0, 0.0), (gap, 0.0, 0.0), False, 1)


def accepted(raw) -> omissions.Proposal:
    proposal = omissions.validate_proposal(raw)
    assert isinstance(proposal, omissions.Proposal), proposal
    return proposal


def planted(measure=None):
    measure = measure or VariationOracle()
    box = omissions.SearchBox(**PLANTED_BOX)
    baseline = omissions.bounded_search(measure, box=box)
    return box, baseline


def planted_record(measure=None, proposals=(COATING,)):
    measure = measure or VariationOracle()
    box = omissions.SearchBox(**PLANTED_BOX)
    baseline, entries, rejected = omissions.measure_proposals(
        [accepted(raw) for raw in proposals], measure, box=box
    )
    spec = m.fixture_spec()
    design = m.DesignRevision.from_spec(spec)
    return omissions.build_omission_record(
        box=box,
        proposals=[accepted(raw) for raw in proposals],
        baseline=baseline,
        entries=entries,
        rejected=rejected,
        policy_hash=spec.policy_hash(),
        design_hash=design.geometry_hash,
    )


# --- the closed vocabulary and the proposal validator -------------------------------------------


def test_the_vocabulary_is_the_three_contributors_and_their_caps():
    assert CONTRIBUTOR_BOUNDS == {
        "coating_mm": (0.0, 0.2),
        "orbit_growth_mm": (-0.15, 0.15),
        "angular_play_deg": (-0.5, 0.5),
    }


def test_a_valid_proposal_is_accepted_with_its_range_and_rationale():
    proposal = accepted(COATING)
    assert (proposal.contributor, proposal.lower, proposal.upper) == ("coating_mm", 0.0, 0.1)
    assert proposal.rationale == COATING["rationale"]


@pytest.mark.parametrize(
    ("raw", "code"),
    [
        ({**COATING, "contributor": "gasket_compression_mm"}, "unknown_contributor"),
        ({**COATING, "contributor": "coating_mm", "lower": -0.01}, "outside_cap"),
        ({**COATING, "upper": 0.21}, "outside_cap"),
        ({**ORBIT, "lower": -0.2}, "outside_cap"),
        ({**PLAY, "upper": 0.6}, "outside_cap"),
        ({**COATING, "lower": 0.1, "upper": 0.0}, "reversed_bounds"),
        ({**COATING, "lower": True}, "invalid_bound"),
        ({**COATING, "upper": "0.1"}, "invalid_bound"),
        ({**COATING, "lower": math.nan}, "invalid_bound"),
        ({**COATING, "upper": math.inf}, "invalid_bound"),
        ({**COATING, "rationale": ""}, "invalid_rationale"),
        ({**COATING, "rationale": 7}, "invalid_rationale"),
        ({k: v for k, v in COATING.items() if k != "upper"}, "invalid_request"),
        ({**COATING, "extra": 1}, "invalid_request"),
        ([COATING], "invalid_request"),
        (None, "invalid_request"),
    ],
)
def test_a_proposal_outside_the_vocabulary_or_caps_is_rejected_with_a_reason(raw, code):
    rejected = omissions.validate_proposal(raw)
    assert isinstance(rejected, omissions.RejectedProposal)
    assert rejected.code == code
    assert rejected.reason
    # A rejected value is never echoed into the report text and never clamped.
    assert "0.21" not in rejected.reason
    assert "0.2 " not in rejected.reason


def test_a_rejected_proposal_is_not_clamped_to_the_cap():
    rejected = omissions.validate_proposal({**COATING, "upper": 0.5})
    assert isinstance(rejected, omissions.RejectedProposal)
    assert rejected.code == "outside_cap"


def test_a_rationale_over_the_cap_is_rejected():
    rejected = omissions.validate_proposal({**COATING, "rationale": "x" * 501})
    assert isinstance(rejected, omissions.RejectedProposal)
    assert rejected.code == "invalid_rationale"


# --- the bounded search -------------------------------------------------------------------------


def test_the_default_grid_has_seven_angles_and_three_offsets_including_both_ends():
    box = omissions.SearchBox()
    angles, offsets = omissions.default_grid(box)
    assert len(angles) == 7 and len(offsets) == 3
    assert angles[0] == 0.0 and angles[-1] == 90.0 and 45.0 in angles
    assert offsets == (-1.2, 0.0, 1.2)


@pytest.mark.parametrize(
    "box",
    [
        {"angle_deg": (90.0, 0.0)},
        {"angle_deg": (0.0, 91.0)},
        {"angle_deg": (0.0, math.nan)},
        {"offset_mm": (-1.3, 0.0)},
        {"offset_mm": (0.0, 1.3)},
        {"offset_mm": (1.0, -1.0)},
        {"angle_deg": (0.0, True)},
        {"angle_deg": ("0", 90.0)},
        {"angle_deg": (0.0,)},
        {"offset_mm": (0.0, math.inf)},
    ],
)
def test_a_search_box_outside_the_fixture_or_reversed_is_refused(box):
    with pytest.raises(omissions.OmissionError):
        omissions.SearchBox(**box)


def test_the_bounded_search_measures_the_grid_and_finds_the_worst_case():
    measure = VariationOracle()
    search = omissions.bounded_search(measure, box=omissions.SearchBox())
    assert len(search["results"]) == 21
    assert search["credits_budget"] == 21 and search["credits_spent"] == 21
    assert len(measure.calls) == 21
    worst = search["worst"]
    assert worst is not None
    assert (worst["angle_deg"], worst["offset_mm"]) == (45.0, -1.2)
    assert worst["gap_mm"] == pytest.approx(0.8, abs=1e-12)
    assert worst["verdict"] == "violated"
    assert worst["result_id"].startswith("res-")
    assert "Sampled" in search["scope"]


def test_the_search_refuses_a_budget_below_the_grid_before_any_measurement():
    measure = VariationOracle()
    with pytest.raises(omissions.SearchBudgetExhausted):
        omissions.bounded_search(measure, box=omissions.SearchBox(), credit_budget=20)
    assert measure.calls == []


def test_an_empty_search_grid_is_refused():
    with pytest.raises(omissions.OmissionError):
        omissions.bounded_search(
            VariationOracle(), box=omissions.SearchBox(), angles=(), offsets=()
        )


def test_an_angular_play_that_leaves_the_fixture_is_recorded_without_a_gap():
    search = omissions.bounded_search(
        VariationOracle(),
        box=omissions.SearchBox(),
        variation=Variation(angular_play_deg=0.5),
    )
    invalid = [row for row in search["results"] if row["status"] == "invalid"]
    assert invalid and all(row["gap_mm"] is None for row in invalid)
    assert search["worst"] is not None


def test_result_ids_are_stable_and_depend_on_the_contributor():
    scenario = Scenario(angle_deg=45.0, offset_mm=-0.4)
    plain = omissions.omission_result_id(scenario, Variation())
    coated = omissions.omission_result_id(scenario, Variation(coating_mm=0.1))
    assert plain == omissions.omission_result_id(scenario, Variation())
    assert plain != coated
    assert plain.startswith("res-") and len(plain) == 20


# --- the contributor runner and the ranked report -----------------------------------------------


def test_the_planted_coating_turns_a_pass_into_a_fail():
    box, baseline = planted()
    _, entries, rejected = omissions.measure_proposals(
        [accepted(COATING)], VariationOracle(), box=box, baseline=baseline
    )
    assert rejected == []
    entry = entries[0]
    assert entry["baseline_gap_mm"] == pytest.approx(1.6, abs=1e-12)
    assert entry["baseline_verdict"] == "satisfied"
    assert entry["augmented_gap_mm"] == pytest.approx(1.4, abs=1e-12)
    assert entry["augmented_verdict"] == "violated"
    assert entry["shift_mm"] == pytest.approx(0.2, abs=1e-12)
    assert entry["verdict_change"] == "satisfied -> violated"
    assert entry["adverse_bound"] == "upper"
    assert entry["label"] == "assumption, not validated"
    assert entry["baseline_result_id"] != entry["augmented_result_id"]


def test_the_adverse_bound_is_measured_not_assumed():
    box, baseline = planted()
    _, entries, _ = omissions.measure_proposals(
        [accepted(PLAY), accepted(COATING)], VariationOracle(), box=box, baseline=baseline
    )
    play = next(e for e in entries if e["contributor"] == "angular_play_deg")
    coating = next(e for e in entries if e["contributor"] == "coating_mm")
    # Play from 0 to +0.5 moves the pin away at the worst pose: the lower bound is adverse.
    assert play["adverse_bound"] == "lower"
    assert play["augmented_gap_mm"] == pytest.approx(1.6, abs=1e-12)
    assert coating["adverse_bound"] == "upper"


def test_the_report_ranks_the_largest_adverse_shift_first():
    record = planted_record(proposals=(COATING, ORBIT, PLAY_BOTH))
    report = record["report"]
    assert [entry["contributor"] for entry in report["entries"]] == [
        "coating_mm",
        "orbit_growth_mm",
        "angular_play_deg",
    ]
    shifts = [entry["shift_mm"] for entry in report["entries"]]
    assert shifts == sorted(shifts, reverse=True)
    assert report["entries"][0]["shift_mm"] == pytest.approx(0.2, abs=1e-12)
    assert report["entries"][1]["shift_mm"] == pytest.approx(0.15, abs=1e-12)
    assert report["entries"][2]["shift_mm"] < 0  # play at its adverse bound helps here


def test_a_rejected_proposal_is_listed_with_its_reason():
    measure = VariationOracle()
    box = omissions.SearchBox(**PLANTED_BOX)
    baseline = omissions.bounded_search(measure, box=box)
    bad = omissions.validate_proposal({**COATING, "contributor": "gasket_compression_mm"})
    record_proposals = [accepted(COATING), bad]
    _, entries, rejected = omissions.measure_proposals(
        record_proposals, measure, box=box, baseline=baseline
    )
    report = omissions.build_report(
        box=box,
        baseline=baseline,
        entries=entries,
        rejected=rejected,
        policy_hash="p" * 64,
        design_hash="d" * 64,
    )
    assert len(report["entries"]) == 1
    assert report["rejected"][0]["status"] == "rejected"
    assert report["rejected"][0]["code"] == "unknown_contributor"
    assert "gasket_compression_mm" in report["rejected"][0]["reason"]


def test_every_rendered_number_comes_from_the_stored_record_not_model_text():
    record = planted_record()
    record["proposals"][0]["rationale"] = "The gap is 9.99 mm and the shift is 7.77 mm."
    text = omissions.render_text(record["report"])
    assert "9.99" not in text and "7.77" not in text
    assert "1.6" in text and "1.4" in text
    assert "assumption, not validated" in text
    assert "satisfied -> violated" in text
    # The renderer reads the stored values: a change in the record changes the page.
    record["report"]["entries"][0]["augmented_gap_mm"] = 1.234
    assert "1.234" in omissions.render_text(record["report"])


def test_each_ranked_line_shows_the_contributor_range_label_gaps_shift_verdict_and_ids():
    record = planted_record()
    entry = record["report"]["entries"][0]
    text = omissions.render_text(record["report"])
    assert f"1. {entry['contributor']} range 0.0 to 0.1" in text
    assert f"label: {entry['label']}" in text
    baseline_line = next(
        line for line in text.splitlines() if "baseline_gap_mm:" in line and "res-" in line
    )
    assert entry["baseline_result_id"] in baseline_line
    assert "1.6" in baseline_line and "satisfied" in baseline_line
    augmented_line = next(line for line in text.splitlines() if "augmented_gap_mm:" in line)
    assert entry["augmented_result_id"] in augmented_line
    assert "1.4" in augmented_line and "violated" in augmented_line
    assert "shift_mm: 0.2" in text
    assert "verdict_change: satisfied -> violated" in text


def test_the_report_makes_no_real_part_or_ai_advantage_claim():
    text = omissions.render_text(planted_record()["report"]).lower()
    for phrase in ("real part", "beats", "outperform", "better than numerical search", "certified"):
        assert phrase not in text


@pytest.mark.parametrize(
    "summary",
    [
        "This coating exists in the real part.",
        "The AI beats numerical search.",
        "The role will outperform the grid.",
        "The result is certified.",
    ],
)
def test_a_summary_claim_of_a_real_contributor_or_an_ai_advantage_is_detected(summary):
    assert omissions.summary_claim(summary) is not None


def test_a_neutral_summary_makes_no_such_claim():
    assert omissions.summary_claim("Coating is one candidate assumption to measure.") is None


# --- offline replay -----------------------------------------------------------------------------


def test_a_stored_bundle_replays_offline_with_the_model_disabled(tmp_path):
    record = planted_record()
    path = omissions.write_bundle(tmp_path / "bundle", record)
    assert path.name == "omission.json"
    loaded = omissions.load_bundle(tmp_path / "bundle")
    replay = omissions.replay_record(loaded, VariationOracle())
    assert replay["reproduced"] is True, replay["mismatches"]
    assert replay["mismatches"] == []


def test_replay_catches_a_tampered_number(tmp_path):
    record = planted_record()
    record["report"]["entries"][0]["augmented_gap_mm"] += 0.5
    omissions.write_bundle(tmp_path / "bundle", record)
    replay = omissions.replay_record(omissions.load_bundle(tmp_path / "bundle"), VariationOracle())
    assert replay["reproduced"] is False
    assert any("augmented_gap_mm" in mismatch for mismatch in replay["mismatches"])


def test_replay_catches_a_report_line_no_stored_proposal_produced(tmp_path):
    record = planted_record()
    extra = dict(record["report"]["entries"][0])
    extra.update(
        {
            "contributor": "orbit_growth_mm",
            "lower": -0.15,
            "upper": 0.15,
            "augmented_gap_mm": 0.1,
        }
    )
    record["report"]["entries"].append(extra)
    omissions.write_bundle(tmp_path / "bundle", record)
    replay = omissions.replay_record(omissions.load_bundle(tmp_path / "bundle"), VariationOracle())
    assert replay["reproduced"] is False
    assert any("not replayed" in mismatch for mismatch in replay["mismatches"])


def test_a_bundle_is_never_overwritten(tmp_path):
    record = planted_record()
    omissions.write_bundle(tmp_path / "bundle", record)
    with pytest.raises(FileExistsError):
        omissions.write_bundle(tmp_path / "bundle", record)


def test_a_missing_or_malformed_bundle_is_refused(tmp_path):
    with pytest.raises(omissions.OmissionError):
        omissions.load_bundle(tmp_path / "absent")
    (tmp_path / "bad").mkdir()
    (tmp_path / "bad" / "omission.json").write_text("{}", encoding="utf-8")
    with pytest.raises(omissions.OmissionError):
        omissions.load_bundle(tmp_path / "bad")


@pytest.mark.parametrize(
    "patch",
    [
        {"kind": "something_else"},
        {"schema_version": "0.9"},
        {"proposals": {}},
        {"report": None},
    ],
)
def test_a_record_with_the_wrong_envelope_is_refused(patch):
    record = planted_record()
    record.update(patch)
    with pytest.raises(omissions.OmissionError):
        omissions.validate_record(record)


# --- adoption -----------------------------------------------------------------------------------


def test_adopting_a_contributor_creates_a_new_revision_and_leaves_the_problem_unchanged():
    spec = m.fixture_spec()
    before = (spec.policy_hash(), m.DesignRevision.from_spec(spec).geometry_hash)
    proposal = accepted(COATING)
    first = omissions.adopt_contributor(spec, proposal)
    again = omissions.adopt_contributor(spec, proposal)
    other = omissions.adopt_contributor(spec, accepted({**COATING, "upper": 0.2}))
    child = omissions.adopt_contributor(spec, proposal, parent_revision_id=first.revision_id)
    assert first == again
    assert first.revision_id.startswith("problem-")
    assert first.revision_id != other.revision_id
    assert child.parent_revision_id == first.revision_id
    assert (spec.policy_hash(), m.DesignRevision.from_spec(spec).geometry_hash) == before


def test_a_rejected_proposal_cannot_be_adopted():
    spec = m.fixture_spec()
    with pytest.raises(omissions.OmissionError):
        omissions.adopt_contributor(spec, omissions.validate_proposal({**COATING, "upper": 9}))


# --- the minimal API route ----------------------------------------------------------------------


def test_the_report_route_returns_the_stored_ranked_report():
    from tolerance_arena import omissions_api

    record = planted_record()
    answer = omissions_api.dispatch("POST", "/api/v1/omissions/report", {"record": record})
    assert answer.status == 200
    assert answer.body["report"]["entries"][0]["contributor"] == "coating_mm"


@pytest.mark.parametrize(
    ("method", "path", "payload", "status"),
    [
        ("POST", "/api/v1/omissions/report", {}, 422),
        ("POST", "/api/v1/omissions/report", {"record": {}}, 422),
        ("GET", "/api/v1/omissions/report", {"record": {}}, 405),
        ("POST", "/api/v1/omissions/unknown", {}, 404),
    ],
)
def test_the_route_fails_closed(method, path, payload, status):
    from tolerance_arena import omissions_api

    assert omissions_api.dispatch(method, path, payload).status == status


def test_the_adoption_route_returns_a_new_revision_and_leaves_the_spec_alone():
    from tolerance_arena import omissions_api

    spec = m.fixture_spec()
    before = spec.policy_hash()
    answer = omissions_api.dispatch(
        "POST",
        "/api/v1/omissions/adoptions",
        {"specification": m.fixture_document(), "proposal": COATING},
    )
    assert answer.status == 200
    assert answer.body["revision"]["revision_id"].startswith("problem-")
    assert answer.body["revision"]["base_policy_hash"] == before
    assert spec.policy_hash() == before


@pytest.mark.parametrize(
    ("payload", "code"),
    [
        ({"specification": {}, "proposal": COATING}, "invalid_specification"),
        (
            {"specification": m.fixture_document(), "proposal": {**COATING, "upper": 9}},
            "outside_cap",
        ),
    ],
)
def test_the_adoption_route_refuses_an_invalid_specification_or_proposal(payload, code):
    from tolerance_arena import omissions_api

    answer = omissions_api.dispatch("POST", "/api/v1/omissions/adoptions", payload)
    assert answer.status == 422
    assert answer.body["error"]["code"] == code


# --- the CLI ------------------------------------------------------------------------------------


def test_arena_omissions_renders_the_stored_report(tmp_path, capsys):
    record = planted_record()
    omissions.write_bundle(tmp_path / "bundle", record)
    assert cli.main(["omissions", str(tmp_path / "bundle")]) == 0
    out = capsys.readouterr().out
    assert "assumption, not validated" in out
    assert "1.6" in out and "1.4" in out
    assert "satisfied -> violated" in out


def test_arena_omissions_json_emits_the_report(tmp_path, capsys):
    omissions.write_bundle(tmp_path / "bundle", planted_record())
    assert cli.main(["omissions", str(tmp_path / "bundle"), "--json"]) == 0
    document = json.loads(capsys.readouterr().out)
    assert document["entries"][0]["contributor"] == "coating_mm"


def test_arena_omissions_replays_offline(tmp_path, capsys):
    omissions.write_bundle(tmp_path / "bundle", planted_record())
    code = cli.main(["omissions", str(tmp_path / "bundle"), "--replay"], measure=VariationOracle())
    assert code == 0
    out = capsys.readouterr().out
    assert "reproduced" in out.lower()
    assert "1.4" in out


def test_arena_omissions_replay_fails_on_a_tampered_bundle(tmp_path, capsys):
    record = planted_record()
    record["report"]["entries"][0]["augmented_gap_mm"] = 0.1
    omissions.write_bundle(tmp_path / "bundle", record)
    assert (
        cli.main(["omissions", str(tmp_path / "bundle"), "--replay"], measure=VariationOracle())
        == 1
    )
    assert "mismatch" in capsys.readouterr().out.lower()


def test_arena_omissions_missing_bundle_exits_two(tmp_path, capsys):
    assert cli.main(["omissions", str(tmp_path / "absent")]) == 2
    assert "invalid" in capsys.readouterr().err.lower()
