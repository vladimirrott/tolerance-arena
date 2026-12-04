# SPDX-License-Identifier: EUPL-1.2
"""Generate ``docs/analyst-evaluation-v6.md`` from the records of the v6 campaign.

The campaign asks which part of the interaction produces the hits of arm U in rung v5. Three arms
run the same prompt, model, boxes and budget on the code of the tag ``eval-v6``: arm U is the
control, arm K returns no coverage block and arm O returns the result id and the status only. The
generator is offline and deterministic: it reads the records of each arm and the one ensemble file,
reuses the tally, the Wilson interval, the Newcombe interval and the sentences of
``scripts/analyst_eval_v6.py`` and the baselines of ``scripts/eval_baselines.py``, and writes the
same bytes for the same input. It imports no CAD kernel, opens no socket and calls no model.

    .venv/bin/python scripts/make_evaluation_report_v6.py
"""

from __future__ import annotations

import argparse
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


V6 = _sibling("analyst_eval_v6")
EV = V6.EV
GEN = _sibling("make_eval_ensemble")
# The baselines of the needle boxes are the ones of rung v5, so the v5 report supplies them.
_V5_REPORT = _sibling("make_evaluation_report_v5")
eval_baselines = _V5_REPORT.eval_baselines
baselines_for = _V5_REPORT.baselines_for
baseline_lines = _V5_REPORT.baseline_lines

DEFAULT_OUT = Path("docs/analyst-evaluation-v6.md")
DEFAULT_RECORDS_ROOT = Path("assets/evaluation/v6")
DEFAULT_ENSEMBLE = Path("assets/evaluation/v6/ensemble.json")
MISSING_SHOWN = 5
ROOT = Path(__file__).resolve().parents[1]
# How the report names an arm after its ablation, and what each arm removes.
ARM_TITLES = {
    "U": "none: the control",
    "K": "omit_coverage: no coverage block",
    "O": "withhold_results: result id and status only",
}
ARM_REMOVES = {
    "U": "removes nothing",
    "K": "removes the coverage block from each evaluation result",
    "O": "removes the gap, the verdict and the coverage from every result and keeps the "
    "result id and the status",
}
LIMITS = (
    V6.POWER_LIMIT,
    "The text that the model reads before its first call, the prompt and the tool declarations, "
    "is the same in all three arms and still describes the coverage block and the measured gap. "
    "In arm K and arm O the model reads a description that its results do not match, and each "
    "withheld result of arm O carries a notice that says so.",
    "The harness does not check a value that the model quotes in its summary. The count of "
    "summaries that quote a gap value is a text screen and can miss a quote.",
    "Each ablation removes one part of the interaction and does not show how the model uses it.",
    "The result holds for these 40 boxes, this model, this prompt and these budgets.",
)


def _wilson_text(low: float, high: float) -> str:
    return f"Wilson 95% [{low:.3f}, {high:.3f}]"


def _rounded(value: float) -> float:
    """Three decimals, with no negative zero, so a tiny negative number prints as 0.000."""
    return round(value, 3) + 0.0


def _not_scored_line(tallied: Mapping[str, Any]) -> str:
    counts = " ".join(f"{cause}={count}" for cause, count in tallied["not_scored"].items())
    return f"not scored: {counts}"


def _unsupported_line(arm: str, tallied: Mapping[str, Any]) -> str:
    entries = tallied["unsupported_claims"]
    if not entries:
        return "unsupported_claim runs: none"
    named = [
        f"{V6.v6_run_name(arm, entry['box_id'], entry['run'])} (error_code {entry['error_code']})"
        for entry in entries
    ]
    return "unsupported_claim runs: " + "; ".join(named)


def _check_arm(arm: str, records: Sequence[Mapping[str, Any]]) -> None:
    for record in records:
        cell = record.get("evaluation_cell")
        found = cell.get("arm") if isinstance(cell, Mapping) else None
        if found != arm:
            raise ValueError(
                f"a record of arm {found!r} cannot enter the block of arm {arm}: each arm "
                "has its own block"
            )


def arm_block(arm: str, stratum: str, records: Sequence[Mapping[str, Any]], *, planned: int) -> str:
    """The tally block of one arm on one stratum, the same text the runner appends to its log.

    A needle stratum prints hits and the boxes with a hit. A near-miss stratum prints false alarms
    with their two causes. Both print the not-scored runs by cause, the requests, the tokens and
    the mean number of poses measured, the model summaries that quote a gap value, the estimated
    cost and the blocked claims.
    """
    if arm not in V6.ARMS:
        raise ValueError(f"unknown arm {arm!r}: use one of {', '.join(V6.ARMS)}")
    label = V6.label_of(stratum)
    _check_arm(arm, records)
    tallied = V6.tally_stratum(records, stratum)
    cost = sum(V6.run_cost_usd(record) for record in records)
    poses = V6.mean_poses_measured(records)
    poses_text = "None" if poses is None else f"{poses:.2f}"
    quoted, written = V6.gap_quotes(records)
    lines = [
        f"arm {arm} ({ARM_TITLES[arm]}) on the {stratum} boxes: planned_runs={planned} "
        f"records={len(records)}"
    ]
    if label == "positive":
        low, high = V6.wilson_interval(tallied["k"], tallied["n"])
        median = tallied["median_evaluations_to_first_violation"]
        lines += [
            f"hits: {tallied['k']} of {tallied['n']} scored runs measured a violated pose "
            f"({_wilson_text(low, high)})",
            f"boxes: {tallied['boxes_hit']} of {tallied['boxes_scored']} scored boxes had at "
            "least one hit",
            _not_scored_line(tallied),
            f"secondary: median evaluations to first violation={median}; "
            f"mean poses measured={poses_text}; requests={tallied['requests']}; "
            f"tokens={tallied['tokens']}",
        ]
    else:
        low, high = V6.wilson_interval(tallied["false_alarms"], tallied["n"])
        lines += [
            f"false alarms: {tallied['false_alarms']} of {tallied['n']} scored runs "
            f"(measured violated pose={tallied['measured_violations']}, unbacked model "
            f"claim={tallied['unbacked_claims']}) ({_wilson_text(low, high)})",
            _not_scored_line(tallied),
            f"secondary: mean poses measured={poses_text}; requests={tallied['requests']}; "
            f"tokens={tallied['tokens']}",
            f"model-written FailureAnalysis={tallied['model_analyses']} of {tallied['n']}",
        ]
    lines += [
        f"summaries that quote a gap value (text screen): {quoted} of {written}",
        f"cost: about {cost:.2f} USD at the registered prices",
        _unsupported_line(arm, tallied),
    ]
    return "\n".join(lines)


# --- loading the records of an arm --------------------------------------------------------------


def _check_record(name: str, run: Mapping[str, Any], record: Mapping[str, Any]) -> None:
    arm = run["arm"]
    cell = record.get("evaluation_cell")
    expected = {
        "rung": V6.ARM_TAG,
        "arm": arm,
        "box_id": run["box_id"],
        "run": run["run"],
        "effort": V6.V6_EFFORT,
        "ablation": V6.ABLATION_OF_ARM[arm],
    }
    if not isinstance(cell, Mapping) or any(cell.get(k) != v for k, v in expected.items()):
        raise ValueError(f"{name} names another run in its evaluation_cell")
    searched = record.get("parameter_box")
    if searched is not None:
        low_a, high_a, low_o, high_o = run["box"]
        wanted = {"angle_deg": [low_a, high_a], "offset_mm": [low_o, high_o]}
        if searched != wanted:
            raise ValueError(f"{name} searched {searched}, the ensemble says {wanted}")
    problems = V6.view_problems(arm, record)
    if problems:
        raise ValueError(f"{name} contradicts arm {arm}: {'; '.join(problems)}")


def load_arm(arm: str, ensemble: Mapping[str, Any], folder: Path, *, label: str) -> dict[str, Any]:
    """The plan of one arm and every stored record, each checked against the plan.

    A missing folder holds no record. A file that is not a planned run, a record that names another
    run or searched another box, a record whose trace contradicts its arm and a stale raw file are
    refused, because each would score a run against the wrong truth or hide a run that may have
    spent quota. ``label`` is how the report names the folder.
    """
    plan = V6.v6_plan(ensemble, arm)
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
                raise ValueError(f"{path.name} is not a planned v6 run of arm {arm}")
            record = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(record, dict):
                raise ValueError(f"{path.name} is not a JSON object")
            _check_record(path.name, run, record)
            found[run["name"]] = record
    return {
        "arm": arm,
        "ensemble": ensemble,
        "plan": plan,
        "label": label,
        "records": {run["name"]: found[run["name"]] for run in plan if run["name"] in found},
        "present": set(found),
        "missing": [run["name"] for run in plan if run["name"] not in found],
    }


def stratum_records(loaded: Mapping[str, Any], stratum: str) -> list[dict[str, Any]]:
    """The stored records of one arm on one stratum, in plan order."""
    label = V6.label_of(stratum)
    return [
        loaded["records"][run["name"]]
        for run in loaded["plan"]
        if run["label"] == label and run["name"] in loaded["records"]
    ]


# --- the report ---------------------------------------------------------------------------------


def _difference_line(noun: str, arm: str, k_x: int, n_x: int, k_u: int, n_u: int) -> str:
    if n_x == 0 or n_u == 0:
        return f"difference {arm} minus U in {noun}: not evaluated, an arm has no scored run"
    difference, lower, upper = V6.newcombe_difference(k_u, n_u, k_x, n_x)
    return (
        f"difference {arm} minus U in {noun}: {_rounded(difference):+.3f} "
        f"(Newcombe 95% [{_rounded(lower):.3f}, {_rounded(upper):.3f}]; "
        f"arm {arm} {k_x} of {n_x}, arm U {k_u} of {n_u})"
    )


def _stratum_section(
    stratum: str,
    loaded: Mapping[str, Mapping[str, Any]],
    tallies: Mapping[str, Mapping[str, Any]],
    pooled: Mapping[str, Any],
) -> list[str]:
    """The heading and the text block of one stratum: the three blocks, the baselines, the rates."""
    positive = V6.label_of(stratum) == "positive"
    blocks = []
    for arm in V6.ARMS:
        planned = sum(1 for run in loaded[arm]["plan"] if run["label"] == V6.label_of(stratum))
        blocks.append(
            arm_block(arm, stratum, stratum_records(loaded[arm], stratum), planned=planned)
        )
    key = "k" if positive else "false_alarms"
    k_u, n_u = tallies["U"][key], tallies["U"]["n"]
    noun = "hit rate" if positive else "false alarm rate"
    return [
        f"### {stratum} boxes",
        "",
        "```text",
        "\n\n".join(blocks),
        "",
        "\n".join(baseline_lines(stratum, pooled)),
        *(
            []
            if positive
            else [
                "(the oracle labels these boxes negative, so a baseline hit would show a "
                "disagreement)"
            ]
        ),
        "",
        *(
            _difference_line(noun, arm, tallies[arm][key], tallies[arm]["n"], k_u, n_u)
            for arm in ("K", "O")
        ),
        "```",
    ]


def _commit_part(shas: Sequence[str]) -> str:
    if not shas:
        return "no record carries a commit yet"
    if len(shas) == 1:
        return f"commit `{shas[0]}`"
    named = ", ".join(f"`{sha}`" for sha in shas)
    return f"commits {named} (more than one commit: the arm changed during the campaign)"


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


def render(
    loaded: Mapping[str, Mapping[str, Any]],
    *,
    baselines: Mapping[str, Mapping[str, Any]] | None = None,
    protocol_committed_at: Any = None,
) -> str:
    """The whole report, ending with one newline. It is deterministic for fixed records.

    ``loaded`` maps each arm to the result of ``load_arm``. ``baselines`` is the result of
    ``eval_baselines.evaluate_ensemble`` for the ensemble and is computed when absent. With
    ``protocol_committed_at`` set, a record that started before it is refused.
    """
    absent = [arm for arm in V6.ARMS if arm not in loaded]
    if absent:
        raise ValueError(f"the report needs all three arms: {', '.join(absent)} is missing")
    ensemble = loaded["U"]["ensemble"]
    if baselines is None:
        baselines = baselines_for(ensemble)
    tallies = {
        stratum: {
            arm: V6.tally_stratum(
                stratum_records(loaded[arm], stratum),
                stratum,
                protocol_committed_at=protocol_committed_at,
            )
            for arm in V6.ARMS
        }
        for stratum, _ in V6.STRATA
    }
    needle, near = tallies["needle"], tallies["near_miss"]
    alarms = {arm: (near[arm]["false_alarms"], near[arm]["n"]) for arm in V6.ARMS}
    all_records = [record for arm in V6.ARMS for record in loaded[arm]["records"].values()]
    planned = sum(len(loaded[arm]["plan"]) for arm in V6.ARMS)
    present = sum(len(loaded[arm]["present"]) for arm in V6.ARMS)
    requests = sum(t["requests"] for tally in tallies.values() for t in tally.values())
    tokens = sum(t["tokens"] for tally in tallies.values() for t in tally.values())
    shas: dict[str, list[str]] = {arm: [] for arm in V6.ARMS}
    for arm in V6.ARMS:
        for record in loaded[arm]["records"].values():
            sha = record.get("rung_sha")
            if isinstance(sha, str) and sha not in shas[arm]:
                shas[arm].append(sha)
    amendment = (
        "- `docs/analyst-evaluation-protocol.md` registers this campaign in the amendment "
        f'"{V6.V6_AMENDMENT_HEADING}".'
    )
    if protocol_committed_at is not None:
        amendment += (
            f" The first commit of the amendment is {protocol_committed_at.isoformat()}, and "
            "every record started after it."
        )
    distinct = {sha for arm_shas in shas.values() for sha in arm_shas}
    budget = eval_baselines().EVALUATION_BUDGET
    cost = sum(V6.run_cost_usd(record) for record in all_records)
    lines = [
        "# Analyst evaluation, rung v6",
        "",
        "Rung v6 asks which part of the interaction produces the hits that arm U of rung v5 "
        "reached on the needle boxes. Three arms run the same prompt, model, boxes and budget. "
        "Arm U is the control. Arm K returns no coverage block with its evaluation results. Arm O "
        "returns the result id and the status only, with a fixed sentence that says the "
        "experiment withholds the gap, the verdict and the coverage. The kernel measures and "
        "stores every pose in every arm, and a hit is scored from the stored measurements. Every "
        f"arm gets {V6.MAX_REQUESTS_PER_RUN} model requests and {budget} poses per run. The file "
        "is generated by `scripts/make_evaluation_report_v6.py` from the stored records. Do not "
        "edit it by hand.",
        "",
        "## Registration",
        "",
        amendment,
        *(
            f"- Arm {arm}: ablation `{V6.ABLATION_OF_ARM[arm]}` ({ARM_REMOVES[arm]}), tag "
            f"`{V6.ARM_TAG}`, child of `{V6.BASE_TAG}`, {_commit_part(shas[arm])}."
            for arm in V6.ARMS
        ),
        *(
            [
                "- The records name more than one commit: the three arms did not all run the same "
                "code."
            ]
            if len(distinct) > 1
            else []
        ),
        f"- Model `{EV.MODEL_ID}`, temperature {EV.TEMPERATURE}, effort {V6.V6_EFFORT}, "
        f"{V6.V6_RUNS_PER_NEEDLE_BOX} runs per needle box and {V6.V6_RUNS_PER_NEAR_MISS_BOX} runs "
        f"per near_miss box per arm, {V6.V6_BOXES} boxes, {planned} planned runs in all.",
        f"- Boxes: `{DEFAULT_ENSEMBLE}`, a byte copy of the needle ensemble of rung v5 "
        f"(SHA-256 `{V6.ENSEMBLE_SHA256}`), seed {ensemble.get('seed')}, "
        f"{V6.V6_BOXES_PER_LABEL} needle and {V6.V6_BOXES_PER_LABEL} near_miss boxes.",
        f"- Outcome margin: arm K or arm O may hit {V6.MARGIN * 100:.0f} percentage points less "
        "often than arm U. The outcome and baseline sentences below are written by code from the "
        "counts, under the rules of the amendment (`outcome_sentence_v6` and `baseline_sentence` "
        "in `scripts/analyst_eval_v6.py`).",
        f"- Spend limits: {V6.PER_ARM_LIMIT_USD:.2f} USD per arm and {V6.TOTAL_LIMIT_USD:.2f} USD "
        "for the three arms, at the registered prices.",
        f"- Runs started: {_run_dates(all_records)}.",
        "",
        "## Records",
        "",
        f"{present} of {planned} planned runs have a record.",
        "",
    ]
    if present == 0:
        lines += [
            "No v6 record exists yet. The sections below show the planned runs and the baselines "
            "on the same boxes, and every sentence reads as not evaluated.",
            "",
        ]
    for arm in V6.ARMS:
        item = loaded[arm]
        lines.append(
            f"- Arm {arm}: {len(item['present'])} of {len(item['plan'])} planned runs have a "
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
        f"The v6 records hold {requests} model requests and {tokens} tokens, which cost about "
        f"{cost:.2f} USD at the registered prices ({EV.INPUT_USD_PER_TOKEN * 1e6:.2f} USD per "
        f"million input tokens, {EV.OUTPUT_USD_PER_TOKEN * 1e6:.2f} USD per million output "
        f"tokens, {EV.FALLBACK_USD_PER_REQUEST} USD per request when a record has no usage).",
        "",
        "## Results",
        "",
        *_stratum_section("needle", loaded, needle, baselines["positives"]),
        "",
        V6.outcome_sentence_v6(
            "K", needle["K"]["k"], needle["K"]["n"], needle["U"]["k"], needle["U"]["n"], alarms
        ),
        "",
        V6.outcome_sentence_v6(
            "O", needle["O"]["k"], needle["O"]["n"], needle["U"]["k"], needle["U"]["n"], alarms
        ),
        "",
        V6.baseline_sentence(
            "U", needle["U"]["k"], needle["U"]["n"], baselines["positives"]["best"], "needle"
        ),
        "",
        V6.baseline_sentence(
            "K", needle["K"]["k"], needle["K"]["n"], baselines["positives"]["best"], "needle"
        ),
        "",
        "Arm O (the model's prior alone) against the no-model baselines:",
        "",
        V6.baseline_sentence(
            "O", needle["O"]["k"], needle["O"]["n"], baselines["positives"]["best"], "needle"
        ),
        "",
        *_stratum_section("near_miss", loaded, near, baselines["negatives"]),
        "",
        V6.false_alarm_sentence(alarms),
        "",
        "## Limits",
        "",
        *(f"- {limit}" for limit in LIMITS),
        "",
        "## Reproduce",
        "",
        "The report is generated offline:",
        "",
        "```sh",
        ".venv/bin/python scripts/make_evaluation_report_v6.py --repo .",
        ".venv/bin/python -m pytest tests/test_evaluation_report_v6.py -q",
        "```",
        "",
        "The records come from the authorized live runs of `scripts/run_analyst_matrix_v6.py`, one "
        "arm per process. The generator and its tests spend no provider quota.",
    ]
    return "\n".join(lines) + "\n"


def load_ensemble(path: Path) -> dict[str, Any]:
    """Read the ensemble through the generator, which checks every box against the oracle.

    The boxes must be the registered ones: a file whose content digest differs is refused.
    """
    ensemble = dict(GEN.load(path))
    if V6.ensemble_digest(ensemble) != V6.ENSEMBLE_CONTENT_SHA256:
        raise ValueError(
            f"the boxes in {path} are not the registered ones: the amendment fixes the content "
            f"digest {V6.ENSEMBLE_CONTENT_SHA256}"
        )
    return ensemble


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--ensemble", type=Path, default=DEFAULT_ENSEMBLE)
    parser.add_argument(
        "--records-root",
        type=Path,
        default=DEFAULT_RECORDS_ROOT,
        help="folder that holds the arm folders u, k and o",
    )
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument(
        "--repo",
        type=Path,
        default=ROOT,
        help="repository whose protocol holds the amendment, read when any record exists",
    )
    args = parser.parse_args(argv)
    try:
        ensemble = load_ensemble(args.ensemble)
        loaded = {}
        for arm in V6.ARMS:
            folder = args.records_root / V6.FOLDER_OF_ARM[arm]
            loaded[arm] = load_arm(arm, ensemble, folder, label=str(folder))
        committed_at = None
        if any(item["present"] for item in loaded.values()):
            committed_at = V6.amendment_commit_time(args.repo)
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
