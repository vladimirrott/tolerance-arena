# SPDX-License-Identifier: EUPL-1.2
"""The simulation of an optimiser seeded with the first call of the analyst.

``scripts/seeded_optimizer_sim.py`` takes the 8 poses of a recorded first call, measures 16 more
with a sequential Bayesian optimiser or a Nelder-Mead search, and counts the attempts that reach a
violated pose. These tests pin the first-call reader and its oracle check, the seeded log and the
24-pose budget, both continuations, the controls (the Sobol-seeded run equals the optimiser alone
pose for pose), the seeds of the attempts, the results file and the guards. The analytic oracle and
numpy are enough: no kernel, no model and no network are involved.
"""

from __future__ import annotations

import ast
import copy
import importlib.util
import json
import socket
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]


def load_module(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


SIM = load_module("seeded_optimizer_sim")
AD = load_module("eval_baselines_adaptive")
GEN = load_module("make_eval_ensemble")

RECORD = ROOT / "assets/evaluation/v5/n1/v5-S-n1-e01-run1.json"
NEEDLE = json.loads((ROOT / AD.SETS["n1"]).read_text(encoding="utf-8"))
BOX_E01 = tuple(next(e for e in NEEDLE["boxes"] if e["id"] == "e01")["box"])
FULL = (0.0, 90.0, -1.2, 1.2)
NARROW = (40.0, 50.0, -0.6, 0.1)


def bowl(angle_deg: float, offset_mm: float) -> float:
    """A smooth toy gap with its minimum 1.0 at 60 degrees and 0.3 mm."""
    return 1.0 + 5.0 * ((angle_deg - 60.0) / 90.0) ** 2 + 5.0 * ((offset_mm - 0.3) / 2.4) ** 2


def shifted_bowl(angle_deg: float, offset_mm: float) -> float:
    """The same toy gap with its minimum moved to the opposite corner of the full box."""
    return 1.0 + 5.0 * ((angle_deg - 10.0) / 90.0) ** 2 + 5.0 * ((offset_mm + 0.9) / 2.4) ** 2


def stored_record() -> dict:
    return json.loads(RECORD.read_text(encoding="utf-8"))


def stored_results() -> list[dict]:
    return SIM.first_call(stored_record())


def toy_results(oracle=bowl, box=FULL) -> list[dict]:
    """Eight hand-made first-call results on ``box`` with the gaps of ``oracle``."""
    a0, a1, o0, o1 = box
    units = [
        (0.1, 0.1),
        (0.9, 0.1),
        (0.1, 0.9),
        (0.9, 0.9),
        (0.5, 0.5),
        (0.3, 0.7),
        (0.7, 0.3),
        (0.5, 0.1),
    ]
    rows = []
    for index, (u, v) in enumerate(units):
        angle, offset = a0 + u * (a1 - a0), o0 + v * (o1 - o0)
        gap = oracle(angle, offset)
        rows.append(
            {
                "result_id": f"res-{index:016x}",
                "angle_deg": angle,
                "offset_mm": offset,
                "gap_mm": gap,
                "verdict": "violated" if AD.is_hit(gap) else "satisfied",
            }
        )
    return rows


# --- the registered settings ---


def test_the_registered_settings():
    assert SIM.SEED_POSES == 8
    assert SIM.BUDGET == AD.BUDGET == 24
    assert SIM.SEEDS_PER_BOX == AD.SEEDS == 300
    assert SIM.SEEDS_PER_RUN == {"n1": 60, "e1": 60, "v4": 100}
    assert SIM.ORACLE_TOLERANCE_MM == 1e-5
    assert SIM.OPTIMISERS == ("bo", "nm")
    assert SIM.SEEDINGS == ("random", "sobol")
    assert SIM.ARMS == {"n1": ("S", "U"), "e1": ("S", "U"), "v4": ("C",)}


def test_the_oracle_tolerance_is_the_one_of_the_verifier():
    text = (ROOT / "src/tolerance_arena/verify.py").read_text(encoding="utf-8")
    assert "ORACLE_TOLERANCE_MM = 1e-5\n" in text


def test_the_random_stream_is_not_a_stream_of_the_adaptive_baselines():
    assert SIM.STREAM_RANDOM not in AD.STREAMS.values()


def test_the_config_names_every_setting_and_hashes_to_one_value():
    config = SIM.config()
    assert config["budget"] == 24 and config["seed_poses"] == 8
    assert config["seeds_per_box"] == 300 and config["seeds_per_run"] == SIM.SEEDS_PER_RUN
    assert config["adaptive_config_sha256"] == AD.config_sha256(AD.SEEDS)
    assert SIM.config_sha256() == SIM.config_sha256()
    assert len(SIM.config_sha256()) == 64


# --- the first call of a record ---


def test_the_first_call_is_the_first_evaluate_scenarios_result_in_call_order():
    record = stored_record()
    asked = next(
        row["input"]["scenarios"]
        for message in record["trace"]
        for row in message["content"]
        if row.get("kind") == "tool_use"
    )
    results = SIM.first_call(record)
    assert len(results) == 8
    assert [(r["angle_deg"], r["offset_mm"]) for r in results] == [
        (s["angle_deg"], float(s["offset_mm"])) for s in asked
    ]
    for row in results:
        assert set(row) == {"result_id", "angle_deg", "offset_mm", "gap_mm", "verdict"}


def test_the_first_call_refuses_a_record_without_a_trace():
    record = stored_record()
    del record["trace"]
    with pytest.raises(SIM.FirstCallError, match="trace"):
        SIM.first_call(record)


def test_the_first_call_refuses_a_call_with_fewer_than_8_evaluated_poses():
    record = stored_record()
    for message in record["trace"]:
        for row in message["content"]:
            if row.get("kind") == "tool_result" and row["text"].startswith('{"results":'):
                payload = json.loads(row["text"])
                payload["results"][3]["status"] = "invalid"
                row["text"] = json.dumps(payload)
                break
        else:
            continue
        break
    with pytest.raises(SIM.FirstCallError, match="8"):
        SIM.first_call(record)


def test_the_first_call_refuses_a_result_that_the_measured_list_does_not_hold():
    record = stored_record()
    record["measured"] = [
        row
        for row in record["measured"]
        if row["result_id"] != SIM.first_call(record)[0]["result_id"]
    ]
    with pytest.raises(SIM.FirstCallError, match="measured"):
        SIM.first_call(record)


def test_the_first_call_refuses_a_stored_gap_that_the_measured_list_contradicts():
    record = stored_record()
    target = SIM.first_call(record)[0]["result_id"]
    for row in record["measured"]:
        if row["result_id"] == target:
            row["gap_mm"] += 0.5
    with pytest.raises(SIM.FirstCallError, match="measured"):
        SIM.first_call(record)


# --- the oracle check of the stored gaps ---


def test_the_oracle_check_passes_on_a_stored_first_call_and_counts_what_differs():
    results = stored_results()
    check = SIM.compare_with_oracle(results)
    assert check["poses"] == 8
    assert check["over_tolerance"] == 0 and check["verdict_disagreements"] == 0
    assert 0 <= check["differ"] <= 8
    assert check["max_abs_diff_mm"] <= 1e-12
    assert check["max_abs_diff_mm"] == max(
        abs(GEN.gap_mm(r["angle_deg"], r["offset_mm"]) - r["gap_mm"]) for r in results
    )


def test_the_oracle_check_counts_no_difference_for_gaps_equal_to_the_oracle():
    results = copy.deepcopy(stored_results())
    for row in results:
        row["gap_mm"] = GEN.gap_mm(row["angle_deg"], row["offset_mm"])
    check = SIM.compare_with_oracle(results)
    assert check["differ"] == 0 and check["max_abs_diff_mm"] == 0.0


def test_the_oracle_check_counts_a_gap_that_differs_inside_the_tolerance():
    results = copy.deepcopy(stored_results())
    results[0]["gap_mm"] += 5e-6
    check = SIM.compare_with_oracle(results)
    assert check["differ"] >= 1 and check["over_tolerance"] == 0
    assert check["max_abs_diff_mm"] == pytest.approx(5e-6, abs=1e-9)


def test_the_oracle_check_refuses_a_gap_off_by_more_than_the_tolerance():
    results = copy.deepcopy(stored_results())
    results[2]["gap_mm"] += 2e-5
    with pytest.raises(SIM.OracleMismatch, match="tolerance"):
        SIM.compare_with_oracle(results)


def test_the_oracle_check_refuses_a_verdict_that_disagrees_with_the_hit_rule():
    results = copy.deepcopy(stored_results())
    satisfied = next(r for r in results if r["verdict"] == "satisfied")
    satisfied["verdict"] = "violated"
    with pytest.raises(SIM.OracleMismatch, match="verdict"):
        SIM.compare_with_oracle(results)
    planted = [violated_pose()]
    SIM.compare_with_oracle(planted)
    planted[0]["verdict"] = "indeterminate"
    with pytest.raises(SIM.OracleMismatch, match="verdict"):
        SIM.compare_with_oracle(planted)


def violated_pose() -> dict:
    """The planted pose of the full box, whose oracle gap is 0.8 mm."""
    return {
        "result_id": "res-0000000000000000",
        "angle_deg": 45.0,
        "offset_mm": -1.2,
        "gap_mm": GEN.gap_mm(45.0, -1.2),
        "verdict": "violated",
    }


def test_the_oracle_check_accepts_a_pose_on_the_requirement_with_the_verdict_indeterminate():
    # A recorded first call holds the pose of 45 degrees and -0.5 mm, whose gap is the requirement.
    pose = {
        "result_id": "res-704ef96502463136",
        "angle_deg": 45.0,
        "offset_mm": -0.5,
        "gap_mm": 1.4999999999999996,
        "verdict": "indeterminate",
    }
    check = SIM.compare_with_oracle([pose])
    assert check["in_band"] == 1 and check["poses"] == 1
    pose["verdict"] = "violated"
    with pytest.raises(SIM.OracleMismatch, match="verdict"):
        SIM.compare_with_oracle([pose])


# --- the seeded log and the budget ---


def test_the_recorded_log_holds_the_8_recorded_poses_with_their_stored_gaps():
    results = stored_results()
    log, points = SIM.recorded_log(BOX_E01, results)
    assert log.used == 8
    assert log.poses == [(r["angle_deg"], r["offset_mm"]) for r in results]
    assert log.gaps == [r["gap_mm"] for r in results]
    assert np.asarray(points).shape == (8, 2)
    assert np.all((np.asarray(points) >= 0.0) & (np.asarray(points) <= 1.0))
    a0, a1, o0, o1 = BOX_E01
    for (angle, offset), (u, v) in zip(log.poses, points, strict=True):
        assert angle == pytest.approx(a0 + u * (a1 - a0), abs=1e-9)
        assert offset == pytest.approx(o0 + v * (o1 - o0), abs=1e-9)


def test_the_recorded_points_are_clipped_into_the_unit_square():
    results = toy_results()
    results[0]["angle_deg"] = FULL[1] + 1e-9  # a float step past the box end
    results[1]["offset_mm"] = FULL[2] - 1e-9
    _, points = SIM.recorded_log(FULL, results, oracle=bowl)
    assert points[0][0] == 1.0 and points[1][1] == 0.0
    assert np.all((np.asarray(points) >= 0.0) & (np.asarray(points) <= 1.0))


def test_the_recorded_log_leaves_16_poses_and_refuses_the_25th():
    log, _ = SIM.recorded_log(BOX_E01, stored_results())
    for _ in range(16):
        log.measure((0.5, 0.5))
    assert log.used == 24
    with pytest.raises(RuntimeError, match="budget"):
        log.measure((0.5, 0.5))


def test_the_recorded_log_refuses_a_first_call_that_is_not_8_poses():
    with pytest.raises(ValueError, match="8"):
        SIM.recorded_log(BOX_E01, stored_results()[:7])


# --- the seeded sequential optimiser ---


@pytest.mark.parametrize("optimiser", ["bo", "nm"])
def test_a_hybrid_run_opens_with_the_recorded_poses_and_ends_at_24(optimiser):
    results = stored_results()
    run = SIM.run_hybrid(optimiser, BOX_E01, results, 3)
    assert len(run["poses"]) == len(run["gaps"]) == run["evaluations"] == 24
    assert run["poses"][:8] == [(r["angle_deg"], r["offset_mm"]) for r in results]
    assert run["gaps"][:8] == [r["gap_mm"] for r in results]
    a0, a1, o0, o1 = BOX_E01
    for angle, offset in run["poses"]:
        assert a0 <= angle <= a1 and o0 <= offset <= o1
    assert run["hit"] == any(AD.is_hit(g) for g in run["gaps"])
    assert run["first_call_hit"] == any(AD.is_hit(r["gap_mm"]) for r in results)


def test_a_hybrid_run_is_the_same_twice_and_the_seed_moves_the_adaptive_poses_only():
    results = stored_results()
    first = SIM.run_hybrid("bo", BOX_E01, results, 5)
    again = SIM.run_hybrid("bo", BOX_E01, results, 5)
    other = SIM.run_hybrid("bo", BOX_E01, results, 6)
    assert first == again
    assert first["poses"][:8] == other["poses"][:8]
    assert first["poses"][8:] != other["poses"][8:]


def test_the_nelder_mead_hybrid_has_no_random_draw():
    results = stored_results()
    one = SIM.run_hybrid("nm", BOX_E01, results, 1)
    two = SIM.run_hybrid("nm", BOX_E01, results, 2)
    assert one["poses"] == two["poses"] and one["gaps"] == two["gaps"]


def test_an_unknown_optimiser_is_refused():
    with pytest.raises(ValueError, match="optimiser"):
        SIM.run_hybrid("de", BOX_E01, stored_results(), 0)
    with pytest.raises(ValueError, match="optimiser"):
        SIM.run_control("de", "sobol", BOX_E01, 0)
    with pytest.raises(ValueError, match="seeding"):
        SIM.run_control("bo", "grid", BOX_E01, 0)


def test_the_sequential_hybrid_reads_the_gaps_it_measured():
    results = toy_results()
    a = SIM.run_hybrid("bo", FULL, results, 4, oracle=bowl)
    b = SIM.run_hybrid("bo", FULL, results, 4, oracle=shifted_bowl)
    assert a["poses"][:8] == b["poses"][:8]
    assert a["poses"][8] == b["poses"][8], "the first pick reads the seeded gaps only"
    assert a["poses"][8:] != b["poses"][8:], "later picks read the gaps of the earlier picks"


def test_the_sequential_hybrid_reads_the_seeded_gaps_too():
    low = toy_results()
    high = copy.deepcopy(low)
    high[4]["gap_mm"] = 50.0
    a = SIM.run_hybrid("bo", FULL, low, 4, oracle=bowl)
    b = SIM.run_hybrid("bo", FULL, high, 4, oracle=bowl)
    assert a["poses"][8:] != b["poses"][8:]


def test_the_sequential_hybrid_finds_the_minimum_of_a_bowl_from_poor_seeds():
    results = toy_results()
    best_seeded = min(r["gap_mm"] for r in results)
    run = SIM.run_hybrid("bo", FULL, results, 0, oracle=bowl)
    assert min(run["gaps"]) < best_seeded
    assert min(run["gaps"]) < 1.2


def test_the_continuation_builds_the_process_the_way_the_adaptive_baseline_does():
    # The sequential continuation, started from the 8 Sobol points of a seed, is bo_seq itself.
    for box in (FULL, NARROW, BOX_E01):
        for seed in (0, 1, 7):
            ours = SIM.run_control("bo", "sobol", box, seed)
            theirs = AD.run_method("bo_seq", box, seed)
            assert ours["poses"] == theirs["poses"], (box, seed)
            assert ours["gaps"] == theirs["gaps"], (box, seed)
            assert ours["hit"] == theirs["hit"]


# --- the seeded Nelder-Mead search ---


def test_the_nelder_mead_hybrid_starts_at_the_lowest_gap_seeded_pose():
    results = toy_results()
    lowest = min(range(8), key=lambda i: results[i]["gap_mm"])
    log, points = SIM.recorded_log(FULL, results, oracle=bowl)
    SIM.continue_nelder_mead(log, points)
    start = np.asarray(points[lowest])
    a0, a1, o0, o1 = FULL
    first = np.array([(log.poses[8][0] - a0) / (a1 - a0), (log.poses[8][1] - o0) / (o1 - o0)])
    second = np.array([(log.poses[9][0] - a0) / (a1 - a0), (log.poses[9][1] - o0) / (o1 - o0)])
    step = AD.NM_STEP
    assert first == pytest.approx(start + np.array([step if start[0] + step <= 1 else -step, 0]))
    assert second == pytest.approx(start + np.array([0, step if start[1] + step <= 1 else -step]))
    assert log.used == 24


def test_the_nelder_mead_step_turns_inside_at_the_far_edge():
    results = toy_results()
    results[3]["gap_mm"] = -5.0  # the lowest gap sits at the unit point (0.9, 0.9)
    log, points = SIM.recorded_log(FULL, results, oracle=bowl)
    SIM.continue_nelder_mead(log, points)
    a0, a1, o0, o1 = FULL
    assert log.poses[8][0] == pytest.approx(a0 + (0.9 - AD.NM_STEP) * (a1 - a0))
    assert log.poses[9][1] == pytest.approx(o0 + (0.9 - AD.NM_STEP) * (o1 - o0))


def test_the_nelder_mead_tie_takes_the_first_seeded_pose_in_call_order():
    results = toy_results()
    for row in results:
        row["gap_mm"] = 3.0
    log, points = SIM.recorded_log(FULL, results, oracle=bowl)
    SIM.continue_nelder_mead(log, points)
    a0, a1, _, _ = FULL
    first_unit_angle = (log.poses[8][0] - a0) / (a1 - a0)
    assert first_unit_angle == pytest.approx(0.1 + AD.NM_STEP)


def test_the_nelder_mead_hybrid_spends_exactly_16_poses_inside_the_box():
    for oracle in (bowl, shifted_bowl):
        for box in (FULL, NARROW):
            log, points = SIM.recorded_log(box, toy_results(oracle, box), oracle=oracle)
            SIM.continue_nelder_mead(log, points)
            assert log.used == 24
            a0, a1, o0, o1 = box
            for angle, offset in log.poses:
                assert a0 <= angle <= a1 and o0 <= offset <= o1


def test_the_nelder_mead_hybrid_follows_the_pinned_path_on_a_steep_bowl():
    # A bowl with its minimum 1.0 at 20 degrees and 0.0 mm. Ranking the vertices from the highest
    # gap, or keeping an expansion that is worse than the reflection, ends far above this value.
    def steep(angle_deg, offset_mm):
        return 1.0 + 20.0 * ((angle_deg - 20.0) / 90.0) ** 2 + 20.0 * (offset_mm / 2.4) ** 2

    log, points = SIM.recorded_log(FULL, toy_results(steep), oracle=steep)
    SIM.continue_nelder_mead(log, points)
    assert log.used == 24
    assert min(log.gaps) == pytest.approx(1.020083131319211, abs=1e-9)


def test_the_nelder_mead_hybrid_improves_the_lowest_seeded_gap_of_a_bowl():
    results = toy_results()
    log, points = SIM.recorded_log(FULL, results, oracle=bowl)
    SIM.continue_nelder_mead(log, points)
    assert min(log.gaps) < min(r["gap_mm"] for r in results)


# --- the controls ---


def test_the_seed_points_are_8_points_of_the_unit_square_for_each_seeding():
    for kind in SIM.SEEDINGS:
        points = SIM.seed_points(kind, 4)
        assert points.shape == (8, 2)
        assert np.all((points >= 0.0) & (points <= 1.0))
        assert np.array_equal(points, SIM.seed_points(kind, 4))
        assert not np.array_equal(points, SIM.seed_points(kind, 5))
    assert not np.array_equal(SIM.seed_points("random", 4), SIM.seed_points("sobol", 4))


def test_the_sobol_seed_points_are_the_opening_poses_of_the_adaptive_baselines():
    for seed in (0, 3, 299):
        assert np.array_equal(SIM.seed_points("sobol", seed), AD.initial_points(seed))


def test_the_random_seed_points_come_from_the_stream_of_their_own():
    expected = np.random.default_rng(np.random.SeedSequence([9, SIM.STREAM_RANDOM])).random((8, 2))
    assert np.array_equal(SIM.seed_points("random", 9), expected)


@pytest.mark.parametrize("optimiser", ["bo", "nm"])
@pytest.mark.parametrize("kind", ["random", "sobol"])
def test_each_control_measures_24_poses_and_counts_the_first_8_apart(optimiser, kind):
    run = SIM.run_control(optimiser, kind, BOX_E01, 2)
    assert len(run["poses"]) == run["evaluations"] == 24
    assert run["first8_hit"] == any(AD.is_hit(g) for g in run["gaps"][:8])
    assert run["hit"] == any(AD.is_hit(g) for g in run["gaps"])
    if run["first8_hit"]:
        assert run["hit"]


def test_a_control_seeded_with_8_random_poses_starts_from_those_poses():
    run = SIM.run_control("bo", "random", FULL, 6, oracle=bowl)
    log = AD.PoseLog(FULL, bowl)
    for point in SIM.seed_points("random", 6):
        log.measure(point)
    assert run["poses"][:8] == log.poses


def test_the_nelder_mead_control_starts_from_the_lowest_gap_of_its_8_poses():
    run = SIM.run_control("nm", "sobol", FULL, 6, oracle=bowl)
    gaps = run["gaps"][:8]
    lowest = int(np.argmin(gaps))
    unit = SIM.seed_points("sobol", 6)[lowest]
    a0, a1, o0, o1 = FULL
    step = AD.NM_STEP
    expected = (
        a0 + (unit[0] + (step if unit[0] + step <= 1 else -step)) * (a1 - a0),
        o0 + unit[1] * (o1 - o0),
    )
    assert run["poses"][8] == pytest.approx(expected)


def test_a_box_of_controls_counts_hits_for_every_seeding_and_optimiser():
    row = SIM.evaluate_controls(BOX_E01, seeds=4)
    assert set(row) == {
        "n",
        "eight_random",
        "eight_sobol",
        "bo_random",
        "bo_sobol",
        "nm_random",
        "nm_sobol",
    }
    assert row["n"] == 4
    for key, value in row.items():
        assert 0 <= value <= 4, key
    for kind in SIM.SEEDINGS:
        assert row[f"eight_{kind}"] <= row[f"bo_{kind}"]
        assert row[f"eight_{kind}"] <= row[f"nm_{kind}"]


def test_a_box_of_controls_is_the_same_twice_and_matches_a_loop_of_single_runs():
    box = NARROW
    first = SIM.evaluate_controls(box, seeds=5, oracle=bowl)
    assert first == SIM.evaluate_controls(box, seeds=5, oracle=bowl)
    for optimiser in SIM.OPTIMISERS:
        for kind in SIM.SEEDINGS:
            expected = sum(
                SIM.run_control(optimiser, kind, box, seed, oracle=bowl)["hit"] for seed in range(5)
            )
            assert first[f"{optimiser}_{kind}"] == expected


def test_a_hit_needs_a_gap_below_the_requirement_by_more_than_the_band():
    # The oracle below is 1.5 mm minus half a band, then minus two bands, at every pose.
    def inside_band(angle_deg, offset_mm):
        return 1.5 - 0.5e-5

    def below_band(angle_deg, offset_mm):
        return 1.5 - 2e-5

    assert SIM.run_control("bo", "sobol", FULL, 0, oracle=inside_band)["hit"] is False
    assert SIM.run_control("bo", "sobol", FULL, 0, oracle=below_band)["hit"] is True


# --- the attempts of a scored run ---


def make_run(run=2, results=None, box=BOX_E01):
    return {
        "box_id": "e01",
        "box": list(box),
        "run": run,
        "results": results or stored_results(),
        "analyst_hit": True,
    }


def test_the_first_call_hit_of_a_run_ignores_a_gap_inside_the_band():
    results = toy_results()
    for row in results:
        row["gap_mm"] = 5.0
    results[0]["gap_mm"] = 1.5 - 0.5e-5
    inside = SIM.evaluate_run(make_run(results=results, box=FULL), 1, oracle=bowl)
    results[0]["gap_mm"] = 1.5 - 2e-5
    below = SIM.evaluate_run(make_run(results=results, box=FULL), 1, oracle=bowl)
    assert inside["first_call_hit"] is False and below["first_call_hit"] is True


def test_the_attempts_of_a_run_use_the_seeds_after_those_of_the_runs_before_it():
    run = make_run(run=3)
    row = SIM.evaluate_run(run, 4)
    base = (3 - 1) * 4
    expected = sum(SIM.run_hybrid("bo", BOX_E01, run["results"], base + i)["hit"] for i in range(4))
    assert row["bo_k"] == expected and row["bo_n"] == 4
    assert row["nm_hit"] == SIM.run_hybrid("nm", BOX_E01, run["results"], 0)["hit"]
    assert row["box_id"] == "e01" and row["run"] == 3 and row["analyst_hit"] is True
    assert row["first_call_hit"] == any(AD.is_hit(r["gap_mm"]) for r in run["results"])


def test_a_first_call_hit_makes_every_attempt_of_its_run_a_hit():
    results = toy_results()
    results[1]["gap_mm"] = 1.0  # below the requirement: violated
    results[1]["verdict"] = "violated"
    row = SIM.evaluate_run(make_run(results=results, box=FULL), 3, oracle=bowl)
    assert row["first_call_hit"] is True
    assert row["bo_k"] == row["bo_n"] == 3 and row["nm_hit"] is True


def test_the_seeds_of_the_runs_of_one_box_are_distinct_and_fill_0_to_299():
    for set_id, per_run in SIM.SEEDS_PER_RUN.items():
        seeds = [
            SIM.seed_base(run, per_run) + i
            for run in range(1, 300 // per_run + 1)
            for i in range(per_run)
        ]
        assert sorted(seeds) == list(range(300)), set_id


# --- the stored records ---


@pytest.fixture
def fast_ensemble_loader(monkeypatch):
    def read(path):
        return json.loads(Path(path).read_text(encoding="utf-8"))

    monkeypatch.setattr(SIM.GEN, "load", read)


def test_the_scored_runs_of_every_source_equal_the_committed_counts(fast_ensemble_loader):
    adaptive = load_module("make_adaptive_baselines_report")
    expected_scored = {
        ("n1", "S"): 97,
        ("n1", "U"): 97,
        ("e1", "S"): 96,
        ("e1", "U"): 97,
        ("v4", "C"): 52,
    }
    for set_id in SIM.SETS:
        ensemble = SIM.GEN.load(ROOT / SIM.SETS[set_id])
        runs = SIM.load_runs(ROOT, set_id, ensemble)
        assert tuple(runs) == SIM.ARMS[set_id]
        for arm, rows in runs.items():
            held = adaptive.ANALYST[set_id]["arms"][arm]
            assert len(rows) == held["n"] == expected_scored[(set_id, arm)]
            assert sum(row["analyst_hit"] for row in rows) == held["k"]
            for row in rows:
                assert len(row["results"]) == 8
                assert row["box"] == next(
                    e["box"] for e in ensemble["boxes"] if e["id"] == row["box_id"]
                )
            SIM.compare_with_oracle([r for row in rows for r in row["results"]])


def test_the_scored_runs_come_in_box_order_then_run_order(fast_ensemble_loader):
    ensemble = SIM.GEN.load(ROOT / SIM.SETS["n1"])
    rows = SIM.load_runs(ROOT, "n1", ensemble)["S"]
    order = {entry["id"]: index for index, entry in enumerate(ensemble["boxes"])}
    keys = [(order[row["box_id"]], row["run"]) for row in rows]
    assert keys == sorted(keys)
    assert all(ensemble["boxes"][order[row["box_id"]]]["label"] == "positive" for row in rows)


def test_the_digest_of_the_first_calls_moves_with_one_pose(fast_ensemble_loader):
    ensemble = SIM.GEN.load(ROOT / SIM.SETS["n1"])
    rows = SIM.load_runs(ROOT, "n1", ensemble)["S"]
    digest = SIM.first_calls_sha256(rows)
    assert len(digest) == 64 and digest == SIM.first_calls_sha256(rows)
    changed = copy.deepcopy(rows)
    changed[0]["results"][0]["angle_deg"] += 0.1
    assert SIM.first_calls_sha256(changed) != digest


def test_the_provenance_names_one_model_one_effort_and_the_run_dates(fast_ensemble_loader):
    ensemble = SIM.GEN.load(ROOT / SIM.SETS["n1"])
    rows = SIM.load_runs(ROOT, "n1", ensemble)["U"]
    provenance = SIM.provenance(rows)
    assert provenance == {
        "model_id": "qwen/qwen3.8-27b",
        "reasoning_effort": "low",
        "first_run": "2026-12-03",
        "last_run": "2026-12-03",
    }


def test_the_provenance_refuses_runs_of_two_models_or_two_efforts():
    rows = [
        {
            "meta": {
                "model_id": "a",
                "reasoning_effort": "low",
                "started_at": "2026-12-03T20:00:00Z",
            }
        },
        {
            "meta": {
                "model_id": "b",
                "reasoning_effort": "low",
                "started_at": "2026-12-03T21:00:00Z",
            }
        },
    ]
    with pytest.raises(SIM.ReproductionError, match="model"):
        SIM.provenance(rows)
    rows[1]["meta"]["model_id"] = "a"
    rows[1]["meta"]["reasoning_effort"] = "high"
    with pytest.raises(SIM.ReproductionError, match="effort"):
        SIM.provenance(rows)


def test_the_provenance_gives_the_first_and_the_last_run_date():
    rows = [
        {
            "meta": {
                "model_id": "a",
                "reasoning_effort": "low",
                "started_at": "2026-12-04T01:00:00Z",
            }
        },
        {
            "meta": {
                "model_id": "a",
                "reasoning_effort": "low",
                "started_at": "2026-12-03T23:00:00Z",
            }
        },
    ]
    found = SIM.provenance(rows)
    assert (found["first_run"], found["last_run"]) == ("2026-12-03", "2026-12-04")


# --- the guards on the stored numbers ---


def adaptive_stub(k_by_box):
    return {
        "sets": {
            "n1": {
                "boxes": [
                    {"id": box_id, "label": "positive", "methods": {"bo_seq": {"k": k, "n": 300}}}
                    for box_id, k in k_by_box.items()
                ]
                + [{"id": "e21", "label": "negative", "methods": {"bo_seq": {"k": 0, "n": 300}}}]
            }
        }
    }


def test_the_reproduction_guard_accepts_equal_counts_and_names_the_box_that_differs():
    controls = [{"id": "e01", "bo_sobol": 12, "n": 300}, {"id": "e02", "bo_sobol": 290, "n": 300}]
    SIM.assert_reproduces_adaptive("n1", controls, adaptive_stub({"e01": 12, "e02": 290}))
    with pytest.raises(SIM.ReproductionError, match="e02"):
        SIM.assert_reproduces_adaptive("n1", controls, adaptive_stub({"e01": 12, "e02": 291}))


def test_the_reproduction_guard_refuses_other_boxes_and_other_seed_counts():
    controls = [{"id": "e01", "bo_sobol": 12, "n": 300}]
    with pytest.raises(SIM.ReproductionError, match="boxes"):
        SIM.assert_reproduces_adaptive("n1", controls, adaptive_stub({"e01": 12, "e02": 3}))
    with pytest.raises(SIM.ReproductionError, match="seeds"):
        SIM.assert_reproduces_adaptive(
            "n1", [{"id": "e01", "bo_sobol": 12, "n": 299}], adaptive_stub({"e01": 12})
        )


def test_the_analyst_guard_accepts_the_committed_counts_and_refuses_a_count_off_by_one():
    rows = [{"analyst_hit": True}] * 86 + [{"analyst_hit": False}] * 11
    SIM.assert_matches_analyst("n1", "S", rows)
    with pytest.raises(SIM.ReproductionError, match="analyst"):
        SIM.assert_matches_analyst("n1", "S", rows[:-1] + [{"analyst_hit": True}])
    with pytest.raises(SIM.ReproductionError, match="analyst"):
        SIM.assert_matches_analyst("n1", "S", rows[1:])


# --- the results file ---


def tiny_results():
    return {
        "schema": 1,
        "config": {"budget": 24, "seeds_per_run": {"n1": 60}},
        "config_sha256": "0" * 64,
        "sets": {
            "n1": {
                "ensemble": "x.json",
                "controls": [
                    {"id": "e01", "n": 3, "bo_sobol": 1},
                    {"id": "e02", "n": 3, "bo_sobol": 2},
                ],
                "arms": {"S": {"runs": [{"run": 1, "bo_k": 2}], "check": {"poses": 8}}},
            }
        },
    }


def test_the_rendered_results_read_back_as_the_same_data_and_end_with_a_newline():
    results = tiny_results()
    text = SIM.render_results(results)
    assert json.loads(text) == results
    assert text.endswith("}\n") and text == SIM.render_results(copy.deepcopy(results))


def test_the_rendered_results_put_one_row_per_line():
    lines = SIM.render_results(tiny_results()).splitlines()
    assert sum(1 for line in lines if '"id": "e01"' in line) == 1
    assert sum(1 for line in lines if '"id": "e02"' in line) == 1


def test_the_rendered_results_refuse_a_non_finite_number():
    results = tiny_results()
    results["sets"]["n1"]["controls"][0]["bo_sobol"] = float("nan")
    with pytest.raises(ValueError):
        SIM.render_results(results)


# --- the guards of the module ---


def test_the_module_imports_no_kernel_no_model_and_no_network_library():
    forbidden = {
        "build123d",
        "OCP",
        "cadquery",
        "strands",
        "openai",
        "httpx",
        "requests",
        "socket",
        "urllib",
        "aiohttp",
        "tolerance_arena",
    }
    tree = ast.parse((ROOT / "scripts" / "seeded_optimizer_sim.py").read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert imported.isdisjoint(forbidden), imported & forbidden


def test_importing_the_module_and_running_it_loads_no_cad_kernel():
    script = ROOT / "scripts" / "seeded_optimizer_sim.py"
    code = (
        "import importlib.util, sys\n"
        f"spec = importlib.util.spec_from_file_location('m', {str(script)!r})\n"
        "module = importlib.util.module_from_spec(spec)\n"
        "spec.loader.exec_module(module)\n"
        f"module.run_control('bo', 'random', (0.0, 90.0, -1.2, 1.2), 1)\n"
        "bad = [n for n in ('build123d', 'OCP', 'cadquery') if n in sys.modules]\n"
        "print('KERNEL', bad)\n"
    )
    env = {"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1"}
    out = subprocess.run(
        [sys.executable, "-I", "-c", code], capture_output=True, text=True, env=env, check=True
    )
    assert out.stdout.strip() == "KERNEL []"


def test_a_run_opens_no_socket(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("the simulation opened a socket")

    monkeypatch.setattr(socket, "socket", forbidden)
    assert len(SIM.run_hybrid("bo", BOX_E01, stored_results(), 0)["poses"]) == 24
