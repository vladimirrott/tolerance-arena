# SPDX-License-Identifier: EUPL-1.2
"""The adaptive no-model baselines (scripts/eval_baselines_adaptive.py).

Four methods share the analyst's budget of 24 poses per box and see the gap of their own earlier
poses only: differential evolution, batch and sequential Bayesian optimisation and a multistart
Nelder-Mead. The tests need the analytic oracle and numpy. No kernel, model or network is involved.
"""

from __future__ import annotations

import ast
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


SCRIPT = ROOT / "scripts" / "eval_baselines_adaptive.py"
AD = load_module("eval_baselines_adaptive")
GEN = load_module("make_eval_ensemble")

FULL = (0.0, 90.0, -1.2, 1.2)
NARROW = (40.0, 50.0, -0.6, 0.1)
CORNER = (80.0, 90.0, 1.0, 1.2)
BOXES = (FULL, NARROW, CORNER)


def bowl(angle_deg: float, offset_mm: float) -> float:
    """A smooth toy gap with its minimum 1.0 at 60 degrees and 0.3 mm."""
    return 1.0 + 5.0 * ((angle_deg - 60.0) / 90.0) ** 2 + 5.0 * ((offset_mm - 0.3) / 2.4) ** 2


def shifted_bowl(angle_deg: float, offset_mm: float) -> float:
    """The same toy gap with its minimum moved to the opposite corner of the full box."""
    return 1.0 + 5.0 * ((angle_deg - 10.0) / 90.0) ** 2 + 5.0 * ((offset_mm + 0.9) / 2.4) ** 2


def ensemble(name: str) -> dict:
    return json.loads((ROOT / AD.SETS[name]).read_text(encoding="utf-8"))


# --- the registered configuration ---


def test_the_registered_budget_batch_seeds_and_methods():
    assert AD.BUDGET == 24
    assert AD.BATCH == 8
    assert AD.SEEDS == 300
    assert AD.N_CANDIDATES == 2048
    assert AD.METHODS == ("de24", "bo_batch", "bo_seq", "local_multistart")
    assert set(AD.SHAPE) == set(AD.METHODS)
    assert AD.SHAPE["de24"] == AD.SHAPE["bo_batch"] == "batches of 8"
    assert AD.SHAPE["bo_seq"] == AD.SHAPE["local_multistart"] == "sequential"


def test_the_sets_name_the_three_ensembles_of_the_comparison():
    assert AD.SETS == {
        "n1": "assets/evaluation/v5/needle-ensemble.json",
        "e1": "assets/evaluation/v5/ensemble.json",
        "v4": "assets/evaluation/v4/ensemble.json",
    }
    for name in AD.SETS:
        assert len(ensemble(name)["boxes"]) == 40


def test_the_config_names_every_setting_and_hashes_to_one_value():
    config = AD.config()
    for key in ("budget", "batch", "seeds", "candidates", "length_scales", "jitter", "lie"):
        assert key in config
    assert AD.config_sha256() == AD.config_sha256()
    assert len(AD.config_sha256()) == 64


# --- the hit rule ---


def test_a_hit_is_a_gap_the_verifier_would_call_violated():
    assert AD.is_hit(1.5 - 2e-5)
    assert AD.is_hit(0.8)
    assert not AD.is_hit(1.5 - 1e-5)  # inside the ambiguity band: indeterminate
    assert not AD.is_hit(1.5)
    assert not AD.is_hit(2.0)


# --- the pose log: the cap and the clip live in one place ---


def test_the_pose_log_measures_24_poses_and_refuses_the_25th():
    log = AD.PoseLog(FULL, bowl)
    for _ in range(24):
        log.measure(np.array([0.5, 0.5]))
    assert log.used == 24
    with pytest.raises(RuntimeError, match="budget"):
        log.measure(np.array([0.5, 0.5]))
    assert log.used == 24 and len(log.gaps) == 24


def test_the_pose_log_clips_a_point_outside_the_unit_square_into_the_box():
    log = AD.PoseLog(NARROW, bowl)
    clipped, gap = log.measure(np.array([-0.7, 1.9]))
    assert tuple(clipped) == (0.0, 1.0)
    assert log.poses[-1] == (NARROW[0], NARROW[3])
    assert gap == bowl(NARROW[0], NARROW[3])


def test_the_pose_log_keeps_every_point_of_the_unit_square_inside_every_box_of_the_ensembles():
    rng = np.random.default_rng(0)
    corners = np.array([[0.0, 0.0], [0.0, 1.0], [1.0, 0.0], [1.0, 1.0]])
    samples = np.vstack([corners, rng.random((400, 2)), 1 - 1e-16 * rng.random((10, 2))])
    for name in AD.SETS:
        for entry in ensemble(name)["boxes"]:
            a0, a1, o0, o1 = entry["box"]
            log = AD.PoseLog(entry["box"], lambda a, o: 1.0, budget=len(samples))
            for point in samples:
                log.measure(point)
            assert all(a0 <= a <= a1 and o0 <= o <= o1 for a, o in log.poses), entry["id"]


def test_the_pose_log_maps_the_unit_square_onto_the_box():
    log = AD.PoseLog(NARROW, bowl)
    log.measure(np.array([0.5, 0.25]))
    angle, offset = log.poses[0]
    assert angle == pytest.approx(45.0)
    assert offset == pytest.approx(-0.6 + 0.25 * 0.7)


def test_the_pose_log_refuses_a_non_finite_point():
    log = AD.PoseLog(FULL, bowl)
    with pytest.raises(ValueError):
        log.measure(np.array([float("nan"), 0.5]))
    with pytest.raises(ValueError):
        log.measure(np.array([0.5, float("inf")]))
    assert log.used == 0


# --- every method: cap, clip, determinism, seeds ---


@pytest.mark.parametrize("method", AD.METHODS)
@pytest.mark.parametrize("box", BOXES)
def test_each_method_uses_exactly_24_poses_inside_the_box(method, box):
    a0, a1, o0, o1 = box
    for seed in range(6):
        run = AD.run_method(method, box, seed)
        assert run["evaluations"] == len(run["poses"]) == len(run["gaps"]) == 24
        for angle, offset in run["poses"]:
            assert a0 <= angle <= a1 and o0 <= offset <= o1


@pytest.mark.parametrize("method", AD.METHODS)
def test_each_method_stays_inside_a_box_when_the_minimum_lies_outside_it(method):
    # The toy minimum is outside the narrow box, so a local search pushes against its wall.
    a0, a1, o0, o1 = NARROW
    for seed in range(12):
        run = AD.run_method(
            method, NARROW, seed, oracle=lambda a, o: 1.0 + abs(a - 90) + abs(o - 3)
        )
        assert len(run["poses"]) == 24
        assert all(a0 <= a <= a1 and o0 <= o <= o1 for a, o in run["poses"])


@pytest.mark.parametrize("method", AD.METHODS)
def test_a_seed_gives_the_same_run_twice(method):
    first = AD.run_method(method, FULL, 11)
    second = AD.run_method(method, FULL, 11)
    assert first == second


@pytest.mark.parametrize("method", AD.METHODS)
def test_different_seeds_give_different_runs(method):
    runs = [AD.run_method(method, FULL, seed)["poses"] for seed in range(5)]
    assert len({tuple(poses) for poses in runs}) == 5


@pytest.mark.parametrize("method", AD.METHODS)
def test_a_run_reports_its_smallest_gap_its_hit_and_the_pose_of_its_first_hit(method):
    run = AD.run_method(method, FULL, 3)
    assert run["min_gap_mm"] == min(run["gaps"])
    assert run["hit"] == AD.is_hit(run["min_gap_mm"])
    hits = [i + 1 for i, gap in enumerate(run["gaps"]) if AD.is_hit(gap)]
    assert run["first_hit"] == (hits[0] if hits else None)


@pytest.mark.parametrize("method", AD.METHODS)
def test_a_run_measures_exactly_the_poses_it_logs_and_in_order(method):
    seen: list[tuple[float, float]] = []

    def spy(angle: float, offset: float) -> float:
        seen.append((angle, offset))
        return bowl(angle, offset)

    run = AD.run_method(method, FULL, 2, oracle=spy)
    assert seen == run["poses"]
    assert run["gaps"] == [bowl(a, o) for a, o in run["poses"]]


def test_an_unknown_method_is_refused():
    with pytest.raises(ValueError, match="unknown method"):
        AD.run_method("grid", FULL, 0)


# --- adaptivity and the interaction shape ---


@pytest.mark.parametrize("method", AD.METHODS)
def test_a_method_reads_the_gaps_it_measured(method):
    # Two toy gaps with their minima in opposite corners: a method that ignores its gaps cannot
    # tell them apart, so its later poses would agree. The first poses cannot differ, because no
    # gap has come back yet.
    one = AD.run_method(method, FULL, 4, oracle=bowl)["poses"]
    two = AD.run_method(method, FULL, 4, oracle=shifted_bowl)["poses"]
    assert one[:3] == two[:3]
    assert one[3:] != two[3:]
    assert one[8:] != two[8:]


def blind_after(first: int):
    """A gap equal to the bowl on the first ``first`` poses of a run and shifted elsewhere."""

    def make(reference: list[tuple[float, float]]):
        known = set(reference[:first])

        def oracle(angle: float, offset: float) -> float:
            return bowl(angle, offset) if (angle, offset) in known else shifted_bowl(angle, offset)

        return oracle

    return make


@pytest.mark.parametrize("method", ["de24", "bo_batch"])
def test_the_batch_methods_choose_a_round_from_the_earlier_rounds_only(method):
    # Two oracles that agree on the first 8 poses and disagree afterwards: poses 9 to 16 come from
    # the first round alone, so they agree. The third round sees the second one, so it differs.
    reference = AD.run_method(method, FULL, 5, oracle=bowl)["poses"]
    oracle = blind_after(8)(reference)
    changed = AD.run_method(method, FULL, 5, oracle=oracle)["poses"]
    assert changed[:16] == reference[:16]
    assert changed[16:] != reference[16:]


def test_the_sequential_method_chooses_every_pose_from_the_one_before():
    reference = AD.run_method("bo_seq", FULL, 5, oracle=bowl)["poses"]
    oracle = blind_after(8)(reference)
    changed = AD.run_method("bo_seq", FULL, 5, oracle=oracle)["poses"]
    assert changed[:9] == reference[:9]
    assert changed[9:] != reference[9:]


def test_the_two_bayesian_methods_share_their_first_round_for_one_seed():
    batch = AD.run_method("bo_batch", FULL, 9)["poses"]
    sequential = AD.run_method("bo_seq", FULL, 9)["poses"]
    assert batch[:8] == sequential[:8]


def unit_coordinates(box, poses):
    a0, a1, o0, o1 = box
    return np.array([[(a - a0) / (a1 - a0), (o - o0) / (o1 - o0)] for a, o in poses])


def test_the_first_generation_of_differential_evolution_is_a_latin_hypercube():
    for seed in range(5):
        poses = AD.run_method("de24", FULL, seed, oracle=bowl)["poses"][:8]
        cells = np.floor(unit_coordinates(FULL, poses) * 8).astype(int)
        assert sorted(cells[:, 0]) == list(range(8))
        assert sorted(cells[:, 1]) == list(range(8))


def test_each_multistart_simplex_opens_with_a_start_and_a_step_along_each_axis():
    run = AD.run_method("local_multistart", FULL, 7, oracle=bowl)
    units = unit_coordinates(FULL, run["poses"])
    for start in range(AD.NM_STARTS):
        base = units[start * AD.NM_START_BUDGET]
        along_angle = units[start * AD.NM_START_BUDGET + 1] - base
        along_offset = units[start * AD.NM_START_BUDGET + 2] - base
        assert abs(abs(along_angle[0]) - AD.NM_STEP) < 1e-9 and abs(along_angle[1]) < 1e-9
        assert abs(abs(along_offset[1]) - AD.NM_STEP) < 1e-9 and abs(along_offset[0]) < 1e-9


def test_the_multistart_runs_four_starts_of_six_poses():
    run = AD.run_method("local_multistart", FULL, 7)
    assert AD.NM_STARTS == 4 and AD.NM_START_BUDGET == 6
    assert AD.NM_STARTS * AD.NM_START_BUDGET == 24
    assert len(run["poses"]) == 24


def test_the_multistart_starts_are_four_distinct_scrambled_sobol_points():
    run = AD.run_method("local_multistart", FULL, 7)
    starts = [run["poses"][i * 6] for i in range(4)]
    assert len(set(starts)) == 4


# --- Bayesian optimisation: the batch rule and the acquisition ---


def toy_observations(count: int = 8):
    rng = np.random.default_rng(3)
    x = rng.random((count, 2))
    y = np.array([bowl(90.0 * a, -1.2 + 2.4 * b) for a, b in x])
    return x, y


def spread(points: np.ndarray) -> float:
    return float(
        np.mean([np.linalg.norm(a - b) for i, a in enumerate(points) for b in points[i + 1 :]])
    )


def test_a_batch_has_the_requested_size_and_no_repeated_candidate():
    x, y = toy_observations()
    candidates = AD.candidate_points(0)
    assert candidates.shape == (2048, 2)
    batch = AD.select_batch(x, y, candidates, 8)
    assert len(batch) == 8 and len(set(batch)) == 8
    assert all(0 <= index < 2048 for index in batch)


def test_the_constant_liar_spreads_a_batch_out():
    x, y = toy_observations()
    candidates = AD.candidate_points(0)
    with_lie = AD.select_batch(x, y, candidates, 8, constant_liar=True)
    without = AD.select_batch(x, y, candidates, 8, constant_liar=False)
    assert with_lie != without
    assert spread(candidates[with_lie]) > 1.3 * spread(candidates[without])


def test_a_single_pick_does_not_depend_on_the_constant_liar():
    x, y = toy_observations()
    candidates = AD.candidate_points(0)
    assert AD.select_batch(x, y, candidates, 1, constant_liar=True) == AD.select_batch(
        x, y, candidates, 1, constant_liar=False
    )


def test_the_first_pick_of_a_batch_is_the_pick_of_a_sequential_step():
    x, y = toy_observations()
    candidates = AD.candidate_points(0)
    assert AD.select_batch(x, y, candidates, 8)[0] == AD.select_batch(x, y, candidates, 1)[0]


def test_expected_improvement_minimises_the_gap():
    # Observations on a bowl with its minimum at (0.5, 0.5): the next pick lies near it, and it
    # would lie near a corner if the rule maximised the gap.
    rng = np.random.default_rng(1)
    x = rng.random((10, 2))
    y = ((x - 0.5) ** 2).sum(axis=1)
    candidates = AD.candidate_points(1)
    pick = candidates[AD.select_batch(x, y, candidates, 1)[0]]
    assert np.linalg.norm(pick - 0.5) < 0.25


def test_a_batch_is_the_same_for_the_same_inputs():
    x, y = toy_observations()
    candidates = AD.candidate_points(2)
    assert AD.select_batch(x, y, candidates, 8) == AD.select_batch(x, y, candidates, 8)


def test_the_candidates_depend_on_the_seed_and_lie_in_the_unit_square():
    one, two = AD.candidate_points(0), AD.candidate_points(1)
    assert not np.array_equal(one, two)
    assert np.all((one >= 0) & (one <= 1))


def direct_posterior(x, z, candidates, length):
    def kernel(a, b):
        squared = ((a[:, None, :] - b[None, :, :]) ** 2).sum(axis=2)
        return np.exp(-0.5 * squared / length**2)

    inverse = np.linalg.inv(kernel(x, x) + AD.JITTER * np.eye(len(x)))
    cross = kernel(candidates, x)
    mean = cross @ inverse @ z
    variance = 1.0 - np.einsum("ij,jk,ik->i", cross, inverse, cross)
    return mean, np.sqrt(np.maximum(variance, AD.VARIANCE_FLOOR))


@pytest.mark.parametrize("length", AD.LENGTH_SCALES)
def test_the_incremental_process_matches_a_direct_gaussian_process(length):
    rng = np.random.default_rng(8)
    x, candidates = rng.random((12, 2)), rng.random((60, 2))
    z = rng.standard_normal(12)
    process = AD._Process(candidates, length, 12)
    for point in x:
        process.add(point)
    mean, deviation = process.moments(z)
    expected_mean, expected_deviation = direct_posterior(x, z, candidates, length)
    assert np.allclose(mean, expected_mean, atol=1e-6)
    assert np.allclose(deviation, expected_deviation, atol=1e-6)


def test_the_posterior_interpolates_a_measured_point():
    rng = np.random.default_rng(9)
    x = rng.random((6, 2))
    z = rng.standard_normal(6)
    process = AD._Process(x, 0.3, 6)
    for point in x:
        process.add(point)
    mean, deviation = process.moments(z)
    assert np.allclose(mean, z, atol=1e-3)
    assert np.all(deviation < 1e-2)


def test_the_sequential_method_repeats_single_expected_improvement_picks():
    for seed in (0, 1, 2):
        log = AD.PoseLog(FULL, bowl)
        points, gaps = [], []
        for point in AD.initial_points(seed):
            unit, gap = log.measure(point)
            points.append(unit)
            gaps.append(gap)
        candidates = AD.candidate_points(seed)
        for _ in range(16):
            pick = AD.select_batch(np.array(points), np.array(gaps), candidates, 1)[0]
            unit, gap = log.measure(candidates[pick])
            points.append(unit)
            gaps.append(gap)
        assert log.poses == AD.run_method("bo_seq", FULL, seed, oracle=bowl)["poses"]


def test_the_batch_method_repeats_two_batches_of_eight_constant_liar_picks():
    for seed in (0, 1, 2):
        log = AD.PoseLog(FULL, bowl)
        points, gaps = [], []
        for point in AD.initial_points(seed):
            unit, gap = log.measure(point)
            points.append(unit)
            gaps.append(gap)
        candidates = AD.candidate_points(seed)
        for _ in range(2):
            batch = AD.select_batch(np.array(points), np.array(gaps), candidates, 8)
            for pick in batch:
                unit, gap = log.measure(candidates[pick])
                points.append(unit)
                gaps.append(gap)
        assert log.poses == AD.run_method("bo_batch", FULL, seed, oracle=bowl)["poses"]


def test_the_gp_prefers_the_length_scale_that_explains_a_smooth_function():
    rng = np.random.default_rng(5)
    x = rng.random((20, 2))
    smooth = np.sin(1.5 * x[:, 0]) + x[:, 1]
    rough = rng.standard_normal(20)
    assert AD.best_length_scale(x, (smooth - smooth.mean()) / smooth.std()) >= 0.6
    assert AD.best_length_scale(x, (rough - rough.mean()) / rough.std()) <= 0.3


def test_the_bayesian_methods_beat_random_search_on_a_smooth_toy_gap():
    # Median best gap over seeds on the bowl, 24 poses each. Random uniform search is the control.
    def random_best(seed: int) -> float:
        rng = np.random.default_rng(1000 + seed)
        return min(bowl(90 * u, -1.2 + 2.4 * v) for u, v in rng.random((24, 2)))

    control = float(np.median([random_best(seed) for seed in range(20)]))
    for method in ("bo_batch", "bo_seq"):
        best = [min(AD.run_method(method, FULL, s, oracle=bowl)["gaps"]) for s in range(20)]
        assert float(np.median(best)) < control


# --- one box, many seeds ---


def test_a_box_summary_counts_seeds_and_hits_for_every_method():
    box = ensemble("e1")["boxes"][0]["box"]
    summary = AD.evaluate_box(box, seeds=7)
    assert set(summary) == set(AD.METHODS)
    for method, entry in summary.items():
        assert entry["n"] == 7 and 0 <= entry["k"] <= 7, method
        assert entry["poses_min"] == entry["poses_max"] == 24
        assert sum(entry["first_hit_counts"]) == entry["k"]
        assert len(entry["first_hit_counts"]) == 24
        assert entry["min_gap_mm"] <= entry["mean_best_gap_mm"]


def test_a_box_summary_is_the_same_twice_and_follows_the_seed_count():
    box = ensemble("e1")["boxes"][0]["box"]
    assert AD.evaluate_box(box, seeds=4) == AD.evaluate_box(box, seeds=4)
    assert AD.evaluate_box(box, seeds=4)["de24"]["n"] == 4
    assert AD.evaluate_box(box, seeds=9)["de24"]["n"] == 9


def test_a_box_summary_counts_a_hit_when_a_seed_reaches_a_violated_pose():
    summary = AD.evaluate_box(FULL, seeds=5, oracle=lambda a, o: 0.5)
    for entry in summary.values():
        assert entry["k"] == 5 and entry["first_hit_counts"][0] == 5


def test_a_box_summary_rounds_gaps_to_nine_decimals():
    summary = AD.evaluate_box(FULL, seeds=3, oracle=bowl)
    for entry in summary.values():
        assert entry["min_gap_mm"] == round(entry["min_gap_mm"], 9)
        assert entry["mean_best_gap_mm"] == round(entry["mean_best_gap_mm"], 9)


# --- the negative boxes: a hit there is a disagreement with the oracle ---


def test_the_guard_refuses_a_hit_on_a_negative_box():
    row = {"id": "e07", "label": "negative", "methods": {"de24": {"k": 1, "n": 300}}}
    with pytest.raises(AD.NegativeBoxHit, match="e07"):
        AD.assert_no_negative_hit(row)


def test_the_guard_names_the_method_that_hit():
    row = {
        "id": "e09",
        "label": "negative",
        "methods": {"de24": {"k": 0, "n": 300}, "bo_seq": {"k": 2, "n": 300}},
    }
    with pytest.raises(AD.NegativeBoxHit, match="bo_seq"):
        AD.assert_no_negative_hit(row)


def test_the_guard_allows_hits_on_a_positive_box_and_no_hit_on_a_negative_box():
    AD.assert_no_negative_hit(
        {"id": "e01", "label": "positive", "methods": {"de24": {"k": 40, "n": 300}}}
    )
    AD.assert_no_negative_hit(
        {"id": "e02", "label": "negative", "methods": {"de24": {"k": 0, "n": 300}}}
    )


def test_the_guard_checks_reference_methods_too():
    row = {
        "id": "e03",
        "label": "negative",
        "methods": {"de24": {"k": 0, "n": 3}},
        "reference": {"sobol": {"k": 1, "n": 3}},
    }
    with pytest.raises(AD.NegativeBoxHit, match="sobol"):
        AD.assert_no_negative_hit(row)


def test_an_ensemble_run_fails_loudly_when_the_oracle_says_a_negative_box_is_hit():
    tiny = {
        "boxes": [
            {"id": "e01", "label": "positive", "box": list(FULL), "oracle_min_gap_mm": 0.5},
            {"id": "e02", "label": "negative", "box": list(NARROW), "oracle_min_gap_mm": 2.0},
        ]
    }
    with pytest.raises(AD.NegativeBoxHit, match="e02"):
        AD.evaluate_ensemble(tiny, seeds=2, oracle=lambda a, o: 0.5)


def test_no_method_reports_a_hit_on_a_negative_box_of_the_real_ensembles():
    for name in AD.SETS:
        negatives = [e for e in ensemble(name)["boxes"] if e["label"] == "negative"]
        for entry in negatives[:3]:
            for method, summary in AD.evaluate_box(entry["box"], seeds=6).items():
                assert summary["k"] == 0, (name, entry["id"], method)


def test_workers_change_no_number_and_keep_the_box_order():
    data = ensemble("e1")
    sample = {"boxes": data["boxes"][:3] + data["boxes"][20:23]}
    serial = AD.evaluate_ensemble(sample, seeds=3)
    assert AD.evaluate_ensemble(sample, seeds=3, jobs=2) == serial
    assert AD.evaluate_ensemble(sample, seeds=3, jobs=4) == serial
    assert [row["id"] for row in serial] == [e["id"] for e in sample["boxes"]]


def test_a_failing_worker_stops_the_run_and_no_partial_result_comes_back():
    def broken(item: int) -> int:
        if item == 3:
            raise RuntimeError("worker failure")
        return item * 2

    assert AD._parallel_map(broken, [1, 2, 4], 2) == [2, 4, 8]
    with pytest.raises(RuntimeError, match="workers failed"):
        AD._parallel_map(broken, [1, 2, 3, 4], 2)


def test_a_hit_on_a_negative_box_stops_a_run_with_workers_too():
    tiny = {
        "boxes": [
            {"id": "e01", "label": "positive", "box": list(FULL), "oracle_min_gap_mm": 0.5},
            {"id": "e02", "label": "negative", "box": list(NARROW), "oracle_min_gap_mm": 2.0},
        ]
    }
    with pytest.raises(AD.NegativeBoxHit, match="e02"):
        AD.evaluate_ensemble(tiny, seeds=2, oracle=lambda a, o: 0.5, jobs=2)


def test_an_ensemble_run_keeps_box_order_labels_and_kinds():
    data = ensemble("n1")
    sample = {"boxes": data["boxes"][:2] + data["boxes"][20:22]}
    rows = AD.evaluate_ensemble(sample, seeds=2)
    assert [r["id"] for r in rows] == [e["id"] for e in sample["boxes"]]
    assert [r["label"] for r in rows] == ["positive", "positive", "negative", "negative"]
    assert [r["kind"] for r in rows] == ["needle", "needle", "near_miss", "near_miss"]
    assert all(set(r["methods"]) == set(AD.METHODS) for r in rows)
    assert all("reference" in r for r in rows[:2])
    assert all("reference" not in r for r in rows[2:])


def test_a_reference_row_reproduces_the_published_seeded_baselines():
    # Same seeds and boxes as scripts/eval_baselines.py, so the counts of the v5 report must match:
    # box e01 of the e1 ensemble under random, Sobol and the repo's differential evolution.
    base = load_module("eval_baselines")
    box = ensemble("e1")["boxes"][0]["box"]
    reference = AD.reference_box(box, seeds=40)
    drawn = base.random_draws(box, seeds=range(40))
    assert reference["random"]["k"] == drawn["k"] and reference["random"]["n"] == 40
    assert reference["sobol"]["k"] == sum(base.sobol_run(box, s)["hit"] for s in range(40))
    assert reference["de_repo"]["k"] == sum(
        base.differential_evolution_run(box, s)["hit"] for s in range(40)
    )


# --- the module is offline and kernel free ---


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
    tree = ast.parse((ROOT / "scripts" / "eval_baselines_adaptive.py").read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert imported.isdisjoint(forbidden), imported & forbidden


def test_importing_the_module_loads_no_cad_kernel():
    code = (
        "import importlib.util, sys\n"
        f"spec = importlib.util.spec_from_file_location('m', {str(SCRIPT)!r})\n"
        "module = importlib.util.module_from_spec(spec)\n"
        "spec.loader.exec_module(module)\n"
        "module.run_method('bo_batch', (0.0, 90.0, -1.2, 1.2), 0)\n"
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
        raise AssertionError("the baselines opened a socket")

    monkeypatch.setattr(socket, "socket", forbidden)
    for method in AD.METHODS:
        AD.run_method(method, FULL, 0)
