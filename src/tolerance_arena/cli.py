# SPDX-License-Identifier: EUPL-1.2
"""Command line: ``verify`` one pose, ``sweep`` a finite grid, ``yield`` a sampled estimate.

Queries run in a supervised worker process by default, so a crash or a hang in the kernel ends as
``indeterminate`` and exit status 2. ``--in-process`` runs the kernel in this process instead.

Exit status: 0 for ``satisfied`` / ``no_failure_found``, 1 for ``violated`` / ``failure_found``,
2 for everything else (invalid input, failed query, ``indeterminate``, ``inconclusive``, an
unexpected error). An unknown outcome maps to 2, never to 0.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import cast

import yaml

from tolerance_arena import (
    api,
    bindings,
    doctor,
    evidence,
    fixture,
    lattice,
    meshes,
    omissions,
    prose_fixture,
    report,
    sketch_input,
    yield_estimate,
)
from tolerance_arena import ledger as ledger_mod
from tolerance_arena import models as m
from tolerance_arena import reduce as reduce_mod
from tolerance_arena import repair as repair_mod
from tolerance_arena import replay as replay_mod
from tolerance_arena import search as search_mod
from tolerance_arena import verify as v
from tolerance_arena.assembly import cli as assembly_cli
from tolerance_arena.kernel_types import FixtureError
from tolerance_arena.oracle import ANGLE_RANGE_DEG, OFFSET_RANGE_MM
from tolerance_arena.worker import CadWorker

_DECIMAL = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")
_INTEGER = re.compile(r"[+-]?\d+")

_EXIT_CODES = {
    "satisfied": 0,
    "no_failure_found": 0,
    "violated": 1,
    "failure_found": 1,
    "indeterminate": 2,
    "inconclusive": 2,
}
FAIL_CLOSED = 2
INTERRUPTED = 130  # spec 5.4: user cancellation

PAIR_TEXT = ", ".join(v.CHECKED_PAIR)
IN_PROCESS_HELP = "run the kernel in this process: no isolation and no deadline (for debugging)"
VERIFY_SCOPE = (
    "Checked the pair pin/obstacle at this one pose only. Nothing else was checked: "
    "no other pairs, poses, offsets or assemblies."
)


def exit_code_for(outcome: str) -> int:
    """Map a verdict or campaign conclusion to the exit status. Unknown values fail closed."""
    return _EXIT_CODES.get(outcome, FAIL_CLOSED)


def safe_text(value: object) -> str:
    """``value`` as printable ASCII, so error text cannot send an escape sequence to a terminal."""
    return v.printable_ascii(str(value))


def _number(text: str) -> float:
    # float() also accepts '4_5' and ' 45'; take plain decimals only.
    if not _DECIMAL.fullmatch(text):
        raise argparse.ArgumentTypeError(f"{text!r} is not a plain decimal number")
    return float(text)


def _integer(text: str) -> int:
    # int() also accepts '1_0' and ' 10'; take plain integers only.
    if not _INTEGER.fullmatch(text):
        raise argparse.ArgumentTypeError(f"{text!r} is not a plain integer")
    return int(text)


def _number_list(text: str) -> list[float]:
    parts = text.split(",")
    if any(not part.strip() for part in parts):
        raise argparse.ArgumentTypeError(f"{text!r} has an empty entry; give numbers like 0,30,60")
    return [_number(part.strip()) for part in parts]


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="arena",
        description=(
            "ToleranceArena B0: measure the gap between the pin and the obstacle of the "
            "rotating_pin_v1 fixture with the OCCT kernel and judge it against 1.5 mm. "
            "A comma list that starts with a negative value needs an equals sign, for example "
            "--offsets-mm=-1.2,0. A single negative value works either way."
        ),
    )
    commands = parser.add_subparsers(
        dest="command",
        required=True,
        metavar=(
            "{verify,sweep,yield,doctor,fixture,validate-spec,fixture-from-prose,fixture-from-sketch,"
            "verify-fixture,report,export-meshes,export-lattice,search,replay,repair-replay,omissions,"
            "reduce,assembly,serve}"
        ),
    )

    # Listed for --help only: main() hands every "arena assembly ..." call to assembly_cli before
    # this parser runs, because argparse cannot pass a leading option such as --help through.
    commands.add_parser(
        "assembly",
        add_help=False,
        help="load a STEP assembly from a sidecar, inspect a STEP file, or export a pose as meshes",
    )

    one = commands.add_parser("verify", help="check one pose")
    one.add_argument(
        "--angle-deg",
        type=_number,
        required=False,
        help="pin angle, 0 to 90 (with --offset-mm instead of --spec/--scenario)",
    )
    one.add_argument(
        "--offset-mm",
        type=_number,
        required=False,
        help="obstacle offset, -1.2 to 1.2 (--offset-mm -1.2 and --offset-mm=-1.2 both work)",
    )
    one.add_argument("--spec", help="mechanism YAML or JSON, used with --scenario")
    one.add_argument("--scenario", help="scenario YAML or JSON, used with --spec")
    one.add_argument("--json", action="store_true", help="print one JSON document")
    one.add_argument("--in-process", action="store_true", help=IN_PROCESS_HELP)

    grid = commands.add_parser(
        "sweep", help="check every angle and offset combination of a finite grid"
    )
    grid.add_argument(
        "--angles-deg", type=_number_list, required=True, help="comma list, for example 0,30,45,90"
    )
    grid.add_argument(
        "--offsets-mm",
        type=_number_list,
        required=True,
        help="comma list; one that starts with a negative value needs --offsets-mm=-1.2,0",
    )
    grid.add_argument("--json", action="store_true", help="print one JSON document")
    grid.add_argument("--in-process", action="store_true", help=IN_PROCESS_HELP)

    sampled = commands.add_parser(
        "yield",
        help="estimate the violating fraction of sampled scenarios beside the worst-case result",
    )
    sampled.add_argument(
        "--samples", type=_integer, required=True, help="positive number of sampled scenarios"
    )
    sampled.add_argument("--seed", type=_integer, required=True, help="fixed sampling seed")
    sampled.add_argument(
        "--angle-distribution",
        choices=("uniform", "normal"),
        default="uniform",
        help="angle distribution (default: uniform over the fixture bounds)",
    )
    sampled.add_argument("--angle-low", type=_number, help="uniform angle lower bound")
    sampled.add_argument("--angle-high", type=_number, help="uniform angle upper bound")
    sampled.add_argument("--angle-mean", type=_number, help="normal angle mean")
    sampled.add_argument("--angle-std", type=_number, help="normal angle standard deviation")
    sampled.add_argument(
        "--offset-distribution",
        choices=("uniform", "normal"),
        default="uniform",
        help="offset distribution (default: uniform over the fixture bounds)",
    )
    sampled.add_argument("--offset-low", type=_number, help="uniform offset lower bound")
    sampled.add_argument("--offset-high", type=_number, help="uniform offset upper bound")
    sampled.add_argument("--offset-mean", type=_number, help="normal offset mean")
    sampled.add_argument("--offset-std", type=_number, help="normal offset standard deviation")
    sampled.add_argument("--json", action="store_true", help="print one JSON document")
    sampled.add_argument("--in-process", action="store_true", help=IN_PROCESS_HELP)

    check = commands.add_parser(
        "doctor", help="print the environment and check the advertised capabilities"
    )
    check.add_argument("--json", action="store_true", help="print one JSON document")

    fixture = commands.add_parser(
        "fixture", help="write the built-in rotating_pin_v1 mechanism specification"
    )
    fixture.add_argument("template", help="registered template name: rotating-pin")
    fixture.add_argument(
        "--output", help="directory for mechanism.yaml and scenario.json (default: stdout)"
    )
    fixture.add_argument("--json", action="store_true", help="print one JSON document")

    validate = commands.add_parser(
        "validate-spec", help="validate a mechanism specification and print its hashes"
    )
    validate.add_argument("path", help="mechanism YAML or JSON file")
    validate.add_argument("--json", action="store_true", help="print one JSON document")
    prose = commands.add_parser(
        "fixture-from-prose",
        help="build the fixture from a description, print the measured echo and write the spec",
    )
    prose.add_argument("description", help="UTF-8 text file holding the description")
    prose.add_argument(
        "--output",
        default="mechanism.yaml",
        help="spec file to create (default: mechanism.yaml; a directory gets mechanism.yaml)",
    )
    prose.add_argument("--json", action="store_true", help="print one JSON document")
    sketch = commands.add_parser(
        "fixture-from-sketch",
        help=(
            "read a dimensioned sketch image into text, then build the fixture as "
            "fixture-from-prose does"
        ),
    )
    sketch.add_argument("image", help="PNG or JPEG of a dimensioned sketch (at most 4 MiB)")
    sketch.add_argument(
        "--output",
        default="mechanism.yaml",
        help=(
            "spec file to create (default: mechanism.yaml; a directory gets mechanism.yaml); "
            "the transcription is written beside it as <stem>.description.txt"
        ),
    )
    sketch.add_argument("--json", action="store_true", help="print one JSON document")
    confirmed = commands.add_parser(
        "verify-fixture",
        help="verify the spec after the echoed confirmation hash matches",
    )
    confirmed.add_argument("--description", required=True, help="the same description file")
    confirmed.add_argument("--spec", required=True, help="the spec written by fixture-from-prose")
    confirmed.add_argument("--confirm", required=True, help="the echoed confirmation hash")
    confirmed.add_argument(
        "--angle-deg", type=_number, default=45.0, help="pin angle for verification"
    )
    confirmed.add_argument(
        "--offset-mm", type=_number, default=0.0, help="obstacle offset for verification"
    )
    confirmed.add_argument("--json", action="store_true", help="print one JSON document")
    confirmed.add_argument("--in-process", action="store_true", help=IN_PROCESS_HELP)

    search_parser = commands.add_parser(
        "search", help="run a bounded seeded search for a clearance violation"
    )
    search_parser.add_argument("--spec", required=True, help="mechanism YAML or JSON file")
    search_parser.add_argument(
        "--budget",
        type=int,
        default=None,
        help="evaluation credits (default: the specification's search.max_evaluations)",
    )
    search_parser.add_argument(
        "--seed",
        type=int,
        default=None,
        help="non-negative seed (default: the specification's search.seed)",
    )
    search_parser.add_argument(
        "--strategy",
        choices=search_mod.STRATEGIES,
        default=None,
        help="search strategy (default: the specification's search.strategy)",
    )
    search_parser.add_argument(
        "--output",
        help="directory for ledger.json and, on a finding, the counterexample bundle",
    )
    search_parser.add_argument("--json", action="store_true", help="print one JSON document")
    search_parser.add_argument("--in-process", action="store_true", help=IN_PROCESS_HELP)

    replay_parser = commands.add_parser(
        "replay", help="re-measure a counterexample bundle offline and compare"
    )
    replay_parser.add_argument("bundle", help="bundle directory or counterexample.json")
    replay_parser.add_argument("--json", action="store_true", help="print one JSON document")
    replay_parser.add_argument("--in-process", action="store_true", help=IN_PROCESS_HELP)

    reduce_parser = commands.add_parser(
        "reduce", help="reduce a stored counterexample to the smallest failing offset"
    )
    reduce_parser.add_argument("bundle", help="bundle directory written by arena search")
    reduce_parser.add_argument(
        "--step-mm",
        type=_number,
        default=0.1,
        help="offset magnitude grid step in mm (default: 0.1)",
    )
    reduce_parser.add_argument(
        "--budget",
        type=_integer,
        default=12,
        help="maximum measured reduction steps (default: 12)",
    )
    reduce_parser.add_argument("--json", action="store_true", help="print one JSON document")
    reduce_parser.add_argument("--in-process", action="store_true", help=IN_PROCESS_HELP)

    page = commands.add_parser(
        "report", help="render an evidence bundle as one self-contained Markdown or HTML page"
    )
    page.add_argument(
        "bundle",
        help="bundle directory with specification.json, scenario.json and result.json",
    )
    page.add_argument(
        "--format",
        choices=report.FORMATS,
        default="markdown",
        help="page format (default: markdown)",
    )
    page.add_argument("--output", help="write the page to this file instead of standard output")
    exported = commands.add_parser(
        "export-meshes",
        help="write one binary glTF per piece of a pose, plus a JSON manifest",
    )
    exported.add_argument("--angle-deg", type=_number, required=True, help="pin angle, 0 to 90")
    exported.add_argument(
        "--offset-mm",
        type=_number,
        required=True,
        help="obstacle offset, -1.2 to 1.2 (a negative value works as --offset-mm=-1.2)",
    )
    exported.add_argument(
        "--output", required=True, help="directory for the .glb files and manifest.json"
    )
    exported.add_argument(
        "--tessellation-mm",
        type=_number,
        default=meshes.DEFAULT_TESSELLATION_TOLERANCE_MM,
        help=(
            "linear tessellation tolerance in mm "
            f"(default: {meshes.DEFAULT_TESSELLATION_TOLERANCE_MM:g})"
        ),
    )
    exported.add_argument("--json", action="store_true", help="print the manifest as JSON")

    repair_replay = commands.add_parser(
        "repair-replay",
        help="re-measure a repair comparison bundle offline and compare both designs",
    )
    repair_replay.add_argument("bundle", help="comparison bundle directory")
    repair_replay.add_argument("--json", action="store_true", help="print one JSON document")
    repair_replay.add_argument("--in-process", action="store_true", help=IN_PROCESS_HELP)

    omitted = commands.add_parser(
        "omissions", help="render or replay a stored omission report (no model)"
    )
    omitted.add_argument("bundle", help="bundle directory with omission.json")
    omitted.add_argument(
        "--replay",
        action="store_true",
        help="re-measure the stored proposals offline and compare every reported number",
    )
    omitted.add_argument("--json", action="store_true", help="print one JSON document")
    omitted.add_argument("--in-process", action="store_true", help=IN_PROCESS_HELP)

    dense = commands.add_parser(
        "export-lattice",
        help="write one JSON file with the measured clearance of a dense angle-by-offset grid",
    )
    dense.add_argument(
        "--angle-step",
        type=_number,
        default=lattice.DEFAULT_ANGLE_STEP_DEG,
        help=f"angle step in degrees (default: {lattice.DEFAULT_ANGLE_STEP_DEG:g})",
    )
    dense.add_argument(
        "--offset-step",
        type=_number,
        default=lattice.DEFAULT_OFFSET_STEP_MM,
        help=f"offset step in mm (default: {lattice.DEFAULT_OFFSET_STEP_MM:g})",
    )
    dense.add_argument(
        "--angle-low",
        type=_number,
        default=ANGLE_RANGE_DEG[0],
        help=f"angle lower bound (default: {ANGLE_RANGE_DEG[0]:g})",
    )
    dense.add_argument(
        "--angle-high",
        type=_number,
        default=ANGLE_RANGE_DEG[1],
        help=f"angle upper bound (default: {ANGLE_RANGE_DEG[1]:g})",
    )
    dense.add_argument(
        "--offset-low",
        type=_number,
        default=OFFSET_RANGE_MM[0],
        help=f"offset lower bound (default: {OFFSET_RANGE_MM[0]:g})",
    )
    dense.add_argument(
        "--offset-high",
        type=_number,
        default=OFFSET_RANGE_MM[1],
        help=f"offset upper bound (default: {OFFSET_RANGE_MM[1]:g})",
    )
    dense.add_argument("--output", required=True, help="JSON file for the measured lattice")
    dense.add_argument("--in-process", action="store_true", help=IN_PROCESS_HELP)
    dense.add_argument("--json", action="store_true", help="print the lattice as JSON")

    served = commands.add_parser(
        "serve", help="serve the local API and the built web viewer on 127.0.0.1"
    )
    served.add_argument(
        "run_dir",
        nargs="?",
        help="directory for run evidence (default: --run-dir or runs/api)",
    )
    served.add_argument(
        "--run-dir",
        dest="run_dir_option",
        help="directory for run evidence (default: runs/api)",
    )
    served.add_argument(
        "--port",
        type=_integer,
        default=api.DEFAULT_PORT,
        help=f"loopback port (default: {api.DEFAULT_PORT})",
    )
    served.add_argument(
        "--web-dir",
        help="built web app directory (default: web/dist when it exists)",
    )
    return parser


def _num(value: float | None) -> str:
    return "none" if value is None else format(value, ".12g")


def _verify_text(result: v.ClearanceResult) -> str:
    lines = [
        f"ToleranceArena clearance check: {v.CHECKED_PAIR[0]} vs {v.CHECKED_PAIR[1]}",
        f"fixture: {result.fixture}",
        f"requirement: {result.requirement}",
        f"angle_deg: {_num(result.scenario.angle_deg)}",
        f"offset_mm: {_num(result.scenario.offset_mm)}",
        f"native_gap_mm: {_num(result.minimum_distance_mm)}",
        f"reference_gap_mm: {_num(result.reference_distance_mm)}",
        f"abs_difference_mm: {_num(result.abs_difference_mm)}",
        f"threshold_mm: {_num(result.minimum_clearance_mm)}",
        f"oracle_tolerance_mm: {result.settings.oracle_tolerance_mm:g}",
        f"ambiguity_band_mm: {result.settings.ambiguity_band_mm:g}",
        f"relation: {result.relation}",
        f"verdict: {result.requirement_verdict}",
        f"reason_codes: {', '.join(result.reason_codes) or 'none'}",
        f"native_error: {safe_text(result.native_error or 'none')}",
        f"native_detail: {safe_text(result.native_detail or 'none')}",
        f"checked_pair: {PAIR_TEXT}",
        f"scope: {VERIFY_SCOPE}",
    ]
    return "\n".join(lines)


def _sweep_text(result: v.SweepResult) -> str:
    lines = [
        f"ToleranceArena clearance sweep: {v.CHECKED_PAIR[0]} vs {v.CHECKED_PAIR[1]}",
        f"points_evaluated: {result.points_evaluated}",
        f"angles_deg: {', '.join(_num(a) for a in result.angles_deg)}"
        f" (spacing: {', '.join(_num(s) for s in result.angle_spacing_deg) or 'none'})",
        f"offsets_mm: {', '.join(_num(o) for o in result.offsets_mm)}"
        f" (spacing: {', '.join(_num(s) for s in result.offset_spacing_mm) or 'none'})",
        f"variation: coating_mm={_num(result.variation.coating_mm)}"
        f" orbit_growth_mm={_num(result.variation.orbit_growth_mm)}"
        f" angular_play_deg={_num(result.variation.angular_play_deg)}",
        f"violated: {result.violated}",
        f"indeterminate: {result.indeterminate}",
        f"satisfied: {result.satisfied}",
        f"minimum_measured_distance_mm: {_num(result.minimum_measured_distance_mm)}",
        f"threshold_mm: {_num(v.MINIMUM_CLEARANCE_MM)}",
        f"campaign_conclusion: {result.campaign_conclusion}",
        f"checked_pair: {PAIR_TEXT}",
        f"scope: {result.scope_statement}",
        "points:",
    ]
    for point in result.results:
        reasons = ",".join(point.reason_codes) or "-"
        lines.append(
            f"  angle_deg={_num(point.scenario.angle_deg)}"
            f" offset_mm={_num(point.scenario.offset_mm)}"
            f" verdict={point.requirement_verdict}"
            f" native_gap_mm={_num(point.minimum_distance_mm)}"
            f" reasons={reasons}"
        )
    return "\n".join(lines)


def _yield_text(result: yield_estimate.YieldResult) -> str:
    worst = result.worst_case
    sampled = result.worst_sampled
    lines = [
        f"ToleranceArena sampled yield estimate: {v.CHECKED_PAIR[0]} vs {v.CHECKED_PAIR[1]}",
        f"fixture: {result.fixture}",
        f"requirement: {result.requirement}",
        f"samples: {result.samples}",
        f"seed: {result.seed}",
        f"angle_distribution: {result.angle_distribution.describe()}",
        f"offset_distribution: {result.offset_distribution.describe()}",
        f"violated: {result.violated}",
        f"indeterminate: {result.indeterminate}",
        f"satisfied: {result.satisfied}",
        f"violating_fraction: {_num(result.violating_fraction)}",
        f"wilson_95_interval: [{_num(result.wilson_95[0])}, {_num(result.wilson_95[1])}]",
        f"worst_case_result: angle_deg={_num(worst.scenario.angle_deg)}"
        f" offset_mm={_num(worst.scenario.offset_mm)}"
        f" native_gap_mm={_num(worst.minimum_distance_mm)}"
        f" verdict={worst.requirement_verdict}"
        " (deterministic fixture worst case over the declared fixture bounds, not sampled)",
        f"worst_sampled: angle_deg={_num(sampled.scenario.angle_deg)}"
        f" offset_mm={_num(sampled.scenario.offset_mm)}"
        f" native_gap_mm={_num(sampled.minimum_distance_mm)}"
        f" verdict={sampled.requirement_verdict}",
        f"campaign_conclusion: {result.campaign_conclusion}",
        f"checked_pair: {PAIR_TEXT}",
        f"scope: {result.scope_statement}",
    ]
    return "\n".join(lines)


def _emit(document: dict[str, object]) -> None:
    print(json.dumps(document, indent=2, allow_nan=False))


def _close(worker: CadWorker, *, result_printed: bool) -> None:
    """Close ``worker``. A failure is a warning: it never discards a result or a pending error."""
    try:
        worker.close()
    except Exception as exc:  # noqa: BLE001 - reported, and the caller's outcome stays as it is
        note = "; the result above stands" if result_printed else ""
        print(f"warning: {safe_text(exc)}{note}", file=sys.stderr)


def _doctor(args: argparse.Namespace, capabilities: Sequence[doctor.Capability] | None) -> int:
    worker: CadWorker | None = None
    try:
        if capabilities is not None:
            report = doctor.build_report(capabilities)
        else:
            worker = CadWorker()
            report = doctor.build_report(doctor.default_capabilities(worker))
        if args.json:
            _emit(doctor.report_document(report, worker))
        else:
            print(doctor.render_text(report, worker))
    except BaseException:
        if worker is not None:
            _close(worker, result_printed=False)
        raise
    if worker is not None:
        _close(worker, result_printed=True)
    return 0 if report.ok else FAIL_CLOSED


def _fixture(args: argparse.Namespace) -> int:
    try:
        spec = m.fixture_spec(args.template)
    except m.UnsupportedSpec as exc:
        print(f"invalid input: {exc}", file=sys.stderr)
        return FAIL_CLOSED
    scenario = m.fixture_scenario_document()
    design = m.DesignRevision.from_spec(spec)
    document: dict[str, object] = {
        "spec": spec.model_dump(mode="json"),
        "scenario": scenario,
        "policy_sha256": spec.policy_hash(),
        "design_sha256": design.geometry_hash,
    }
    if args.output:
        directory = Path(args.output)
        if directory.exists() and not directory.is_dir():
            print(f"invalid input: {directory} is not a directory", file=sys.stderr)
            return FAIL_CLOSED
        directory.mkdir(parents=True, exist_ok=True)
        spec_path = directory / "mechanism.yaml"
        scenario_path = directory / "scenario.json"
        spec_path.write_text(
            yaml.safe_dump(spec.model_dump(mode="json"), sort_keys=False), encoding="utf-8"
        )
        scenario_path.write_text(json.dumps(scenario, indent=2) + "\n", encoding="utf-8")
        if args.json:
            _emit(document)
        else:
            print(f"wrote {spec_path}")
            print(f"wrote {scenario_path}")
        return 0
    if args.json:
        _emit(document)
    else:
        print(yaml.safe_dump(spec.model_dump(mode="json"), sort_keys=False), end="")
    return 0


def _validate_spec(args: argparse.Namespace) -> int:
    try:
        spec = m.load_spec(args.path)
        design = m.DesignRevision.from_spec(spec)
    except (m.SpecError, OSError) as exc:
        if args.json:
            _emit({"valid": False, "error": str(exc)})
        else:
            print(f"invalid spec: {exc}", file=sys.stderr)
        return FAIL_CLOSED
    if args.json:
        _emit(
            {
                "valid": True,
                "schema_version": spec.schema_version,
                "project_id": spec.project_id,
                "template_id": spec.geometry.template_id,
                "template_version": spec.geometry.template_version or m.TEMPLATE_VERSION,
                "policy_sha256": spec.policy_hash(),
                "design_sha256": design.geometry_hash,
            }
        )
    else:
        print("spec: valid")
        print(f"schema_version: {spec.schema_version}")
        print(f"project_id: {spec.project_id}")
        print(
            f"template: {spec.geometry.template_id}@"
            f"{spec.geometry.template_version or m.TEMPLATE_VERSION}"
        )
        print(f"policy_sha256: {spec.policy_hash()}")
        print(f"design_sha256: {design.geometry_hash}")
    return 0


def _report(args: argparse.Namespace) -> int:
    try:
        bundle = report.load_bundle(args.bundle)
        page = report.render(bundle, args.format)
    except report.ReportError as exc:
        print(f"invalid bundle: {safe_text(exc)}", file=sys.stderr)
        return FAIL_CLOSED
    if args.output:
        try:
            Path(args.output).write_text(page, encoding="utf-8")
        except OSError as exc:
            print(f"error: {safe_text(exc)}", file=sys.stderr)
            return FAIL_CLOSED
        return 0
    print(page, end="" if page.endswith("\n") else "\n")
    return 0


def _typed_verify_text(result: m.VerificationResult) -> str:
    constraint = result.constraints[0]
    lines = [
        f"ToleranceArena clearance check: {result.scope.checked_pair[0]} vs "
        f"{result.scope.checked_pair[1]}",
        f"fixture: {m.TEMPLATE_ID}",
        f"scenario_id: {result.scenario.scenario_id}",
        f"execution: {result.execution}",
        f"angle_deg: {_num(result.scenario.angle_deg)}",
        f"offset_mm: {_num(result.scenario.offset_mm)}",
        f"native_gap_mm: {_num(result.query.minimum_distance_mm)}",
        f"threshold_mm: {_num(constraint.threshold_mm)}",
        f"relation: {result.query.relation}",
        f"verdict: {constraint.verdict}",
        f"reason_codes: {', '.join(constraint.reason_codes) or 'none'}",
        f"native_error: {safe_text(result.query.native_error or 'none')}",
        f"policy_sha256: {result.policy_hash}",
        f"design_sha256: {result.design_hash}",
        f"result_id: {result.result_id}",
        f"checked_pair: {', '.join(result.scope.checked_pair)}",
        f"scope: {result.scope.statement}",
    ]
    return "\n".join(lines)


def _verify_typed(args: argparse.Namespace, measure: v.MeasureFn) -> int:
    try:
        spec = m.load_spec(args.spec)
        design = m.DesignRevision.from_spec(spec)
        scenario = m.load_scenario(spec, args.scenario)
        m.require_verifiable(spec, design, scenario)
    except (m.SpecError, OSError) as exc:
        print(f"invalid input: {exc}", file=sys.stderr)
        return FAIL_CLOSED
    legacy = v.validate_scenario(scenario.angle_deg, scenario.offset_mm)
    settings = v.Settings(minimum_clearance_mm=spec.requirements[0].minimum_mm)
    result = v.evaluate(legacy, measure, settings)
    verification = evidence.typed_verification(spec, scenario, result)
    if args.json:
        _emit(verification.model_dump(mode="json"))
    else:
        print(_typed_verify_text(verification))
    return exit_code_for(result.requirement_verdict)


def _yield_request(args: argparse.Namespace) -> yield_estimate.YieldRequest:
    """Validate the distribution arguments before any worker or kernel is touched."""
    angle = yield_estimate.make_distribution(
        args.angle_distribution,
        label="angle",
        bounds=ANGLE_RANGE_DEG,
        low=args.angle_low,
        high=args.angle_high,
        mean=args.angle_mean,
        std=args.angle_std,
    )
    offset = yield_estimate.make_distribution(
        args.offset_distribution,
        label="offset",
        bounds=OFFSET_RANGE_MM,
        low=args.offset_low,
        high=args.offset_high,
        mean=args.offset_mean,
        std=args.offset_std,
    )
    return yield_estimate.YieldRequest(
        samples=args.samples, seed=args.seed, angle=angle, offset=offset
    )


def _yield(request: yield_estimate.YieldRequest, measure: v.MeasureFn, as_json: bool) -> int:
    result = yield_estimate.estimate(request, measure)
    if as_json:
        _emit(result.model_dump(mode="json") | {"environment": v.environment()})
    else:
        print(_yield_text(result))
    return exit_code_for(result.campaign_conclusion)


def _search_text(outcome: search_mod.SearchOutcome, bundle: Path | None) -> str:
    lines = [
        f"ToleranceArena bounded search: {v.CHECKED_PAIR[0]} vs {v.CHECKED_PAIR[1]}",
        f"strategy: {outcome.strategy}",
        f"seed: {outcome.seed}",
        f"budget: {outcome.budget}",
        f"status: {outcome.status}",
        f"stop_reason: {outcome.stop_reason}",
        f"execution: {outcome.execution}",
        f"conclusion: {outcome.conclusion}",
        f"evaluations: {outcome.evaluations}",
        f"credits_spent: {outcome.credits_spent}",
        f"native_queries: {outcome.native_queries}",
        f"rejected_requests: {outcome.rejected_requests}",
        f"retries: {outcome.retries}",
        f"cache_hits: {outcome.cache_hits}",
        f"confirmation_queries: {outcome.confirmation_queries}",
        f"polishing_evaluations: {outcome.polishing_evaluations}",
        f"latency_s: {outcome.latency_s:.6f}",
        f"findings: {len(outcome.findings)}",
    ]
    for finding in outcome.findings:
        lines.append(
            f"  angle_deg={_num(finding.scenario.angle_deg)}"
            f" offset_mm={_num(finding.scenario.offset_mm)}"
            f" native_gap_mm={_num(finding.confirmation.minimum_distance_mm)}"
            f" verdict={finding.confirmation.requirement_verdict}"
        )
    lines.append(f"checked_pair: {PAIR_TEXT}")
    lines.append(f"scope: {outcome.scope_statement}")
    lines.append(f"bundle: {bundle if bundle is not None else 'not written (use --output)'}")
    return "\n".join(lines)


def _search(args: argparse.Namespace, measure: v.MeasureFn) -> int:
    try:
        spec = m.load_spec(args.spec)
        design = m.DesignRevision.from_spec(spec)
        space = search_mod.SearchSpace.from_spec(spec)
        joint = spec.joints[0]
        uncertainty = spec.uncertainties[0]
        nominal = m.parse_scenario_document(
            spec,
            {
                "joint_positions_deg": {
                    joint.id: (joint.limits_deg[0] + joint.limits_deg[1]) / 2.0
                },
                "deviations_mm": {
                    uncertainty.id: (uncertainty.bounds[0] + uncertainty.bounds[1]) / 2.0
                },
            },
        )
        m.require_verifiable(spec, design, nominal)
        config = spec.search
        strategy = args.strategy or (config.strategy.replace("_", "-") if config else "seeded")
        budget = search_mod.SearchBudget(
            max_evaluations=(
                args.budget
                if args.budget is not None
                else (config.max_evaluations if config else 500)
            ),
            seed=args.seed if args.seed is not None else (config.seed if config else 42),
            strategy=cast(search_mod.Strategy, strategy),
            max_wall_time_s=config.max_wall_time_s if config else None,
        )
    except (m.SpecError, OSError, ValueError) as exc:
        print(f"invalid input: {exc}", file=sys.stderr)
        return FAIL_CLOSED

    output = Path(args.output) if args.output else None
    try:
        if output is None:
            book = ledger_mod.SearchLedger.in_memory(budget.max_evaluations)
        else:
            output.mkdir(parents=True, exist_ok=True)
            ledger_path = output / "ledger.json"
            if ledger_path.exists():
                book = ledger_mod.SearchLedger.open(ledger_path, budget=budget.max_evaluations)
            else:
                book = ledger_mod.SearchLedger.create(ledger_path, budget.max_evaluations)
        outcome = search_mod.run_search(budget, space, book, measure)
    except (ledger_mod.LedgerError, OSError, ValueError) as exc:
        print(f"invalid input: {exc}", file=sys.stderr)
        return FAIL_CLOSED

    bundle: Path | None = None
    if output is not None and outcome.findings:
        best = min(
            outcome.findings,
            key=lambda finding: (
                finding.confirmation.minimum_distance_mm
                if finding.confirmation.minimum_distance_mm is not None
                else float("inf")
            ),
        )
        try:
            evidence.write_bundle(
                output,
                spec=spec,
                scenario_document=evidence.scenario_document_for(spec, best.scenario),
                clearance=best.result,
                outcome=outcome,
                command=(
                    f"arena search --spec {args.spec} --budget {budget.max_evaluations}"
                    f" --seed {budget.seed} --strategy {budget.strategy}"
                ),
            )
            bundle = output
        except evidence.EvidenceError as exc:
            print(f"error: {safe_text(exc)}", file=sys.stderr)
            return FAIL_CLOSED

    if args.json:
        document = evidence.outcome_document(outcome)
        document.update(
            {
                "execution": outcome.execution,
                "conclusion": outcome.conclusion,
                "scope_statement": outcome.scope_statement,
                "bundle": str(bundle) if bundle is not None else None,
                "findings": [
                    {
                        "scenario_key": search_mod.scenario_key(finding.scenario),
                        "angle_deg": finding.scenario.angle_deg,
                        "offset_mm": finding.scenario.offset_mm,
                        "verdict": finding.confirmation.requirement_verdict,
                        "distance_mm": finding.confirmation.minimum_distance_mm,
                    }
                    for finding in outcome.findings
                ],
            }
        )
        _emit(document)
    else:
        print(_search_text(outcome, bundle))
    if outcome.status == "cancelled":
        return INTERRUPTED
    return exit_code_for(outcome.conclusion)


def _replay_num(value: float | None) -> str:
    return "none" if value is None else repr(value)


def _replay_text(comparison: replay_mod.ReplayComparison) -> str:
    return "\n".join(
        [
            f"ToleranceArena replay: {comparison.bundle.scenario.scenario_id}",
            f"replay: {'match' if comparison.matched else 'mismatch'}",
            f"reason: {comparison.reason}",
            f"stored_verdict: {comparison.stored_verdict}",
            f"replayed_verdict: {comparison.replayed_verdict}",
            f"verdict_match: {str(comparison.verdict_match).lower()}",
            f"stored_distance_mm: {_replay_num(comparison.stored_distance_mm)}",
            f"replayed_distance_mm: {_replay_num(comparison.replayed_distance_mm)}",
            f"distance_difference_mm: {_replay_num(comparison.distance_difference_mm)}",
            f"distance_tolerance_mm: {comparison.tolerance_mm:g}",
            f"numerical_match: {str(comparison.numerical_match).lower()}",
            f"checked_pair: {PAIR_TEXT}",
            f"scope: {replay_mod.verify_scope_statement()}",
        ]
    )


def _replay(args: argparse.Namespace, measure: v.MeasureFn) -> int:
    try:
        comparison = replay_mod.replay_bundle(args.bundle, measure)
    except (evidence.EvidenceError, replay_mod.ReplayError, OSError) as exc:
        print(f"invalid bundle: {safe_text(exc)}", file=sys.stderr)
        return FAIL_CLOSED
    if args.json:
        _emit(replay_mod.comparison_document(comparison))
    else:
        print(_replay_text(comparison))
    if not comparison.matched:
        return FAIL_CLOSED
    return exit_code_for(comparison.replayed_verdict)


def _reduce_text(outcome: reduce_mod.ReductionOutcome) -> str:
    record = outcome.record
    lines = [
        f"ToleranceArena counterexample reduction: {PAIR_TEXT}",
        f"bundle: {outcome.bundle.directory}",
        f"reduction: {'already_minimal' if outcome.already_minimal else 'reduced'}",
        f"angle_deg: {_num(record.angle_deg)}",
        f"original_offset_mm: {_num(record.original_offset_mm)}",
        f"reduced_offset_mm: {_num(record.reduced_offset_mm)}",
        f"reduced_distance_mm: {_num(record.reduced_distance_mm)}",
        f"reduced_verdict: {outcome.reduced_clearance.requirement_verdict}",
        f"step_mm: {_num(record.step_mm)}",
        f"step_budget: {record.step_budget}",
        f"next_smaller_offset_mm: {_num(record.next_smaller_offset_mm)}",
        f"next_smaller_distance_mm: {_num(record.next_smaller_distance_mm)}",
        f"next_smaller_verdict: {record.next_smaller_verdict or 'none'}",
        f"already_minimal: {str(outcome.already_minimal).lower()}",
        f"credits_spent: {outcome.credits_spent}",
        f"native_queries: {outcome.native_queries}",
        f"ledger_file: {record.ledger_file}",
        "reduction_steps:",
    ]
    for step in outcome.steps:
        lines.append(
            f"  index={step.index}"
            f" angle_deg={_num(step.angle_deg)}"
            f" offset_mm={_num(step.offset_mm)}"
            f" measured_distance_mm={_num(step.measured_distance_mm)}"
            f" verdict={step.verdict}"
            f" reason_codes={','.join(step.reason_codes) or 'none'}"
        )
    lines.append(f"checked_pair: {PAIR_TEXT}")
    lines.append(
        "scope: one stored angle and one offset of the pair pin/obstacle. "
        "Nothing else was checked: no other pairs, poses, offsets or assemblies."
    )
    return "\n".join(lines)


def _reduce(args: argparse.Namespace, measure: v.MeasureFn) -> int:
    try:
        outcome = reduce_mod.reduce_bundle(
            args.bundle,
            measure,
            step_mm=args.step_mm,
            max_steps=args.budget,
            command=(f"arena reduce {args.bundle} --step-mm {args.step_mm} --budget {args.budget}"),
        )
    except reduce_mod.ReductionError as exc:
        print(f"reduction failed: {safe_text(exc)}", file=sys.stderr)
        return FAIL_CLOSED
    except (evidence.EvidenceError, OSError, ValueError) as exc:
        print(f"invalid input: {safe_text(exc)}", file=sys.stderr)
        return FAIL_CLOSED
    if args.json:
        _emit(reduce_mod.reduction_document(outcome))
    else:
        print(_reduce_text(outcome))
    return exit_code_for(outcome.reduced_clearance.requirement_verdict)


def _dispatch_measure(
    args: argparse.Namespace,
    measure: v.MeasureFn | None,
    action: Callable[[v.MeasureFn], int],
) -> int:
    if measure is not None:
        return action(measure)
    if args.in_process:
        return action(v.measure_scenario)
    worker = CadWorker()
    try:
        code = action(worker.measure)
    except BaseException:
        _close(worker, result_printed=False)
        raise
    _close(worker, result_printed=True)
    return code


def _omissions_replay(
    args: argparse.Namespace, record: dict[str, object], measure: v.MeasureFn
) -> int:
    replay = omissions.replay_record(record, measure)
    if args.json:
        _emit(replay)
    else:
        print(omissions.render_replay_text(replay), end="")
    return 0 if replay["reproduced"] else 1


def _omissions(args: argparse.Namespace, measure: v.MeasureFn | None) -> int:
    try:
        record = omissions.load_bundle(args.bundle)
    except omissions.OmissionError as exc:
        print(f"invalid bundle: {safe_text(exc)}", file=sys.stderr)
        return FAIL_CLOSED
    if not args.replay:
        report_document = omissions.report_from_record(record)
        if args.json:
            _emit(dict(report_document))
        else:
            print(omissions.render_text(report_document), end="")
        return 0
    return _dispatch_measure(args, measure, lambda fn: _omissions_replay(args, record, fn))


def _yield_run(args: argparse.Namespace, measure: v.MeasureFn | None) -> int:
    request = _yield_request(args)
    return _dispatch_measure(args, measure, lambda fn: _yield(request, fn, args.json))


def _export_meshes(args: argparse.Namespace) -> int:
    try:
        scenario = v.validate_scenario(args.angle_deg, args.offset_mm)
        realized = bindings.realize(scenario.angle_deg, scenario.offset_mm)
        pin, obstacle = fixture.build_realized(realized)
        manifest = meshes.export_meshes(
            [meshes.NamedSolid("pin", pin), meshes.NamedSolid("obstacle", obstacle)],
            args.output,
            tessellation_tolerance_mm=args.tessellation_mm,
            pose={
                "fixture": v.FIXTURE_NAME,
                "angle_deg": scenario.angle_deg,
                "offset_mm": scenario.offset_mm,
            },
        )
    except (
        v.InvalidScenario,
        bindings.BindingError,
        FixtureError,
        meshes.MeshExportError,
        OSError,
    ) as exc:
        print(f"invalid input: {safe_text(exc)}", file=sys.stderr)
        return FAIL_CLOSED
    if args.json:
        _emit(manifest)
    else:
        print(f"ToleranceArena mesh export: {PAIR_TEXT}")
        print(f"pose: angle_deg={_num(scenario.angle_deg)} offset_mm={_num(scenario.offset_mm)}")
        print(f"unit: {meshes.CAD_UNIT}; view unit: {meshes.VIEW_UNIT}, +Y up")
        print("cad_to_view: 0.001 * (x, z, -y), one 4 by 4 matrix in the manifest")
        for piece in manifest["pieces"]:
            print(f"wrote {Path(args.output) / piece['file_name']} sha256={piece['sha256']}")
        print(f"wrote {Path(args.output) / meshes.MANIFEST_NAME}")
    return 0


def _read_description(path: str) -> str:
    source = Path(path)
    if source.stat().st_size > prose_fixture.MAX_DESCRIPTION_BYTES:
        raise OSError(f"{source} is over {prose_fixture.MAX_DESCRIPTION_BYTES} bytes")
    return source.read_text(encoding="utf-8")


def _fixture_from_prose(
    args: argparse.Namespace,
    propose: prose_fixture.ProposeFn | None,
    build: prose_fixture.BuildFn | None,
) -> int:
    try:
        description = _read_description(args.description)
    except (OSError, UnicodeDecodeError) as exc:
        print(f"error: cannot read description: {safe_text(exc)}", file=sys.stderr)
        return FAIL_CLOSED
    result = prose_fixture.fixture_echo(description, propose=propose, builder=build)
    if isinstance(result, prose_fixture.Refusal):
        if args.json:
            _emit({"ok": False, "error": result.code, "reasons": list(result.reasons)})
        else:
            print(
                f"{result.code}: " + "; ".join(safe_text(r) for r in result.reasons),
                file=sys.stderr,
            )
        return FAIL_CLOSED
    if isinstance(result, prose_fixture.Questions):
        if args.json:
            _emit(
                {
                    "ok": False,
                    "questions": [
                        {"field": question.field, "question": question.text}
                        for question in result.questions
                    ],
                }
            )
        else:
            print("questions:", file=sys.stderr)
            for question in result.questions:
                print(f"  {question.field}: {safe_text(question.text)}", file=sys.stderr)
        return FAIL_CLOSED
    output = Path(args.output)
    if output.is_dir():
        output = output / "mechanism.yaml"
    try:
        output.parent.mkdir(parents=True, exist_ok=True)
        with output.open("x", encoding="utf-8") as handle:
            handle.write(yaml.safe_dump(result.spec.model_dump(mode="json"), sort_keys=False))
    except FileExistsError:
        print(f"error: {output} exists: refusing to overwrite a spec", file=sys.stderr)
        return FAIL_CLOSED
    except OSError as exc:
        print(f"error: cannot write {output}: {safe_text(exc)}", file=sys.stderr)
        return FAIL_CLOSED
    if args.json:
        _emit(
            {
                "ok": True,
                "description": result.description,
                "spec": result.spec.model_dump(mode="json"),
                "rows": [row.__dict__ for row in result.rows],
                "confirmation_sha256": result.hash,
                "clearance_verification": "not_run",
                "spec_path": str(output),
            }
        )
    else:
        print(prose_fixture.format_echo(result))
        print(f"spec: {output}")
        print(
            "verify with: arena verify-fixture --description "
            f"{args.description} --spec {output} --confirm {result.hash}"
        )
    return 0


def _sketch_context(outcome: sketch_input.SketchOutcome) -> dict[str, object]:
    document: dict[str, object] = {}
    if outcome.image is not None:
        document["image"] = sketch_input.image_document(outcome.image)
    if outcome.transcription is not None:
        document["transcription"] = outcome.transcription
    return document


def _sketch_refusal(
    args: argparse.Namespace, outcome: sketch_input.SketchOutcome, refusal: prose_fixture.Refusal
) -> int:
    if args.json:
        _emit(
            {"ok": False, "error": refusal.code, "reasons": list(refusal.reasons)}
            | _sketch_context(outcome)
        )
    else:
        print(
            f"{refusal.code}: " + "; ".join(safe_text(r) for r in refusal.reasons),
            file=sys.stderr,
        )
    return FAIL_CLOSED


def _sketch_questions(
    args: argparse.Namespace,
    outcome: sketch_input.SketchOutcome,
    questions: prose_fixture.Questions,
) -> int:
    if args.json:
        _emit(
            {
                "ok": False,
                "questions": [
                    {"field": question.field, "question": question.text}
                    for question in questions.questions
                ],
            }
            | _sketch_context(outcome)
        )
        return FAIL_CLOSED
    print("questions:", file=sys.stderr)
    for question in questions.questions:
        print(f"  {question.field}: {safe_text(question.text)}", file=sys.stderr)
    if outcome.transcription is not None:
        print("\n".join(sketch_input.transcription_lines(outcome.transcription)), file=sys.stderr)
    return FAIL_CLOSED


def _fixture_from_sketch(
    args: argparse.Namespace,
    transcribe: sketch_input.TranscribeFn | None,
    propose: prose_fixture.ProposeFn | None,
    build: prose_fixture.BuildFn | None,
) -> int:
    outcome = sketch_input.sketch_echo(
        args.image, transcribe=transcribe, propose=propose, builder=build
    )
    result = outcome.result
    if isinstance(result, prose_fixture.Refusal):
        return _sketch_refusal(args, outcome, result)
    if isinstance(result, prose_fixture.Questions):
        return _sketch_questions(args, outcome, result)
    if outcome.image is None or outcome.transcription is None:
        print("error: a sketch echo needs its image and transcription", file=sys.stderr)
        return FAIL_CLOSED
    output = Path(args.output)
    if output.is_dir():
        output = output / "mechanism.yaml"
    description = sketch_input.description_path(output)
    for target in (output, description):
        if os.path.lexists(target):
            print(f"error: {target} exists: refusing to overwrite it", file=sys.stderr)
            return FAIL_CLOSED
    try:
        output.parent.mkdir(parents=True, exist_ok=True)
        with output.open("x", encoding="utf-8") as handle:
            handle.write(yaml.safe_dump(result.spec.model_dump(mode="json"), sort_keys=False))
        with description.open("x", encoding="utf-8") as handle:
            handle.write(outcome.transcription)
    except FileExistsError as exc:
        print(f"error: {safe_text(exc.filename)} exists: refusing to overwrite it", file=sys.stderr)
        return FAIL_CLOSED
    except OSError as exc:
        print(f"error: cannot write {output}: {safe_text(exc)}", file=sys.stderr)
        return FAIL_CLOSED
    if args.json:
        _emit(
            {
                "ok": True,
                "image": sketch_input.image_document(outcome.image),
                "transcription": outcome.transcription,
                "description": result.description,
                "spec": result.spec.model_dump(mode="json"),
                "rows": [row.__dict__ for row in result.rows],
                "confirmation_sha256": result.hash,
                "clearance_verification": "not_run",
                "spec_path": str(output),
                "description_path": str(description),
            }
        )
    else:
        print(sketch_input.format_sketch_echo(outcome.image, result))
        print(f"spec: {output}")
        print(f"description: {description}")
        print(
            f"verify with: arena verify-fixture --description {description} "
            f"--spec {output} --confirm {result.hash}"
        )
    return 0


def _confirmed_fixture(
    args: argparse.Namespace, build: prose_fixture.BuildFn | None
) -> prose_fixture.Confirmed | None:
    try:
        description = _read_description(args.description)
    except (OSError, UnicodeDecodeError) as exc:
        print(f"error: cannot read description: {safe_text(exc)}", file=sys.stderr)
        return None
    try:
        spec = m.load_spec(args.spec)
        m.DesignRevision.from_spec(spec)
    except (m.SpecError, OSError) as exc:
        print(f"invalid spec: {safe_text(exc)}", file=sys.stderr)
        return None
    result = prose_fixture.confirm(description, spec, args.confirm, builder=build)
    if isinstance(result, prose_fixture.Refusal):
        print(f"{result.code}: " + "; ".join(safe_text(r) for r in result.reasons), file=sys.stderr)
        return None
    return result


def _verify_fixture(
    args: argparse.Namespace, measure: v.MeasureFn, confirmed: prose_fixture.Confirmed
) -> int:
    spec = confirmed.spec
    if len(spec.joints) != 1 or len(spec.uncertainties) != 1:
        print("unsupported: one joint and one uncertainty are required", file=sys.stderr)
        return FAIL_CLOSED
    scenario_document = {
        "joint_positions_deg": {spec.joints[0].id: args.angle_deg},
        "deviations_mm": {spec.uncertainties[0].id: args.offset_mm},
    }
    try:
        scenario = m.parse_scenario_document(spec, scenario_document)
        design = m.DesignRevision.from_spec(spec)
        m.require_verifiable(spec, design, scenario)
    except m.UnsupportedSpec as exc:
        print(f"unsupported: {safe_text(exc)}", file=sys.stderr)
        return FAIL_CLOSED
    except m.SpecError as exc:
        print(f"invalid input: {safe_text(exc)}", file=sys.stderr)
        return FAIL_CLOSED
    legacy = v.validate_scenario(scenario.angle_deg, scenario.offset_mm)
    settings = v.Settings(minimum_clearance_mm=spec.requirements[0].minimum_mm)
    result = v.evaluate(legacy, measure, settings)
    verification = evidence.typed_verification(spec, scenario, result)
    if args.json:
        _emit(verification.model_dump(mode="json"))
    else:
        print(_typed_verify_text(verification))
    return exit_code_for(result.requirement_verdict)


def _lattice_write(
    args: argparse.Namespace,
    grid: lattice.LatticeGrid,
    measure: v.MeasureFn,
) -> int:
    try:
        document = lattice.export_lattice(args.output, grid=grid, measure=measure)
    except (lattice.LatticeError, OSError) as exc:
        print(f"invalid input: {safe_text(exc)}", file=sys.stderr)
        return FAIL_CLOSED
    if args.json:
        _emit(document)
    else:
        violated = sum(cell["requirement_verdict"] == "violated" for cell in document["cells"])
        print(f"ToleranceArena lattice export: {PAIR_TEXT}")
        print(
            f"grid: {len(grid.angles_deg)} angles x {len(grid.offsets_mm)} offsets"
            f" = {len(document['cells'])} cells"
        )
        print(f"violated: {violated}")
        print(f"scope: {document['scope_statement']}")
        print(f"wrote {args.output}")
    return 0


def _export_lattice(args: argparse.Namespace, measure: v.MeasureFn | None) -> int:
    try:
        grid = lattice.build_grid(
            angle_step_deg=args.angle_step,
            offset_step_mm=args.offset_step,
            angle_bounds_deg=(args.angle_low, args.angle_high),
            offset_bounds_mm=(args.offset_low, args.offset_high),
        )
    except lattice.LatticeError as exc:
        print(f"invalid input: {safe_text(exc)}", file=sys.stderr)
        return FAIL_CLOSED
    if measure is not None:
        return _lattice_write(args, grid, measure)
    if args.in_process:
        return _lattice_write(args, grid, v.measure_scenario)
    worker = CadWorker()
    try:
        code = _lattice_write(args, grid, worker.measure)
    except BaseException:
        _close(worker, result_printed=False)
        raise
    _close(worker, result_printed=True)
    return code


def _repair_replay_text(document: dict[str, object]) -> str:
    return "\n".join(
        [
            f"ToleranceArena repair comparison replay: {document['comparison_id']}",
            f"replay: {document['replay']}",
            f"complete: {str(document['complete']).lower()}",
            f"model_required: {str(document['model_required']).lower()}",
            f"plan_hash: {document['plan_hash']}",
            f"original_results: {document['original_results']}",
            f"candidate_results: {document['candidate_results']}",
            f"source_case_fixed: {str(document['source_case_fixed']).lower()}",
            f"original_outcome: {document['original_outcome']}",
            f"candidate_outcome: {document['candidate_outcome']}",
            f"checked_pair: {PAIR_TEXT}",
            f"scope: {document['scope_statement']}",
        ]
    )


def _repair_replay_action(args: argparse.Namespace, measure: repair_mod.RepairMeasure) -> int:
    try:
        replay = repair_mod.replay_bundle(args.bundle, measure)
    except (repair_mod.RepairError, OSError) as exc:
        print(f"invalid comparison bundle: {safe_text(exc)}", file=sys.stderr)
        return FAIL_CLOSED
    document = repair_mod.replay_document(replay)
    if args.json:
        _emit(document)
    else:
        print(_repair_replay_text(document))
    return 0 if replay.matched and replay.complete else FAIL_CLOSED


def _repair_replay(args: argparse.Namespace, measure: v.MeasureFn | None) -> int:
    if measure is not None:
        return _repair_replay_action(args, lambda scenario, radius: measure(scenario))
    if args.in_process:
        return _repair_replay_action(
            args,
            lambda scenario, radius: v.measure_scenario(scenario, nominal_radius_mm=radius),
        )
    worker = CadWorker()
    try:
        code = _repair_replay_action(
            args,
            lambda scenario, radius: worker.measure(scenario, nominal_radius_mm=radius),
        )
    except BaseException:
        _close(worker, result_printed=False)
        raise
    _close(worker, result_printed=True)
    return code


NO_VIEWER_NOTE = (
    "note: no built web viewer was found, so this serves the API only. The viewer needs a "
    "source checkout and Node.js: run `npm ci && npm run build` in web/, or pass --web-dir DIR."
)


def _checkout_web_dir() -> Path | None:
    """``web/dist`` of the source checkout this file sits in, or None for an installed copy."""
    candidate = Path(__file__).resolve().parents[2] / "web" / "dist"
    return candidate if candidate.is_dir() else None


def _checkout_samples_dir() -> Path | None:
    """``assets/step-samples`` of the source checkout, or None for an installed copy."""
    candidate = Path(__file__).resolve().parents[2] / "assets" / "step-samples"
    return candidate if candidate.is_dir() else None


def _checkout_evidence_root() -> Path | None:
    """The source checkout whose committed evaluation records the adversary page reads.

    None for an installed copy, which carries neither the records nor the reports.
    """
    root = Path(__file__).resolve().parents[2]
    return root if (root / "assets" / "evaluation").is_dir() else None


def _serve(args: argparse.Namespace) -> int:
    if not 0 <= args.port <= 65535:
        print(f"invalid input: port must be 0 to 65535, got {args.port}", file=sys.stderr)
        return FAIL_CLOSED
    run_dir = Path(args.run_dir_option or args.run_dir or "runs/api")
    web_dir = Path(args.web_dir) if args.web_dir else _checkout_web_dir()
    if web_dir is None:
        print(NO_VIEWER_NOTE, file=sys.stderr)
    try:
        return api.serve(
            host=api.HOST,
            port=args.port,
            run_dir=run_dir,
            web_dir=web_dir,
            samples_dir=_checkout_samples_dir(),
            evidence_root=_checkout_evidence_root(),
        )
    except (OSError, ValueError) as exc:
        print(f"error: {safe_text(exc)}", file=sys.stderr)
        return FAIL_CLOSED


def _run(
    args: argparse.Namespace,
    measure: v.MeasureFn | None,
    capabilities: Sequence[doctor.Capability] | None,
    propose: prose_fixture.ProposeFn | None = None,
    build: prose_fixture.BuildFn | None = None,
    transcribe: sketch_input.TranscribeFn | None = None,
) -> int:
    if args.command == "doctor":
        return _doctor(args, capabilities)
    if args.command == "fixture":
        return _fixture(args)
    if args.command == "validate-spec":
        return _validate_spec(args)
    if args.command == "fixture-from-prose":
        return _fixture_from_prose(args, propose, build)
    if args.command == "fixture-from-sketch":
        return _fixture_from_sketch(args, transcribe, propose, build)
    if args.command == "verify-fixture":
        confirmed = _confirmed_fixture(args, build)
        if confirmed is None:
            return FAIL_CLOSED
        return _dispatch_measure(args, measure, lambda fn: _verify_fixture(args, fn, confirmed))
    if args.command == "report":
        return _report(args)
    if args.command == "yield":
        return _yield_run(args, measure)
    if args.command == "export-meshes":
        return _export_meshes(args)
    if args.command == "search":
        return _dispatch_measure(args, measure, lambda fn: _search(args, fn))
    if args.command == "replay":
        return _dispatch_measure(args, measure, lambda fn: _replay(args, fn))
    if args.command == "repair-replay":
        return _repair_replay(args, measure)
    if args.command == "omissions":
        return _omissions(args, measure)
    if args.command == "reduce":
        return _dispatch_measure(args, measure, lambda fn: _reduce(args, fn))
    if args.command == "export-lattice":
        return _export_lattice(args, measure)
    if args.command == "serve":
        return _serve(args)
    if measure is not None:
        return _check(args, measure)
    if args.in_process:
        return _check(args, v.measure_scenario)
    worker = CadWorker()
    try:
        code = _check(args, worker.measure)
    except BaseException:
        _close(worker, result_printed=False)
        raise
    _close(worker, result_printed=True)
    return code


def _check(args: argparse.Namespace, measure: v.MeasureFn) -> int:
    if args.command == "verify":
        if args.spec is not None or args.scenario is not None:
            if not (args.spec and args.scenario) or (
                args.angle_deg is not None or args.offset_mm is not None
            ):
                raise v.InvalidScenario(
                    "give either --angle-deg and --offset-mm, or --spec and --scenario"
                )
            return _verify_typed(args, measure)
        if args.angle_deg is None or args.offset_mm is None:
            raise v.InvalidScenario(
                "verify needs --angle-deg and --offset-mm, or --spec and --scenario"
            )
        scenario = v.validate_scenario(args.angle_deg, args.offset_mm)
        result = v.evaluate(scenario, measure)
        if args.json:
            _emit(
                result.model_dump(mode="json")
                | {"environment": v.environment(), "scope_statement": VERIFY_SCOPE}
            )
        else:
            print(_verify_text(result))
        return exit_code_for(result.requirement_verdict)

    swept = v.sweep(args.angles_deg, args.offsets_mm, measure)
    if args.json:
        _emit(swept.model_dump(mode="json") | {"environment": v.environment()})
    else:
        print(_sweep_text(swept))
    return exit_code_for(swept.campaign_conclusion)


def main(
    argv: Sequence[str] | None = None,
    *,
    measure: v.MeasureFn | None = None,
    capabilities: Sequence[doctor.Capability] | None = None,
    propose: prose_fixture.ProposeFn | None = None,
    build: prose_fixture.BuildFn | None = None,
    transcribe: sketch_input.TranscribeFn | None = None,
) -> int:
    """Run the command and return the exit status.

    ``measure``, ``capabilities``, ``propose``, ``build`` and ``transcribe`` are test injection
    seams. With none, queries run in a supervised worker, ``doctor`` checks the real
    capabilities, the prose command calls the one-request fixture builder and the sketch command
    adds the one-request vision transcription before it.
    """
    words = list(sys.argv[1:] if argv is None else argv)
    if words[:1] == ["assembly"]:
        return assembly_cli.main(words[1:])
    try:
        args = _parser().parse_args(argv)
    except SystemExit as exc:  # argparse: 0 for --help, 2 for a usage error
        return exc.code if isinstance(exc.code, int) else FAIL_CLOSED
    try:
        return _run(args, measure, capabilities, propose, build, transcribe)
    except v.InvalidScenario as exc:
        print(f"invalid input: {exc}", file=sys.stderr)
        return FAIL_CLOSED
    except KeyboardInterrupt:
        print("interrupted: no verdict was produced", file=sys.stderr)
        return INTERRUPTED
    except Exception as exc:  # noqa: BLE001 - an unexpected failure must read as "no verdict"
        print(f"error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return FAIL_CLOSED


if __name__ == "__main__":
    raise SystemExit(main())
