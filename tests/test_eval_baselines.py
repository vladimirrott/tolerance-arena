# SPDX-License-Identifier: EUPL-1.2
"""The equal-budget no-model baselines of the v4 rung (scripts/eval_baselines.py).

The golden numbers come from the development script runs/explore/baselines.py of 2026-12-03, which
the registration says these baselines mirror. The tests need only the analytic oracle.
"""

from __future__ import annotations

import importlib.util
import math
import random
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
ENSEMBLE = ROOT / "assets" / "evaluation" / "v4" / "ensemble.json"


def load_module(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


BASE = load_module("eval_baselines")
GEN = load_module("make_eval_ensemble")

# name: (box, grid24 smallest gap, scripted evaluations, scripted smallest gap, random24 hit % of
# 400 seeds), as printed by runs/explore/baselines.py.
GOLDEN = {
    "full": ((0, 90, -1.2, 1.2), 1.672, 18, 0.800, 32.5),
    "off": ((0, 60, -1.2, 1.2), 0.905, 16, 0.800, 42.2),
    "p1": ((35, 55, -1.2, 0.0), 0.847, 18, 0.800, 97.8),
    "p2": ((44, 90, -1.2, -0.5), 0.857, 14, 0.857, 86.5),
    "p3": ((10, 46, -1.2, 0.0), 0.857, 14, 0.857, 72.2),
    "p4": ((40, 50, -1.2, 1.2), 0.800, 18, 0.800, 97.8),
    "n1": ((0, 30, -1.2, 1.2), 8.048, 14, 8.048, 0.0),
    "n2": ((30, 90, 0.0, 1.2), 2.086, 18, 2.000, 0.0),
    "n3": ((49, 60, -1.2, -0.5), 1.637, 14, 1.637, 0.0),
    "n4": ((40, 50, -0.4, 1.2), 1.610, 18, 1.600, 0.0),
    "n5": ((0, 90, 0.0, 1.2), 2.736, 18, 2.000, 0.0),
}


@pytest.mark.parametrize("name", sorted(GOLDEN))
def test_the_baselines_reproduce_the_development_script(name):
    box, grid_gap, evaluations, proc_gap, random_percent = GOLDEN[name]
    grid = BASE.aspect_matched_grid(box)
    assert round(grid["min_gap_mm"], 3) == grid_gap
    procedure = BASE.scripted_procedure(box)
    assert procedure["evaluations"] == evaluations
    assert round(procedure["min_gap_mm"], 3) == proc_gap
    drawn = BASE.random_draws(box, seeds=range(400))
    assert round(100 * drawn["k"] / drawn["n"], 1) == random_percent


def test_the_default_budget_is_24_evaluations_and_300_seeds():
    assert BASE.EVALUATION_BUDGET == 24
    assert BASE.RANDOM_SEEDS == 300
    drawn = BASE.random_draws((0, 90, -1.2, 1.2))
    assert drawn["n"] == 300 and drawn["evaluations_per_seed"] == 24


def test_a_hit_is_a_gap_the_verifier_would_call_violated():
    assert BASE.is_hit(1.5 - 2e-5)
    assert not BASE.is_hit(1.5 - 1e-5)  # inside the ambiguity band: indeterminate
    assert not BASE.is_hit(1.5)
    assert not BASE.is_hit(2.0)


@pytest.mark.parametrize("name", sorted(GOLDEN))
def test_no_baseline_exceeds_the_evaluation_budget(name):
    box = GOLDEN[name][0]
    grid = BASE.aspect_matched_grid(box)
    assert grid["evaluations"] == grid["rows"] * grid["cols"] <= 24
    assert BASE.scripted_procedure(box)["evaluations"] <= 24


def test_the_grid_is_the_one_whose_aspect_is_closest_to_the_box():
    # A wide box (90 degrees by 2.4 mm) takes the grid with the most rows, a tall one the fewest.
    wide = BASE.aspect_matched_grid((0, 90, -1.2, 1.2))
    narrow = BASE.aspect_matched_grid((40, 50, -1.2, 1.2))
    assert (wide["rows"], wide["cols"]) == (12, 2)
    assert narrow["rows"] < wide["rows"]
    for box in ((0, 90, -1.2, 1.2), (40, 50, -1.2, 1.2), (10, 46, -1.2, 0.0)):
        chosen = BASE.aspect_matched_grid(box)
        a0, a1, o0, o1 = box
        errors = {
            (rows, 24 // rows): abs(
                math.log((a1 - a0 + 1e-9) / (o1 - o0 + 1e-9)) - math.log(rows / (24 // rows))
            )
            for rows in range(2, 13)
            if 24 // rows >= 2
        }
        best = min(errors.values())
        assert errors[(chosen["rows"], chosen["cols"])] == best


def test_a_grid_tie_goes_to_the_smaller_measured_gap(monkeypatch):
    # With every aspect error equal, all grids tie, and the registration says the smaller
    # measured gap wins. The box is the one where the candidate grids differ most in gap.
    box = (0.0, 90.0, -1.2, 1.2)
    gaps = []
    for rows in range(2, 13):
        cols = 24 // rows
        if cols < 2:
            continue
        points = [
            (
                box[0] + (box[1] - box[0]) * i / (rows - 1),
                box[2] + (box[3] - box[2]) * j / (cols - 1),
            )
            for i in range(rows)
            for j in range(cols)
        ]
        gaps.append(min(GEN.gap_mm(*point) for point in points))
    assert min(gaps) < max(gaps)
    flat = types.SimpleNamespace(log=lambda value: 0.0)
    monkeypatch.setattr(BASE, "math", flat)
    assert BASE.aspect_matched_grid(box)["min_gap_mm"] == min(gaps)


def _row(*, grid, procedure, random_k):
    return {
        "grid": {"hit": grid},
        "procedure": {"hit": procedure},
        "random": {"k": random_k, "n": 300},
        "sobol": {"k": 0, "n": 300},
        "differential_evolution": {"k": 0, "n": 300},
    }


def test_the_best_baseline_is_the_highest_of_the_three_rates():
    rows = [
        _row(grid=False, procedure=False, random_k=240),
        _row(grid=False, procedure=False, random_k=60),
    ]
    pooled = BASE._pool(rows)
    assert pooled["random"] == {"k": 300, "n": 600}
    assert pooled["best"] == 0.5  # only the random baseline hits
    rows = [
        _row(grid=True, procedure=False, random_k=0),
        _row(grid=True, procedure=False, random_k=0),
    ]
    assert BASE._pool(rows)["best"] == 1.0
    rows = [
        _row(grid=False, procedure=True, random_k=0),
        _row(grid=False, procedure=False, random_k=0),
    ]
    assert BASE._pool(rows)["best"] == 0.5


def test_the_grid_spans_the_box_corner_to_corner():
    grid = BASE.aspect_matched_grid((10.0, 46.0, -1.2, 0.0))
    angles = sorted({point[0] for point in grid["points"]})
    offsets = sorted({point[1] for point in grid["points"]})
    assert angles[0] == 10.0 and angles[-1] == 46.0
    assert offsets[0] == -1.2 and offsets[-1] == 0.0
    assert len(grid["points"]) == grid["evaluations"]


def test_the_scripted_procedure_is_corners_and_midpoints_then_two_rings_around_the_minimum():
    box = (20.0, 80.0, -1.0, 1.0)
    procedure = BASE.scripted_procedure(box)
    a0, a1, o0, o1 = box
    first = [
        (a0, o0),
        (a0, o1),
        (a1, o0),
        (a1, o1),
        (a0, 0.0),
        (a1, 0.0),
        (50.0, o0),
        (50.0, o1),
    ]
    assert procedure["points"][:8] == first
    assert 8 < procedure["evaluations"] <= 24
    assert all(a0 <= a <= a1 and o0 <= o <= o1 for a, o in procedure["points"])
    assert len(set(procedure["points"])) == len(procedure["points"])


def test_the_random_baseline_is_reproducible_and_driven_by_the_seed():
    box = (0, 60, -1.2, 1.2)
    again = BASE.random_draws(box, seeds=range(50))
    assert again == BASE.random_draws(box, seeds=range(50))
    assert BASE.random_draws(box, seeds=range(50, 100)) != again
    rng = random.Random(7)
    expected = min(GEN.gap_mm(rng.uniform(0, 60), rng.uniform(-1.2, 1.2)) for _ in range(24))
    assert BASE.random_min_gap(box, 24, 7) == expected


def test_evaluating_the_committed_ensemble_gives_one_row_per_box_and_split_totals():
    ensemble = GEN.load(ENSEMBLE)
    result = BASE.evaluate_ensemble(ensemble)
    assert len(result["boxes"]) == 40
    assert result["positives"]["boxes"] == 20 and result["negatives"]["boxes"] == 20
    for name in ("grid", "procedure"):
        assert result["positives"][name]["n"] == 20
        assert 0 <= result["positives"][name]["k"] <= 20
    assert result["positives"]["random"]["n"] == 20 * 300
    assert result["positives"]["best"] == max(
        result["positives"][name]["k"] / result["positives"][name]["n"]
        for name in ("grid", "procedure", "random")
    )


def test_no_baseline_hits_a_negative_box():
    # A hit on a negative box would mean the oracle label is wrong, so the count is reported and
    # must read zero for the committed ensemble.
    result = BASE.evaluate_ensemble(GEN.load(ENSEMBLE))
    for name in ("grid", "procedure", "random"):
        assert result["negatives"][name]["k"] == 0


def test_a_box_row_reports_each_baseline_against_its_label():
    ensemble = GEN.load(ENSEMBLE)
    result = BASE.evaluate_ensemble(ensemble)
    for entry, row in zip(ensemble["boxes"], result["boxes"], strict=True):
        assert row["id"] == entry["id"] and row["label"] == entry["label"]
        assert row["grid"]["hit"] == BASE.is_hit(row["grid"]["min_gap_mm"])
        assert row["procedure"]["hit"] == BASE.is_hit(row["procedure"]["min_gap_mm"])
        assert 0 <= row["random"]["k"] <= 300
        assert row["grid"]["min_gap_mm"] >= entry["oracle_min_gap_mm"] - 1e-12
        assert row["procedure"]["min_gap_mm"] >= entry["oracle_min_gap_mm"] - 1e-12


def test_the_cells_a_and_b_boxes_are_scored_the_same_way():
    for name, box in (("full", (0.0, 90.0, -1.2, 1.2)), ("off-lattice", (0.0, 60.0, -1.2, 1.2))):
        row = BASE.evaluate_box(box)
        assert set(row) >= {"box", "grid", "procedure", "random"}
        assert row["random"]["n"] == 300, name


def test_the_lines_name_every_baseline_with_its_wilson_interval():
    result = BASE.evaluate_ensemble(GEN.load(ENSEMBLE))
    text = "\n".join(BASE.format_lines("cell C positives", result["positives"]))
    assert "grid baseline" in text and "scripted procedure baseline" in text
    assert "random baseline" in text and "Wilson 95%" in text
    assert "best baseline hit rate" in text


def test_the_cli_prints_the_ensemble_baselines_and_refuses_a_missing_file(tmp_path, capsys):
    assert BASE.main(["--ensemble", str(ENSEMBLE)]) == 0
    out = capsys.readouterr().out
    assert "cell C positives" in out and "cell C negatives" in out
    assert BASE.main(["--ensemble", str(tmp_path / "missing.json")]) == 2
    assert "!!" in capsys.readouterr().out


@pytest.mark.parametrize("method", ["sobol_run", "differential_evolution_run"])
def test_new_baselines_enforce_budget_and_reproduce_points_over_all_seeds(method, monkeypatch):
    run = getattr(BASE, method)
    original = BASE.GEN.gap_mm
    calls = []

    def measure(angle, offset):
        calls.append((angle, offset))
        return original(angle, offset)

    monkeypatch.setattr(BASE.GEN, "gap_mm", measure)
    for box in ((0, 90, -1.2, 1.2), (40, 50, -0.4, 1.2)):
        for seed in range(300):
            calls.clear()
            result = run(box, seed)
            assert 0 < len(calls) <= 24
            assert result["points"] == calls
            assert result["evaluations"] == len(calls)
            assert result["min_gap_mm"] == min(original(*point) for point in calls)
            if seed == 0:
                calls.clear()
                assert run(box, seed) == result
                assert calls == result["points"]


def test_new_baselines_participate_in_pool_and_claim_rule():
    row = _row(grid=False, procedure=False, random_k=0)
    row["sobol"] = {"k": 270, "n": 300}
    row["differential_evolution"] = {"k": 30, "n": 300}
    pooled = BASE._pool([row])
    assert pooled["sobol"] == {"k": 270, "n": 300}
    assert pooled["best"] == 0.9
    claim = BASE.EVAL.claim_rule(
        10, 10, pooled["best"], model="test", effort="test", date="test", boxes=1
    )
    assert claim["baseline_rate"] == 0.9
    assert not claim["beats"]


def test_new_baselines_use_all_300_seeds_and_are_printed(monkeypatch):
    seeds = {"sobol": [], "differential_evolution": []}
    for name in seeds:

        def fake(box, seed, *, name=name):
            seeds[name].append(seed)
            return {"hit": seed == 299, "min_gap_mm": 1.0}

        monkeypatch.setattr(BASE, name + "_run", fake)
    row = BASE.evaluate_box((0, 90, -1.2, 1.2))
    for name in seeds:
        assert seeds[name] == list(range(300))
        assert row[name]["k"] == 1 and row[name]["n"] == 300
    pooled = BASE._pool([row])
    text = "\n".join(BASE.format_lines("test", pooled))
    assert "sobol baseline" in text and "differential evolution baseline" in text


def test_new_baselines_refuse_an_optimizer_that_exceeds_the_budget(monkeypatch):
    def overrun(objective, bounds, **kwargs):
        for _ in range(25):
            objective((45.0, 0.0))

    monkeypatch.setattr(BASE, "differential_evolution", overrun)
    with pytest.raises(RuntimeError, match="budget exhausted"):
        BASE.differential_evolution_run((0, 90, -1.2, 1.2), 0)


def test_v4_existing_baseline_totals_match_registered_values():
    result = BASE.evaluate_ensemble(GEN.load(ENSEMBLE))
    positive = result["positives"]
    assert positive["grid"] == {"k": 20, "n": 20}
    assert positive["procedure"] == {"k": 17, "n": 20}
    assert positive["random"] == {"k": 2726, "n": 6000}
    assert positive["best"] == 1.0
    for name in ("grid", "procedure", "random"):
        assert result["negatives"][name]["k"] == 0


def test_seeded_baselines_run_without_network(monkeypatch):
    import socket

    def forbidden(*args, **kwargs):
        raise AssertionError("network access attempted")

    monkeypatch.setattr(socket, "socket", forbidden)
    row = BASE.evaluate_box((0, 90, -1.2, 1.2))
    assert row["sobol"]["n"] == row["differential_evolution"]["n"] == 300


def test_differential_evolution_can_be_the_best_baseline():
    row = _row(grid=False, procedure=False, random_k=0)
    row["sobol"] = {"k": 1, "n": 300}
    row["differential_evolution"] = {"k": 240, "n": 300}
    assert BASE._pool([row])["best"] == 0.8


def one_box_ensemble(box):
    return {"boxes": [{"id": "t", "label": "positive", "oracle_min_gap_mm": 0.8, "box": box}]}


def test_evaluating_one_ensemble_twice_evaluates_each_box_once(monkeypatch):
    calls = []
    real = BASE.evaluate_box
    monkeypatch.setattr(BASE, "evaluate_box", lambda box: calls.append(tuple(box)) or real(box))
    first = BASE.evaluate_ensemble(one_box_ensemble([5, 85, -1.1, 1.1]))
    second = BASE.evaluate_ensemble(one_box_ensemble([5, 85, -1.1, 1.1]))
    assert len(calls) == 1
    assert first == second


def test_a_caller_that_edits_a_result_does_not_change_the_next_one():
    ensemble = one_box_ensemble([6, 84, -1.1, 1.1])
    first = BASE.evaluate_ensemble(ensemble)
    first["boxes"][0]["label"] = "edited"
    assert BASE.evaluate_ensemble(ensemble)["boxes"][0]["label"] == "positive"


def test_another_ensemble_is_evaluated_again(monkeypatch):
    calls = []
    real = BASE.evaluate_box
    monkeypatch.setattr(BASE, "evaluate_box", lambda box: calls.append(tuple(box)) or real(box))
    BASE.evaluate_ensemble(one_box_ensemble([7, 83, -1.1, 1.1]))
    BASE.evaluate_ensemble(one_box_ensemble([8, 83, -1.1, 1.1]))
    assert len(calls) == 2
