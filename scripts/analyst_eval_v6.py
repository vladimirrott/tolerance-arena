# SPDX-License-Identifier: EUPL-1.2
"""The pure, offline part of rung v6 of the analyst evaluation (experiments B and C).

The registration is "Amendment 2026-12-03: rung v6" in ``docs/analyst-evaluation-protocol.md``.
Three arms run on the 40 needle and near-miss boxes of rung v5, all on the code of the tag
``eval-v6``: arm U is the control, arm K returns no coverage block, and arm O returns the result id
and the status only. This module holds what the runner and the report share: the constants, the run
plan of one arm, the tally of one stratum, the check that a record shows what its arm should show,
the spend of the whole campaign and the sentences the registration allows. It imports no CAD kernel
and no model and makes no network call. The tally, the Wilson and Newcombe intervals, the cost
estimate and the registration lookup come from ``scripts/analyst_eval.py`` and
``scripts/analyst_eval_v5.py`` and are not copied here.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
from collections.abc import Mapping, Sequence
from datetime import datetime
from fractions import Fraction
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

V6_AMENDMENT_HEADING = "## Amendment 2026-12-03: rung v6"
# Arm U is the control, arm K omits the coverage block and arm O withholds the results. The three
# arms run the code of one tag, which is a child of the tag of rung v5, and differ by one argument.
ARMS = ("U", "K", "O")
ARM_TAG = "eval-v6"
BASE_TAG = "eval-v5"
ABLATION_OF_ARM = {"U": "none", "K": "omit_coverage", "O": "withhold_results"}
FOLDER_OF_ARM = {"U": "u", "K": "k", "O": "o"}
V6_EFFORT = "low"
V6_BOXES = 40
V6_BOXES_PER_LABEL = 20
# Runs of one arm on one box: the needle comparison is the question, so its boxes get more runs.
V6_RUNS_PER_NEEDLE_BOX = 10
V6_RUNS_PER_NEAR_MISS_BOX = 5
RUNS_PER_BOX_OF_STRATUM = {
    "needle": V6_RUNS_PER_NEEDLE_BOX,
    "near_miss": V6_RUNS_PER_NEAR_MISS_BOX,
}
V6_NEEDLE_RUNS_PER_ARM = V6_BOXES_PER_LABEL * V6_RUNS_PER_NEEDLE_BOX
V6_NEAR_MISS_RUNS_PER_ARM = V6_BOXES_PER_LABEL * V6_RUNS_PER_NEAR_MISS_BOX
V6_RUNS_PER_ARM = V6_NEEDLE_RUNS_PER_ARM + V6_NEAR_MISS_RUNS_PER_ARM
V6_RUNS_IN_ALL = V6_RUNS_PER_ARM * 3
# The 40 boxes are the needle ensemble of rung v5, copied byte for byte.
ENSEMBLE_SEED = 20261206
ENSEMBLE_SHA256 = "f6ad0b8d170bf971f0dff0d3f85cd1693625fbecffe3a7708b34d617a1b68215"
# The same boxes as parsed JSON in canonical form (sorted keys, no spaces). A runner or a report
# that reads another file, or the same file with a box moved, refuses to start.
ENSEMBLE_CONTENT_SHA256 = "142122c7f6fc90b1e4d4fc7623a30571d9a3f47c40536d06fb9717d84d2b98f3"
# Arm K or arm O may hit this much less often than arm U (a share, so 0.10 is 10 percentage points)
# before the outcome says that the removed part carries hits.
MARGIN = 0.10
# The analyst budget on main: a child that wrote no record may have made every request.
MAX_REQUESTS_PER_RUN = 4
# One arm may spend this much and the three arms together this much (USD, at the registered
# prices). A run costs about 0.015 to 0.02 USD, so an arm of 300 runs costs about 4.5 to 6 USD.
PER_ARM_LIMIT_USD = 7.0
TOTAL_LIMIT_USD = 15.0
# The stratum name and the oracle label of its boxes. A needle box is positive and a near-miss box
# is negative, so the label alone fixes the stratum.
STRATA = (("needle", "positive"), ("near_miss", "negative"))
# The outcome phrases of the registration, word for word. Arm K first, then arm O. The first phrase
# of each pair reads the drop, the second the absence of one.
COVERAGE_CARRIES = "the coverage block carries part of the result on these boxes"
COVERAGE_NOT_NEEDED = "the model does not need the coverage block on these boxes"
LOOP_ADDS_HITS = (
    "the model uses what the verifier returns: the observe-and-refine loop adds hits on these boxes"
)
PRIOR_ALONE = (
    "the model's prior alone reaches the hit rate of the full loop on these boxes: the loop adds "
    "no measured hits here"
)
INTERVAL_CAVEAT = "the interval does not exclude a larger drop"
PHRASES = {"K": (COVERAGE_CARRIES, COVERAGE_NOT_NEEDED), "O": (LOOP_ADDS_HITS, PRIOR_ALONE)}
POWER_LIMIT = (
    "Power limit: the hit comparison on the needle boxes uses the 200 needle runs of each arm, and "
    "200 runs per arm detect differences of roughly 12 percentage points or more near a hit rate "
    "of 0.8 (80% power, 5% two-sided level). The 10 runs on one box are correlated, so the real "
    "limit is higher: counted at the level of the 20 needle boxes of an arm, the same arithmetic "
    "gives roughly 40 points."
)
# The first words of the notice that the gateway puts in a withheld result. A test compares them
# with ``WITHHELD_NOTICE`` in ``tolerance_arena.agents.gateway``.
WITHHELD_MARKER = (
    "This experiment withholds the gap values, the verdicts and the coverage block from tool "
    "results"
)
# What a withheld tool result must never carry. Each is a JSON key of a measured value.
WITHHELD_KEYS = ('"gap_mm":', '"verdict":', '"coverage"', '"reason_codes":')


def v6_run_name(arm: str, box_id: str, run: int) -> str:
    """The stem of a v6 record file: arm, box and run index."""
    return f"v6-{arm}-{box_id}-run{run}"


def stratum_of(label: str) -> str:
    """The stratum a box of oracle ``label`` belongs to: ``needle`` or ``near_miss``."""
    for name, stratum_label in STRATA:
        if stratum_label == label:
            return name
    raise ValueError(f"box label {label!r} is neither positive nor negative")


def label_of(stratum: str) -> str:
    """The oracle label of the boxes of ``stratum``: ``needle`` is ``positive``."""
    for name, label in STRATA:
        if name == stratum:
            return label
    raise ValueError(f"unknown stratum {stratum!r}: use needle or near_miss")


def v6_plan(ensemble: Mapping[str, Any], arm: str) -> list[dict[str, Any]]:
    """The 300 planned runs of one arm in the registered order: each box, each run index in turn.

    A needle box has run indexes 1 to 10 and a near-miss box 1 to 5.

    The ensemble holds exactly 40 boxes, 20 of each label. When a box carries a ``kind``, it must
    name the stratum that its label gives, so a plain ensemble cannot run as a needle ensemble.
    """
    if arm not in ARMS:
        raise ValueError(f"unknown arm {arm!r}: use one of {', '.join(ARMS)}")
    entries = list(ensemble["boxes"])
    if len(entries) != V6_BOXES:
        raise ValueError(f"the registration fixes {V6_BOXES} boxes, found {len(entries)}")
    seen: set[str] = set()
    plan: list[dict[str, Any]] = []
    for entry in entries:
        box_id = entry["id"]
        if box_id in seen:
            raise ValueError(f"the ensemble repeats the box id {box_id!r}")
        seen.add(box_id)
        stratum = stratum_of(entry["label"])
        kind = entry.get("kind")
        if kind is not None and kind != stratum:
            raise ValueError(
                f"box {box_id} has kind {kind!r}, but a {entry['label']} box belongs to the "
                f"{stratum!r} stratum"
            )
        for run in range(1, RUNS_PER_BOX_OF_STRATUM[stratum] + 1):
            plan.append(
                {
                    "name": v6_run_name(arm, box_id, run),
                    "arm": arm,
                    "box_id": box_id,
                    "box": tuple(entry["box"]),
                    "label": entry["label"],
                    "stratum": stratum,
                    "run": run,
                }
            )
    for _, label in STRATA:
        count = sum(1 for entry in entries if entry["label"] == label)
        if count != V6_BOXES_PER_LABEL:
            raise ValueError(
                f"the registration fixes {V6_BOXES_PER_LABEL} {label} boxes, found {count}"
            )
    return plan


def ensemble_digest(ensemble: Mapping[str, Any]) -> str:
    """The SHA-256 of ``ensemble`` as canonical JSON, so the layout of the file never counts."""
    text = json.dumps(ensemble, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def tally_stratum(
    records: Sequence[Mapping[str, Any]],
    stratum: str,
    *,
    protocol_committed_at: datetime | None = None,
) -> dict[str, Any]:
    """Counts for the records of one arm on one stratum, from the stored measurements.

    It is the tally of rung v4: a hit on a needle box is a scored run with a measured violated pose,
    a false alarm on a near-miss box is a scored run with a measured violated pose or an unbacked
    model claim, and a not-scored run counts in neither. The stored measurement decides, so an arm
    that never saw a verdict is scored like the others. With ``protocol_committed_at`` set, a record
    that started before the amendment is refused.
    """
    label = label_of(stratum)
    return dict(EV.v4_tally(records, label, protocol_committed_at=protocol_committed_at))


def run_cost_usd(record: Mapping[str, Any]) -> float:
    """The estimated cost of one record, as the spend ledger charges it (the v5 rule)."""
    return float(V5.run_cost_usd(record))


def amendment_commit_time(repo: Path) -> datetime:
    """The committer time of the first commit that adds the v6 amendment heading to the protocol."""
    try:
        return EV.amendment_commit_time(repo, V6_AMENDMENT_HEADING)
    except ValueError as exc:
        raise ValueError(
            f"the v6 amendment {V6_AMENDMENT_HEADING!r} has no commit in "
            f"{EV.PROTOCOL_PATH}: commit it before any v6 run"
        ) from exc


wilson_interval = V5.wilson_interval
newcombe_difference = V5.newcombe_difference
baseline_sentence = V5.baseline_sentence


def campaign_spent_usd(parent: Path) -> float:
    """The estimated spend of every arm folder under ``parent``, read from their ledgers.

    An arm that has not started has no ledger and adds nothing. A damaged ledger raises ValueError,
    so a total that cannot be read never reads as a total below the limit.
    """
    total = 0.0
    for folder in FOLDER_OF_ARM.values():
        path = Path(parent) / folder / "ledger.jsonl"
        if path.is_file():
            total += float(EV.SpendLedger(path, limit_usd=TOTAL_LIMIT_USD).spent())
    return total


# --- what an arm showed the model ---------------------------------------------------------------


def _evaluation_texts(record: Mapping[str, Any]) -> list[str]:
    """The text of each successful evaluation or evidence result that the trace holds."""
    texts: list[str] = []
    trace = record.get("trace")
    for message in trace if isinstance(trace, list) else []:
        content = message.get("content") if isinstance(message, Mapping) else None
        for row in content if isinstance(content, list) else []:
            if not isinstance(row, Mapping) or row.get("kind") != "tool_result":
                continue
            text = row.get("text")
            if row.get("status") == "success" and isinstance(text, str):
                if text.startswith(('{"results":', '{"evidence":')):
                    texts.append(text)
    return texts


def view_problems(arm: str, record: Mapping[str, Any]) -> list[str]:
    """What the record shows that arm ``arm`` should not have shown, or failed to show.

    The record names the ablation its child ran, and the trace holds the tool results the model
    read. Arm U must have seen the coverage block and the gap. Arm K must have seen the gap and no
    coverage block. Arm O must have seen no gap, verdict, reason or coverage and must carry the
    notice of the experiment in every result. A runner-error record has no trace and names no
    ablation, and a trace that was not kept contradicts nothing.
    """
    if arm not in ARMS:
        raise ValueError(f"unknown arm {arm!r}: use one of {', '.join(ARMS)}")
    problems: list[str] = []
    expected = ABLATION_OF_ARM[arm]
    if record.get("status") != "runner_error" and record.get("ablation") != expected:
        problems.append(
            f"the record names ablation {record.get('ablation')!r}, but arm {arm} runs {expected!r}"
        )
    for text in _evaluation_texts(record):
        evaluation = text.startswith('{"results":')
        if arm == "U" and evaluation and '"coverage":' not in text:
            problems.append("arm U read an evaluation result without the coverage block")
        if arm in ("U", "K") and '"gap_mm":' not in text:
            problems.append(f"arm {arm} read a tool result without the gap")
        if arm == "K" and '"coverage"' in text:
            problems.append("arm K read a coverage block")
        if arm == "O":
            for key in WITHHELD_KEYS:
                if key in text:
                    problems.append(f"arm O read what the experiment withholds: {key}")
            if WITHHELD_MARKER not in text:
                problems.append("arm O read a tool result without the withheld notice")
    return problems


_GAP_WORD = re.compile(r"\b(?:gap|clearance|distance)\b", re.IGNORECASE)
_MM_VALUE = re.compile(r"(\d+(?:\.\d+)?)\s*mm\b", re.IGNORECASE)
_SENTENCES = re.compile(r"(?<=[.!?;])\s+")


def quotes_gap_value(summary: str) -> bool:
    """Whether a sentence of ``summary`` names a gap, a clearance or a distance and a value in mm.

    The requirement of 1.5 mm is declared in the first message, so it is not a quoted gap. It is a
    text screen and can miss a value worded in a way it does not match. Arm O never read a gap, so
    any value it quotes comes from the model and not from a result.
    """
    for sentence in _SENTENCES.split(summary):
        if _GAP_WORD.search(sentence) is None:
            continue
        if any(float(found.group(1)) != 1.5 for found in _MM_VALUE.finditer(sentence)):
            return True
    return False


def _scored(records: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    return [record for record in records if EV.v4_not_scored_cause(record) is None]


def mean_poses_measured(records: Sequence[Mapping[str, Any]]) -> float | None:
    """The mean number of poses the kernel measured and stored per scored run, or ``None``.

    The count comes from the stored measurements, which every arm keeps in full, so it compares
    the arms on how much each one searched.
    """
    counts = [len(EV._measured(record)) for record in _scored(records)]
    return sum(counts) / len(counts) if counts else None


def gap_quotes(records: Sequence[Mapping[str, Any]]) -> tuple[int, int]:
    """How many scored, model-written summaries quote a gap value, and how many there are.

    The screen is ``quotes_gap_value``. A harness-written summary is not the model's text and does
    not count.
    """
    written = [
        str(record["analysis"].get("summary", ""))
        for record in _scored(records)
        if record.get("analysis_source") == "model" and isinstance(record.get("analysis"), Mapping)
    ]
    return sum(1 for summary in written if quotes_gap_value(summary)), len(written)


# --- the sentences ------------------------------------------------------------------------------


def _proportion(k: int, n: int) -> None:
    if n < 0 or not 0 <= k <= n:
        raise ValueError(f"{k} successes in {n} trials is not a proportion")


def _rounded(value: float) -> float:
    """Three decimals, with no negative zero, so a tiny negative number prints as 0.000."""
    return round(value, 3) + 0.0


def false_alarm_sentence(false_alarms: Mapping[str, tuple[int, int]]) -> str:
    """The sentence about the near-miss false alarms of all three arms.

    ``false_alarms`` maps each arm to its false alarms and its scored near-miss runs. The sentence
    names every arm with a false alarm, and says that none occurred when none did. An arm with no
    scored near-miss run has nothing to count, so the sentence says that its false alarms are not
    evaluated and never reads it as free of them.
    """
    for arm in ARMS:
        if arm not in false_alarms:
            raise ValueError(f"the false alarm counts miss arm {arm}")
        _proportion(*false_alarms[arm])
    counts = ", ".join(f"{arm} {false_alarms[arm][0]} of {false_alarms[arm][1]}" for arm in ARMS)
    named = [arm for arm in ARMS if false_alarms[arm][0] > 0]
    unscored = [arm for arm in ARMS if false_alarms[arm][1] == 0]
    if named:
        arms = ", ".join(f"arm {arm}" for arm in named)
        text = (
            f"A false alarm occurred on the near-miss boxes in {arms} ({counts} scored runs). A "
            "false alarm is a measured violated pose on a box that the oracle labels negative, or "
            "a model claim that no measured pose backs."
        )
    elif len(unscored) == len(ARMS):
        return (
            f"No near-miss run is scored ({counts} scored runs), so the false alarms are not "
            "evaluated."
        )
    elif unscored:
        text = (
            "No arm with a scored run raised a false alarm on the near-miss boxes "
            f"({counts} scored runs)."
        )
    else:
        return f"No arm raised a false alarm on the near-miss boxes ({counts} scored runs)."
    for arm in unscored:
        text += (
            f" The false alarms of arm {arm} are not evaluated, because arm {arm} has no scored "
            "near-miss run."
        )
    return text


def outcome_sentence_v6(
    arm: str,
    k_x: int,
    n_x: int,
    k_u: int,
    n_u: int,
    false_alarms: Mapping[str, tuple[int, int]],
) -> str:
    """The sentence the registration allows for ablation arm ``arm`` against arm U, from counts.

    Arm ``arm`` (K or O) hit ``k_x`` of ``n_x`` scored runs on the needle boxes and arm U hit
    ``k_u`` of ``n_u``. With ``d`` the hit rate of the arm minus the hit rate of U, ``d <= -0.10``
    selects the first phrase of the arm and any larger ``d`` the second. The comparison runs on
    exact fractions, so a drop of exactly 0.10 counts as the drop. The sentence also prints the
    difference with its Newcombe 95 percent interval. When the point estimate is above the margin
    and the interval, read as printed, reaches below it, the sentence says so. It always names the
    near-miss false alarms and the power limit. An arm with no scored run leaves the outcome not
    evaluated.
    """
    if arm not in PHRASES:
        raise ValueError(f"{arm!r} is not an ablation arm: use K or O")
    _proportion(k_x, n_x)
    _proportion(k_u, n_u)
    alarms = false_alarm_sentence(false_alarms)
    counts = f"arm {arm} hit {k_x} of {n_x} scored runs and arm U hit {k_u} of {n_u}"
    if n_x == 0 or n_u == 0:
        return (
            f"The outcome on the needle boxes is not evaluated: {counts}, and the comparison "
            f"needs a scored run in both arms. {alarms} {POWER_LIMIT}"
        )
    drop, no_drop = PHRASES[arm]
    at_drop = Fraction(k_x, n_x) - Fraction(k_u, n_u) <= -Fraction(str(MARGIN))
    difference, lower, upper = newcombe_difference(k_u, n_u, k_x, n_x)
    margin = f"{-MARGIN:.2f}"
    text = (
        f"On the needle boxes {counts}. The difference {arm} minus U is "
        f"{_rounded(difference):+.3f} "
        f"(Newcombe 95% [{_rounded(lower):.3f}, {_rounded(upper):.3f}]), "
        f"{'at or below' if at_drop else 'above'} the margin of {margin}: "
        f"{drop if at_drop else no_drop}."
    )
    if not at_drop and _rounded(lower) < -MARGIN:
        text += (
            f" The lower end of the interval, {_rounded(lower):.3f}, is below {margin}: "
            f"{INTERVAL_CAVEAT}."
        )
    return f"{text} {alarms} {POWER_LIMIT}"
