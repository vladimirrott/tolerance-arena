# SPDX-License-Identifier: EUPL-1.2
"""The planted truth of issue 25 holds on the real OCCT kernel, not only on the oracle."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

from tolerance_arena import omissions
from tolerance_arena import verify as v
from tolerance_arena.bindings import CONTRIBUTOR_BOUNDS

pytestmark = pytest.mark.native

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "tests" / "data" / "planted"


def load_bench():
    spec = importlib.util.spec_from_file_location(
        "planted_benchmark", ROOT / "scripts" / "planted_benchmark.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["planted_benchmark"] = module
    spec.loader.exec_module(module)
    return module


bench = load_bench()


def test_the_kernel_flips_exactly_the_planted_contributor_in_each_omission_case():
    public = bench.load_public_cases(DATA)
    answers = bench.load_answers(DATA)
    proposals = [
        omissions.Proposal(name, low, high, "capped")
        for name, (low, high) in CONTRIBUTOR_BOUNDS.items()
    ]
    for case in public.omission:
        box = omissions.SearchBox(angle_deg=case.angle_deg, offset_mm=case.offset_mm)
        baseline, entries, _ = omissions.measure_proposals(proposals, None, box=box)
        truth = answers.omission[case.case_id]
        assert baseline["worst"]["verdict"] == "satisfied", case.case_id
        flipped = [e["contributor"] for e in entries if e["augmented_verdict"] == "violated"]
        assert flipped == ([truth["flipper"]] if truth["flipper"] else []), case.case_id
        lowest = min(e["augmented_gap_mm"] for e in entries)
        assert lowest == pytest.approx(truth["lowest_capped_worst_gap_mm"], abs=1e-4)


def test_the_kernel_says_the_source_is_violated_and_the_smallest_fix_sits_where_planted():
    public = bench.load_public_cases(DATA)
    answers = bench.load_answers(DATA)
    for case in public.repair:
        scenario = v.validate_scenario(case.angle_deg, case.offset_mm)
        fix = answers.repair[case.case_id]["minimum_fix_radius_mm"]
        original = v.evaluate(scenario, None, nominal_radius_mm=46.0)
        below = v.evaluate(scenario, None, nominal_radius_mm=fix - 1e-3)
        above = v.evaluate(scenario, None, nominal_radius_mm=fix + 1e-3)
        assert original.requirement_verdict == "violated", case.case_id
        assert below.requirement_verdict == "violated", case.case_id
        assert above.requirement_verdict == "satisfied", case.case_id


def test_the_blind_optimizer_finds_the_smallest_fix_through_the_supervised_worker():
    from tolerance_arena.worker import CadWorker

    case = next(c for c in bench.load_public_cases(DATA).repair if c.case_id == "rp-01")
    with CadWorker() as worker:
        kernel = bench.Kernel("native", worker)
        result = bench.blind_optimizer(case, kernel)
    assert 46.7 <= result["radius_mm"] <= 46.7 + 2e-4
    assert result["queries"] == kernel.queries == 15
