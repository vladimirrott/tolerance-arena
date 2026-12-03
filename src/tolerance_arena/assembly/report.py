# SPDX-License-Identifier: EUPL-1.2
"""One self-contained clearance report for an assembly bundle (AP-09).

The page copies every value from the four stored records (``specification.json``,
``scenario.json``, ``result.json`` and ``provenance.json``) and computes no engineering number.
The static text holds no number. The pages are rendered by the pin report's renderers, which
escape every value and request nothing from outside the file. Loading and validating a bundle is
done by ``bundle.load_bundle`` before the report is built, so an edited bundle is refused.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from tolerance_arena import report as pin_report
from tolerance_arena.report import Row, Section

FORMATS = pin_report.FORMATS
REPLAY_COMMAND = "arena assembly replay BUNDLE_DIRECTORY"
REPORT_COMMAND = "arena assembly report BUNDLE_DIRECTORY"


class ReportError(ValueError):
    """The report format is unknown or the stored records lack a field the report prints."""


@dataclass(frozen=True)
class Documents:
    """The four stored records, as decoded JSON."""

    specification: dict[str, object]
    scenario: dict[str, object]
    result: dict[str, object]
    provenance: dict[str, object]


def show(value: object) -> str:
    """A stored value as text. Numbers keep their JSON spelling and nothing is computed."""
    if isinstance(value, str):
        return value
    if value is None:
        return "none"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int | float):
        return json.dumps(value, allow_nan=False)
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


def _mapping(value: object) -> dict[str, object]:
    return {str(k): v for k, v in value.items()} if isinstance(value, dict) else {}


def _sequence(value: object) -> list[object]:
    return value if isinstance(value, list) else []


def _pair(documents: Documents) -> tuple[str, str]:
    pair = _sequence(documents.result.get("checked_pair"))
    if len(pair) != 2:
        raise ReportError("result.json does not name one checked pair")
    return str(pair[0]), str(pair[1])


def _requirement_section(documents: Documents) -> Section:
    requirement = _mapping(documents.specification.get("requirement"))
    parts = _sequence(requirement.get("parts"))
    return Section(
        "Requirement",
        (
            Row("assembly", show(documents.specification.get("assembly_id"))),
            Row("requirement id", show(requirement.get("id"))),
            Row("type", show(requirement.get("type"))),
            Row("first part", show(parts[0] if parts else None)),
            Row("second part", show(parts[1] if len(parts) > 1 else None)),
            Row("minimum clearance (mm)", show(requirement.get("minimum_mm"))),
        ),
    )


def _bounds_section(documents: Documents) -> Section:
    joint = _mapping(documents.specification.get("joint"))
    deviation = _mapping(documents.specification.get("deviation"))
    joint_range = _sequence(joint.get("range"))
    delta_range = _sequence(deviation.get("range_mm"))
    unit = show(joint.get("unit"))
    low = joint_range[0] if joint_range else None
    high = joint_range[1] if len(joint_range) > 1 else None
    delta_low = delta_range[0] if delta_range else None
    delta_high = delta_range[1] if len(delta_range) > 1 else None
    scenario = documents.scenario
    return Section(
        "Declared bounds and scenario",
        (
            Row("joint id", show(joint.get("id"))),
            Row("joint kind", show(joint.get("kind"))),
            Row("joint unit", unit),
            Row(f"joint range lower ({unit})", show(low)),
            Row(f"joint range upper ({unit})", show(high)),
            Row("deviation id", show(deviation.get("id"))),
            Row("deviation range lower (mm)", show(delta_low)),
            Row("deviation range upper (mm)", show(delta_high)),
            Row(f"scenario joint value ({unit})", show(scenario.get("q"))),
            Row("scenario deviation (mm)", show(scenario.get("delta_mm"))),
        ),
    )


def _result_section(documents: Documents) -> Section:
    result = documents.result
    settings = _mapping(result.get("settings"))
    return Section(
        "Measured result",
        (
            Row("measured distance (mm)", show(result.get("minimum_distance_mm"))),
            Row("reference distance (mm)", show(result.get("reference_distance_mm"))),
            Row("reference source", show(result.get("reference_source"))),
            Row("difference (mm)", show(result.get("abs_difference_mm"))),
            Row("witness points (mm)", show(result.get("witness_points_mm"))),
            Row("relation", show(result.get("relation"))),
            Row("verdict", show(result.get("requirement_verdict"))),
            Row("reason codes", show(result.get("reason_codes"))),
            Row("oracle tolerance (mm)", show(settings.get("oracle_tolerance_mm"))),
            Row("ambiguity band (mm)", show(settings.get("ambiguity_band_mm"))),
        ),
    )


def _source_section(documents: Documents) -> Section:
    provenance = documents.provenance
    rows: list[Row] = [Row("source kind", show(provenance.get("kind")))]
    if provenance.get("kind") == "family":
        family = _mapping(provenance.get("family"))
        rows.append(Row("family id", show(family.get("id"))))
        rows.append(Row("family version", show(family.get("version"))))
        for name, value in sorted(_mapping(family.get("parameters")).items()):
            rows.append(Row(f"parameter {name}", show(value)))
    else:
        sidecar = _mapping(provenance.get("sidecar"))
        rows.append(Row("sidecar path", show(sidecar.get("path"))))
        rows.append(Row("sidecar sha256", show(sidecar.get("sha256"))))
        for part, raw in sorted(_mapping(provenance.get("step_files")).items()):
            step = _mapping(raw)
            rows.append(Row(f"STEP file of part {part}", show(step.get("file"))))
            rows.append(Row(f"STEP sha256 of part {part}", show(step.get("sha256"))))
    return Section("Source", tuple(rows))


def _scope_section(documents: Documents) -> Section:
    first, second = _pair(documents)
    source = documents.result.get("reference_source")
    if source == "analytic":
        reference = (
            "The reference distance is the closed-form gap of the family, computed without "
            "the kernel."
        )
    else:
        reference = (
            "The reference distance is an independent second measurement of the same pose in "
            "a second kernel process, not an analytic value. It catches an unstable placement "
            "and does not catch an error that both measurements share."
        )
    return Section(
        "Scope limits",
        text=(
            f"Checked the pair {first}/{second} at this one pose only. Nothing else was checked: "
            f"no other pairs, poses, deviations or assemblies. {reference} A search is a "
            "finite sample and says nothing about poses it did not measure."
        ),
    )


def _replay_section() -> Section:
    return Section(
        "Replay",
        text=(
            "From the repository, this command repeats the measurement. It refuses the bundle "
            "when the sidecar, a STEP file or the family version differs from the record:"
        ),
        command=REPLAY_COMMAND,
    )


def build_document(documents: Documents) -> tuple[str, tuple[Section, ...]]:
    """The report title and sections, all values copied from the stored records."""
    first, second = _pair(documents)
    title = f"Assembly clearance report: {first} vs {second}"
    return title, (
        _requirement_section(documents),
        _bounds_section(documents),
        _result_section(documents),
        _source_section(documents),
        _scope_section(documents),
        _replay_section(),
    )


def render(documents: Documents, fmt: str) -> str:
    """Render ``documents`` as ``markdown`` or ``html``; any other format is refused."""
    if fmt not in FORMATS:
        raise ReportError(f"unknown report format {fmt!r}: choose markdown or html")
    title, sections = build_document(documents)
    if fmt == "markdown":
        return pin_report.render_document_markdown(title, sections)
    return pin_report.render_document_html(title, sections)
