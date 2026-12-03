# SPDX-License-Identifier: EUPL-1.2
"""The omission live-run script's credential hygiene and sanitized record (issue 4).

The fake Groq wire stands in for the provider and the independent oracle for the CAD worker, so
nothing leaves the process. The key is a canary: it must never appear in output or in the record.
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
from pathlib import Path

import httpx2
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests" / "agents"))

from wire import Wire, tool_call_response  # noqa: E402

from tolerance_arena import models as m  # noqa: E402

pytestmark = pytest.mark.agents

KEY = "gsk-omission-live-SECRET-value"
ENV = {"GROQ_API_KEY": KEY, "TOLERANCE_ARENA_MODEL_ID": "qwen/qwen3.8-27b"}
ANGLE = (10.0, 80.0)
OFFSET = (-0.5, 0.5)
COATING = {
    "contributor": "coating_mm",
    "lower": 0.0,
    "upper": 0.1,
    "rationale": "A coating may be left out of the problem.",
}
SUMMARY = {"summary": "Coating is one candidate assumption for the verifier to measure."}


class VariationOracle:
    """The analytic gap with the contributor inputs, so no CAD kernel is needed."""

    def __call__(self, scenario, variation=None):
        from tolerance_arena.bindings import Variation
        from tolerance_arena.kernel_types import NativeMeasurement
        from tolerance_arena.oracle import reference_clearance_mm

        variation = variation if variation is not None else Variation()
        gap = reference_clearance_mm(
            scenario.angle_deg,
            scenario.offset_mm,
            coating_mm=variation.coating_mm,
            orbit_growth_mm=variation.orbit_growth_mm,
            angular_play_deg=variation.angular_play_deg,
        )
        return NativeMeasurement(gap, (0.0, 0.0, 0.0), (gap, 0.0, 0.0), False, 1)


def load_script():
    spec = importlib.util.spec_from_file_location(
        "omission_live_run", ROOT / "scripts" / "omission_live_run.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


SCRIPT = load_script()


def write_bundle(tmp_path: Path, *, angle=ANGLE, offset=OFFSET) -> Path:
    """A stored search bundle: the specification the search ran, with a narrower box."""
    bundle = tmp_path / "search-bundle"
    bundle.mkdir()
    document = m.fixture_spec().model_dump(mode="json")
    document["joints"][0]["limits_deg"] = [angle[0], angle[1]]
    document["uncertainties"][0]["bounds"] = [offset[0], offset[1]]
    (bundle / "specification.json").write_text(json.dumps(document), encoding="utf-8")
    return bundle


def run(tmp_path, wire, *, environ=ENV, measure=None, bundle=None):
    out = tmp_path / "record.json"
    code = SCRIPT.main(
        ["--bundle", str(bundle or write_bundle(tmp_path)), "--out", str(out)],
        environ=environ,
        transport=wire.transport(),
        measure=measure or VariationOracle(),
    )
    return code, out


def test_it_refuses_to_start_without_the_key_and_writes_nothing(tmp_path, capsys):
    out = tmp_path / "record.json"
    code = SCRIPT.main(
        ["--bundle", str(write_bundle(tmp_path)), "--out", str(out)],
        environ={},
        transport=Wire([]).transport(),
        measure=VariationOracle(),
    )
    captured = capsys.readouterr()
    assert code == 2
    assert not out.exists()
    assert "GROQ_API_KEY" in captured.err
    assert KEY not in captured.out + captured.err


def test_an_existing_record_is_not_overwritten(tmp_path, capsys):
    out = tmp_path / "record.json"
    out.write_text("{}\n", encoding="utf-8")
    wire = Wire(
        [
            tool_call_response("propose_contributors", {"proposals": [COATING]}),
            tool_call_response("OmissionSubmission", SUMMARY),
        ]
    )
    code = SCRIPT.main(
        ["--bundle", str(write_bundle(tmp_path)), "--out", str(out)],
        environ=ENV,
        transport=wire.transport(),
        measure=VariationOracle(),
    )
    assert code == 2
    assert out.read_text(encoding="utf-8") == "{}\n"
    assert wire.requests == []
    assert "exists" in capsys.readouterr().err


def test_a_bundle_without_a_specification_writes_nothing(tmp_path, capsys):
    bundle = tmp_path / "empty-bundle"
    bundle.mkdir()
    out = tmp_path / "record.json"
    code = SCRIPT.main(
        ["--bundle", str(bundle), "--out", str(out)],
        environ=ENV,
        transport=Wire([]).transport(),
        measure=VariationOracle(),
    )
    assert code == 2
    assert not out.exists()
    assert "specification" in capsys.readouterr().err


def test_the_clean_record_holds_the_live_fields_and_no_key(tmp_path, capsys):
    wire = Wire(
        [
            tool_call_response("propose_contributors", {"proposals": [COATING]}),
            tool_call_response("OmissionSubmission", SUMMARY),
        ]
    )
    code, out = run(tmp_path, wire)
    captured = capsys.readouterr()
    assert code == 0
    text = out.read_text(encoding="utf-8")
    record = json.loads(text)
    assert KEY not in text
    assert KEY not in captured.out + captured.err
    assert record["status"] == "completed"
    assert record["provider"] == "groq"
    assert record["model"] == "qwen/qwen3.8-27b"
    assert record["versions"]["python"]
    assert record["reasoning_effort"] == "low"
    assert record["admitted_tools"] == ["propose_contributors"]
    assert record["tool_calls"] == [
        {"name": "propose_contributors", "status": "success"},
        {"name": "OmissionSubmission", "status": "success"},
    ]
    assert record["tool_calls_ok"] is True
    assert record["schema_valid"] is True
    assert record["usage"]["totalTokens"] > 0
    assert record["stop_reason"]
    assert record["problem"]["box"] == {"angle_deg": [10.0, 80.0], "offset_mm": [-0.5, 0.5]}
    assert record["search_bundle"]["specification_sha256"]
    entry = record["report"]["entries"][0]
    assert entry["augmented_result_id"] in record["measured_result_ids"]


def test_the_key_is_removed_before_any_cad_work(tmp_path, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", KEY)
    seen: list[str | None] = []
    oracle = VariationOracle()

    def measure(scenario, variation=None):
        seen.append(os.environ.get("GROQ_API_KEY"))
        return oracle(scenario, variation)

    wire = Wire(
        [
            tool_call_response("propose_contributors", {"proposals": [COATING]}),
            tool_call_response("OmissionSubmission", SUMMARY),
        ]
    )
    code, _ = run(tmp_path, wire, measure=measure)
    assert code == 0
    assert seen and set(seen) == {None}
    assert os.environ.get("GROQ_API_KEY") is None


def test_a_provider_error_exits_one_and_records_the_status_without_the_key(tmp_path, capsys):
    wire = Wire([httpx2.Response(500, json={"error": {"message": "boom"}})])
    code, out = run(tmp_path, wire)
    captured = capsys.readouterr()
    assert code == 1
    text = out.read_text(encoding="utf-8")
    record = json.loads(text)
    assert record["status"] == "provider_error"
    assert record["stop_reason"] is None
    assert record["schema_valid"] is None
    assert record["tool_calls"] == []
    assert KEY not in text + captured.out + captured.err


def test_a_schema_invalid_reply_exits_one_and_records_false(tmp_path, capsys):
    bad = {"summary": "A candidate.", "gap_mm": 1.4}
    wire = Wire(
        [
            tool_call_response("OmissionSubmission", bad),
            tool_call_response("OmissionSubmission", bad),
        ]
    )
    code, out = run(tmp_path, wire)
    captured = capsys.readouterr()
    assert code == 1
    text = out.read_text(encoding="utf-8")
    record = json.loads(text)
    assert record["status"] == "no_structured_output"
    assert record["schema_valid"] is False
    assert [call["status"] for call in record["tool_calls"]] == ["error", "error"]
    assert KEY not in text + captured.out + captured.err


def test_a_tool_call_failure_exits_one_and_records_the_outcome(tmp_path, capsys):
    wire = Wire(
        [
            tool_call_response("propose_contributors", {"wrong": []}),
            tool_call_response("OmissionSubmission", SUMMARY),
        ]
    )
    code, out = run(tmp_path, wire)
    captured = capsys.readouterr()
    assert code == 1
    text = out.read_text(encoding="utf-8")
    record = json.loads(text)
    assert record["status"] == "completed"
    assert record["schema_valid"] is True
    assert record["tool_calls"][0] == {"name": "propose_contributors", "status": "error"}
    assert record["tool_calls_ok"] is False
    assert KEY not in text + captured.out + captured.err
