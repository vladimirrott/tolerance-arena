# SPDX-License-Identifier: EUPL-1.2
"""The Stop gate (issue 39): a session cannot end while the fast gate or a test floor is red.

The real gate never runs here. `run_stop_hook` takes the gate, the working-tree scripts and the
HEAD lookup as arguments, so each rule is exercised with a stub.
"""

from __future__ import annotations

import hashlib
import io
import json
import subprocess
from pathlib import Path

import pytest

from tolerance_arena.kiro_hooks import stop_gate


def invoke(
    stdin_text: str = "{}",
    *,
    gate=None,
    scripts: dict[str, str] | None = None,
    head: dict[str, str] | None = None,
    state_dir: Path,
) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    scripts = {} if scripts is None else scripts
    head = {} if head is None else head
    rc = stop_gate.run_stop_hook(
        stdin_text,
        gate=gate or (lambda: stop_gate.GateRun(0, "OK check-fast")),
        scripts=scripts,
        head_text=head.get,
        state_dir=state_dir,
        stdout=out,
        stderr=err,
    )
    return rc, out.getvalue(), err.getvalue()


def red_gate() -> stop_gate.GateRun:
    return stop_gate.GateRun(1, "FAILED tests/test_x.py::test_y")


# --- the gate ---------------------------------------------------------------------------------


def test_green_gate_and_floors_at_head_print_nothing_and_exit_zero(tmp_path):
    rc, out, err = invoke(
        gate=lambda: stop_gate.GateRun(0, "OK check-fast: 657 tests passed"),
        scripts={"check-fast.sh": "MIN_TESTS=657\n"},
        head={"check-fast.sh": "MIN_TESTS=657\n"},
        state_dir=tmp_path,
    )
    assert (rc, out, err) == (0, "", "")


def test_red_gate_blocks_with_the_last_40_lines(tmp_path):
    lines = [f"line {i}" for i in range(100)]
    rc, out, err = invoke(gate=lambda: stop_gate.GateRun(1, "\n".join(lines)), state_dir=tmp_path)
    payload = json.loads(out)
    assert rc == 0
    assert payload["decision"] == "block"
    assert payload["reason"] == "\n".join(lines[-40:])
    assert err == ""


def test_red_gate_reason_is_cut_to_2500_characters(tmp_path):
    lines = [f"{i:03d} " + "x" * 96 for i in range(100)]
    _, out, _ = invoke(gate=lambda: stop_gate.GateRun(1, "\n".join(lines)), state_dir=tmp_path)
    reason = json.loads(out)["reason"]
    assert len(reason) == stop_gate.REASON_MAX_CHARS
    assert reason == "\n".join(lines[-40:])[: stop_gate.REASON_MAX_CHARS]


def test_gate_exit_2_is_red_and_the_reason_carries_the_missing_venv_cause(tmp_path):
    output = "!! .venv/bin/python missing: run 'uv sync' first"
    _, out, _ = invoke(gate=lambda: stop_gate.GateRun(2, output), state_dir=tmp_path)
    payload = json.loads(out)
    assert payload["decision"] == "block"
    assert ".venv/bin/python missing" in payload["reason"]


def test_a_gate_that_runs_past_the_timeout_is_red_with_that_cause(tmp_path):
    _, out, _ = invoke(gate=lambda: stop_gate.GateRun(None, "", timed_out=True), state_dir=tmp_path)
    reason = json.loads(out)["reason"]
    assert "timed out" in reason
    assert str(stop_gate.GATE_TIMEOUT_S) in reason


def test_a_red_gate_with_no_output_still_names_its_exit_code(tmp_path):
    _, out, _ = invoke(gate=lambda: stop_gate.GateRun(2, ""), state_dir=tmp_path)
    reason = json.loads(out)["reason"]
    assert "2" in reason


# --- the floors -------------------------------------------------------------------------------


def test_a_lowered_floor_is_red_even_when_every_test_passes(tmp_path):
    _, out, _ = invoke(
        gate=lambda: stop_gate.GateRun(0, "OK"),
        scripts={"check-fast.sh": "MIN_TESTS=600\n"},
        head={"check-fast.sh": "MIN_TESTS=657\n"},
        state_dir=tmp_path,
    )
    payload = json.loads(out)
    assert payload["decision"] == "block"
    assert "scripts/check-fast.sh" in payload["reason"]
    assert "600" in payload["reason"] and "657" in payload["reason"]


@pytest.mark.parametrize("current", [657, 700])
def test_a_raised_or_unchanged_floor_passes(tmp_path, current):
    _, out, err = invoke(
        gate=lambda: stop_gate.GateRun(0, "OK"),
        scripts={"check-fast.sh": f"MIN_TESTS={current}\n"},
        head={"check-fast.sh": "MIN_TESTS=657\n"},
        state_dir=tmp_path,
    )
    assert (out, err) == ("", "")


def test_a_script_that_does_not_exist_at_head_passes(tmp_path):
    _, out, _ = invoke(
        gate=lambda: stop_gate.GateRun(0, "OK"),
        scripts={"check-new.sh": "MIN_TESTS=1\n"},
        head={},
        state_dir=tmp_path,
    )
    assert out == ""


def test_a_script_without_a_floor_at_head_passes(tmp_path):
    _, out, _ = invoke(
        scripts={"check-fast.sh": "MIN_TESTS=1\n"},
        head={"check-fast.sh": "echo no floor here\n"},
        state_dir=tmp_path,
    )
    assert out == ""


def test_a_working_script_that_lost_its_floor_is_red(tmp_path):
    _, out, _ = invoke(
        scripts={"check-fast.sh": "echo no floor\n"},
        head={"check-fast.sh": "MIN_TESTS=657\n"},
        state_dir=tmp_path,
    )
    payload = json.loads(out)
    assert payload["decision"] == "block"
    assert "657" in payload["reason"]


# --- the counter ------------------------------------------------------------------------------


def test_the_third_consecutive_red_stop_is_allowed_with_one_stderr_line(tmp_path):
    calls = [invoke('{"session_id": "s1"}', gate=red_gate, state_dir=tmp_path) for _ in range(3)]
    assert [json.loads(out)["decision"] for _, out, _ in calls[:2]] == ["block", "block"]
    rc, out, err = calls[2]
    assert (rc, out) == (0, "")
    assert err.count("\n") == 1
    assert "still red" in err


def test_a_green_run_resets_the_counter(tmp_path):
    invoke('{"session_id": "s"}', gate=red_gate, state_dir=tmp_path)
    invoke('{"session_id": "s"}', gate=red_gate, state_dir=tmp_path)
    invoke(
        '{"session_id": "s"}',
        gate=lambda: stop_gate.GateRun(0, "OK"),
        state_dir=tmp_path,
    )
    _, out, _ = invoke('{"session_id": "s"}', gate=red_gate, state_dir=tmp_path)
    assert json.loads(out)["decision"] == "block"


def test_a_corrupt_counter_file_starts_again_at_zero(tmp_path):
    state = stop_gate.state_path_for("s", tmp_path)
    state.parent.mkdir(parents=True, exist_ok=True)
    state.write_text("not a number", encoding="utf-8")
    _, out, _ = invoke('{"session_id": "s"}', gate=red_gate, state_dir=tmp_path)
    assert json.loads(out)["decision"] == "block"


# --- state paths and stdin --------------------------------------------------------------------


def test_state_file_is_named_by_the_sha256_of_the_session_id(tmp_path):
    invoke('{"session_id": "sess-1"}', gate=red_gate, state_dir=tmp_path)
    expected = hashlib.sha256(b"sess-1").hexdigest()
    assert [p.name for p in tmp_path.iterdir()] == [expected]


def test_a_session_id_with_path_separators_cannot_reach_another_path(tmp_path):
    session = "../../escaped"
    path = stop_gate.state_path_for(session, tmp_path)
    assert path.parent == tmp_path
    assert path.name == hashlib.sha256(session.encode()).hexdigest()
    invoke(json.dumps({"session_id": session}), gate=red_gate, state_dir=tmp_path)
    assert [p.name for p in tmp_path.iterdir()] == [path.name]
    assert not (tmp_path.parent.parent / "escaped").exists()


@pytest.mark.parametrize("stdin_text", ["not json", "[]", "{}", '{"session_id": 5}'])
def test_stdin_without_a_usable_session_id_is_one_anonymous_session(tmp_path, stdin_text):
    first = invoke(stdin_text, gate=red_gate, state_dir=tmp_path)
    second = invoke(stdin_text, gate=red_gate, state_dir=tmp_path)
    assert json.loads(first[1])["decision"] == "block"
    assert json.loads(second[1])["decision"] == "block"
    expected = hashlib.sha256(stop_gate.ANONYMOUS_SESSION.encode()).hexdigest()
    assert [p.name for p in tmp_path.iterdir()] == [expected]


# --- the real gate runner (still no real gate) ------------------------------------------------


def test_the_gate_runner_uses_the_150_second_timeout(monkeypatch, tmp_path):
    seen = {}

    def fake_run(cmd, **kwargs):
        seen.update(kwargs)
        return subprocess.CompletedProcess(cmd, 0, stdout="OK", stderr="")

    monkeypatch.setattr(stop_gate.subprocess, "run", fake_run)
    run = stop_gate.run_fast_gate(tmp_path)
    assert run.ok
    assert seen["timeout"] == stop_gate.GATE_TIMEOUT_S
    assert seen["cwd"] == tmp_path


def test_the_gate_runner_captures_stderr_after_stdout(monkeypatch, tmp_path):
    def fake_run(cmd, **kwargs):
        return subprocess.CompletedProcess(
            cmd,
            2,
            stdout="out\n",
            stderr="!! .venv/bin/python missing: run 'uv sync' first\n",
        )

    monkeypatch.setattr(stop_gate.subprocess, "run", fake_run)
    run = stop_gate.run_fast_gate(tmp_path)
    assert not run.ok
    assert run.exit_code == 2
    assert run.output.endswith(".venv/bin/python missing: run 'uv sync' first\n")


def test_the_gate_runner_turns_a_timeout_into_a_red_run(monkeypatch, tmp_path):
    def fake_run(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd, kwargs["timeout"], output="partial output")

    monkeypatch.setattr(stop_gate.subprocess, "run", fake_run)
    run = stop_gate.run_fast_gate(tmp_path)
    assert run.timed_out
    assert not run.ok
    assert "partial output" in run.output


def test_the_gate_runner_decodes_byte_output_from_a_timeout(monkeypatch, tmp_path):
    def fake_run(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd, kwargs["timeout"], output=b"partial bytes")

    monkeypatch.setattr(stop_gate.subprocess, "run", fake_run)
    run = stop_gate.run_fast_gate(tmp_path)
    assert run.timed_out
    assert "partial bytes" in run.output


def test_the_gate_runner_reports_a_missing_bash_as_red(monkeypatch, tmp_path):
    def fake_run(cmd, **kwargs):
        raise OSError("no bash")

    monkeypatch.setattr(stop_gate.subprocess, "run", fake_run)
    run = stop_gate.run_fast_gate(tmp_path)
    assert not run.ok
    assert "no bash" in run.output
