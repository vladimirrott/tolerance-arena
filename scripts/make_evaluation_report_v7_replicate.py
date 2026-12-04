# SPDX-License-Identifier: EUPL-1.2
"""Generate ``docs/analyst-evaluation-v7-replicate.md`` from the records of both v7 campaigns.

The replicate repeats the 400 runs of rung v7 under the identical design (the registration is
"Amendment 2026-12-04: rung v7, replicate campaign" in ``docs/analyst-evaluation-protocol.md``). The
page prints the v7 campaign and the replicate side by side with the difference of their rates and
its Newcombe interval, and code chooses every sentence from the counts. The two campaigns are never
pooled: no count, rate or interval of the page adds a v7 record to a replicate record. The generator
is offline and deterministic. It reads the records of the folders ``h`` and ``h-rep``, reuses the
loader, the tally block and the sentences of ``scripts/make_evaluation_report_v7.py`` and
``scripts/analyst_eval_v7.py``, imports no CAD kernel, opens no socket and calls no model. It
refuses a record of a dry run and a record of the other campaign.

    .venv/bin/python scripts/make_evaluation_report_v7_replicate.py
"""

from __future__ import annotations

import argparse
import importlib.util
import sys
from collections.abc import Mapping, Sequence
from datetime import datetime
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


REPORT = _sibling("make_evaluation_report_v7")
V7 = REPORT.V7
REP = REPORT.REP
EV = V7.EV
load_ensembles = REPORT.load_ensembles

DEFAULT_OUT = Path("docs/analyst-evaluation-v7-replicate.md")
DEFAULT_RECORDS_ROOT = Path("assets/evaluation/v7")
MISSING_SHOWN = REPORT.MISSING_SHOWN
STRATUM_TITLES = REPORT.STRATUM_TITLES
# The line above each pair of counts: the rate that the block compares.
RATE_TITLES = {
    "needle": "needle hit rate, hits over scored runs",
    "near_miss": "near-miss false alarm rate, false alarms over scored runs",
    "e1_positive": "E1 hit rate, hits over scored runs",
}
COMPARISON_PREFIX = "Replicate campaign: "
SIDES = ("v7", "replicate")
LIMITS = (
    "The replicate is registered after the v7 results are known. The margin and the sentences come "
    "from the v7 amendment, and the replicate sets no new threshold except the two-sided reading.",
    "The replicate repeats the model sampling and the provider on the same 60 box entries. It "
    "measures drift between two campaigns of one design, and it says nothing about other boxes, "
    "other models or another fixture.",
    "One replicate gives one more draw. It cannot separate the sampling of the model from the "
    "variance of the provider and the day.",
    *REPORT.LIMITS,
)


def _rounded(value: float) -> float:
    """Three decimals, with no negative zero, so a tiny negative number prints as 0.000."""
    return round(value, 3) + 0.0


# --- loading the records ------------------------------------------------------------------------


def load_both(
    ensembles: Mapping[str, Mapping[str, Any]], records_root: Path
) -> tuple[dict[str, Any], dict[str, Any]]:
    """The v7 campaign (folder ``h``) and the replicate (folder ``h-rep``), each loaded and checked.

    A record of the replicate in the v7 folder and a record of v7 in the replicate folder are
    refused, and so are a record of a dry run, a stale raw file and every other fault that the v7
    loader refuses. A missing folder holds no record.
    """
    roots = Path(records_root)
    sides = []
    for name in SIDES:
        chosen = REP.campaign(name)
        folder = roots / chosen.live_folder
        sides.append(REPORT.load_h(ensembles, folder, label=str(folder), campaign=chosen))
    return sides[0], sides[1]


# --- the report ---------------------------------------------------------------------------------


def _scored_text(k: int, n: int) -> str:
    low, high = V7.wilson_interval(k, n)
    rate = f"rate {k / n:.3f}" if n else "no rate"
    return f"{k} of {n} scored runs, {rate} (Wilson 95% [{low:.3f}, {high:.3f}])"


def _difference_line(k_v7: int, n_v7: int, k_rep: int, n_rep: int) -> str:
    if n_v7 == 0 or n_rep == 0:
        return "difference replicate minus v7: not evaluated, a side has no scored run"
    difference, lower, upper = V7.newcombe_difference(k_v7, n_v7, k_rep, n_rep)
    return (
        f"difference replicate minus v7: {_rounded(difference):+.3f} "
        f"(Newcombe 95% [{_rounded(lower):.3f}, {_rounded(upper):.3f}])"
    )


def _comparison_sentences(stratum: str, k: int, n: int) -> list[str]:
    """The sentences of the v7 report for the replicate counts, each with the replicate prefix."""
    if stratum == "near_miss":
        return [COMPARISON_PREFIX + V7.false_alarm_sentence_v7(k, n)]
    sentences = [
        V7.outcome_sentence_v7(stratum, name, k, n, k_ref, n_ref)
        for name, k_ref, n_ref in V7.REFERENCES[stratum]
    ]
    sentences += [
        V7.baseline_sentence_v7(stratum, k, n),
        V7.one_pass_sentence_v7(stratum, k, n, V7.BEST_ONE_PASS[stratum]),
    ]
    return [COMPARISON_PREFIX + sentence for sentence in sentences]


def _stratum_section(
    stratum: str,
    loaded: tuple[Mapping[str, Any], Mapping[str, Any]],
    tallies: Mapping[str, Mapping[str, Any]],
) -> list[str]:
    v7_loaded, rep_loaded = loaded
    k_v7, n_v7 = REP.reading_counts(stratum, tallies["v7"])
    k_rep, n_rep = REP.reading_counts(stratum, tallies["replicate"])
    kind = "Headline reading." if REP.is_headline(stratum) else "Secondary reading."
    sentence = REP.replication_sentence(stratum, k_rep, n_rep, k_v7, n_v7)
    blocks = []
    for label, side in (("v7 campaign", v7_loaded), ("replicate campaign", rep_loaded)):
        block = REPORT.arm_block(
            stratum,
            REPORT.stratum_records(side, stratum),
            planned=REPORT._planned(side, stratum),
        )
        blocks += [label, block, ""]
    return [
        f"### {STRATUM_TITLES[stratum]}",
        "",
        "```text",
        RATE_TITLES[stratum],
        f"v7 campaign: {_scored_text(k_v7, n_v7)}",
        f"replicate campaign: {_scored_text(k_rep, n_rep)}",
        _difference_line(k_v7, n_v7, k_rep, n_rep),
        "```",
        "",
        f"{kind} {sentence}",
        "",
        "```text",
        *blocks[:-1],
        "```",
        "",
        *(line for text in _comparison_sentences(stratum, k_rep, n_rep) for line in (text, "")),
    ]


def _edge_limit(tallies: Mapping[str, Mapping[str, Any]]) -> list[str]:
    """The limit that names the lowest replicate rate the margin admits, from the v7 count."""
    k, n = REP.reading_counts("needle", tallies["v7"]["needle"])
    if n == 0:
        return []
    edge = k / n - REP.MARGIN
    text = (
        f"The margin of {REP.MARGIN:.2f} around the v7 needle rate {k / n:.3f} admits a replicate "
        f"rate down to {edge:.3f}."
    )
    for name, k_ref, n_ref in V7.REFERENCES["needle"]:
        if name.startswith("arm K") and edge < k_ref / n_ref:
            text += (
                f" A replicate at that edge is below {name} ({k_ref} of {n_ref}, "
                f"{k_ref / n_ref:.3f}), and the page prints that comparison for the replicate. "
                '"Replicated" does not say that the comparisons of the v7 page with that arm and '
                "with the sequential Bayesian optimiser hold in the replicate."
            )
    return [text]


def _records_line(side: str, loaded: Mapping[str, Any]) -> str:
    return (
        f"{len(loaded['present'])} of {len(loaded['plan'])} planned runs have a record in "
        f"`{loaded['label']}` ({side} campaign)."
    )


def render(
    v7_loaded: Mapping[str, Any],
    rep_loaded: Mapping[str, Any],
    *,
    v7_committed_at: datetime | None = None,
    rep_committed_at: datetime | None = None,
) -> str:
    """The whole report, ending with one newline. It is deterministic for fixed records.

    With ``v7_committed_at`` or ``rep_committed_at`` set, a record of that campaign that started
    before it is refused.
    """
    ensembles = rep_loaded["ensembles"]
    loaded = (v7_loaded, rep_loaded)
    tallies = {
        "v7": {
            stratum: V7.tally_stratum(
                REPORT.stratum_records(v7_loaded, stratum),
                stratum,
                protocol_committed_at=v7_committed_at,
            )
            for stratum in V7.STRATA
        },
        "replicate": {
            stratum: V7.tally_stratum(
                REPORT.stratum_records(rep_loaded, stratum),
                stratum,
                protocol_committed_at=rep_committed_at,
            )
            for stratum in V7.STRATA
        },
    }
    v7_records = list(v7_loaded["records"].values())
    rep_records = list(rep_loaded["records"].values())
    planned = len(rep_loaded["plan"])
    shas: list[str] = []
    for record in [*v7_records, *rep_records]:
        sha = record.get("rung_sha")
        if isinstance(sha, str) and sha not in shas:
            shas.append(sha)
    registration = [
        "- `docs/analyst-evaluation-protocol.md` registers the replicate in the amendment "
        f'"{REP.REPLICATE_AMENDMENT_HEADING}".'
        + (
            f" The first commit of the amendment is {rep_committed_at.isoformat()}, and every "
            "replicate record started after it."
            if rep_committed_at is not None
            else ""
        ),
        f'- The v7 campaign is registered in the amendment "{V7.V7_AMENDMENT_HEADING}".'
        + (
            f" The first commit of that amendment is {v7_committed_at.isoformat()}, and every "
            "record started after it."
            if v7_committed_at is not None
            else ""
        ),
        f"- Both campaigns run the code of the tag `{V7.ARM_TAG}`, child of `{V7.BASE_TAG}`, "
        f"{REPORT._commit_part(shas)}.",
        *(
            ["- The records name more than one commit: the runs did not all run the same code."]
            if len(shas) > 1
            else []
        ),
        f"- Model `{EV.MODEL_ID}`, temperature {EV.TEMPERATURE}, effort {V7.V7_EFFORT}, "
        f"{V7.RUNS_PER_BOX['needle']} runs per needle box, {V7.RUNS_PER_BOX['near_miss']} per "
        f"near-miss box and {V7.RUNS_PER_BOX['e1_positive']} per E1 positive box, {planned} "
        "planned runs in each campaign.",
        *(
            f"- Boxes of set {set_id.upper()}: `{V7.SET_FILES[set_id]}` "
            f"(SHA-256 `{V7.SET_FILE_SHA256[set_id]}`), seed {ensembles[set_id].get('seed')}."
            for set_id in V7.SETS
        ),
        f"- Optimiser settings hash `{V7.CONFIG_SHA256}`, stored in every record.",
        f"- The replicate is within the margin of the v7 campaign when the two rates differ by "
        f"less than {REP.MARGIN:.2f} ({REP.MARGIN * 100:.0f} percentage points), on either side. "
        "The sentences that state the reading are written by code from the counts, under the rules "
        "of the amendment (`replication_sentence` in `scripts/analyst_eval_v7_replicate.py`). The "
        "comparison sentences for the replicate are those of the v7 report.",
        f"- Spend limit: {REP.TOTAL_LIMIT_USD:.2f} USD for the replicate alone, at the registered "
        "prices.",
        f"- Runs started: v7 {REPORT._run_dates(v7_records)}, replicate "
        f"{REPORT._run_dates(rep_records)}.",
    ]
    lines = [
        "# Analyst evaluation, rung v7, replicate campaign",
        "",
        "The replicate repeats the 400 runs of rung v7 under the identical design: the same tag, "
        "prompt, optimiser settings, boxes, model, effort and run counts. Arm H makes one model "
        f"request and spends {V7.POSES_PER_RUN} poses per run. The two campaigns are not pooled. "
        "This page prints them side by side, and code chooses every sentence from the counts. The "
        "file is generated by `scripts/make_evaluation_report_v7_replicate.py` from the stored "
        "records of both campaigns. Do not edit it by hand.",
        "",
        "## Registration",
        "",
        *registration,
        "",
        "## Records",
        "",
        _records_line("v7", v7_loaded),
        _records_line("replicate", rep_loaded),
        "",
    ]
    if not rep_loaded["present"]:
        lines += [
            "No replicate record exists yet. The replicate rows below show no scored run, and "
            "every reading is not evaluated.",
            "",
        ]
    for stratum in V7.STRATA:
        lines.append(
            f"- {STRATUM_TITLES[stratum]}: v7 {len(REPORT.stratum_records(v7_loaded, stratum))} of "
            f"{REPORT._planned(v7_loaded, stratum)}, replicate "
            f"{len(REPORT.stratum_records(rep_loaded, stratum))} of "
            f"{REPORT._planned(rep_loaded, stratum)} planned runs."
        )
    if rep_loaded["present"] and rep_loaded["missing"]:
        shown = ", ".join(rep_loaded["missing"][:MISSING_SHOWN])
        more = len(rep_loaded["missing"]) - MISSING_SHOWN
        lines.append(
            f"  Replicate runs without a record: {shown}"
            + (f" and {more} more." if more > 0 else ".")
        )
    cost = {
        name: sum(V7.run_cost_usd(record) for record in records)
        for name, records in (("v7", v7_records), ("replicate", rep_records))
    }
    tokens_requests = {
        name: (
            sum(tallies[name][s]["requests"] for s in V7.STRATA),
            sum(tallies[name][s]["tokens"] for s in V7.STRATA),
        )
        for name in SIDES
    }
    lines += [""]
    for name in SIDES:
        requests, tokens = tokens_requests[name]
        lines += [
            f"The {name} records hold {requests} model requests and {tokens} tokens, which cost "
            f"about {cost[name]:.2f} USD at the registered prices ("
            f"{EV.INPUT_USD_PER_TOKEN * 1e6:.2f} USD per million input tokens, "
            f"{EV.OUTPUT_USD_PER_TOKEN * 1e6:.2f} USD per million output tokens, "
            f"{EV.FALLBACK_USD_PER_REQUEST} USD per request when a record has no usage).",
            "",
        ]
    lines += [
        "## Results",
        "",
        "Each block puts the v7 campaign and the replicate side by side. The difference is the "
        "rate of the replicate minus the rate of the v7 campaign, over the scored runs of each. "
        "The headline reading is the needle hit rate, and the other two are secondary. The "
        "comparison sentences after each reading are the sentences of the v7 report for the "
        "replicate counts alone.",
        "",
    ]
    for stratum in ("needle", "near_miss", "e1_positive"):
        lines += _stratum_section(
            stratum,
            loaded,
            {side: tallies[side][stratum] for side in SIDES},
        )
    lines += [
        "## Limits",
        "",
        *(f"- {limit}" for limit in LIMITS),
        *(f"- {limit}" for limit in _edge_limit(tallies)),
        "",
        "## Reproduce",
        "",
        "The report is generated offline:",
        "",
        "```sh",
        ".venv/bin/python scripts/make_evaluation_report_v7_replicate.py --repo .",
        ".venv/bin/python -m pytest tests/test_evaluation_report_v7_replicate.py -q",
        "```",
        "",
        "The replicate records come from the authorized live runs of "
        "`scripts/run_analyst_matrix_v7.py --campaign replicate`, several worker processes writing "
        "to one folder. The generator and its tests spend no provider quota.",
    ]
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--n1", type=Path, default=ROOT / V7.SET_FILES["n1"])
    parser.add_argument("--e1", type=Path, default=ROOT / V7.SET_FILES["e1"])
    parser.add_argument(
        "--records-root",
        type=Path,
        default=DEFAULT_RECORDS_ROOT,
        help="folder that holds the folders h (v7) and h-rep (replicate)",
    )
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument(
        "--repo",
        type=Path,
        default=ROOT,
        help="repository whose protocol holds the amendments, read when a record exists",
    )
    args = parser.parse_args(argv)
    try:
        ensembles = load_ensembles({"n1": args.n1, "e1": args.e1})
        v7_loaded, rep_loaded = load_both(ensembles, args.records_root)
        v7_committed_at = V7.amendment_commit_time(args.repo) if v7_loaded["present"] else None
        rep_committed_at = REP.amendment_commit_time(args.repo) if rep_loaded["present"] else None
        text = render(
            v7_loaded,
            rep_loaded,
            v7_committed_at=v7_committed_at,
            rep_committed_at=rep_committed_at,
        )
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    except Exception as exc:
        print(f"!! {type(exc).__name__}: {exc}")
        return 2
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
