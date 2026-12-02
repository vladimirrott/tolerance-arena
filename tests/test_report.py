# SPDX-License-Identifier: EUPL-1.2
"""``arena report``: one self-contained page from an evidence bundle (issue 14).

The bundle is the section 5.3 layout this build can produce: ``specification.json``, the
normalized ``MechanismSpec``; ``scenario.json``, the concrete scenario; and ``result.json``, the
typed ``VerificationResult``. The tests assemble it through the real ``arena verify --spec``
command with an injected kernel, so the report reads exactly what the verifier wrote.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from html.parser import HTMLParser
from pathlib import Path

import pytest
from kernel_stubs import perfect_kernel

from tolerance_arena import cli, models, report

SRC = Path(__file__).resolve().parents[1] / "src"
NUMBER = re.compile(r"(?<![\w.])[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?(?![\w.])")


def make_bundle(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    *,
    scenario_document: dict[str, object] | None = None,
) -> Path:
    """Write a bundle whose result comes from ``arena verify --spec`` with the perfect kernel."""
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    spec = models.fixture_spec()
    spec_path = bundle / report.SPECIFICATION_FILE
    scenario_path = bundle / report.SCENARIO_FILE
    spec_path.write_text(
        json.dumps(spec.model_dump(mode="json"), indent=2) + "\n", encoding="utf-8"
    )
    scenario_path.write_text(
        json.dumps(scenario_document or models.fixture_scenario_document(), indent=2) + "\n",
        encoding="utf-8",
    )
    code = cli.main(
        ["verify", "--spec", str(spec_path), "--scenario", str(scenario_path), "--json"],
        measure=perfect_kernel,
    )
    assert code in {0, 1, 2}
    result = json.loads(capsys.readouterr().out)
    (bundle / report.RESULT_FILE).write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return bundle


class VisibleText(HTMLParser):
    """The text a browser shows, without tags, attributes, style or script."""

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.hidden = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"style", "script"}:
            self.hidden += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in {"style", "script"} and self.hidden:
            self.hidden -= 1

    def handle_data(self, data: str) -> None:
        if not self.hidden:
            self.parts.append(data)


class ExternalRequests(HTMLParser):
    """Every tag and every attribute that could make the page fetch something."""

    def __init__(self) -> None:
        super().__init__()
        self.tags: list[str] = []
        self.external: list[tuple[str, str, str | None]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.append(tag)
        for key, value in attrs:
            if key in {"src", "href"} or (
                value is not None and ("http://" in value or "https://" in value)
            ):
                self.external.append((tag, key, value))


def visible_text(document: str) -> str:
    parser = VisibleText()
    parser.feed(document)
    return "\n".join(parser.parts)


def bundle_numbers(bundle: Path) -> set[str]:
    found: set[str] = set()
    for name in (report.SPECIFICATION_FILE, report.SCENARIO_FILE, report.RESULT_FILE):
        found.update(NUMBER.findall((bundle / name).read_text(encoding="utf-8")))
    return found


# --- content ----------------------------------------------------------------------------------


def test_markdown_report_states_requirement_bounds_pair_result_environment_and_replay(
    tmp_path, capsys
):
    bundle = make_bundle(tmp_path, capsys)
    assert cli.main(["report", str(bundle)]) == 0
    out = capsys.readouterr().out
    for text in (
        "pin_obstacle_clearance",
        "minimum_clearance",
        "1.5",
        "pin",
        "obstacle",
        "arm_hinge",
        "0.0",
        "90.0",
        "placement_error",
        "-1.2",
        "1.2",
        "obstacle_placement_radius",
        "46.0",
        "47.0",
        "45.0",
        "measured distance",
        "0.799999999999998",
        "violated",
        "clearance_below_minimum",
        "python",
        "policy hash",
        "design hash",
        "scenario id",
        "result id",
        "arena verify --spec specification.json --scenario scenario.json",
    ):
        assert text in out, text


def test_report_states_the_scope_and_that_nothing_else_was_checked(tmp_path, capsys):
    bundle = make_bundle(tmp_path, capsys)
    result = json.loads((bundle / report.RESULT_FILE).read_text(encoding="utf-8"))
    assert cli.main(["report", str(bundle)]) == 0
    out = capsys.readouterr().out
    assert result["scope"]["statement"] in out
    assert "nothing else was checked" in out.lower()


def test_every_number_in_the_markdown_and_html_report_appears_in_the_bundle(tmp_path, capsys):
    bundle = make_bundle(tmp_path, capsys)
    expected = bundle_numbers(bundle)
    for fmt in ("markdown", "html"):
        assert cli.main(["report", str(bundle), "--format", fmt]) == 0
        out = capsys.readouterr().out
        text = out if fmt == "markdown" else visible_text(out)
        found = set(NUMBER.findall(text))
        assert found <= expected, (
            f"{fmt}: numbers absent from the bundle: {sorted(found - expected)}"
        )


def test_output_writes_the_page_and_leaves_stdout_empty(tmp_path, capsys):
    bundle = make_bundle(tmp_path, capsys)
    target = tmp_path / "report.html"
    assert cli.main(["report", str(bundle), "--format", "html", "--output", str(target)]) == 0
    assert capsys.readouterr().out == ""
    assert target.read_text(encoding="utf-8").startswith("<!DOCTYPE html>")


# --- tamper rejection --------------------------------------------------------------------------


def test_a_tampered_result_is_rejected_not_summarised(tmp_path, capsys):
    bundle = make_bundle(tmp_path, capsys)
    result_path = bundle / report.RESULT_FILE
    result = json.loads(result_path.read_text(encoding="utf-8"))
    result["verifier"][0]["version"] = "tampered"
    result_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    target = tmp_path / "report.md"
    assert cli.main(["report", str(bundle), "--output", str(target)]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "invalid bundle" in captured.err
    assert "result_id" in captured.err
    assert not target.exists()


def test_a_tampered_specification_is_rejected(tmp_path, capsys):
    bundle = make_bundle(tmp_path, capsys)
    spec_path = bundle / report.SPECIFICATION_FILE
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    spec["requirements"][0]["minimum_mm"] = 2.0
    spec_path.write_text(json.dumps(spec, indent=2) + "\n", encoding="utf-8")
    assert cli.main(["report", str(bundle)]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "policy hash" in captured.err


def test_a_tampered_design_value_is_rejected(tmp_path, capsys):
    bundle = make_bundle(tmp_path, capsys)
    spec_path = bundle / report.SPECIFICATION_FILE
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    spec["geometry"]["parameters"]["obstacle_placement_radius_mm"] = 46.5
    spec_path.write_text(json.dumps(spec, indent=2) + "\n", encoding="utf-8")
    assert cli.main(["report", str(bundle)]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "design hash" in captured.err


def test_a_tampered_scenario_is_rejected(tmp_path, capsys):
    bundle = make_bundle(tmp_path, capsys)
    scenario_path = bundle / report.SCENARIO_FILE
    scenario = json.loads(scenario_path.read_text(encoding="utf-8"))
    scenario["deviations_mm"]["placement_error"] = -1.0
    scenario_path.write_text(json.dumps(scenario, indent=2) + "\n", encoding="utf-8")
    assert cli.main(["report", str(bundle)]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "scenario" in captured.err


@pytest.mark.parametrize(
    "name",
    [report.SPECIFICATION_FILE, report.SCENARIO_FILE, report.RESULT_FILE],
)
def test_a_bundle_missing_a_file_is_rejected(tmp_path, capsys, name):
    bundle = make_bundle(tmp_path, capsys)
    (bundle / name).unlink()
    assert cli.main(["report", str(bundle)]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "is missing from the bundle" in captured.err


def test_a_missing_bundle_directory_is_rejected(tmp_path, capsys):
    assert cli.main(["report", str(tmp_path / "absent")]) == 2
    assert "not a bundle directory" in capsys.readouterr().err


def test_a_bundle_with_invalid_json_is_rejected(tmp_path, capsys):
    bundle = make_bundle(tmp_path, capsys)
    (bundle / report.RESULT_FILE).write_text("{not json", encoding="utf-8")
    assert cli.main(["report", str(bundle)]) == 2
    assert "not valid JSON" in capsys.readouterr().err


def test_a_bundle_whose_result_is_not_an_object_is_rejected(tmp_path, capsys):
    bundle = make_bundle(tmp_path, capsys)
    (bundle / report.RESULT_FILE).write_text("[]\n", encoding="utf-8")
    assert cli.main(["report", str(bundle)]) == 2
    assert "must hold a JSON object" in capsys.readouterr().err


def test_a_bundle_with_an_invalid_specification_is_rejected(tmp_path, capsys):
    bundle = make_bundle(tmp_path, capsys)
    spec_path = bundle / report.SPECIFICATION_FILE
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    spec["geometry"]["template_id"] = "other_template"
    spec_path.write_text(json.dumps(spec, indent=2) + "\n", encoding="utf-8")
    assert cli.main(["report", str(bundle)]) == 2
    assert "unsupported geometry template" in capsys.readouterr().err


# --- HTML and formats --------------------------------------------------------------------------


def test_html_opens_offline_with_no_external_requests(tmp_path, capsys):
    bundle = make_bundle(tmp_path, capsys)
    assert cli.main(["report", str(bundle), "--format", "html"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("<!DOCTYPE html>")
    parser = ExternalRequests()
    parser.feed(out)
    assert parser.external == []
    assert "script" not in parser.tags
    assert "link" not in parser.tags
    assert "img" not in parser.tags
    assert "http://" not in out
    assert "https://" not in out
    assert "@import" not in out
    assert "url(" not in out
    assert "Nothing else was checked" in out


def test_html_escapes_bundle_text(tmp_path, capsys):
    bundle = make_bundle(tmp_path, capsys)
    result_path = bundle / report.RESULT_FILE
    result = json.loads(result_path.read_text(encoding="utf-8"))
    result["scope"]["statement"] = (
        "Checked the pair pin/obstacle at this one pose only. Nothing else was checked: "
        "<script>alert('x')</script>."
    )
    resealed = models.VerificationResult.model_validate({**result, "result_id": ""})
    result_path.write_text(
        json.dumps(resealed.model_dump(mode="json"), indent=2) + "\n", encoding="utf-8"
    )
    assert cli.main(["report", str(bundle), "--format", "html"]) == 0
    out = capsys.readouterr().out
    assert "<script>alert" not in out
    assert "&lt;script&gt;" in out


def test_render_refuses_an_unknown_format(tmp_path, capsys):
    loaded = report.load_bundle(make_bundle(tmp_path, capsys))
    with pytest.raises(report.ReportError, match="unknown report format"):
        report.render(loaded, "xml")


def test_the_cli_refuses_an_unknown_format(tmp_path, capsys):
    bundle = make_bundle(tmp_path, capsys)
    assert cli.main(["report", str(bundle), "--format", "xml"]) == 2
    assert "invalid choice" in capsys.readouterr().err


def test_report_imports_no_agent_runtime_or_network():
    code = (
        "import socket, sys; "
        "socket.socket.connect = lambda *a, **k: (_ for _ in ()).throw(AssertionError('network')); "
        "import tolerance_arena.report; "
        "assert 'strands' not in sys.modules; "
        "assert 'openai' not in sys.modules; "
        "assert 'httpx2' not in sys.modules; "
        "print('offline')"
    )
    done = subprocess.run(
        [sys.executable, "-c", code],
        cwd=SRC.parent,
        env={"PYTHONPATH": str(SRC), "PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "offline"
