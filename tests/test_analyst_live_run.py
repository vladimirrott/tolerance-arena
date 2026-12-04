# SPDX-License-Identifier: EUPL-1.2
"""The live-run script's exit codes, output handling and credential hygiene (issue 4, Proof).

The script's ``main`` runs against the fake Groq wire and an oracle-backed stand-in for the CAD
worker, so nothing leaves the process and no kernel starts. The tests drive the same ``execute``
path a paid run takes. Needs the optional agent runtime.
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
from pathlib import Path

import httpx2
import pytest
from agent_helpers import OracleMeasure

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests" / "agents"))  # the fake wire lives beside the agent tests
from wire import Wire, tool_call_response  # noqa: E402

from tolerance_arena.agents.gateway import result_id  # noqa: E402
from tolerance_arena.verify import Scenario  # noqa: E402

pytestmark = pytest.mark.agents

KEY = "gsk-live-SECRET-value"
ENV = {"GROQ_API_KEY": KEY, "TOLERANCE_ARENA_MODEL_ID": "qwen/qwen3.8-27b"}
ADVERSE = {"scenarios": [{"angle_deg": 45, "offset_mm": -1.2}]}
ADVERSE_ID = result_id(Scenario(angle_deg=45, offset_mm=-1.2))
ANALYSIS = {
    "summary": "At 45 degrees with the obstacle 1.2 mm inward the measured gap is 0.8 mm.",
    "evidence_ids": [ADVERSE_ID],
    "suggested_next_action": "inspect_finding",
}
NOTHING_CITED = {**ANALYSIS, "evidence_ids": [], "suggested_next_action": "stop"}


def load_script():
    spec = importlib.util.spec_from_file_location(
        "analyst_live_run", ROOT / "scripts" / "analyst_live_run.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


SCRIPT = load_script()


class FakeWorker:
    """Stands in for ``CadWorker``: an oracle measure, and a log of what it saw at start."""

    created = 0
    key_in_environment_at_start: list[bool] = []
    out_existed_at_start: list[bool] = []
    out: Path | None = None

    def __init__(self) -> None:
        self.measure = OracleMeasure()

    def __enter__(self):
        type(self).created += 1
        type(self).key_in_environment_at_start.append("GROQ_API_KEY" in os.environ)
        type(self).out_existed_at_start.append(bool(self.out and self.out.exists()))
        return self

    def __exit__(self, *_exc):
        return None


@pytest.fixture(autouse=True)
def fresh_fake(monkeypatch):
    FakeWorker.created = 0
    FakeWorker.key_in_environment_at_start = []
    FakeWorker.out_existed_at_start = []
    FakeWorker.out = None
    monkeypatch.setenv("GROQ_API_KEY", KEY)  # a real environment the script must scrub


def completed_wire():
    return Wire(
        [
            tool_call_response("evaluate_scenarios", ADVERSE),
            tool_call_response("FailureAnalysis", ANALYSIS),
        ]
    )


def run_script(tmp_path, wire, *, env=ENV, name="out/run.json", worker=FakeWorker, extra=()):
    out = tmp_path / name
    FakeWorker.out = out
    code = SCRIPT.main(
        ["--out", str(out), *extra], environ=env, worker_factory=worker, transport=wire.transport()
    )
    return code, out


def test_a_completed_run_with_an_evaluation_exits_0_and_records_it(tmp_path, capsys):
    code, out = run_script(tmp_path, completed_wire())
    printed = capsys.readouterr().out
    record = json.loads(out.read_text())
    assert code == 0 and record["status"] == "completed"
    assert record["comparison"]["agent_evaluations_requested"] == 1
    assert printed.rstrip().splitlines()[-1] == record["outcome_scope"]
    assert record["outcome_scope"].startswith("Sampled: 1 poses measured in this run")


def test_a_completed_run_that_requested_no_evaluation_exits_1(tmp_path, capsys):
    wire = Wire([tool_call_response("FailureAnalysis", NOTHING_CITED)])
    code, out = run_script(tmp_path, wire)
    record = json.loads(out.read_text())
    assert record["status"] == "completed" and record["counters"]["requested_evaluations"] == 0
    assert code == 1
    assert "measured nothing" in capsys.readouterr().out


def test_any_other_typed_status_exits_1_and_still_writes_the_recording(tmp_path):
    wire = Wire([httpx2.Response(500, json={"error": {"message": "boom"}})])
    code, out = run_script(tmp_path, wire)
    assert code == 1 and json.loads(out.read_text())["status"] == "provider_error"


@pytest.mark.parametrize(
    "env",
    [
        {},
        {"TOLERANCE_ARENA_MODEL_ID": "qwen/qwen3.8-27b"},
        {"GROQ_API_KEY": "  ", "TOLERANCE_ARENA_MODEL_ID": "qwen/qwen3.8-27b"},
        {"GROQ_API_KEY": "a\nb", "TOLERANCE_ARENA_MODEL_ID": "qwen/qwen3.8-27b"},
        {"GROQ_API_KEY": KEY, "TOLERANCE_ARENA_MODEL_ID": "gpt-4o"},
        {"GROQ_API_KEY": KEY, "TOLERANCE_ARENA_REASONING_EFFORT": "extreme"},
    ],
    ids=["nothing", "no-key", "blank-key", "newline-in-key", "unlisted-model", "unlisted-effort"],
)
def test_missing_or_unusable_credentials_exit_2_before_anything_starts(tmp_path, env):
    wire = completed_wire()
    code, out = run_script(tmp_path, wire, env=env)
    assert code == 2 and not out.exists() and not out.parent.exists()
    assert FakeWorker.created == 0 and wire.requests == []


def test_an_existing_output_is_refused_and_left_untouched(tmp_path):
    out = tmp_path / "taken.json"
    out.write_text("precious recording")
    wire = completed_wire()
    code = SCRIPT.main(
        ["--out", str(out)], environ=ENV, worker_factory=FakeWorker, transport=wire.transport()
    )
    assert code == 2 and out.read_text() == "precious recording"
    assert FakeWorker.created == 0 and wire.requests == []


def test_an_output_folder_that_cannot_be_made_exits_2_before_the_paid_call(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    wire = completed_wire()
    code, _ = run_script(tmp_path, wire, name="file/run.json")
    assert code == 2 and wire.requests == [] and FakeWorker.created == 0


def test_the_output_exists_and_its_folder_was_made_before_the_worker_starts(tmp_path):
    code, out = run_script(tmp_path, completed_wire(), name="deep/er/run.json")
    assert code == 0 and FakeWorker.out_existed_at_start == [True]


def test_the_key_is_gone_from_the_environment_before_the_worker_starts(tmp_path):
    run_script(tmp_path, completed_wire())
    assert FakeWorker.key_in_environment_at_start == [False]
    assert "GROQ_API_KEY" not in os.environ


def test_the_key_never_reaches_the_file_or_the_screen(tmp_path, capsys):
    leaky = {**ANALYSIS, "summary": f"The key {KEY} is irrelevant; the gap is 0.8 mm."}
    wire = Wire(
        [
            tool_call_response("evaluate_scenarios", ADVERSE),
            tool_call_response("FailureAnalysis", leaky),
        ]
    )
    code, out = run_script(tmp_path, wire)
    assert KEY not in out.read_text() and KEY not in capsys.readouterr().out
    assert code == 0 and "[redacted]" in out.read_text()


class ExplodingWorker:
    def __enter__(self):
        raise RuntimeError(f"secret detail {KEY} /home/user/private")

    def __exit__(self, *_exc):
        return None


def test_an_uncaught_exception_exits_3_prints_only_the_class_and_leaves_no_empty_file(
    tmp_path, capsys
):
    code, out = run_script(tmp_path, completed_wire(), worker=ExplodingWorker)
    printed = capsys.readouterr().out
    assert code == 3 and not out.exists()
    assert "RuntimeError" in printed
    assert "secret" not in printed and KEY not in printed and "/home" not in printed


# --- a declared parameter box (issue 29) -------------------------------------------------------


def test_the_box_arguments_reach_the_record(tmp_path):
    wire = Wire([tool_call_response("FailureAnalysis", NOTHING_CITED)])
    extra = ["--angle-range", "0", "60", "--offset-range", "-1.2", "0.6"]
    code, out = run_script(tmp_path, wire, extra=extra)
    record = json.loads(out.read_text())
    assert code == 1 and record["status"] == "completed"
    assert record["parameter_box"] == {"angle_deg": [0.0, 60.0], "offset_mm": [-1.2, 0.6]}
    assert record["baseline"]["angles_deg"][-1] == 60
    assert record["baseline"]["offsets_mm"][-1] == pytest.approx(0.6)


def test_one_box_argument_leaves_the_other_range_at_the_fixture_bounds(tmp_path):
    wire = Wire([tool_call_response("FailureAnalysis", NOTHING_CITED)])
    _, out = run_script(tmp_path, wire, extra=["--angle-range", "0", "60"])
    assert json.loads(out.read_text())["parameter_box"] == {
        "angle_deg": [0.0, 60.0],
        "offset_mm": [-1.2, 1.2],
    }


def test_without_box_arguments_the_record_declares_the_whole_fixture(tmp_path):
    _, out = run_script(tmp_path, completed_wire())
    assert json.loads(out.read_text())["parameter_box"] == {
        "angle_deg": [0.0, 90.0],
        "offset_mm": [-1.2, 1.2],
    }


@pytest.mark.parametrize(
    "extra",
    [
        ["--angle-range", "60", "0"],
        ["--angle-range", "30", "30"],
        ["--angle-range", "0", "95"],
        ["--angle-range", "nan", "60"],
        ["--angle-range", "0", "inf"],
        ["--offset-range", "-2", "0"],
        ["--offset-range", "0", "1.3"],
        ["--offset-range", "1", "-1"],
    ],
)
def test_an_unusable_box_exits_2_before_any_request_worker_or_file(tmp_path, extra, capsys):
    wire = completed_wire()
    code, out = run_script(tmp_path, wire, extra=extra)
    assert code == 2 and wire.requests == [] and FakeWorker.created == 0
    assert not out.exists() and not out.parent.exists()
    assert "!!" in capsys.readouterr().out


# --- the ablation switch of rung v6 -------------------------------------------------------------


def evaluation_wire():
    return Wire(
        [
            tool_call_response("evaluate_scenarios", ADVERSE),
            tool_call_response("FailureAnalysis", ANALYSIS),
        ]
    )


def tool_text(wire):
    return next(m["content"] for m in wire.bodies()[-1]["messages"] if m["role"] == "tool")


def test_without_the_argument_the_run_keeps_the_coverage_block_and_records_no_ablation(tmp_path):
    wire = evaluation_wire()
    code, out = run_script(tmp_path, wire)
    assert code == 0 and json.loads(out.read_text())["ablation"] == "none"
    assert '"coverage":' in tool_text(wire) and '"gap_mm":' in tool_text(wire)


def test_the_omit_coverage_argument_drops_the_block_and_the_record_says_so(tmp_path):
    wire = evaluation_wire()
    code, out = run_script(tmp_path, wire, extra=["--ablation", "omit_coverage"])
    assert code == 0 and json.loads(out.read_text())["ablation"] == "omit_coverage"
    assert '"coverage"' not in tool_text(wire) and '"gap_mm":' in tool_text(wire)


def test_the_withhold_results_argument_hides_the_gap_and_still_records_the_measurement(tmp_path):
    wire = evaluation_wire()
    code, out = run_script(tmp_path, wire, extra=["--ablation", "withhold_results"])
    record = json.loads(out.read_text())
    assert code == 0 and record["ablation"] == "withhold_results"
    text = tool_text(wire)
    assert '"gap_mm":' not in text and '"verdict":' not in text and '"coverage"' not in text
    assert "withholds" in text and ADVERSE_ID in text
    assert [row["verdict"] for row in record["measured"]] == ["violated"]
    assert record["measured"][0]["gap_mm"] == pytest.approx(0.8)


@pytest.mark.parametrize("value", ["", "None", "omit", "both", "withhold", "OMIT_COVERAGE"])
def test_an_unknown_ablation_stops_the_script_before_anything_starts(tmp_path, value):
    wire = evaluation_wire()
    with pytest.raises(SystemExit) as stopped:
        run_script(tmp_path, wire, extra=["--ablation", value])
    assert stopped.value.code == 2
    assert wire.requests == [] and FakeWorker.created == 0
    assert not (tmp_path / "out").exists()


# --- rung v7, arm H: one model call, then a search (--hybrid, --stub-model) ---------------------

HYBRID_POSES = {
    "scenarios": [
        {"angle_deg": 5, "offset_mm": "-1.1"},
        {"angle_deg": 55, "offset_mm": "-1.1"},
        {"angle_deg": 5, "offset_mm": "0.5"},
        {"angle_deg": 55, "offset_mm": "0.5"},
        {"angle_deg": 30, "offset_mm": "-1.1"},
        {"angle_deg": 30, "offset_mm": "0.5"},
        {"angle_deg": 5, "offset_mm": "-0.3"},
        {"angle_deg": 55, "offset_mm": "-0.3"},
    ]
}


def hybrid_wire():
    return Wire([tool_call_response("evaluate_scenarios", HYBRID_POSES)])


def test_the_hybrid_flag_runs_one_model_call_and_a_search_and_records_both(tmp_path):
    wire = hybrid_wire()
    code, out = run_script(tmp_path, wire, extra=["--hybrid"])
    record = json.loads(out.read_text())
    assert code == 0 and len(wire.requests) == 1
    assert record["status"] == "hybrid_completed" and record["dry_run"] is False
    assert record["hybrid"]["arm"] == "H" and len(record["hybrid"]["poses"]) == 24
    assert record["comparison"]["agent_evaluations_requested"] == 24
    assert record["ablation"] == "none"


def test_the_hybrid_run_prints_the_same_last_line_as_any_run(tmp_path, capsys):
    code, out = run_script(tmp_path, hybrid_wire(), extra=["--hybrid"])
    printed = capsys.readouterr().out
    record = json.loads(out.read_text())
    assert printed.rstrip().splitlines()[-1] == record["outcome_scope"]
    assert "status=hybrid_completed" in printed


def test_a_hybrid_run_whose_call_measured_nothing_exits_1_and_still_writes_the_recording(tmp_path):
    bad = {"scenarios": [{"angle_deg": 95, "offset_mm": "0"}]}
    wire = Wire([tool_call_response("evaluate_scenarios", bad)])
    code, out = run_script(tmp_path, wire, extra=["--hybrid"])
    record = json.loads(out.read_text())
    assert code == 1 and record["hybrid"]["optimiser"]["status"] == "no_start_pose"


def test_a_hybrid_provider_error_exits_1_and_is_recorded(tmp_path):
    wire = Wire([httpx2.Response(500, json={"error": {"message": "boom"}})])
    code, out = run_script(tmp_path, wire, extra=["--hybrid"])
    assert code == 1 and json.loads(out.read_text())["status"] == "provider_error"


def test_without_the_hybrid_flag_the_record_has_no_hybrid_keys(tmp_path):
    _, out = run_script(tmp_path, completed_wire())
    record = json.loads(out.read_text())
    assert "hybrid" not in record and "dry_run" not in record


def test_the_stub_model_needs_no_key_and_sends_nothing_to_the_wire(tmp_path):
    wire = Wire([])  # any request that reaches it raises
    code, out = run_script(tmp_path, wire, env={}, extra=["--hybrid", "--stub-model"])
    record = json.loads(out.read_text())
    assert code == 0 and wire.requests == []
    assert record["dry_run"] is True and record["status"] == "hybrid_completed"
    assert len(record["hybrid"]["poses"]) == 24 and FakeWorker.created == 1


def test_the_stub_model_ignores_a_real_key_and_never_writes_it(tmp_path, capsys):
    code, out = run_script(tmp_path, Wire([]), extra=["--hybrid", "--stub-model"])
    assert code == 0 and KEY not in out.read_text() and KEY not in capsys.readouterr().out


def test_the_stub_model_keeps_the_effort_of_the_environment(tmp_path):
    env = {"TOLERANCE_ARENA_REASONING_EFFORT": "medium"}
    _, out = run_script(tmp_path, Wire([]), env=env, extra=["--hybrid", "--stub-model"])
    assert json.loads(out.read_text())["reasoning_effort"] == "medium"


def test_the_stub_model_without_the_hybrid_flag_stops_the_script_before_anything_starts(tmp_path):
    wire = Wire([])
    with pytest.raises(SystemExit) as stopped:
        run_script(tmp_path, wire, extra=["--stub-model"])
    assert stopped.value.code == 2
    assert wire.requests == [] and FakeWorker.created == 0 and not (tmp_path / "out").exists()


@pytest.mark.parametrize("value", ["omit_coverage", "withhold_results"])
def test_the_hybrid_flag_refuses_an_ablation_before_anything_starts(tmp_path, value):
    wire = hybrid_wire()
    with pytest.raises(SystemExit) as stopped:
        run_script(tmp_path, wire, extra=["--hybrid", "--ablation", value])
    assert stopped.value.code == 2
    assert wire.requests == [] and FakeWorker.created == 0 and not (tmp_path / "out").exists()


def test_the_hybrid_flag_without_a_key_exits_2_before_anything_starts(tmp_path):
    wire = hybrid_wire()
    code, out = run_script(tmp_path, wire, env={}, extra=["--hybrid"])
    assert code == 2 and wire.requests == [] and FakeWorker.created == 0 and not out.exists()


def test_the_key_never_reaches_a_hybrid_file_or_the_screen(tmp_path, capsys):
    code, out = run_script(tmp_path, hybrid_wire(), extra=["--hybrid"])
    assert code == 0 and KEY not in out.read_text() and KEY not in capsys.readouterr().out
    assert FakeWorker.key_in_environment_at_start == [False]
