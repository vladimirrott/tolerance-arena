# SPDX-License-Identifier: EUPL-1.2
"""``arena assembly verify``, ``sweep``, ``search``, ``replay`` and ``report`` (AP-10).

The commands read a sidecar (``--sidecar``) or a named family (``--family`` with ``--planted`` or
one ``--param NAME=VALUE`` per parameter) and run the shared verify, sweep, search, replay and
report code through the adapter in ``pipeline.py``. Exit codes follow the pin: ``exit_code_for`` of
the verdict or conclusion, 2 for a refused input or bundle, 130 for a cancelled search. The heavy
modules are imported inside the functions, so ``arena assembly validate`` and ``inspect`` keep
loading what they loaded before.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, cast

from tolerance_arena import verify

NAMES = ("verify", "sweep", "search", "replay", "report")
FAIL_CLOSED = 2
INTERRUPTED = 130
STRATEGIES = ("seeded", "sobol", "differential-evolution")
DEFAULT_SEED = 42

MeasurerFactory = Callable[[Any], Any]


def _number(text: str) -> float:
    try:
        return float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is not a number") from None


def _number_list(text: str) -> list[float]:
    return [_number(part) for part in text.split(",") if part.strip()]


def _add_source(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--sidecar", help="the sidecar YAML file, beside its STEP files")
    parser.add_argument("--family", help="a family id: hinged-flap-post, sliding-block-post, ...")
    parser.add_argument("--planted", action="store_true", help="the planted configuration")
    parser.add_argument(
        "--param",
        action="append",
        default=[],
        help="one family parameter NAME=VALUE, repeated (use --param=NAME=-1 for a negative value)",
    )


def add_parsers(commands: Any) -> None:
    """Add the five measuring subcommands to the ``arena assembly`` parser."""
    one = commands.add_parser("verify", help="check one pose of an assembly")
    _add_source(one)
    one.add_argument("--q", type=_number, required=True, help="joint value: degrees or mm")
    one.add_argument("--delta-mm", type=_number, required=True, help="deviation in mm")
    one.add_argument("--json", action="store_true", help="print one JSON document")

    grid = commands.add_parser("sweep", help="check every joint value and deviation of a grid")
    _add_source(grid)
    grid.add_argument("--q-values", type=_number_list, help="comma list of joint values")
    grid.add_argument(
        "--four-point", action="store_true", help="the joint range cut into three equal parts"
    )
    grid.add_argument(
        "--delta-values",
        type=_number_list,
        help="comma list of deviations in mm (default: both ends and zero)",
    )
    grid.add_argument("--json", action="store_true", help="print one JSON document")

    found = commands.add_parser("search", help="run a bounded seeded search for a violation")
    _add_source(found)
    found.add_argument("--budget", type=int, default=None, help="evaluation credits (default 100)")
    found.add_argument("--seed", type=int, default=None, help="non-negative seed (default 42)")
    found.add_argument("--strategy", choices=STRATEGIES, default="seeded", help="search strategy")
    found.add_argument("--output", help="directory for ledger.json and the bundle of a finding")
    found.add_argument("--json", action="store_true", help="print one JSON document")

    again = commands.add_parser("replay", help="re-measure an assembly bundle offline")
    again.add_argument("bundle", help="bundle directory")
    again.add_argument("--sidecar", help="the sidecar if it is not at its recorded path")
    again.add_argument("--json", action="store_true", help="print one JSON document")

    page = commands.add_parser("report", help="render an assembly bundle as one page")
    page.add_argument("bundle", help="bundle directory")
    page.add_argument("--format", choices=("markdown", "html"), default="markdown")
    page.add_argument("--output", help="write the page to this file instead of standard output")


def _num(value: float | None) -> str:
    return "none" if value is None else repr(value)


def _text(value: object) -> str:
    return verify.printable_ascii(str(value))


def _emit(document: dict[str, object]) -> None:
    print(json.dumps(document, indent=2, allow_nan=False))


class _Refused(Exception):
    """An input the command cannot use. ``code`` is the exit status."""


def _usage(message: str) -> _Refused:
    return _Refused(f"invalid input: {message}")


def _open(args: argparse.Namespace, reader: Any) -> Any:
    from tolerance_arena.assembly import families, pipeline

    if args.sidecar and args.family:
        raise _usage("give --sidecar or --family, not both")
    if not args.sidecar and not args.family:
        raise _usage("give --sidecar or --family")
    if args.sidecar:
        if args.planted or args.param:
            raise _usage("--planted and --param are used only with --family")
        try:
            return pipeline.open_sidecar(args.sidecar, reader)
        except pipeline.SourceError as exc:
            raise _Refused(str(exc)) from None
    if args.planted and args.param:
        raise _usage("give --planted or --param, not both")
    try:
        if args.planted:
            params = dict(families.planted(args.family).params)
        else:
            params = pipeline.parse_params(args.param)
        return pipeline.open_family(args.family, params)
    except (pipeline.SourceError, families.FamilyError) as exc:
        raise _Refused(str(exc) if str(exc).startswith("refused") else f"refused: {exc}") from None


def _source_line(provenance: Any) -> str:
    if provenance.kind == "family":
        family = provenance.family
        return f"family {family.id} version {family.version}"
    return f"sidecar {Path(provenance.sidecar.path).name} sha256 {provenance.sidecar.sha256}"


def _verify_text(handle: Any, result: Any) -> str:
    from tolerance_arena.assembly import results

    unit = result.joint_unit
    lines = [
        f"ToleranceArena assembly clearance check: {result.checked_pair[0]} vs "
        f"{result.checked_pair[1]}",
        f"assembly: {_text(result.assembly_id)}",
        f"source: {_text(_source_line(handle.provenance))}",
        f"requirement: {_text(result.requirement)}",
        f"joint_value_{unit}: {_num(result.scenario.q)}",
        f"deviation_mm: {_num(result.scenario.delta_mm)}",
        f"native_gap_mm: {_num(result.minimum_distance_mm)}",
        f"reference_gap_mm: {_num(result.reference_distance_mm)}",
        f"reference_source: {result.reference_source}",
        f"abs_difference_mm: {_num(result.abs_difference_mm)}",
        f"threshold_mm: {_num(result.minimum_clearance_mm)}",
        f"oracle_tolerance_mm: {result.settings.oracle_tolerance_mm:g}",
        f"ambiguity_band_mm: {result.settings.ambiguity_band_mm:g}",
        f"relation: {result.relation}",
        f"verdict: {result.requirement_verdict}",
        f"reason_codes: {', '.join(result.reason_codes) or 'none'}",
        f"native_error: {_text(result.native_error or 'none')}",
        f"native_detail: {_text(result.native_detail or 'none')}",
        f"checked_pair: {', '.join(result.checked_pair)}",
        f"scope: {results.scope_text('/'.join(result.checked_pair))}",
    ]
    return "\n".join(lines)


def _sweep_text(handle: Any, swept: Any) -> str:
    unit = swept.joint_unit

    def axis(values: Sequence[float], spacing: Sequence[float]) -> str:
        step = ", ".join(_num(s) for s in spacing) or "none"
        return f"{', '.join(_num(v) for v in values)} (spacing: {step})"

    lines = [
        "ToleranceArena assembly clearance sweep: "
        f"{swept.checked_pair[0]} vs {swept.checked_pair[1]}",
        f"assembly: {_text(swept.assembly_id)}",
        f"source: {_text(_source_line(handle.provenance))}",
        f"points_evaluated: {swept.points_evaluated}",
        f"q_values_{unit}: {axis(swept.q_values, swept.q_spacing)}",
        f"delta_values_mm: {axis(swept.delta_values_mm, swept.delta_spacing_mm)}",
        f"violated: {swept.violated}",
        f"indeterminate: {swept.indeterminate}",
        f"satisfied: {swept.satisfied}",
        f"minimum_measured_distance_mm: {_num(swept.minimum_measured_distance_mm)}",
        f"threshold_mm: {_num(swept.settings.minimum_clearance_mm)}",
        f"campaign_conclusion: {swept.campaign_conclusion}",
        f"checked_pair: {', '.join(swept.checked_pair)}",
        f"scope: {swept.scope_statement}",
        "points:",
    ]
    for point in swept.results:
        reasons = ",".join(point.reason_codes) or "-"
        lines.append(
            f"  q={_num(point.scenario.q)} delta_mm={_num(point.scenario.delta_mm)}"
            f" verdict={point.requirement_verdict}"
            f" native_gap_mm={_num(point.minimum_distance_mm)} reasons={reasons}"
        )
    return "\n".join(lines)


def _environment() -> dict[str, str]:
    return verify.environment()


def _run_verify(args: argparse.Namespace, reader: Any, factory: MeasurerFactory | None) -> int:
    from tolerance_arena.assembly import pipeline, results
    from tolerance_arena.cli import exit_code_for

    handle = _open(args, reader)
    try:
        scenario = handle.context.scenario(args.q, args.delta_mm)
    except verify.InvalidScenario as exc:
        raise _usage(str(exc)) from None
    measurer = (factory or pipeline.Measurer)(handle)
    try:
        result = results.evaluate(
            handle.context, scenario, measurer, handle.context.settings(), handle.reference
        )
    finally:
        measurer.close()
    if args.json:
        _emit(
            {
                "result": result.model_dump(mode="json"),
                "source": handle.provenance.model_dump(mode="json"),
                "scope_statement": results.scope_text("/".join(result.checked_pair)),
                "environment": _environment(),
            }
        )
    else:
        print(_verify_text(handle, result))
    return exit_code_for(result.requirement_verdict)


def _four_points(low: float, high: float) -> list[float]:
    step = (high - low) / 3.0
    return [low, low + step, low + 2.0 * step, high]


def _run_sweep(args: argparse.Namespace, reader: Any, factory: MeasurerFactory | None) -> int:
    from tolerance_arena.assembly import pipeline, results
    from tolerance_arena.cli import exit_code_for

    if args.four_point == (args.q_values is not None):
        raise _usage("give --q-values or --four-point, not both and not neither")
    handle = _open(args, reader)
    context = handle.context
    q_values = _four_points(*context.q_range) if args.four_point else args.q_values
    deltas = (
        args.delta_values
        if args.delta_values is not None
        else [context.delta_range[0], 0.0, context.delta_range[1]]
    )
    measurer = (factory or pipeline.Measurer)(handle)
    try:
        try:
            swept = results.sweep(
                context, q_values, deltas, measurer, context.settings(), handle.reference
            )
        except verify.InvalidScenario as exc:
            raise _usage(str(exc)) from None
    finally:
        measurer.close()
    if args.json:
        _emit(
            {
                "sweep": swept.model_dump(mode="json"),
                "source": handle.provenance.model_dump(mode="json"),
                "environment": _environment(),
            }
        )
    else:
        print(_sweep_text(handle, swept))
    return exit_code_for(swept.campaign_conclusion)


def _search_text(handle: Any, outcome: Any, bundle_dir: Path | None) -> str:
    pair = handle.context.pair
    lines = [
        f"ToleranceArena bounded search: {pair[0]} vs {pair[1]}",
        f"source: {_text(_source_line(handle.provenance))}",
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
            f"  q={_num(finding.scenario.q)} delta_mm={_num(finding.scenario.delta_mm)}"
            f" native_gap_mm={_num(finding.confirmation.minimum_distance_mm)}"
            f" verdict={finding.confirmation.requirement_verdict}"
        )
    lines.append(f"checked_pair: {', '.join(pair)}")
    lines.append(f"scope: {outcome.scope_statement}")
    lines.append(
        f"bundle: {bundle_dir if bundle_dir is not None else 'not written (use --output)'}"
    )
    return "\n".join(lines)


def _run_search(args: argparse.Namespace, reader: Any, factory: MeasurerFactory | None) -> int:
    from tolerance_arena import ledger as ledger_mod
    from tolerance_arena import search as search_mod
    from tolerance_arena.assembly import bundle, pipeline
    from tolerance_arena.cli import exit_code_for
    from tolerance_arena.evidence import outcome_document

    try:
        budget = search_mod.SearchBudget(
            max_evaluations=args.budget if args.budget is not None else pipeline.DEFAULT_BUDGET,
            seed=args.seed if args.seed is not None else DEFAULT_SEED,
            strategy=cast(search_mod.Strategy, args.strategy.replace("_", "-")),
        )
    except ValueError as exc:
        raise _usage(str(exc)) from None
    handle = _open(args, reader)
    output = Path(args.output) if args.output else None
    measurer = (factory or pipeline.Measurer)(handle)
    try:
        try:
            if output is None:
                book = ledger_mod.SearchLedger.in_memory(budget.max_evaluations)
            else:
                output.mkdir(parents=True, exist_ok=True)
                path = output / "ledger.json"
                book = (
                    ledger_mod.SearchLedger.open(path, budget=budget.max_evaluations)
                    if path.exists()
                    else ledger_mod.SearchLedger.create(path, budget.max_evaluations)
                )
            outcome = pipeline.run_search(handle.context, handle.reference, measurer, budget, book)
        except (ledger_mod.LedgerError, OSError, ValueError) as exc:
            raise _usage(str(exc)) from None
    finally:
        measurer.close()

    bundle_dir: Path | None = None
    if output is not None and outcome.findings:
        best = min(
            outcome.findings,
            key=lambda f: (
                f.confirmation.minimum_distance_mm
                if f.confirmation.minimum_distance_mm is not None
                else float("inf")
            ),
        )
        source = f"--sidecar {args.sidecar}" if args.sidecar else f"--family {args.family}"
        try:
            bundle.write_bundle(
                output,
                handle=handle,
                result=best.confirmation,
                outcome=outcome,
                command=(
                    f"arena assembly search {source} --budget {budget.max_evaluations}"
                    f" --seed {budget.seed} --strategy {budget.strategy}"
                ),
            )
            bundle_dir = output
        except bundle.BundleError as exc:
            raise _Refused(f"error: {_text(exc)}") from None
    if args.json:
        document = outcome_document(outcome)
        document.update(
            {
                "execution": outcome.execution,
                "conclusion": outcome.conclusion,
                "scope_statement": outcome.scope_statement,
                "bundle": str(bundle_dir) if bundle_dir is not None else None,
                "source": handle.provenance.model_dump(mode="json"),
                "findings": [
                    {
                        "scenario_key": search_mod.scenario_key(f.scenario),
                        "q": f.scenario.q,
                        "delta_mm": f.scenario.delta_mm,
                        "verdict": f.confirmation.requirement_verdict,
                        "distance_mm": f.confirmation.minimum_distance_mm,
                    }
                    for f in outcome.findings
                ],
            }
        )
        _emit(document)
    else:
        print(_search_text(handle, outcome, bundle_dir))
    if outcome.status == "cancelled":
        return INTERRUPTED
    return exit_code_for(outcome.conclusion)


def _replay_text(comparison: Any) -> str:
    from tolerance_arena.assembly import replay

    stored = comparison.bundle
    return "\n".join(
        [
            f"ToleranceArena assembly replay: {_text(stored.result.assembly_id)}",
            f"replay: {'match' if comparison.matched else 'mismatch'}",
            f"reason: {comparison.reason}",
            f"stored_verdict: {comparison.stored_verdict}",
            f"replayed_verdict: {comparison.replayed_verdict}",
            f"verdict_match: {str(comparison.verdict_match).lower()}",
            f"stored_distance_mm: {_num(comparison.stored_distance_mm)}",
            f"replayed_distance_mm: {_num(comparison.replayed_distance_mm)}",
            f"distance_difference_mm: {_num(comparison.distance_difference_mm)}",
            f"distance_tolerance_mm: {comparison.tolerance_mm:g}",
            f"numerical_match: {str(comparison.numerical_match).lower()}",
            f"reference_source: {comparison.replayed.reference_source}",
            f"checked_pair: {', '.join(stored.result.checked_pair)}",
            f"scope: {replay.scope_statement(stored.result.checked_pair)}",
        ]
    )


def _run_replay(args: argparse.Namespace, reader: Any, factory: MeasurerFactory | None) -> int:
    from tolerance_arena.assembly import replay
    from tolerance_arena.cli import exit_code_for

    try:
        comparison = replay.replay_bundle(
            args.bundle, sidecar_path=args.sidecar, reader=reader, measurer_factory=factory
        )
    except replay.ReplayError as exc:
        raise _Refused(f"invalid bundle: {_text(exc)}") from None
    if args.json:
        _emit(replay.comparison_document(comparison))
    else:
        print(_replay_text(comparison))
    if not comparison.matched:
        return FAIL_CLOSED
    return exit_code_for(comparison.replayed_verdict)


def _run_report(args: argparse.Namespace, _reader: Any, _factory: MeasurerFactory | None) -> int:
    from tolerance_arena.assembly import bundle, report

    try:
        loaded = bundle.load_bundle(args.bundle)
        page = report.render(loaded.documents, args.format)
    except (bundle.BundleError, report.ReportError) as exc:
        raise _Refused(f"invalid bundle: {_text(exc)}") from None
    if args.output:
        try:
            Path(args.output).write_text(page, encoding="utf-8")
        except OSError as exc:
            raise _Refused(f"error: {_text(exc)}") from None
        return 0
    print(page, end="" if page.endswith("\n") else "\n")
    return 0


_RUNNERS: dict[str, Callable[[argparse.Namespace, Any, MeasurerFactory | None], int]] = {
    "verify": _run_verify,
    "sweep": _run_sweep,
    "search": _run_search,
    "replay": _run_replay,
    "report": _run_report,
}


def run(args: argparse.Namespace, *, reader: Any = None, measurer_factory: Any = None) -> int:
    """Run one of the five subcommands and return the exit status."""
    try:
        return _RUNNERS[args.command](args, reader, measurer_factory)
    except _Refused as exc:
        print(_text(exc), file=sys.stderr)
        return FAIL_CLOSED
    except KeyboardInterrupt:
        print("interrupted: no verdict was produced", file=sys.stderr)
        return INTERRUPTED
