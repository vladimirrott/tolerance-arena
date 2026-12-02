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
import re
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import cast

import yaml

from tolerance_arena import (
    bindings,
    doctor,
    evidence,
    fixture,
    meshes,
    omissions,
    report,
    yield_estimate,
)
from tolerance_arena import ledger as ledger_mod
from tolerance_arena import models as m
from tolerance_arena import replay as replay_mod
from tolerance_arena import search as search_mod
from tolerance_arena import verify as v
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
        metavar="{verify,sweep,yield,doctor,fixture,validate-spec,report,export-meshes,search,replay,omissions}",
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


def _run(
    args: argparse.Namespace,
    measure: v.MeasureFn | None,
    capabilities: Sequence[doctor.Capability] | None,
) -> int:
    if args.command == "doctor":
        return _doctor(args, capabilities)
    if args.command == "fixture":
        return _fixture(args)
    if args.command == "validate-spec":
        return _validate_spec(args)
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
    if args.command == "omissions":
        return _omissions(args, measure)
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
) -> int:
    """Run the command and return the exit status.

    ``measure`` and ``capabilities`` are test injection seams. With neither, queries run in a
    supervised worker and ``doctor`` checks the real capabilities.
    """
    try:
        args = _parser().parse_args(argv)
    except SystemExit as exc:  # argparse: 0 for --help, 2 for a usage error
        return exc.code if isinstance(exc.code, int) else FAIL_CLOSED
    try:
        return _run(args, measure, capabilities)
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
