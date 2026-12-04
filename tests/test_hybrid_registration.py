# SPDX-License-Identifier: EUPL-1.2
"""The search of arm H against the registered adaptive baseline and the protocol text.

These tests read files that rung v6 does not have (``scripts/eval_baselines_adaptive.py`` and the
amendment of rung v7), so they live outside ``tests/agents/test_hybrid.py``, which the tag of rung
v7 carries. The tests at the end check the registered numbers and the committed page of the report
against the committed files. They compute the no-model baselines, which takes about a minute, so
they sit here and not in the fast files.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from tolerance_arena.agents import hybrid as hy

pytestmark = pytest.mark.agents

ROOT = Path(__file__).resolve().parents[1]


def load_script(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def bowl(point):
    u, v = point
    return 1.5 + 3.0 * ((u - 0.3) ** 2 + (v - 0.7) ** 2)


def ridge(point):
    u, v = point
    return 1.4 + abs(u - 0.5) * 2.0 + 0.1 * v


def flat(_point):
    return 2.0


def plateau(point):
    return max(2.0, bowl(point))


def recording(function):
    calls: list[tuple[tuple[float, float], str]] = []

    def measure(unit, move):
        calls.append((unit, move))
        return function(unit)

    return measure, calls


def adaptive():
    return load_script("eval_baselines_adaptive")


@pytest.mark.parametrize("seed", range(6))
@pytest.mark.parametrize(
    "landscape", [bowl, ridge, flat, plateau], ids=["bowl", "ridge", "flat", "plateau"]
)
def test_the_search_visits_the_poses_of_the_registered_adaptive_baseline(landscape, seed):
    """The Nelder-Mead of local_multistart, with the start gap given instead of measured."""
    import numpy as np

    module = adaptive()
    rng = np.random.default_rng(seed)
    start = (float(rng.random()), float(rng.random()))
    log = module.PoseLog((0.0, 1.0, 0.0, 1.0), lambda a, o: landscape((a, o)), budget=40)
    module._nelder_mead(log, np.array(start), 17)
    measure, calls = recording(landscape)
    hy.nelder_mead(measure, start, landscape(start), 16)
    assert [unit for unit, _ in calls] == log.poses[1:]


def test_the_registered_settings_are_the_ones_the_protocol_states():
    protocol = (ROOT / "docs" / "analyst-evaluation-protocol.md").read_text(encoding="utf-8")
    amendment = protocol.split("## Amendment 2026-12-04: rung v7", 1)[1]
    assert hy.STEP == 0.25 and "plus 0.25 along u and plus 0.25 along v" in amendment
    assert (hy.EXPANSION, hy.CONTRACTION, hy.SHRINK) == (2.0, 0.5, 0.5)
    assert "| Reflection, expansion | 1 and 2," in amendment
    assert "| Contraction, shrink | 0.5 and 0.5;" in amendment
    assert hy.FAILED_GAP == 1e6 and "scores 1e6" in amendment
    assert hy.POSE_DECIMALS == 6 and "rounded to 6 decimals" in amendment
    assert hy.POSES_PER_RUN == 24 and "One model request and 24 poses" in amendment
    settings = hy.config()
    assert settings["step"] == 0.25 and settings["poses_per_run"] == 24
    assert settings["reflection"] == 1.0 and settings["expansion"] == 2.0
    assert len(hy.config_sha256()) == 64 and hy.config_sha256() == hy.config_sha256()


def test_the_pure_module_and_the_hybrid_code_state_the_same_registered_numbers():
    v7 = load_script("analyst_eval_v7")
    assert hy.config_sha256() == v7.CONFIG_SHA256
    assert hy.ARM == v7.ARM and hy.POSES_PER_RUN == v7.POSES_PER_RUN
    assert v7.MODEL_POSES_MAX == 8 and not hasattr(v7, "OPTIMISER_POSES_MAX")
    assert hy.HYBRID_SDK_LIMITS["turns"] == 1 and hy.DESIGNED_END == (
        "budget_exhausted",
        "limit_turns",
    )
    assert hy.config()["random_draws"] == 0 and hy.config()["failed_gap_mm"] == 1e6


# --- the registered numbers and the committed page ----------------------------------------------


def test_the_best_one_pass_baseline_rates_are_the_ones_of_the_v5_report():
    v7 = load_script("analyst_eval_v7")
    report = load_script("make_evaluation_report_v5")
    for set_id, stratum in (("n1", "needle"), ("e1", "e1_positive")):
        ensemble = json.loads((ROOT / v7.SET_FILES[set_id]).read_text(encoding="utf-8"))
        best = report.baselines_for(ensemble)["positives"]["best"]
        assert round(best, 3) == v7.BEST_ONE_PASS[stratum]
    assert v7.BEST_ONE_PASS == {"needle": 0.4, "e1_positive": 0.9}


def test_the_report_with_the_real_baselines_renders_both_sets(tmp_path):
    report = load_script("make_evaluation_report_v7")
    v7 = load_script("analyst_eval_v7")
    ensembles = {
        set_id: json.loads((ROOT / v7.SET_FILES[set_id]).read_text(encoding="utf-8"))
        for set_id in v7.SETS
    }
    text = report.render(report.load_h(ensembles, tmp_path / "none", label="none"))
    assert "grid baseline: 4 of 20 boxes" in text and "best baseline hit rate: 0.400" in text
    assert "best baseline hit rate: 0.900" in text
    assert "baselines on needle boxes (N1): 20 boxes" in text
    assert "baselines on E1 positive boxes: 20 boxes" in text


def test_the_committed_page_is_the_page_the_generator_writes_from_the_committed_records(
    tmp_path, monkeypatch
):
    report = load_script("make_evaluation_report_v7")
    monkeypatch.chdir(ROOT)  # the page names the records folder by its relative default path
    out = tmp_path / "page.md"
    assert report.main(["--out", str(out), "--repo", str(ROOT)]) == 0
    assert (ROOT / "docs" / "analyst-evaluation-v7.md").read_bytes() == out.read_bytes()
