# SPDX-License-Identifier: EUPL-1.2
"""The live sign probe (issue 58): its request shapes, its counting and its credential hygiene.

The probe measures a provider behaviour, so it is a live script and runs in no gate. These tests
drive it through a fake transport and a fake HTTP opener: nothing leaves the process.
"""

from __future__ import annotations

import importlib.util
import io
import json
import re
import sys
import urllib.error
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
KEY = "gsk-probe-SECRET-value"
ENV = {"GROQ_API_KEY": KEY}


def load_script() -> Any:
    spec = importlib.util.spec_from_file_location(
        "groq_sign_probe", ROOT / "scripts" / "groq_sign_probe.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["groq_sign_probe"] = module
    spec.loader.exec_module(module)
    return module


PROBE = load_script()


def arguments(*offsets: object) -> str:
    angles = (45, 30, 60, 75)
    return json.dumps(
        {
            "scenarios": [
                {"angle_deg": a, "offset_mm": o} for a, o in zip(angles, offsets, strict=True)
            ]
        }
    )


def run(transport: Any, argv: list[str] | None = None, env: Any = ENV) -> tuple[int, str]:
    out = io.StringIO()
    code = PROBE.main(argv or [], environ=env, transport=transport, out=out)
    return code, out.getvalue()


class Recorder:
    """A transport that records each request body and answers with a canned argument string."""

    def __init__(self, answer: Any) -> None:
        self.answer = answer
        self.bodies: list[dict[str, Any]] = []

    def __call__(self, body: dict[str, Any]) -> str:
        self.bodies.append(body)
        return self.answer(body) if callable(self.answer) else self.answer


def keeps_the_sign(body: dict[str, Any]) -> str:
    item = body["tools"][0]["function"]["parameters"]["properties"]["scenarios"]["items"]
    kind = item["properties"]["offset_mm"]["type"]
    if kind == "string":
        return arguments("-1.2", "-0.6", "-0.3", "-1.0")
    if kind == "integer":
        return arguments(-2, -1, -3, -1)
    return arguments(-1.2, -0.6, -0.3, -1.0)


def drops_the_sign(_body: dict[str, Any]) -> str:
    return arguments(1.2, 0.6, 0.3, 1.0)


# --- start-up: the key ------------------------------------------------------------------------


@pytest.mark.parametrize("env", [{}, {"GROQ_API_KEY": ""}, {"GROQ_API_KEY": "   "}, {"OTHER": "x"}])
def test_the_probe_refuses_to_start_without_a_key_and_calls_nothing(env: dict[str, str]) -> None:
    transport = Recorder(drops_the_sign)
    code, text = run(transport, env=env)
    assert code == 2
    assert transport.bodies == []
    assert "GROQ_API_KEY" in text


def test_the_key_is_not_taken_from_a_command_line_argument(
    capsys: pytest.CaptureFixture[str],
) -> None:
    transport = Recorder(drops_the_sign)
    with pytest.raises(SystemExit) as caught:
        run(transport, argv=["--key", KEY], env={})
    assert caught.value.code == 2
    assert transport.bodies == []
    seen = capsys.readouterr()
    assert KEY not in seen.err and KEY not in seen.out


def test_the_key_never_reaches_a_request_body_or_the_printed_table() -> None:
    transport = Recorder(keeps_the_sign)
    code, text = run(transport)
    assert code == 0
    assert KEY not in text
    assert all(KEY not in json.dumps(body) for body in transport.bodies)


def test_a_failed_call_prints_its_class_and_never_the_key() -> None:
    def failing(_body: dict[str, Any]) -> str:
        raise RuntimeError(f"Authorization: Bearer {KEY}")

    code, text = run(failing)
    assert code == 1
    assert KEY not in text and "Bearer" not in text
    assert "RuntimeError" in text


# --- the requests -----------------------------------------------------------------------------


def test_the_probe_makes_ten_calls_per_encoding_over_five_encodings() -> None:
    transport = Recorder(keeps_the_sign)
    code, _ = run(transport)
    assert code == 0
    assert len(transport.bodies) == 50
    assert PROBE.CALLS_PER_ENCODING == 10


def test_the_probe_runs_the_five_cases_of_the_defect_table() -> None:
    kinds = []
    for case in PROBE.CASES:
        body = PROBE.request_body(case)
        item = body["tools"][0]["function"]["parameters"]["properties"]["scenarios"]["items"]
        kinds.append((case.name, body["model"], item["properties"]["offset_mm"]))
    assert [(n, m) for n, m, _ in kinds] == [
        ("number", "qwen/qwen3.8-27b"),
        ("number with minimum and maximum", "qwen/qwen3.8-27b"),
        ("string", "qwen/qwen3.8-27b"),
        ("integer", "qwen/qwen3.8-27b"),
        ("number", "openai/gpt-oss-120b"),
    ]
    assert kinds[0][2] == {"type": "number"}
    assert kinds[1][2] == {"type": "number", "minimum": -1.2, "maximum": 1.2}
    assert kinds[2][2]["type"] == "string" and "-1.2" in kinds[2][2]["description"]
    assert kinds[3][2] == {"type": "integer"}
    assert kinds[4][2] == {"type": "number"}


def test_the_request_shape_is_the_one_the_note_records() -> None:
    body = PROBE.request_body(PROBE.CASES[0])
    assert {k: v for k, v in body.items() if k not in ("tools", "messages")} == {
        "model": "qwen/qwen3.8-27b",
        "temperature": 0.2,
        "max_tokens": 600,
        "reasoning_effort": "low",
        "tool_choice": "auto",
    }
    function = body["tools"][0]["function"]
    assert body["tools"][0]["type"] == "function" and function["name"] == "evaluate_scenarios"
    assert function["parameters"]["required"] == ["scenarios"]
    (message,) = body["messages"]
    assert message["role"] == "user"
    for expected in ("angle 45 offset -1.2", "angle 30 offset -0.6", "angle 60 offset -0.3"):
        assert expected in message["content"]
    assert "angle 75 offset -1.0" in message["content"]


def test_the_integer_case_asks_for_whole_negative_values() -> None:
    body = PROBE.request_body(PROBE.CASES[3])
    text = body["messages"][0]["content"]
    for expected in ("offset -2", "offset -1", "offset -3"):
        assert expected in text
    assert "-1.2" not in text


# --- the counting and the table ---------------------------------------------------------------


def test_a_provider_that_drops_every_sign_prints_zero_of_forty() -> None:
    code, text = run(Recorder(drops_the_sign))
    assert code == 0
    rows = [line for line in text.splitlines() if "negative offsets kept" in line]
    assert len(rows) == 5
    assert all("kept 0 of 40" in row for row in rows)


def test_a_provider_that_keeps_every_sign_prints_forty_of_forty() -> None:
    code, text = run(Recorder(keeps_the_sign))
    assert code == 0
    rows = [line for line in text.splitlines() if "negative offsets kept" in line]
    assert len(rows) == 5 and all("kept 40 of 40" in row for row in rows)


def test_the_table_names_each_encoding_and_model() -> None:
    _, text = run(Recorder(keeps_the_sign))
    assert "qwen/qwen3.8-27b" in text and "openai/gpt-oss-120b" in text
    for name in ("number with minimum and maximum", "string", "integer"):
        assert name in text


def test_a_mixed_answer_counts_only_the_negative_values() -> None:
    answers = iter([arguments(-1.2, 0.6, -0.3, 1.0)] * 10 + [arguments(1, 1, 1, 1)] * 40)
    code, text = run(lambda _body: next(answers))
    assert code == 0
    first = next(line for line in text.splitlines() if "negative offsets kept" in line)
    assert "kept 20 of 40" in first


def test_a_zero_is_not_a_kept_negative() -> None:
    code, text = run(Recorder(lambda _body: arguments(0, -0.0, 0.0, "0")))
    assert code == 0
    assert all("kept 0 of 40" in row for row in text.splitlines() if "negative offsets kept" in row)


def test_a_text_that_is_not_a_number_is_not_a_kept_negative() -> None:
    code, text = run(Recorder(lambda _body: arguments("nan", "-", "x", None)))
    assert code == 0
    assert all("kept 0 of 40" in row for row in text.splitlines() if "negative offsets kept" in row)


@pytest.mark.parametrize(
    "answer",
    [
        "not json",
        "[]",
        "{}",
        '{"scenarios": []}',
        '{"scenarios": 3}',
        '{"scenarios": [1, 2]}',
        '{"scenarios": [{}]}',
    ],
)
def test_an_unusable_answer_is_a_failed_call_that_keeps_the_requested_count(answer: str) -> None:
    code, text = run(Recorder(answer))
    assert code == 1
    rows = [line for line in text.splitlines() if "negative offsets kept" in line]
    assert len(rows) == 5
    assert all("kept 0 of 40" in row and "10 of 10 calls failed" in row for row in rows)


def test_some_failed_calls_still_leave_the_requested_count_at_forty() -> None:
    state = {"n": 0}

    def flaky(body: dict[str, Any]) -> str:
        state["n"] += 1
        if state["n"] <= 3:
            raise TimeoutError("slow")
        return keeps_the_sign(body)

    code, text = run(flaky)
    assert code == 0
    first = next(line for line in text.splitlines() if "negative offsets kept" in line)
    assert "kept 28 of 40" in first and "3 of 10 calls failed" in first


# --- the real transport, with a fake opener ---------------------------------------------------


class FakeResponse:
    def __init__(self, payload: dict[str, Any]) -> None:
        self._data = json.dumps(payload).encode()

    def read(self) -> bytes:
        return self._data

    def __enter__(self) -> FakeResponse:
        return self

    def __exit__(self, *_exc: object) -> None:
        return None


def completion(arguments_text: str) -> dict[str, Any]:
    call = {"function": {"name": "evaluate_scenarios", "arguments": arguments_text}}
    return {"choices": [{"message": {"tool_calls": [call]}}]}


def test_the_http_transport_posts_json_to_groq_with_the_key_only_in_the_header() -> None:
    seen: dict[str, Any] = {}

    def opener(request: Any, timeout: float) -> FakeResponse:
        seen["url"] = request.full_url
        seen["method"] = request.get_method()
        seen["headers"] = {k.lower(): v for k, v in request.header_items()}
        seen["body"] = request.data
        seen["timeout"] = timeout
        return FakeResponse(completion('{"scenarios": []}'))

    transport = PROBE.http_transport(KEY, opener=opener)
    body = PROBE.request_body(PROBE.CASES[0])
    assert transport(body) == '{"scenarios": []}'
    assert seen["url"] == "https://api.groq.com/openai/v1/chat/completions"
    assert seen["method"] == "POST"
    assert seen["headers"]["authorization"] == f"Bearer {KEY}"
    assert seen["headers"]["content-type"] == "application/json"
    assert json.loads(seen["body"]) == body and KEY not in seen["body"].decode()
    assert seen["timeout"] == 60


def test_the_http_transport_reports_only_the_status_of_a_refused_call() -> None:
    def opener(request: Any, timeout: float) -> FakeResponse:
        raise urllib.error.HTTPError(
            request.full_url,
            403,
            f"Forbidden {KEY}",
            {},
            io.BytesIO(KEY.encode()),  # type: ignore[arg-type]
        )

    transport = PROBE.http_transport(KEY, opener=opener)
    with pytest.raises(PROBE.ProbeCallFailed) as caught:
        transport(PROBE.request_body(PROBE.CASES[0]))
    assert "403" in str(caught.value) and KEY not in str(caught.value)


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"choices": []},
        {"choices": [{"message": {}}]},
        {"choices": [{"message": {"tool_calls": []}}]},
    ],
)
def test_an_answer_without_a_tool_call_is_a_failed_call(payload: dict[str, Any]) -> None:
    transport = PROBE.http_transport(KEY, opener=lambda _r, timeout: FakeResponse(payload))
    with pytest.raises(PROBE.ProbeCallFailed):
        transport(PROBE.request_body(PROBE.CASES[0]))


def test_main_builds_the_http_transport_from_the_environment_key_when_none_is_injected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    built: list[str] = []

    def fake_http_transport(key: str, **_kwargs: Any) -> Any:
        built.append(key)
        return Recorder(keeps_the_sign)

    monkeypatch.setattr(PROBE, "http_transport", fake_http_transport)
    out = io.StringIO()
    assert PROBE.main([], environ=ENV, out=out) == 0
    assert built == [KEY] and KEY not in out.getvalue()


# --- the probe belongs to no gate -------------------------------------------------------------


def test_no_gate_hook_or_test_runs_the_probe() -> None:
    probe = re.compile(r"groq_sign_probe")
    guarded = [
        *ROOT.glob("scripts/check-*.sh"),
        *ROOT.glob("scripts/hook-*.sh"),
        *ROOT.glob(".kiro/hooks/*.json"),
        *ROOT.glob(".githooks/*"),
    ]
    assert guarded, "no gate file found: the check proves nothing"
    assert [str(p) for p in guarded if probe.search(p.read_text(encoding="utf-8"))] == []
    for test in ROOT.glob("tests/**/*.py"):
        if test.name == Path(__file__).name:
            continue
        assert not probe.search(test.read_text(encoding="utf-8")), test


def test_the_script_has_no_import_time_side_effect() -> None:
    assert callable(PROBE.main) and len(PROBE.CASES) == 5
