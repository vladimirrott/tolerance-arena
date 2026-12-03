# SPDX-License-Identifier: EUPL-1.2
"""The fixture live-run script's credential hygiene and sanitized record (issue 23, FP-08).

The fake Groq wire stands in for the provider and fake solids for the kernel, so nothing leaves
the process. The key is a canary: it must never appear in output or in the record.
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
from pathlib import Path

import pytest
from test_prose_fixture import FULL_DESCRIPTION, fake_builder

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests" / "agents"))

from wire import Wire, text_response, tool_call_response  # noqa: E402

pytestmark = pytest.mark.agents

KEY = "gsk-live-SECRET-value"
ENV = {"GROQ_API_KEY": KEY, "TOLERANCE_ARENA_MODEL_ID": "qwen/qwen3.8-27b"}
PROPOSAL = {
    "pin_radius": {"state": "given", "value": 2, "unit": "mm", "quote": "pin of 2 mm radius"},
    "pin_orbit_radius": {"state": "given", "value": 40, "unit": "mm", "quote": "40 mm arm"},
    "obstacle_radius": {
        "state": "given",
        "value": 2,
        "unit": "mm",
        "quote": "post of 2 mm radius",
    },
    "cylinder_height": {"state": "given", "value": 8, "unit": "mm", "quote": "8 mm high"},
    "obstacle_placement_radius": {
        "state": "given",
        "value": 46,
        "unit": "mm",
        "quote": "at 46 mm",
    },
    "obstacle_placement_angle": {
        "state": "given",
        "value": 45,
        "unit": "degrees",
        "quote": "45 degrees",
    },
    "placement_offset": {
        "state": "given",
        "value": 1.2,
        "unit": "mm",
        "quote": "plus or minus 1.2 mm",
    },
    "minimum_clearance": {
        "state": "given",
        "value": 1.5,
        "unit": "mm",
        "quote": "1.5 mm requirement",
    },
    "unsupported": [],
}


def load_script():
    spec = importlib.util.spec_from_file_location(
        "fixture_live_run", ROOT / "scripts" / "fixture_live_run.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


SCRIPT = load_script()


def write_description(tmp_path: Path) -> Path:
    path = tmp_path / "description.txt"
    path.write_text(FULL_DESCRIPTION, encoding="utf-8")
    return path


def test_it_refuses_to_start_without_the_key_and_writes_nothing(tmp_path, capsys):
    out = tmp_path / "record.json"
    code = SCRIPT.main(
        ["--description", str(write_description(tmp_path)), "--out", str(out)],
        environ={},
        transport=Wire([]).transport(),
        builder=fake_builder,
    )
    captured = capsys.readouterr()
    assert code == 2
    assert not out.exists()
    assert "GROQ_API_KEY" in captured.err
    assert KEY not in captured.out + captured.err


def test_the_record_and_output_never_contain_the_key(tmp_path, capsys):
    out = tmp_path / "record.json"
    wire = Wire([tool_call_response("FixtureProposal", PROPOSAL)])
    code = SCRIPT.main(
        ["--description", str(write_description(tmp_path)), "--out", str(out)],
        environ=ENV,
        transport=wire.transport(),
        builder=fake_builder,
    )
    captured = capsys.readouterr()
    assert code == 0
    assert len(wire.requests) == 1
    text = out.read_text(encoding="utf-8")
    record = json.loads(text)
    assert KEY not in text
    assert KEY not in captured.out + captured.err
    assert record["kind"] == "fixture_live_run"
    assert record["provider"] == "groq"
    assert record["model"] == "qwen/qwen3.8-27b"
    assert record["clearance_verification"] == "not_run"
    assert record["spec"]["geometry"]["template_id"] == "rotating_pin_v1"
    assert len(record["echo_sha256"]) == 12
    assert record["budget"]["model_requests"]["used"] == 1
    assert "api_key" not in text.lower()


def test_the_key_is_removed_before_any_cad_work(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", KEY)
    seen: list[str | None] = []

    def builder(spec):
        seen.append(os.environ.get("GROQ_API_KEY"))
        return fake_builder(spec)

    out = tmp_path / "record.json"
    wire = Wire([tool_call_response("FixtureProposal", PROPOSAL)])
    code = SCRIPT.main(
        ["--description", str(write_description(tmp_path)), "--out", str(out)],
        environ=ENV,
        transport=wire.transport(),
        builder=builder,
    )
    assert code == 0
    assert seen == [None]


def test_an_existing_record_is_not_overwritten(tmp_path, capsys):
    out = tmp_path / "record.json"
    out.write_text("{}\n", encoding="utf-8")
    wire = Wire([tool_call_response("FixtureProposal", PROPOSAL)])
    code = SCRIPT.main(
        ["--description", str(write_description(tmp_path)), "--out", str(out)],
        environ=ENV,
        transport=wire.transport(),
        builder=fake_builder,
    )
    assert code == 2
    assert out.read_text(encoding="utf-8") == "{}\n"
    assert wire.requests == []
    assert "exists" in capsys.readouterr().err


def test_a_missing_description_writes_nothing(tmp_path, capsys):
    out = tmp_path / "record.json"
    code = SCRIPT.main(
        ["--description", str(tmp_path / "absent.txt"), "--out", str(out)],
        environ=ENV,
        transport=Wire([]).transport(),
        builder=fake_builder,
    )
    assert code == 2
    assert not out.exists()
    assert "description" in capsys.readouterr().err


def test_a_failed_extraction_records_why_without_the_key(tmp_path, capsys):
    # The first live run on 2026-12-03 recorded the detail "NoneType", which names nothing.
    out = tmp_path / "record.json"
    wire = Wire([text_response("I cannot call the tool.")])
    code = SCRIPT.main(
        ["--description", str(write_description(tmp_path)), "--out", str(out)],
        environ=ENV,
        transport=wire.transport(),
        builder=fake_builder,
    )
    captured = capsys.readouterr()
    assert code == 1
    text = out.read_text(encoding="utf-8")
    record = json.loads(text)
    assert record["status"] == "no_structured_output"
    assert "stop reason" in record["detail"]
    assert "NoneType" not in record["detail"]
    assert KEY not in text + captured.out + captured.err
