# SPDX-License-Identifier: EUPL-1.2
"""Real-kernel counterexample reduction and fresh-process replay of the reduced bundle."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from tolerance_arena import evidence, replay, verify
from tolerance_arena import ledger as lg
from tolerance_arena import models as m
from tolerance_arena import reduce as red
from tolerance_arena import search as s

pytestmark = pytest.mark.native

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"


def make_real_bundle(tmp_path: Path) -> Path:
    spec = m.fixture_spec()
    book = lg.SearchLedger.in_memory(12)
    outcome = s.run_search(
        s.SearchBudget(max_evaluations=12, seed=42, strategy="seeded"),
        s.SearchSpace(),
        book,
        verify.measure_scenario,
    )
    assert outcome.findings
    finding = outcome.findings[0]
    directory = tmp_path / "real-bundle"
    evidence.write_bundle(
        directory,
        spec=spec,
        scenario_document=evidence.scenario_document_for(spec, finding.scenario),
        clearance=finding.result,
        outcome=outcome,
        command="arena search --spec mechanism.yaml --budget 12 --seed 42",
    )
    return directory


def test_the_real_planted_counterexample_reduces_to_the_first_failing_step(tmp_path):
    bundle = make_real_bundle(tmp_path)
    outcome = red.reduce_bundle(bundle, verify.measure_scenario, step_mm=0.1, max_steps=12)
    assert outcome.already_minimal is False
    assert outcome.record.original_offset_mm == pytest.approx(-1.2)
    assert outcome.record.reduced_offset_mm == pytest.approx(-0.6)
    assert outcome.record.reduced_distance_mm == pytest.approx(1.4, abs=1e-5)
    assert outcome.record.next_smaller_offset_mm == pytest.approx(-0.5)
    assert outcome.record.next_smaller_distance_mm == pytest.approx(1.5, abs=1e-5)
    assert outcome.record.next_smaller_verdict == "indeterminate"
    assert outcome.credits_spent == len(outcome.steps) == 7
    assert outcome.native_queries == 7

    comparison = replay.replay_bundle(bundle, verify.measure_scenario)
    assert comparison.matched
    assert comparison.stored_distance_mm == pytest.approx(1.4, abs=1e-5)
    assert comparison.replayed_distance_mm == pytest.approx(1.4, abs=1e-5)


def test_property_fresh_process_reduce_and_replay_stay_offline(tmp_path):
    bundle = make_real_bundle(tmp_path)
    code = (
        "import socket, sys; "
        "socket.socket.connect = lambda *a, **k: (_ for _ in ()).throw(AssertionError('network')); "
        "from tolerance_arena.cli import main; "
        f"reduce_code = main(['reduce', {str(bundle)!r}, '--step-mm', '0.1', '--budget', '12']); "
        "assert 'strands' not in sys.modules, 'agent runtime imported'; "
        "assert 'openai' not in sys.modules, 'provider client imported'; "
        "assert 'httpx2' not in sys.modules, 'provider transport imported'; "
        "print('agent_runtime: not imported'); "
        "print('REDUCE_EXIT', reduce_code); "
        f"replay_code = main(['replay', {str(bundle)!r}]); "
        "print('REPLAY_EXIT', replay_code)"
    )
    done = subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        env={"PYTHONPATH": str(SRC), "PATH": "/usr/bin:/bin", "HOME": "/tmp"},
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert "agent_runtime: not imported" in done.stdout
    assert "REDUCE_EXIT 1" in done.stdout
    assert "reduced_offset_mm: -0.6" in done.stdout
    assert "next_smaller_offset_mm: -0.5" in done.stdout
    assert "next_smaller_verdict: indeterminate" in done.stdout
    assert "REPLAY_EXIT 1" in done.stdout
    assert "replay: match" in done.stdout
    stored_line = next(
        line for line in done.stdout.splitlines() if line.startswith("stored_distance_mm:")
    )
    assert float(stored_line.split(":", 1)[1]) == pytest.approx(1.4, abs=1e-9)
    line = next(
        line for line in done.stdout.splitlines() if line.startswith("distance_difference_mm:")
    )
    assert float(line.split(":", 1)[1]) <= 1e-5


def test_a_reduced_bundle_keeps_the_original_scenario_and_result(tmp_path):
    bundle = make_real_bundle(tmp_path)
    red.reduce_bundle(bundle, verify.measure_scenario, step_mm=0.1, max_steps=12)
    record = evidence.ReductionRecord.model_validate(
        evidence.load_json(bundle / evidence.REDUCTION_FILE)
    )
    assert record.original_scenario["deviations_mm"] == {"placement_error": -1.2}
    assert record.original_result["constraints"][0]["verdict"] == "violated"  # type: ignore[index]
    assert record.reduced_scenario["deviations_mm"] == {"placement_error": -0.6}
    assert record.original_scenario_id != record.reduced_scenario_id
