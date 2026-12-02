# SPDX-License-Identifier: EUPL-1.2
"""Fresh-process determinism of ``arena yield`` with the real kernel (issue 12)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"

pytestmark = pytest.mark.native


def arena(*args):
    env = {**os.environ, "PYTHONPATH": str(SRC), "PYTHONDONTWRITEBYTECODE": "1"}
    return subprocess.run(
        [sys.executable, "-m", "tolerance_arena.cli", *args],
        capture_output=True,
        text=True,
        timeout=120,
        env=env,
        check=False,
    )


def test_the_same_seed_gives_the_same_yield_result_in_a_fresh_process():
    argv = ("yield", "--samples", "5", "--seed", "7", "--in-process", "--json")
    first = arena(*argv)
    second = arena(*argv)
    assert first.returncode == second.returncode == 1, first.stderr
    one = json.loads(first.stdout)
    two = json.loads(second.stdout)
    assert [r["scenario"] for r in one["results"]] == [r["scenario"] for r in two["results"]]
    assert one["violating_fraction"] == two["violating_fraction"]
    assert one["wilson_95"] == two["wilson_95"]
    assert one["worst_case"]["minimum_distance_mm"] == two["worst_case"]["minimum_distance_mm"]
    assert one["worst_case"]["minimum_distance_mm"] == pytest.approx(0.8, abs=1e-5)


def test_yield_runs_through_the_supervised_worker():
    done = arena("yield", "--samples", "3", "--seed", "7", "--json")
    assert done.returncode == 1, done.stderr
    document = json.loads(done.stdout)
    assert document["samples"] == 3
    assert document["worst_case"]["scenario"] == {"angle_deg": 45.0, "offset_mm": -1.2}
    assert document["worst_case"]["minimum_distance_mm"] == pytest.approx(0.8, abs=1e-5)
