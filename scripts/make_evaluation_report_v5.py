# SPDX-License-Identifier: EUPL-1.2
"""Generate ``docs/analyst-evaluation-v5.md`` from the records of the v5 campaign (issue 65).

The campaign compares two arms on the same boxes: arm S runs the prompt of the tag ``eval-v4`` and
arm U the prompt of the tag ``eval-v5``. The generator is offline and deterministic: it reads the
records of each set and the two ensemble files, reuses the tally, the Wilson interval, the Newcombe
interval and the sentences of ``scripts/analyst_eval_v5.py`` and the baselines of
``scripts/eval_baselines.py``, and writes the same bytes for the same input. It imports no CAD
kernel, opens no socket and calls no model.

    .venv/bin/python scripts/make_evaluation_report_v5.py
"""

from __future__ import annotations

import argparse
import functools
import importlib.util
import json
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

SCRIPTS = Path(__file__).resolve().parent


def _sibling(name: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


V5 = _sibling("analyst_eval_v5")
EV = V5.EV


def _wilson_text(low: float, high: float) -> str:
    return f"Wilson 95% [{low:.3f}, {high:.3f}]"


def _not_scored_line(tallied: Mapping[str, Any]) -> str:
    counts = " ".join(f"{cause}={count}" for cause, count in tallied["not_scored"].items())
    return f"not scored: {counts}"


def _unsupported_line(set_id: str, arm: str, tallied: Mapping[str, Any]) -> str:
    entries = tallied["unsupported_claims"]
    if not entries:
        return "unsupported_claim runs: none"
    named = [
        f"{V5.v5_run_name(arm, set_id, entry['box_id'], entry['run'])} "
        f"(error_code {entry['error_code']})"
        for entry in entries
    ]
    return "unsupported_claim runs: " + "; ".join(named)


def _check_arm_and_set(set_id: str, arm: str, records: Sequence[Mapping[str, Any]]) -> None:
    for record in records:
        cell = record.get("evaluation_cell")
        found = (cell.get("arm"), cell.get("set")) if isinstance(cell, Mapping) else (None, None)
        if found != (arm, set_id):
            raise ValueError(
                f"a record of arm {found[0]!r} in set {found[1]!r} cannot enter the block of "
                f"arm {arm} in set {set_id}"
            )


def arm_block(
    set_id: str,
    stratum: str,
    arm: str,
    records: Sequence[Mapping[str, Any]],
    *,
    planned: int,
) -> str:
    """The tally block of one arm on one stratum, the same text the runner appends to its log.

    A positive stratum prints hits and the boxes with a hit. A negative stratum prints false alarms
    with their two causes. Both print the not-scored runs by cause, the requests and tokens of
    every record, the estimated cost and the blocked claims.
    """
    if arm not in V5.ARMS:
        raise ValueError(f"unknown arm {arm!r}: use one of {', '.join(V5.ARMS)}")
    label = V5.label_of(set_id, stratum)
    _check_arm_and_set(set_id, arm, records)
    tallied = V5.tally_stratum(records, label)
    cost = sum(V5.run_cost_usd(record) for record in records)
    lines = [
        f"arm {arm} ({V5.ARMS[arm]}) on the {set_id} {stratum} boxes: planned_runs={planned} "
        f"records={len(records)}"
    ]
    if label == "positive":
        low, high = V5.wilson_interval(tallied["k"], tallied["n"])
        median = tallied["median_evaluations_to_first_violation"]
        lines += [
            f"hits: {tallied['k']} of {tallied['n']} scored runs measured a violated pose "
            f"({_wilson_text(low, high)})",
            f"boxes: {tallied['boxes_hit']} of {tallied['boxes_scored']} scored boxes had at "
            "least one hit",
            _not_scored_line(tallied),
            f"secondary: median evaluations to first violation={median}; "
            f"requests={tallied['requests']}; tokens={tallied['tokens']}",
        ]
    else:
        low, high = V5.wilson_interval(tallied["false_alarms"], tallied["n"])
        lines += [
            f"false alarms: {tallied['false_alarms']} of {tallied['n']} scored runs "
            f"(measured violated pose={tallied['measured_violations']}, unbacked model "
            f"claim={tallied['unbacked_claims']}) ({_wilson_text(low, high)})",
            _not_scored_line(tallied),
            f"secondary: requests={tallied['requests']}; tokens={tallied['tokens']}",
            f"model-written FailureAnalysis={tallied['model_analyses']} of {tallied['n']}",
        ]
    lines += [
        f"cost: about {cost:.2f} USD at the registered prices",
        _unsupported_line(set_id, arm, tallied),
    ]
    return "\n".join(lines)


# --- the baselines of a stratum ----------------------------------------------------------------

# The pooled baseline dict of ``eval_baselines.evaluate_ensemble`` holds one entry per method. The
# report reads them by name and skips a method the file does not hold, so it prints whatever set of
# baselines the file computes.
BASELINE_METHODS = (
    ("grid", "grid baseline"),
    ("procedure", "scripted procedure baseline"),
    ("random", "random baseline"),
    ("sobol", "Sobol baseline"),
    ("differential_evolution", "differential evolution baseline"),
)


@functools.cache
def eval_baselines() -> Any:
    """The equal-budget baselines, loaded once. They import only the analytic oracle."""
    return _sibling("eval_baselines")


@functools.cache
def _baselines_of(text: str) -> dict[str, Any]:
    return dict(eval_baselines().evaluate_ensemble(json.loads(text)))


def baselines_for(ensemble: Mapping[str, Any]) -> dict[str, Any]:
    """The baselines on every box of an ensemble, computed once per distinct ensemble."""
    return _baselines_of(json.dumps(ensemble, sort_keys=True))


def baseline_lines(title: str, pooled: Mapping[str, Any]) -> list[str]:
    """The printed baseline block for one stratum, from its pooled counts."""
    lines = [
        f"baselines on {title}: {pooled['boxes']} boxes, at most "
        f"{eval_baselines().EVALUATION_BUDGET} poses each"
    ]
    for key, name in BASELINE_METHODS:
        entry = pooled.get(key)
        if not isinstance(entry, Mapping):
            continue
        low, high = V5.wilson_interval(entry["k"], entry["n"])
        unit = "boxes" if entry["n"] == pooled["boxes"] else "seeded draws"
        lines.append(
            f"{name}: {entry['k']} of {entry['n']} {unit} found a violated pose "
            f"({_wilson_text(low, high)})"
        )
    lines.append(f"best baseline hit rate: {pooled['best']:.3f}")
    return lines


# --- loading the records of a set --------------------------------------------------------------


def _check_record(name: str, run: Mapping[str, Any], record: Mapping[str, Any]) -> None:
    cell = record.get("evaluation_cell")
    expected = {
        "rung": V5.ARMS[run["arm"]],
        "arm": run["arm"],
        "set": run["set"],
        "box_id": run["box_id"],
        "run": run["run"],
    }
    if not isinstance(cell, Mapping) or any(cell.get(k) != v for k, v in expected.items()):
        raise ValueError(f"{name} names another run in its evaluation_cell")
    searched = record.get("parameter_box")
    if searched is not None:
        low_a, high_a, low_o, high_o = run["box"]
        wanted = {"angle_deg": [low_a, high_a], "offset_mm": [low_o, high_o]}
        if searched != wanted:
            raise ValueError(f"{name} searched {searched}, the ensemble says {wanted}")


def load_set(
    set_id: str, ensemble: Mapping[str, Any], folder: Path, *, label: str
) -> dict[str, Any]:
    """The plan of one set and every stored record, each checked against the plan.

    A missing folder holds no record. A file that is not a planned run, a record that names another
    run or searched another box, and a stale raw file are refused, because each would score a run
    against the wrong truth or hide a run that may have spent quota. ``label`` is how the report
    names the folder.
    """
    plan = V5.v5_plan(ensemble, set_id)
    by_name = {run["name"]: run for run in plan}
    found: dict[str, dict[str, Any]] = {}
    folder = Path(folder)
    if folder.is_dir():
        stale = sorted(path.name for path in folder.glob(".raw-*.json"))
        if stale:
            raise ValueError(
                f"stale raw file {', '.join(stale)} in {label}: a run may have started and spent "
                "quota. Inspect it, then remove it"
            )
        for path in sorted(folder.glob("*.json"), key=lambda candidate: candidate.name):
            run = by_name.get(path.stem)
            if run is None:
                raise ValueError(f"{path.name} is not a planned v5 run of set {set_id}")
            record = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(record, dict):
                raise ValueError(f"{path.name} is not a JSON object")
            _check_record(path.name, run, record)
            found[run["name"]] = record
    return {
        "set": set_id,
        "ensemble": ensemble,
        "plan": plan,
        "label": label,
        "records": found,
        "present": set(found),
        "missing": [run["name"] for run in plan if run["name"] not in found],
    }


def stratum_records(loaded: Mapping[str, Any], stratum: str, arm: str) -> list[dict[str, Any]]:
    """The stored records of one arm on one stratum, in plan order."""
    label = V5.label_of(loaded["set"], stratum)
    return [
        loaded["records"][run["name"]]
        for run in loaded["plan"]
        if run["arm"] == arm and run["label"] == label and run["name"] in loaded["records"]
    ]


# --- the report --------------------------------------------------------------------------------

DEFAULT_OUT = Path("docs/analyst-evaluation-v5.md")
DEFAULT_ENSEMBLE_E1 = Path("assets/evaluation/v5/ensemble.json")
DEFAULT_ENSEMBLE_N1 = Path("assets/evaluation/v5/needle-ensemble.json")
DEFAULT_RECORDS_E1 = Path("assets/evaluation/v5/e1")
DEFAULT_RECORDS_N1 = Path("assets/evaluation/v5/n1")
MISSING_SHOWN = 5
ROOT = Path(__file__).resolve().parents[1]


def _rounded(value: float) -> float:
    """Three decimals, with no negative zero, so a tiny negative number prints as 0.000."""
    return round(value, 3) + 0.0


def _difference_line(label: str, k_s: int, n_s: int, k_u: int, n_u: int) -> str:
    noun = "hit rate" if label == "positive" else "false alarm rate"
    if n_s == 0 or n_u == 0:
        return f"difference U minus S in {noun}: not evaluated, an arm has no scored run"
    difference, lower, upper = V5.newcombe_difference(k_s, n_s, k_u, n_u)
    return (
        f"difference U minus S in {noun}: {_rounded(difference):+.3f} "
        f"(Newcombe 95% [{_rounded(lower):.3f}, {_rounded(upper):.3f}]; "
        f"arm S {k_s} of {n_s}, arm U {k_u} of {n_u})"
    )


def _successes(label: str, tallied: Mapping[str, Any]) -> int:
    return int(tallied["k"] if label == "positive" else tallied["false_alarms"])


def _stratum_section(
    set_id: str,
    stratum: str,
    loaded: Mapping[str, Any],
    pooled: Mapping[str, Any],
    protocol_committed_at: Any,
) -> tuple[list[str], dict[str, Any]]:
    """The heading, the text block and, on a positive stratum, the two code-written sentences."""
    label = V5.label_of(set_id, stratum)
    title = f"{set_id} {stratum}"
    tallies: dict[str, Any] = {}
    blocks: list[str] = []
    for arm in V5.ARMS:
        records = stratum_records(loaded, stratum, arm)
        planned = sum(1 for run in loaded["plan"] if run["arm"] == arm and run["label"] == label)
        tallies[arm] = V5.tally_stratum(records, label, protocol_committed_at=protocol_committed_at)
        blocks.append(arm_block(set_id, stratum, arm, records, planned=planned))
    k_s, n_s = _successes(label, tallies["S"]), tallies["S"]["n"]
    k_u, n_u = _successes(label, tallies["U"]), tallies["U"]["n"]
    lines = [
        f"### {title} boxes",
        "",
        "```text",
        "\n\n".join(blocks),
        "",
        "\n".join(baseline_lines(title, pooled)),
        *(
            [
                "(the oracle labels these boxes negative, so a baseline hit would show a "
                "disagreement)"
            ]
            if label == "negative"
            else []
        ),
        "",
        _difference_line(label, k_s, n_s, k_u, n_u),
        "```",
    ]
    if label == "positive":
        lines += [
            "",
            V5.outcome_sentence(k_s, n_s, k_u, n_u, title),
            "",
            V5.baseline_sentence("S", k_s, n_s, pooled["best"], title),
            "",
            V5.baseline_sentence("U", k_u, n_u, pooled["best"], title),
        ]
    return lines, tallies


def _commit_line(arm: str, tag: str, shas: Sequence[str]) -> str:
    prefix = f"- Arm {arm}: tag `{tag}`, "
    if not shas:
        return prefix + "no record carries a commit yet."
    if len(shas) == 1:
        return prefix + f"commit `{shas[0]}`."
    named = ", ".join(f"`{sha}`" for sha in shas)
    return prefix + f"commits {named} (more than one commit: the arm changed during the campaign)."


def _run_dates(records: Sequence[Mapping[str, Any]]) -> str:
    days = sorted(
        {
            EV.parse_timestamp(str(record["started_at"])).date().isoformat()
            for record in records
            if isinstance(record.get("started_at"), str)
        }
    )
    if not days:
        return "no run yet"
    return days[0] if len(days) == 1 else f"{days[0]} to {days[-1]}"


def _ensemble_line(set_id: str, ensemble: Mapping[str, Any]) -> str:
    counts = []
    for name, label in V5.STRATA[set_id]:
        total = sum(1 for entry in ensemble["boxes"] if entry["label"] == label)
        counts.append(f"{total} {name}")
    return f"- {set_id}: seed {ensemble.get('seed')}, {counts[0]} and {counts[1]} boxes."


def render(
    loaded: Mapping[str, Mapping[str, Any]],
    *,
    baselines: Mapping[str, Mapping[str, Any]] | None = None,
    protocol_committed_at: Any = None,
) -> str:
    """The whole report, ending with one newline. It is deterministic for fixed records.

    ``loaded`` maps each set to the result of ``load_set``. ``baselines`` maps each set to the
    result of ``eval_baselines.evaluate_ensemble`` for its ensemble and is computed when absent.
    With ``protocol_committed_at`` set, a record that started before it is refused.
    """
    absent = [set_id for set_id in V5.SETS if set_id not in loaded]
    if absent:
        raise ValueError(f"the report needs both sets: {', '.join(absent)} is missing")
    if baselines is None:
        baselines = {set_id: baselines_for(loaded[set_id]["ensemble"]) for set_id in V5.SETS}
    planned = sum(len(loaded[set_id]["plan"]) for set_id in V5.SETS)
    present = sum(len(loaded[set_id]["present"]) for set_id in V5.SETS)
    all_records = [record for set_id in V5.SETS for record in loaded[set_id]["records"].values()]
    sections: list[str] = []
    requests = tokens = 0
    for set_id in V5.SETS:
        pools = baselines[set_id]
        sections += ["", f"## Set {set_id}"]
        for stratum, label in V5.STRATA[set_id]:
            pooled = pools["positives" if label == "positive" else "negatives"]
            lines, tallies = _stratum_section(
                set_id, stratum, loaded[set_id], pooled, protocol_committed_at
            )
            sections += ["", *lines]
            requests += sum(t["requests"] for t in tallies.values())
            tokens += sum(t["tokens"] for t in tallies.values())
    shas: dict[str, list[str]] = {arm: [] for arm in V5.ARMS}
    for record in all_records:
        cell = record["evaluation_cell"]
        sha = record.get("rung_sha")
        if isinstance(sha, str) and sha not in shas[cell["arm"]]:
            shas[cell["arm"]].append(sha)
    amendment = (
        f"- `docs/analyst-evaluation-protocol.md` registers this campaign in the amendment "
        f'"{V5.V5_AMENDMENT_HEADING}".'
    )
    if protocol_committed_at is not None:
        amendment += (
            f" The first commit of the amendment is {protocol_committed_at.isoformat()}, and "
            "every record started after it."
        )
    budget = eval_baselines().EVALUATION_BUDGET
    cost = sum(V5.run_cost_usd(record) for record in all_records)
    lines = [
        "# Analyst evaluation, rung v5",
        "",
        "Rung v5 asks whether the failure analyst plans its own search or whether its result comes "
        "from the sampling procedure that the prompt dictates. Arm S runs the prompt of rung v4, "
        "which spells out the three-call procedure. Arm U runs a prompt that gives the problem, "
        "the tools, the budget and the rules and leaves the choice of poses to the model. Both "
        f"arms get {V5.MAX_REQUESTS_PER_RUN} model requests and {budget} poses per box and run on "
        "the same boxes. The file is generated by `scripts/make_evaluation_report_v5.py` from the "
        "stored records. Do not edit it by hand.",
        "",
        "## Registration",
        "",
        amendment,
        *(_commit_line(arm, tag, shas[arm]) for arm, tag in V5.ARMS.items()),
        f"- Model `{EV.MODEL_ID}`, temperature {EV.TEMPERATURE}, effort {V5.V5_EFFORT}, "
        f"{V5.V5_RUNS_PER_BOX} runs per box per arm, {V5.V5_BOXES_PER_SET} boxes per set, "
        f"{planned} planned runs in all.",
        *(_ensemble_line(set_id, loaded[set_id]["ensemble"]) for set_id in V5.SETS),
        f"- Outcome margin: arm U may hit {V5.MARGIN * 100:.0f} percentage points less often "
        "than arm S. The outcome and baseline sentences below are written by code from the "
        "counts, under the rules of the amendment (`outcome_sentence` and `baseline_sentence` in "
        "`scripts/analyst_eval_v5.py`).",
        f"- Runs started: {_run_dates(all_records)}.",
        "",
        "## Records",
        "",
        f"{present} of {planned} planned runs have a record.",
        "",
    ]
    if present == 0:
        lines += [
            "No v5 record exists yet. The sections below show the planned runs and the baselines "
            "on the same boxes, and every sentence reads as not evaluated.",
            "",
        ]
    for set_id in V5.SETS:
        item = loaded[set_id]
        lines.append(
            f"- {set_id}: {len(item['present'])} of {len(item['plan'])} planned runs have a "
            f"record in `{item['label']}`."
        )
        if item["present"] and item["missing"]:
            shown = ", ".join(item["missing"][:MISSING_SHOWN])
            more = len(item["missing"]) - MISSING_SHOWN
            lines.append(
                f"  Runs without a record: {shown}" + (f" and {more} more." if more > 0 else ".")
            )
    lines += [
        "",
        f"The v5 records hold {requests} model requests and {tokens} tokens, which cost about "
        f"{cost:.2f} USD at the registered prices ({EV.INPUT_USD_PER_TOKEN * 1e6:.2f} USD per "
        f"million input tokens, {EV.OUTPUT_USD_PER_TOKEN * 1e6:.2f} USD per million output "
        f"tokens, {EV.FALLBACK_USD_PER_REQUEST} USD per request when a record has no usage).",
        *sections,
        "",
        "## Reproduce",
        "",
        "The report is generated offline:",
        "",
        "```sh",
        ".venv/bin/python scripts/make_evaluation_report_v5.py --repo .",
        ".venv/bin/python -m pytest tests/test_evaluation_report_v5.py -q",
        "```",
        "",
        "The records come from the authorized live runs of `scripts/run_analyst_matrix_v5.py`, one "
        "set at a time. The generator and its tests spend no provider quota.",
    ]
    return "\n".join(lines) + "\n"


def load_ensemble(path: Path) -> dict[str, Any]:
    """Read an ensemble file through the generator, which checks every box against the oracle."""
    return dict(_sibling("make_eval_ensemble").load(path))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--ensemble-e1", type=Path, default=DEFAULT_ENSEMBLE_E1)
    parser.add_argument("--ensemble-n1", type=Path, default=DEFAULT_ENSEMBLE_N1)
    parser.add_argument("--records-e1", type=Path, default=DEFAULT_RECORDS_E1)
    parser.add_argument("--records-n1", type=Path, default=DEFAULT_RECORDS_N1)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument(
        "--repo",
        type=Path,
        default=ROOT,
        help="repository whose protocol holds the amendment, read when any record exists",
    )
    args = parser.parse_args(argv)
    ensembles = {"e1": args.ensemble_e1, "n1": args.ensemble_n1}
    folders = {"e1": args.records_e1, "n1": args.records_n1}
    try:
        loaded = {
            set_id: load_set(
                set_id,
                load_ensemble(ensembles[set_id]),
                folders[set_id],
                label=str(folders[set_id]),
            )
            for set_id in V5.SETS
        }
        committed_at = None
        if any(item["present"] for item in loaded.values()):
            committed_at = V5.amendment_commit_time(args.repo)
        text = render(loaded, protocol_committed_at=committed_at)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    except Exception as exc:
        print(f"!! {type(exc).__name__}: {exc}")
        return 2
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
