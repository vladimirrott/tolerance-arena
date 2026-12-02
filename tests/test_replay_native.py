# SPDX-License-Identifier: EUPL-1.2
"""A fresh process replays a real counterexample without the agent runtime (SR-05).

The bundle is written from a real kernel search. A new Python process, with internet sockets
blocked, runs ``arena replay`` through the supervised worker and checks the verdict and the
distance within 1e-5 mm. The same process asserts that no agent runtime module was imported.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from tolerance_arena import evidence, verify
from tolerance_arena import ledger as lg
from tolerance_arena import models as m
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


def test_property_fresh_process_replay_matches_verdict_and_distance_without_the_agent_runtime(
    tmp_path,
):
    bundle = make_real_bundle(tmp_path)
    code = (
        "import socket, sys; "
        "socket.socket.connect = lambda *a, **k: (_ for _ in ()).throw(AssertionError('network')); "
        "from tolerance_arena.cli import main; "
        f"code = main(['replay', {str(bundle)!r}]); "
        "assert 'strands' not in sys.modules, 'agent runtime imported'; "
        "assert 'openai' not in sys.modules, 'provider client imported'; "
        "assert 'httpx2' not in sys.modules, 'provider transport imported'; "
        "print('agent_runtime: not imported'); "
        "print('EXIT', code)"
    )
    env = {
        "PYTHONPATH": str(SRC),
        "PATH": "/usr/bin:/bin",
        "HOME": "/tmp",
    }
    done = subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert "agent_runtime: not imported" in done.stdout
    assert "replay: match" in done.stdout
    assert "stored_verdict: violated" in done.stdout
    assert "replayed_verdict: violated" in done.stdout
    assert "verdict_match: true" in done.stdout
    assert "numerical_match: true" in done.stdout
    assert "EXIT 1" in done.stdout
    line = next(
        line for line in done.stdout.splitlines() if line.startswith("distance_difference_mm:")
    )
    difference = float(line.split(":", 1)[1])
    assert difference <= 1e-5


def test_the_real_bundle_carries_the_frozen_problem_and_replay_policy(tmp_path):
    bundle = make_real_bundle(tmp_path)
    loaded = evidence.report.load_bundle(bundle)
    assert loaded.result_model.constraints[0].verdict == "violated"
    counterexample = evidence.Counterexample.model_validate(
        evidence.load_json(bundle / evidence.COUNTEREXAMPLE_FILE)
    )
    assert counterexample.replay.expected_distance_mm == pytest.approx(0.8, abs=1e-5)
    assert counterexample.replay.distance_tolerance_mm == 1e-5
