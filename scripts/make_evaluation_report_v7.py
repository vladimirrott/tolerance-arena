# SPDX-License-Identifier: EUPL-1.2
"""Generate ``docs/analyst-evaluation-v7.md`` from the records of the v7 campaign.

The campaign asks whether one model call plus a deterministic Nelder-Mead search reaches the hit
rate of the full analyst loop. Arm H runs the code of the tag ``eval-v7``: one model request with
the prompt, model, tools and first message of arm U of rung v6, then 24 poses in all through the
same gateway. The generator is offline and deterministic: it reads the records of arm H and the two
ensemble files, reuses the tally, the Wilson and Newcombe intervals and the sentences of
``scripts/analyst_eval_v7.py`` and the baselines of ``scripts/eval_baselines.py``, and writes the
same bytes for the same input. It imports no CAD kernel, opens no socket and calls no model. It
refuses a record of a dry run.

    .venv/bin/python scripts/make_evaluation_report_v7.py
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
ROOT = SCRIPTS.parent


def _sibling(name: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


V7 = _sibling("analyst_eval_v7")
EV = V7.EV
REP = _sibling("analyst_eval_v7_replicate")
GEN = _sibling("make_eval_ensemble")
# The text helpers and the baselines are those of the reports of rungs v5 and v6.
_V6_REPORT = _sibling("make_evaluation_report_v6")
_wilson_text = _V6_REPORT._wilson_text
_not_scored_line = _V6_REPORT._not_scored_line
_commit_part = _V6_REPORT._commit_part
_run_dates = _V6_REPORT._run_dates
eval_baselines = _V6_REPORT.eval_baselines
baselines_for = _V6_REPORT.baselines_for
baseline_lines = _V6_REPORT.baseline_lines

DEFAULT_OUT = Path("docs/analyst-evaluation-v7.md")
DEFAULT_RECORDS_ROOT = Path("assets/evaluation/v7")
MISSING_SHOWN = 5
ARM_TITLE = "one model call, then Nelder-Mead"
STRATUM_TITLES = {
    "needle": "needle boxes (N1)",
    "near_miss": "near-miss boxes (N1)",
    "e1_positive": "E1 positive boxes",
}
LIMITS = (
    "The model reads a prompt that describes three evaluation calls and a first message that "
    "declares 4 model requests, and it gets one. The experiment measures the first call under "
    "that mismatch.",
    "The comparison with arm U and arm K of rung v6 sets two campaigns against each other. The v6 "
    "control sat below the v5 run on the same boxes by 0.085, so drift between campaigns is "
    "real, and the Newcombe interval ignores it.",
    "The optimiser settings are fixed and untuned on the live boxes. A different step or a "
    "different start rule could score differently.",
    V7.POWER_LIMIT,
    "The Wilson and Newcombe intervals treat the runs on one box as independent, and they are not.",
    "One model, one fixture, one oracle, one effort and 20 needle boxes.",
    "The report makes no safety, certification or collision-free statement, and no claim about "
    "how the model reasons.",
)


def _rounded(value: float) -> float:
    """Three decimals, with no negative zero, so a tiny negative number prints as 0.000."""
    return round(value, 3) + 0.0


def _counts_line(counts: Mapping[str, int]) -> str:
    return ", ".join(f"{key}={value}" for key, value in counts.items()) or "none"


def arm_block(stratum: str, records: Sequence[Mapping[str, Any]], *, planned: int) -> str:
    """The tally block of arm H on one stratum, the same text the runner appends to its log.

    A positive stratum prints hits, the boxes with a hit and where the first violated pose lay. A
    near-miss stratum prints false alarms. Both print the search outcomes, the not-scored runs by
    cause, the runs that ended in another status, the requests, the tokens, the mean number of
    poses measured and the estimated cost.
    """
    label = V7.label_of(stratum)
    tallied = V7.tally_stratum(records, stratum)
    cost = sum(V7.run_cost_usd(record) for record in records)
    poses = V7.mean_poses_measured(records)
    poses_text = "None" if poses is None else f"{poses:.2f}"
    lines = [
        f"arm H ({ARM_TITLE}) on the {stratum} boxes: planned_runs={planned} records={len(records)}"
    ]
    if label == "positive":
        low, high = V7.wilson_interval(tallied["k"], tallied["n"])
        sources = V7.hit_sources(records)
        median = tallied["median_evaluations_to_first_violation"]
        lines += [
            f"hits: {tallied['k']} of {tallied['n']} scored runs measured a violated pose "
            f"({_wilson_text(low, high)})",
            f"boxes: {tallied['boxes_hit']} of {tallied['boxes_scored']} scored boxes had at "
            "least one hit",
            f"first violated pose: model call={sources['model']}, "
            f"optimiser={sources['optimiser']}, "
            f"unattributed={sources['unattributed']}",
            f"optimiser: {_counts_line(V7.optimiser_statuses(records))}",
            _not_scored_line(tallied),
            f"other statuses: {_counts_line(V7.other_statuses(records))}",
            f"secondary: median evaluations to first violation={median}; "
            f"mean poses measured={poses_text}; requests={tallied['requests']}; "
            f"tokens={tallied['tokens']}",
        ]
    else:
        low, high = V7.wilson_interval(tallied["false_alarms"], tallied["n"])
        lines += [
            f"false alarms: {tallied['false_alarms']} of {tallied['n']} scored runs "
            f"(measured violated pose={tallied['measured_violations']}) "
            f"({_wilson_text(low, high)})",
            f"optimiser: {_counts_line(V7.optimiser_statuses(records))}",
            _not_scored_line(tallied),
            f"other statuses: {_counts_line(V7.other_statuses(records))}",
            f"secondary: mean poses measured={poses_text}; requests={tallied['requests']}; "
            f"tokens={tallied['tokens']}",
        ]
    lines.append(f"cost: about {cost:.2f} USD at the registered prices")
    return "\n".join(lines)


# --- loading the records ------------------------------------------------------------------------


def _check_record(
    name: str, run: Mapping[str, Any], record: Mapping[str, Any], campaign: Any
) -> None:
    cell = record.get("evaluation_cell")
    expected = {
        "rung": V7.ARM_TAG,
        "arm": V7.ARM,
        "set": run["set"],
        "box_id": run["box_id"],
        "run": run["run"],
        "effort": V7.V7_EFFORT,
        "ablation": V7.ABLATION,
    }
    if not isinstance(cell, Mapping) or any(cell.get(k) != v for k, v in expected.items()):
        raise ValueError(f"{name} names another run in its evaluation_cell")
    mixed = REP.campaign_problem(record, campaign)
    if mixed is not None:
        raise ValueError(f"{name}: {mixed}")
    if record.get("dry_run") is True:
        raise ValueError(f"{name} is the record of a dry run: the report refuses it")
    searched = record.get("parameter_box")
    if searched is not None:
        low_a, high_a, low_o, high_o = run["box"]
        wanted = {"angle_deg": [low_a, high_a], "offset_mm": [low_o, high_o]}
        if searched != wanted:
            raise ValueError(f"{name} searched {searched}, the ensemble says {wanted}")
    problems = V7.view_problems(record)
    if problems:
        raise ValueError(f"{name} contradicts arm H: {'; '.join(problems)}")


def load_h(
    ensembles: Mapping[str, Mapping[str, Any]],
    folder: Path,
    *,
    label: str,
    campaign: Any = None,
) -> dict[str, Any]:
    """The plan and every stored record of arm H, each checked against the plan.

    A missing folder holds no record. A file that is not a planned run, a record that names another
    run or searched another box, a record of a dry run, a record whose view contradicts the design
    and a stale raw file are refused, because each would score a run against the wrong truth or hide
    a run that may have spent quota. ``label`` is how the report names the folder. ``campaign`` is
    the campaign whose folder it is (``REP.campaign(name)``): v7 when absent. A record of the other
    campaign is refused, because the two campaigns are never pooled.
    """
    campaign = campaign if campaign is not None else REP.campaign(REP.CAMPAIGN_V7)
    plan = V7.h_plan(ensembles)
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
                raise ValueError(f"{path.name} is not a planned v7 run")
            record = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(record, dict):
                raise ValueError(f"{path.name} is not a JSON object")
            _check_record(path.name, run, record, campaign)
            found[run["name"]] = record
    return {
        "ensembles": ensembles,
        "plan": plan,
        "label": label,
        "records": {run["name"]: found[run["name"]] for run in plan if run["name"] in found},
        "present": set(found),
        "missing": [run["name"] for run in plan if run["name"] not in found],
    }


def stratum_records(loaded: Mapping[str, Any], stratum: str) -> list[dict[str, Any]]:
    """The stored records on one stratum, in plan order."""
    return [
        loaded["records"][run["name"]]
        for run in loaded["plan"]
        if run["stratum"] == stratum and run["name"] in loaded["records"]
    ]


def _planned(loaded: Mapping[str, Any], stratum: str) -> int:
    return sum(1 for run in loaded["plan"] if run["stratum"] == stratum)


# --- the report ---------------------------------------------------------------------------------


def _reference_lines(stratum: str) -> list[str]:
    lines = []
    for name, k, n in V7.REFERENCES.get(stratum, ()):
        low, high = V7.wilson_interval(k, n)
        lines.append(f"{name}: {k} of {n} scored runs ({_wilson_text(low, high)}), not rerun")
    if stratum in V7.SEQUENTIAL:
        k, n = V7.SEQUENTIAL[stratum]
        low, high = V7.wilson_interval(k, n)
        lines.append(
            f"sequential Bayesian optimiser: {k} of {n} attempts ({_wilson_text(low, high)}), "
            "24 poses each"
        )
    return lines


def _positive_section(
    stratum: str, loaded: Mapping[str, Any], pooled: Mapping[str, Any], tallied: Mapping[str, Any]
) -> list[str]:
    block = arm_block(stratum, stratum_records(loaded, stratum), planned=_planned(loaded, stratum))
    sentences = [
        V7.outcome_sentence_v7(stratum, name, tallied["k"], tallied["n"], k_ref, n_ref)
        for name, k_ref, n_ref in V7.REFERENCES[stratum]
    ]
    sentences += [
        V7.baseline_sentence_v7(stratum, tallied["k"], tallied["n"]),
        V7.one_pass_sentence_v7(stratum, tallied["k"], tallied["n"], pooled["best"]),
    ]
    return [
        f"### {STRATUM_TITLES[stratum]}",
        "",
        "```text",
        block,
        "",
        "\n".join(baseline_lines(STRATUM_TITLES[stratum], pooled)),
        "",
        "\n".join(_reference_lines(stratum)),
        "```",
        "",
        *(line for sentence in sentences for line in (sentence, "")),
    ]


def render(
    loaded: Mapping[str, Any],
    *,
    baselines: Mapping[str, Mapping[str, Any]] | None = None,
    protocol_committed_at: Any = None,
) -> str:
    """The whole report, ending with one newline. It is deterministic for fixed records.

    ``baselines`` maps each set to the result of ``eval_baselines.evaluate_ensemble`` for its
    ensemble and is computed when absent. With ``protocol_committed_at`` set, a record that started
    before it is refused.
    """
    ensembles = loaded["ensembles"]
    if baselines is None:
        baselines = {set_id: baselines_for(ensembles[set_id]) for set_id in V7.SETS}
    tallies = {
        stratum: V7.tally_stratum(
            stratum_records(loaded, stratum),
            stratum,
            protocol_committed_at=protocol_committed_at,
        )
        for stratum in V7.STRATA
    }
    records = list(loaded["records"].values())
    planned = len(loaded["plan"])
    present = len(loaded["present"])
    requests = sum(t["requests"] for t in tallies.values())
    tokens = sum(t["tokens"] for t in tallies.values())
    shas: list[str] = []
    for record in records:
        sha = record.get("rung_sha")
        if isinstance(sha, str) and sha not in shas:
            shas.append(sha)
    amendment = (
        "- `docs/analyst-evaluation-protocol.md` registers this campaign in the amendment "
        f'"{V7.V7_AMENDMENT_HEADING}".'
    )
    if protocol_committed_at is not None:
        amendment += (
            f" The first commit of the amendment is {protocol_committed_at.isoformat()}, and "
            "every record started after it."
        )
    cost = sum(V7.run_cost_usd(record) for record in records)
    budget = eval_baselines().EVALUATION_BUDGET
    lines = [
        "# Analyst evaluation, rung v7",
        "",
        "Rung v7 asks whether one model call plus a deterministic search reaches the hit rate of "
        "the "
        "full analyst loop. Arm H sends the model the prompt, tools and first message of arm U of "
        "rung v6 and lets it make one call of up to 8 poses. A bounded Nelder-Mead search then "
        f"spends the rest of {V7.POSES_PER_RUN} poses through the same gateway, worker and store. "
        "The model reads no result and writes no verdict. The kernel measures and stores every "
        "pose, and a hit is scored from the stored measurements. Arm H gets "
        f"{V7.MAX_REQUESTS_PER_RUN} model request and {V7.POSES_PER_RUN} poses per run, and the "
        f"baselines below get {budget}. The file is generated by "
        "`scripts/make_evaluation_report_v7.py` from the stored records. Do not edit it by hand.",
        "",
        "## Registration",
        "",
        amendment,
        f"- Arm H runs the code of the tag `{V7.ARM_TAG}`, child of `{V7.BASE_TAG}`, "
        f"{_commit_part(shas)}.",
        *(
            ["- The records name more than one commit: the runs did not all run the same code."]
            if len(shas) > 1
            else []
        ),
        f"- Model `{EV.MODEL_ID}`, temperature {EV.TEMPERATURE}, effort {V7.V7_EFFORT}, "
        f"{V7.RUNS_PER_BOX['needle']} runs per needle box, {V7.RUNS_PER_BOX['near_miss']} per "
        f"near-miss box and {V7.RUNS_PER_BOX['e1_positive']} per E1 positive box, "
        f"{planned} planned "
        "runs in all.",
        *(
            f"- Boxes of set {set_id.upper()}: `{V7.SET_FILES[set_id]}` "
            f"(SHA-256 `{V7.SET_FILE_SHA256[set_id]}`), seed {ensembles[set_id].get('seed')}."
            for set_id in V7.SETS
        ),
        f"- Optimiser settings hash `{V7.CONFIG_SHA256}`, stored in every record.",
        f"- Outcome margin: arm H may hit {V7.MARGIN * 100:.0f} percentage points less often than "
        "the reference. The sentences below are written by code from the counts, under the rules "
        "of the amendment (`outcome_sentence_v7`, `baseline_sentence_v7` and "
        "`false_alarm_sentence_v7` in `scripts/analyst_eval_v7.py`).",
        f"- Spend limit: {V7.TOTAL_LIMIT_USD:.2f} USD for all workers together, at the registered "
        "prices.",
        f"- Runs started: {_run_dates(records)}.",
        "",
        "## Records",
        "",
        f"{present} of {planned} planned runs have a record in `{loaded['label']}`.",
        "",
    ]
    if present == 0:
        lines += [
            "No v7 record exists yet. The sections below show the planned runs, the registered "
            "references and the baselines on the same boxes, and every sentence reads as not "
            "evaluated.",
            "",
        ]
    for stratum in V7.STRATA:
        have = len(stratum_records(loaded, stratum))
        lines.append(
            f"- {STRATUM_TITLES[stratum]}: {have} of {_planned(loaded, stratum)} planned runs have "
            "a record."
        )
    if loaded["present"] and loaded["missing"]:
        shown = ", ".join(loaded["missing"][:MISSING_SHOWN])
        more = len(loaded["missing"]) - MISSING_SHOWN
        lines.append(
            f"  Runs without a record: {shown}" + (f" and {more} more." if more > 0 else ".")
        )
    lines += [
        "",
        f"The v7 records hold {requests} model requests and {tokens} tokens, which cost about "
        f"{cost:.2f} USD at the registered prices ({EV.INPUT_USD_PER_TOKEN * 1e6:.2f} USD per "
        f"million input tokens, {EV.OUTPUT_USD_PER_TOKEN * 1e6:.2f} USD per million output "
        f"tokens, {EV.FALLBACK_USD_PER_REQUEST} USD per request when a record has no usage).",
        "",
        "## Results",
        "",
        *_positive_section("needle", loaded, baselines["n1"]["positives"], tallies["needle"]),
        "### near-miss boxes (N1)",
        "",
        "```text",
        arm_block(
            "near_miss",
            stratum_records(loaded, "near_miss"),
            planned=_planned(loaded, "near_miss"),
        ),
        "",
        "\n".join(baseline_lines("near-miss boxes (N1)", baselines["n1"]["negatives"])),
        "(the oracle labels these boxes negative, so a baseline hit would show a disagreement)",
        "```",
        "",
        V7.false_alarm_sentence_v7(tallies["near_miss"]["false_alarms"], tallies["near_miss"]["n"]),
        "",
        *_positive_section(
            "e1_positive", loaded, baselines["e1"]["positives"], tallies["e1_positive"]
        ),
        "## Limits",
        "",
        *(f"- {limit}" for limit in LIMITS),
        "",
        "## Reproduce",
        "",
        "The report is generated offline:",
        "",
        "```sh",
        ".venv/bin/python scripts/make_evaluation_report_v7.py --repo .",
        ".venv/bin/python -m pytest tests/test_evaluation_report_v7.py -q",
        "```",
        "",
        "The records come from the authorized live runs of `scripts/run_analyst_matrix_v7.py`, "
        "several worker processes writing to one folder. The generator and its tests spend no "
        "provider quota.",
    ]
    return "\n".join(lines) + "\n"


def load_ensembles(paths: Mapping[str, Path]) -> dict[str, dict[str, Any]]:
    """Read both ensembles through the generator, which checks every box against the oracle.

    The boxes must be the registered ones: a file whose content digest differs is refused.
    """
    ensembles = {set_id: dict(GEN.load(paths[set_id])) for set_id in V7.SETS}
    V7.check_ensembles(ensembles)
    return ensembles


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--n1", type=Path, default=ROOT / V7.SET_FILES["n1"])
    parser.add_argument("--e1", type=Path, default=ROOT / V7.SET_FILES["e1"])
    parser.add_argument(
        "--records-root",
        type=Path,
        default=DEFAULT_RECORDS_ROOT,
        help="folder that holds the folder h of arm H",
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
        ensembles = load_ensembles({"n1": args.n1, "e1": args.e1})
        folder = args.records_root / V7.LIVE_FOLDER
        loaded = load_h(ensembles, folder, label=str(folder))
        committed_at = V7.amendment_commit_time(args.repo) if loaded["present"] else None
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
