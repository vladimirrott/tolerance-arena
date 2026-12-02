# SPDX-License-Identifier: EUPL-1.2
"""Command line: ``verify`` one pose, ``sweep`` a finite grid, or run ``doctor``.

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
from collections.abc import Sequence

from tolerance_arena import doctor
from tolerance_arena import verify as v
from tolerance_arena.worker import CadWorker

_DECIMAL = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")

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
    commands = parser.add_subparsers(dest="command", required=True, metavar="{verify,sweep,doctor}")

    one = commands.add_parser("verify", help="check one pose")
    one.add_argument("--angle-deg", type=_number, required=True, help="pin angle, 0 to 90")
    one.add_argument(
        "--offset-mm",
        type=_number,
        required=True,
        help="obstacle offset, -1.2 to 1.2 (--offset-mm -1.2 and --offset-mm=-1.2 both work)",
    )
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

    check = commands.add_parser(
        "doctor", help="print the environment and check the advertised capabilities"
    )
    check.add_argument("--json", action="store_true", help="print one JSON document")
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
        f"angles_deg: {', '.join(_num(a) for a in result.angles_deg)}",
        f"offsets_mm: {', '.join(_num(o) for o in result.offsets_mm)}",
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


def _run(
    args: argparse.Namespace,
    measure: v.MeasureFn | None,
    capabilities: Sequence[doctor.Capability] | None,
) -> int:
    if args.command == "doctor":
        return _doctor(args, capabilities)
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
