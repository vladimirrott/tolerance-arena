# SPDX-License-Identifier: EUPL-1.2
"""One self-contained clearance report from an evidence bundle (issue 14).

A bundle is the section 5.3 layout this build can produce: ``specification.json`` (the normalized
``MechanismSpec``), ``scenario.json`` (the concrete scenario) and ``result.json`` (the typed
``VerificationResult``). The report copies values from those files and computes no engineering
number. Loading validates the result seal and the links between the three documents, so an edited
bundle is refused instead of summarised. The HTML carries inline style only and requests nothing
from outside the file. No CAD library, provider SDK, web server or network is imported here.
"""

from __future__ import annotations

import html
import json
import re
from dataclasses import dataclass
from pathlib import Path

from tolerance_arena import models as m

SPECIFICATION_FILE = "specification.json"
SCENARIO_FILE = "scenario.json"
RESULT_FILE = "result.json"
REPLAY_COMMAND = f"arena verify --spec {SPECIFICATION_FILE} --scenario {SCENARIO_FILE}"
FORMATS = ("markdown", "html")
_MARKDOWN_ESCAPES = {
    ord(char): f"\\{char}" for char in ("\\", "`", "*", "_", "[", "]", "(", ")", "#", "!", "|", "~")
}
_LIST_MARKER = re.compile(r"^([-+]|\d+[.)])(?=\s)")

_STYLE = (
    "body { font-family: sans-serif; }\n"
    "table { border-collapse: collapse; }\n"
    "th, td { text-align: left; vertical-align: top; }\n"
    "th { font-weight: bold; }\n"
)


class ReportError(ValueError):
    """The bundle is missing, malformed, tampered, or the report format is unknown."""


@dataclass(frozen=True)
class Bundle:
    """The three raw documents and their validated models."""

    specification: dict[str, object]
    scenario: dict[str, object]
    result: dict[str, object]
    spec: m.MechanismSpec
    scenario_model: m.Scenario
    result_model: m.VerificationResult


@dataclass(frozen=True)
class Row:
    label: str
    value: str


@dataclass(frozen=True)
class Section:
    heading: str
    rows: tuple[Row, ...] = ()
    text: str = ""
    command: str = ""


def _mapping(value: object) -> dict[str, object]:
    if not isinstance(value, dict):
        return {}
    return {str(key): item for key, item in value.items()}


def _sequence(value: object) -> list[object]:
    return value if isinstance(value, list) else []


def _show(value: object) -> str:
    """A bundle value as text. Numbers keep their JSON spelling and nothing is computed."""
    if isinstance(value, str):
        return value
    if value is None:
        return "none"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return json.dumps(value, allow_nan=False)
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


def _read_json(path: Path) -> dict[str, object]:
    if not path.is_file():
        raise ReportError(f"{path.name} is missing from the bundle")
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ReportError(f"{path.name} is not valid JSON: {exc}") from exc
    except (OSError, UnicodeDecodeError) as exc:
        raise ReportError(f"{path.name} cannot be read: {exc}") from exc
    if not isinstance(document, dict):
        raise ReportError(f"{path.name} must hold a JSON object")
    return {str(key): item for key, item in document.items()}


def load_bundle(directory: str | Path) -> Bundle:
    """Read and validate the three bundle documents, or refuse the bundle.

    The ``VerificationResult`` seal covers the result content, the scenario seal covers the
    scenario, and the policy and design hashes bind the result to the specification. A change
    in any file therefore fails one of these checks.
    """
    root = Path(directory)
    if not root.is_dir():
        raise ReportError(f"{root} is not a bundle directory")
    specification = _read_json(root / SPECIFICATION_FILE)
    scenario = _read_json(root / SCENARIO_FILE)
    result = _read_json(root / RESULT_FILE)
    try:
        spec = m.parse_spec_document(specification)
        scenario_model = m.parse_scenario_document(spec, scenario)
        result_model = m.VerificationResult.model_validate(result)
    except ValueError as exc:
        raise ReportError(str(exc)) from exc
    design = m.DesignRevision.from_spec(spec)
    if result_model.policy_hash != spec.policy_hash():
        raise ReportError("result.json policy hash does not match specification.json")
    if result_model.design_hash != design.geometry_hash:
        raise ReportError("result.json design hash does not match specification.json")
    if result_model.scenario.scenario_id != scenario_model.scenario_id:
        raise ReportError("result.json scenario does not match scenario.json")
    return Bundle(
        specification=specification,
        scenario=scenario,
        result=result,
        spec=spec,
        scenario_model=scenario_model,
        result_model=result_model,
    )


def _checked_pair(result: dict[str, object]) -> tuple[str, str]:
    scope = _mapping(result.get("scope"))
    pair = _sequence(scope.get("checked_pair"))
    if len(pair) != 2:
        raise ReportError("result.json scope does not name one checked pair")
    return str(pair[0]), str(pair[1])


def _range(values: list[object]) -> str:
    if len(values) != 2:
        return _show(values)
    return f"{_show(values[0])} to {_show(values[1])}"


def _requirement_section(spec: dict[str, object]) -> Section:
    rows: list[Row] = []
    for raw in _sequence(spec.get("requirements")):
        requirement = _mapping(raw)
        rows.extend(
            [
                Row("requirement id", _show(requirement.get("id"))),
                Row("type", _show(requirement.get("type"))),
                Row("occurrences", _show(requirement.get("occurrences"))),
                Row("minimum clearance (mm)", _show(requirement.get("minimum_mm"))),
            ]
        )
    return Section("Requirement", tuple(rows))


def _bounds_section(spec: dict[str, object], scenario: dict[str, object]) -> Section:
    rows: list[Row] = []
    for raw in _sequence(spec.get("joints")):
        joint = _mapping(raw)
        rows.append(
            Row(
                f"joint {_show(joint.get('id'))} limits (deg)",
                _range(_sequence(joint.get("limits_deg"))),
            )
        )
    for raw in _sequence(spec.get("uncertainties")):
        uncertainty = _mapping(raw)
        rows.append(
            Row(
                f"uncertainty {_show(uncertainty.get('id'))} bounds (mm)",
                _range(_sequence(uncertainty.get("bounds"))),
            )
        )
    design_space = _mapping(spec.get("design_space"))
    for raw in _sequence(design_space.get("editable_parameters")):
        editable = _mapping(raw)
        rows.append(
            Row(
                f"design {_show(editable.get('target'))} bounds (mm)",
                _range(_sequence(editable.get("bounds"))),
            )
        )
    positions = _mapping(scenario.get("joint_positions_deg"))
    for joint_id in sorted(positions):
        rows.append(Row(f"scenario joint {joint_id} (deg)", _show(positions[joint_id])))
    deviations = _mapping(scenario.get("deviations_mm"))
    for deviation_id in sorted(deviations):
        rows.append(Row(f"scenario deviation {deviation_id} (mm)", _show(deviations[deviation_id])))
    return Section("Declared bounds and scenario", tuple(rows))


def _result_section(result: dict[str, object]) -> Section:
    query = _mapping(result.get("query"))
    settings = _mapping(query.get("settings"))
    rows = [
        Row("execution", _show(result.get("execution"))),
        Row("kernel status", _show(query.get("kernel_status"))),
        Row("relation", _show(query.get("relation"))),
        Row("measured distance (mm)", _show(query.get("minimum_distance_mm"))),
        Row("oracle tolerance (mm)", _show(settings.get("oracle_tolerance_mm"))),
        Row("ambiguity band (mm)", _show(settings.get("ambiguity_band_mm"))),
    ]
    for raw in _sequence(result.get("constraints")):
        constraint = _mapping(raw)
        requirement_id = _show(constraint.get("requirement_id"))
        rows.extend(
            [
                Row(f"requirement {requirement_id} verdict", _show(constraint.get("verdict"))),
                Row(
                    f"requirement {requirement_id} threshold (mm)",
                    _show(constraint.get("threshold_mm")),
                ),
                Row(
                    f"requirement {requirement_id} reason codes",
                    _show(constraint.get("reason_codes")),
                ),
            ]
        )
    scenario = _mapping(result.get("scenario"))
    rows.extend(
        [
            Row("scenario id", _show(scenario.get("scenario_id"))),
            Row("policy hash", _show(result.get("policy_hash"))),
            Row("design hash", _show(result.get("design_hash"))),
            Row("result id", _show(result.get("result_id"))),
        ]
    )
    return Section("Measured result", tuple(rows))


def _scope_section(result: dict[str, object]) -> Section:
    scope = _mapping(result.get("scope"))
    return Section("Scope limits", text=_show(scope.get("statement")))


def _environment_section(result: dict[str, object]) -> Section:
    rows: list[Row] = []
    for raw in _sequence(result.get("verifier")):
        fact = _mapping(raw)
        rows.append(Row(_show(fact.get("name")), _show(fact.get("version"))))
    if not rows:
        rows.append(Row("verifier", "not recorded"))
    return Section("Environment", tuple(rows))


def _replay_section() -> Section:
    return Section(
        "Replay",
        text="From the bundle directory, this command repeats the measurement:",
        command=REPLAY_COMMAND,
    )


def build_document(bundle: Bundle) -> tuple[str, tuple[Section, ...]]:
    """The report title and sections, all values copied from the bundle."""
    first, second = _checked_pair(bundle.result)
    title = f"Clearance report: {first} vs {second}"
    sections = (
        _requirement_section(bundle.specification),
        _bounds_section(bundle.specification, bundle.scenario),
        _result_section(bundle.result),
        _scope_section(bundle.result),
        _environment_section(bundle.result),
        _replay_section(),
    )
    return title, sections


def _escape_list_marker(match: re.Match[str]) -> str:
    marker = match.group(0)
    return marker[:-1] + "\\" + marker[-1]


def _markdown(value: str) -> str:
    """One bundle value as inert Markdown text on a single line.

    HTML characters become entities, Markdown punctuation gets a backslash, and a line-leading
    list marker is escaped because section text starts its own line. CR and LF become spaces so a
    value cannot open a new block. The renderer adds the only structural line breaks.
    """
    single_line = value.replace("\r", " ").replace("\n", " ")
    escaped = single_line.translate(_MARKDOWN_ESCAPES)
    escaped = html.escape(escaped, quote=False)
    return _LIST_MARKER.sub(_escape_list_marker, escaped, count=1)


def render_markdown(bundle: Bundle) -> str:
    title, sections = build_document(bundle)
    return render_document_markdown(title, sections)


def render_document_markdown(title: str, sections: tuple[Section, ...]) -> str:
    """The Markdown page of ``title`` and ``sections``. Shared with the assembly report."""
    lines = [f"# {_markdown(title)}", ""]
    for section in sections:
        lines.extend([f"## {section.heading}", ""])
        if section.text:
            lines.extend([_markdown(section.text), ""])
        for row in section.rows:
            lines.append(f"- {_markdown(row.label)}: {_markdown(row.value)}")
        if section.rows:
            lines.append("")
        if section.command:
            lines.extend(["```", section.command, "```", ""])
    return "\n".join(lines).rstrip("\n") + "\n"


def _escaped(value: str) -> str:
    return html.escape(value, quote=True)


def render_html(bundle: Bundle) -> str:
    title, sections = build_document(bundle)
    return render_document_html(title, sections)


def render_document_html(title: str, sections: tuple[Section, ...]) -> str:
    """The HTML page of ``title`` and ``sections``. Shared with the assembly report."""
    parts = [
        "<!DOCTYPE html>",
        '<html lang="en">',
        "<head>",
        '<meta charset="utf-8">',
        f"<title>{_escaped(title)}</title>",
        f"<style>{_STYLE}</style>",
        "</head>",
        "<body>",
        f"<h1>{_escaped(title)}</h1>",
    ]
    for section in sections:
        parts.append("<section>")
        parts.append(f"<h2>{_escaped(section.heading)}</h2>")
        if section.text:
            parts.append(f"<p>{_escaped(section.text)}</p>")
        if section.rows:
            parts.append("<table>")
            parts.append("<tbody>")
            for row in section.rows:
                parts.append(
                    f'<tr><th scope="row">{_escaped(row.label)}</th>'
                    f"<td>{_escaped(row.value)}</td></tr>"
                )
            parts.append("</tbody>")
            parts.append("</table>")
        if section.command:
            parts.append(f"<pre><code>{_escaped(section.command)}</code></pre>")
        parts.append("</section>")
    parts.extend(["</body>", "</html>"])
    return "\n".join(parts) + "\n"


def render(bundle: Bundle, fmt: str) -> str:
    """Render ``bundle`` as ``markdown`` or ``html``; any other format is refused."""
    if fmt == "markdown":
        return render_markdown(bundle)
    if fmt == "html":
        return render_html(bundle)
    raise ReportError(f"unknown report format {fmt!r}: choose markdown or html")
