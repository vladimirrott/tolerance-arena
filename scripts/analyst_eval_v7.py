# SPDX-License-Identifier: EUPL-1.2
"""The pure, offline part of rung v7 of the analyst evaluation (arm H, the hybrid).

The registration is "Amendment 2026-12-04: rung v7" in ``docs/analyst-evaluation-protocol.md``.
Arm H makes one model request, then a deterministic Nelder-Mead search spends the rest of 24 poses
through the same gateway. This module holds what the runner and the report share: the constants, the
run plan and its shards, the tally of one stratum, the check that a record shows what arm H should
show, the spend of the campaign and the sentences the registration allows. It imports no CAD kernel
and no model and makes no network call. The tally, the Wilson and Newcombe intervals, the cost
estimate and the registration lookup come from ``scripts/analyst_eval.py``,
``scripts/analyst_eval_v5.py`` and ``scripts/analyst_eval_v6.py`` and are not copied here.
"""

from __future__ import annotations

import importlib.util
import subprocess
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime
from fractions import Fraction
from pathlib import Path, PurePosixPath
from typing import Any

SCRIPTS = Path(__file__).resolve().parent


def _sibling(name: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


V6 = _sibling("analyst_eval_v6")
V5 = V6.V5
EV = V6.EV

V7_AMENDMENT_HEADING = "## Amendment 2026-12-04: rung v7"
REGISTERED_DATE = "2026-12-04"
ARM = "H"
ARM_TAG = "eval-v7"
BASE_TAG = "eval-v6"
# The commit of the base tag, and the only parent the tag of this rung may have.
BASE_COMMIT = "d15f796efcac2392d2c6a76d0a3eeae233efee5b"
# The system prompt of rung v6, byte for byte. The tag of this rung must not change it.
PROMPT_PATH = "src/tolerance_arena/agents/prompts/failure_analyst.md"
PROMPT_SHA256 = "49278e189933b28bb98c8e3e8f767ca2948d6c36145c6b31b26c01124a5cd7f3"
# The files the tag of this rung may change, besides everything under tests/.
CODE_FILES = (
    "scripts/analyst_live_run.py",
    "src/tolerance_arena/agents/analyst.py",
    "src/tolerance_arena/agents/hybrid.py",
)
TEST_PREFIX = "tests/"
# The hash of the optimiser settings of ``tolerance_arena.agents.hybrid.config()``. A record whose
# hybrid block carries another hash ran other settings.
CONFIG_SHA256 = "e958e1fda0a5dabfeb91b66b800c5837b47f174618d499fda819a9514a93cc10"
V7_EFFORT = "low"
ABLATION = "none"
POSES_PER_RUN = 24
MODEL_POSES_MAX = 8
# The search spends the credits that the call left: POSES_PER_RUN minus the credits of the call.
# One model request per run: a child that wrote no record may have made it.
MAX_REQUESTS_PER_RUN = 1
# Arm H may hit this much less often than the reference (a share, so 0.10 is 10 percentage points)
# before the outcome says that the later model calls carry hits.
MARGIN = 0.10
# The ledgers of all workers together stop the campaign here (USD, at the registered prices).
TOTAL_LIMIT_USD = 3.0
MAX_WORKERS = 8
LIVE_FOLDER = "h"
DRY_FOLDER = "h-dry"

# The two sets of boxes. N1 is the needle ensemble of rung v5 (also the ensemble of rung v6) and E1
# is the plain ensemble of rung v5. The runner and the report refuse a file whose content differs.
SETS = ("n1", "e1")
SET_FILES = {
    "n1": "assets/evaluation/v6/ensemble.json",
    "e1": "assets/evaluation/v5/ensemble.json",
}
SET_FILE_SHA256 = {
    "n1": "f6ad0b8d170bf971f0dff0d3f85cd1693625fbecffe3a7708b34d617a1b68215",
    "e1": "6139c72223d375fa6d9f19432de4b300fe57bc325a388b030896980330750fa4",
}
# The same boxes as parsed JSON in canonical form (sorted keys, no spaces).
SET_CONTENT_SHA256 = {
    "n1": "142122c7f6fc90b1e4d4fc7623a30571d9a3f47c40536d06fb9717d84d2b98f3",
    "e1": "85de08b2fe887113cb6c856ba7a76c0afd31bcaa08b8f7ef9e37fa5f92b4cf5f",
}
BOXES_PER_SET = 40
BOXES_PER_STRATUM = 20
# The strata, the set each one draws on and the oracle label of its boxes.
STRATA = ("needle", "near_miss", "e1_positive")
STRATUM_SET = {"needle": "n1", "near_miss": "n1", "e1_positive": "e1"}
STRATUM_LABEL = {"needle": "positive", "near_miss": "negative", "e1_positive": "positive"}
RUNS_PER_BOX = {"needle": 10, "near_miss": 5, "e1_positive": 5}
RUNS_PER_STRATUM = {stratum: BOXES_PER_STRATUM * RUNS_PER_BOX[stratum] for stratum in STRATA}
V7_RUNS_IN_ALL = sum(RUNS_PER_STRATUM.values())
BOXES_OF_STRATUM = {
    "needle": "the 20 needle boxes of ensemble N1",
    "near_miss": "the 20 near-miss boxes of ensemble N1",
    "e1_positive": "the 20 positive boxes of ensemble E1",
}

# What arm H is compared with, fixed before any v7 record exists. Each entry is a name, the hits and
# the scored runs. ``tests/test_analyst_eval_v7.py`` recomputes every one from the stored files.
REFERENCES = {
    "needle": (("arm U of rung v6", 139, 196), ("arm K of rung v6", 165, 191)),
    "e1_positive": (("arm U of rung v5", 82, 97),),
}
# The sequential Bayesian optimiser, per attempt (docs/analyst-baselines-adaptive.md): hits and
# attempts over the positive boxes of each set.
SEQUENTIAL = {"needle": (5003, 6000), "e1_positive": (5803, 6000)}
# The best one-pass baseline of the v5 report on the same boxes, to three decimals.
BEST_ONE_PASS = {"needle": 0.4, "e1_positive": 0.9}

# The outcome phrases of the registration, word for word.
LATER_CALLS_ADD_HITS = (
    "the later model calls of the full analyst loop add hits that one model call and the "
    "optimiser do not reach on these boxes"
)
HITS_MORE = (
    "one model call and the optimiser hit more often than the full analyst loop on these boxes"
)
REACHES_RATE = (
    "one model call and the optimiser reach the hit rate of the full analyst loop on these boxes: "
    "the later model calls add no measured hits here"
)
INTERVAL_CAVEAT = "the interval does not exclude a larger drop"
ABOVE_SEQUENTIAL = (
    "one model call and the optimiser are above the sequential Bayesian optimiser on those boxes"
)
BELOW_SEQUENTIAL = (
    "one model call and the optimiser are below the sequential Bayesian optimiser on those boxes"
)
NO_DIFFERENCE_SEQUENTIAL = (
    "the data detect no difference between one model call and the optimiser and the sequential "
    "Bayesian optimiser on those boxes"
)
POWER_LIMIT = (
    "Power limit: 200 needle runs of arm H against 196 or 191 runs of the reference detect "
    "differences of roughly 12 percentage points or more near a hit rate of 0.8 (80% power, 5% "
    "two-sided level). The runs on one box are correlated, so the real limit is higher."
)

wilson_interval = V5.wilson_interval
newcombe_difference = V5.newcombe_difference
ensemble_digest = V6.ensemble_digest


def h_run_name(set_id: str, box_id: str, run: int) -> str:
    """The stem of a v7 record file: arm, set, box and run index."""
    return f"v7-{ARM}-{set_id}-{box_id}-run{run}"


def label_of(stratum: str) -> str:
    """The oracle label of the boxes of ``stratum``: ``needle`` and ``e1_positive`` are positive."""
    try:
        return STRATUM_LABEL[stratum]
    except KeyError:
        raise ValueError(f"unknown stratum {stratum!r}: use one of {', '.join(STRATA)}") from None


def ledger_name(worker: int) -> str:
    """The spend ledger of worker ``worker``: workers never share a file."""
    return f"ledger-{worker}.jsonl"


def log_name(worker: int) -> str:
    """The matrix log of worker ``worker``."""
    return f"matrix-{worker}.log"


def check_ensembles(ensembles: Mapping[str, Mapping[str, Any]]) -> None:
    """Refuse a set whose boxes are not the registered ones (canonical JSON digest)."""
    for set_id in SETS:
        if set_id not in ensembles:
            raise ValueError(f"the plan needs set {set_id}, which is missing")
        if ensemble_digest(ensembles[set_id]) != SET_CONTENT_SHA256[set_id]:
            raise ValueError(
                f"the boxes of set {set_id} are not the registered ones: the amendment fixes the "
                f"content digest {SET_CONTENT_SHA256[set_id]}"
            )


def h_plan(ensembles: Mapping[str, Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The 400 planned runs in the registered order: N1 boxes in file order, then E1 positives.

    A needle box has run indexes 1 to 10, a near-miss box 1 to 5 and an E1 positive box 1 to 5, and
    each box runs run index by run index. The E1 negative boxes do not run. Each set holds exactly
    40 boxes and each stratum 20. When an N1 box carries a ``kind``, it must name the stratum that
    its label gives. ``index`` is the position in the plan, which a worker shard reads.
    """
    plan: list[dict[str, Any]] = []
    for set_id in SETS:
        if set_id not in ensembles:
            raise ValueError(f"the plan needs set {set_id}, which is missing")
        entries = list(ensembles[set_id]["boxes"])
        if len(entries) != BOXES_PER_SET:
            raise ValueError(
                f"the registration fixes {BOXES_PER_SET} boxes in set {set_id}, "
                f"found {len(entries)}"
            )
        seen: set[str] = set()
        for entry in entries:
            box_id = entry["id"]
            if box_id in seen:
                raise ValueError(f"set {set_id} repeats the box id {box_id!r}")
            seen.add(box_id)
            label = entry["label"]
            if label not in ("positive", "negative"):
                raise ValueError(f"box {box_id} has the label {label!r}")
            if set_id == "n1":
                stratum = "needle" if label == "positive" else "near_miss"
                kind = entry.get("kind")
                if kind is not None and kind != stratum:
                    raise ValueError(
                        f"box {box_id} has kind {kind!r}, but a {label} box belongs to the "
                        f"{stratum!r} stratum"
                    )
            else:
                if entry.get("kind") not in (None, label):
                    raise ValueError(f"box {box_id} has kind {entry['kind']!r}, not {label!r}")
                if label != "positive":
                    continue
                stratum = "e1_positive"
            for run in range(1, RUNS_PER_BOX[stratum] + 1):
                plan.append(
                    {
                        "name": h_run_name(set_id, box_id, run),
                        "arm": ARM,
                        "set": set_id,
                        "box_id": box_id,
                        "box": tuple(entry["box"]),
                        "label": label,
                        "stratum": stratum,
                        "run": run,
                    }
                )
    for stratum in STRATA:
        boxes = sum(1 for run in plan if run["stratum"] == stratum and run["run"] == 1)
        if boxes != BOXES_PER_STRATUM:
            raise ValueError(
                f"the registration fixes {BOXES_PER_STRATUM} boxes in the {stratum} stratum, "
                f"found {boxes}"
            )
    for index, run in enumerate(plan):
        run["index"] = index
    return plan


def shard(plan: Sequence[Mapping[str, Any]], worker: int, workers: int) -> list[dict[str, Any]]:
    """The runs of worker ``worker`` of ``workers``: the plan positions congruent to ``worker``."""
    if not 1 <= workers <= MAX_WORKERS:
        raise ValueError(f"the number of workers must be 1 to {MAX_WORKERS}, got {workers}")
    if not 0 <= worker < workers:
        raise ValueError(f"the worker index must be 0 to {workers - 1}, got {worker}")
    return [dict(run) for run in plan if run["index"] % workers == worker]


def changed_files_problem(files: Iterable[str]) -> str | None:
    """Why a tag that changes ``files`` against its base is refused, or ``None``.

    The tag may change the three code files of ``CODE_FILES`` and any file under ``tests/``. A file
    that climbs out of ``tests/`` with ``..`` does not count as a test.
    """
    refused = []
    for name in files:
        parts = PurePosixPath(name).parts
        in_tests = name.startswith(TEST_PREFIX) and ".." not in parts
        if name not in CODE_FILES and not in_tests:
            refused.append(name)
    if refused:
        return (
            f"the tag {ARM_TAG} changes files the registration does not allow: "
            f"{', '.join(refused)}. It may change {', '.join(CODE_FILES)} and files under "
            f"{TEST_PREFIX}"
        )
    return None


def tally_stratum(
    records: Sequence[Mapping[str, Any]],
    stratum: str,
    *,
    protocol_committed_at: datetime | None = None,
) -> dict[str, Any]:
    """Counts for the records of arm H on one stratum, from the stored measurements.

    It is the tally of rung v4: a hit is a scored run with a measured violated pose, a false alarm
    on a near-miss box is a scored run with a measured violated pose (arm H writes no model summary,
    so no unbacked claim exists) and a not-scored run counts in neither. With
    ``protocol_committed_at`` set, a record that started before the amendment is refused.
    """
    return dict(
        EV.v4_tally(records, label_of(stratum), protocol_committed_at=protocol_committed_at)
    )


def run_cost_usd(record: Mapping[str, Any]) -> float:
    """The estimated cost of one record, as the spend ledger charges it.

    A record with usage costs its tokens at the registered prices and a record with requests and no
    usage costs the fallback per request. A child that wrote no record may have made the one
    request of its budget, so a runner error costs one request.
    """
    if record.get("status") == "runner_error":
        return MAX_REQUESTS_PER_RUN * float(EV.FALLBACK_USD_PER_REQUEST)
    return float(EV.record_cost_usd(record))


def amendment_commit_time(repo: Path) -> datetime:
    """The committer time of the first commit that adds the v7 amendment heading to the protocol."""
    try:
        return EV.amendment_commit_time(repo, V7_AMENDMENT_HEADING)
    except (ValueError, subprocess.CalledProcessError) as exc:
        raise ValueError(
            f"the v7 amendment {V7_AMENDMENT_HEADING!r} has no commit in "
            f"{EV.PROTOCOL_PATH}: commit it before any v7 record"
        ) from exc


def campaign_spent_usd(folder: Path) -> float:
    """The estimated spend of every worker ledger in ``folder``.

    A worker that has not started has no ledger and adds nothing. A damaged ledger raises
    ValueError, so a total that cannot be read never reads as a total below the limit.
    """
    total = 0.0
    for path in sorted(Path(folder).glob("ledger-*.jsonl")):
        total += float(EV.SpendLedger(path, limit_usd=TOTAL_LIMIT_USD).spent())
    return total


# --- what a record shows ------------------------------------------------------------------------


def _count(value: Any) -> int | None:
    return value if type(value) is int else None


def view_problems(record: Mapping[str, Any]) -> list[str]:
    """What the record shows that arm H should not show, or fails to show.

    The first phase is arm U of rung v6 with a turn cap of 1, so the ablation is ``none`` and the
    model read the coverage block and the gap. The hybrid block must name arm H and the registered
    settings, the budget must hold (one model request, 24 credits, at most 8 poses in the call and
    in the search the credits that the call left), every logged pose must be a stored result, and
    the poses must run model phase first. A runner-error record has no hybrid block and names no
    ablation, and a trace that was not kept contradicts nothing.
    """
    problems = list(V6.view_problems("U", record))
    if record.get("status") == "runner_error":
        return problems
    hybrid = record.get("hybrid")
    if not isinstance(hybrid, Mapping):
        return [*problems, "the record has no hybrid block"]
    if hybrid.get("arm") != ARM:
        problems.append(f"the hybrid block names arm {hybrid.get('arm')!r}, not arm {ARM}")
    if hybrid.get("config_sha256") != CONFIG_SHA256:
        problems.append("the hybrid block carries another config hash than the registered one")
    if not isinstance(record.get("dry_run"), bool):
        problems.append("the record has no boolean dry_run flag")
    requests = EV._requests(record)
    if requests > MAX_REQUESTS_PER_RUN:
        problems.append(
            f"the record shows {requests} model requests, the registration allows "
            f"{MAX_REQUESTS_PER_RUN}"
        )
    budget = record.get("budget")
    credits = None
    if isinstance(budget, Mapping) and isinstance(budget.get("evaluation_credits"), Mapping):
        credits = _count(budget["evaluation_credits"].get("used"))
    if credits is not None and credits > POSES_PER_RUN:
        problems.append(
            f"the record shows {credits} evaluation credits, the registration allows "
            f"{POSES_PER_RUN}"
        )
    model_phase = hybrid.get("model_phase")
    optimiser = hybrid.get("optimiser")
    if not isinstance(model_phase, Mapping) or not isinstance(optimiser, Mapping):
        return [*problems, "the hybrid block lacks its model phase or its optimiser outcome"]
    model_credits = _count(model_phase.get("credits"))
    if model_credits is None or model_credits > MODEL_POSES_MAX:
        problems.append(
            f"the model phase shows {model_credits} credits, the registration allows "
            f"{MODEL_POSES_MAX}"
        )
    searched = _count(optimiser.get("poses_measured"))
    left = POSES_PER_RUN - (model_credits if model_credits is not None else 0)
    if searched is None or searched > left:
        problems.append(
            f"the optimiser shows {searched} poses, the registration allows {left}: "
            f"{POSES_PER_RUN} minus the {model_credits} credits of the call"
        )
    if record.get("status") == "hybrid_completed" and (
        model_phase.get("status"),
        model_phase.get("error_code"),
    ) != ("budget_exhausted", "limit_turns"):
        problems.append(
            "the record has status hybrid_completed, but its model phase did not end on the "
            f"turn cap: {model_phase.get('status')!r} {model_phase.get('error_code')!r}"
        )
    poses = hybrid.get("poses")
    if not isinstance(poses, list):
        return [*problems, "the hybrid block has no pose log"]
    if len(poses) > POSES_PER_RUN or (credits is not None and len(poses) > credits):
        problems.append(
            f"the pose log holds {len(poses)} poses, more than the {POSES_PER_RUN} poses or the "
            "credits the record shows"
        )
    measured = {row.get("result_id") for row in EV._measured(record) if isinstance(row, Mapping)}
    seen_optimiser = False
    for pose in poses:
        if not isinstance(pose, Mapping) or pose.get("phase") not in ("model", "optimiser"):
            problems.append("a logged pose names a phase other than model or optimiser")
            continue
        if pose["phase"] == "optimiser":
            seen_optimiser = True
        elif seen_optimiser:
            problems.append("a model pose follows an optimiser pose: the phase order is broken")
        if pose.get("result_id") not in measured:
            problems.append(
                f"a logged pose {pose.get('result_id')!r} is not in the measured results"
            )
    in_model = sum(
        1 for pose in poses if isinstance(pose, Mapping) and pose.get("phase") == "model"
    )
    if _count(model_phase.get("poses")) != in_model:
        problems.append("the model phase pose count differs from the logged model poses")
    return problems


# --- secondary counts ---------------------------------------------------------------------------


def _scored(records: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    return [record for record in records if EV.v4_not_scored_cause(record) is None]


def hit_sources(records: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    """For each scored run with a measured violated pose, the phase of its first violated pose.

    The pose log, read in request order, says whether the model's call or the search found it. A
    hit that the log does not show counts as unattributed.
    """
    counts = {"model": 0, "optimiser": 0, "unattributed": 0}
    for record in _scored(records):
        if not any(
            isinstance(row, Mapping) and row.get("verdict") == "violated"
            for row in EV._measured(record)
        ):
            continue
        hybrid = record.get("hybrid")
        poses = hybrid.get("poses") if isinstance(hybrid, Mapping) else None
        phase = None
        for pose in sorted(
            (p for p in poses if isinstance(p, Mapping)) if isinstance(poses, list) else [],
            key=lambda p: p.get("seq") if type(p.get("seq")) is int else 0,
        ):
            if pose.get("verdict") == "violated":
                phase = pose.get("phase")
                break
        counts[phase if phase in ("model", "optimiser") else "unattributed"] += 1
    return counts


def optimiser_statuses(records: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    """How the search ended in each scored run, by status: ran, no_start_pose, no_credit_left."""
    counts: dict[str, int] = {}
    for record in _scored(records):
        hybrid = record.get("hybrid")
        optimiser = hybrid.get("optimiser") if isinstance(hybrid, Mapping) else None
        status = optimiser.get("status") if isinstance(optimiser, Mapping) else None
        key = str(status)
        counts[key] = counts.get(key, 0) + 1
    return dict(sorted(counts.items()))


def other_statuses(records: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    """The runs that ended in a status other than ``hybrid_completed``, by status."""
    counts: dict[str, int] = {}
    for record in records:
        status = str(record.get("status"))
        if status != "hybrid_completed":
            counts[status] = counts.get(status, 0) + 1
    return dict(sorted(counts.items()))


mean_poses_measured = V6.mean_poses_measured


# --- the sentences ------------------------------------------------------------------------------


def _proportion(k: int, n: int) -> None:
    if n < 0 or not 0 <= k <= n:
        raise ValueError(f"{k} successes in {n} trials is not a proportion")


def _rounded(value: float) -> float:
    """Three decimals, with no negative zero, so a tiny negative number prints as 0.000."""
    return round(value, 3) + 0.0


def _where() -> str:
    """The words that tie a sentence to its model, effort and date."""
    return f"model {EV.MODEL_ID}, effort {V7_EFFORT}, registered {REGISTERED_DATE}"


def _scope(stratum: str) -> str:
    """The words that tie a sentence to its boxes, model, effort and date."""
    return f"{BOXES_OF_STRATUM[stratum]}, {_where()}"


def _hit_stratum(stratum: str) -> None:
    if stratum not in ("needle", "e1_positive"):
        raise ValueError(
            f"unknown stratum {stratum!r} for a hit comparison: use needle or e1_positive"
        )


def outcome_sentence_v7(
    stratum: str, reference: str, k_h: int, n_h: int, k_r: int, n_r: int
) -> str:
    """The sentence the registration allows for arm H against one reference arm, from counts.

    Arm H hit ``k_h`` of ``n_h`` scored runs and the reference ``k_r`` of ``n_r``. With ``d`` the
    hit rate of arm H minus the hit rate of the reference, ``d <= -0.10`` selects the first phrase.
    Any larger ``d`` selects the second phrase when the lower end of the Newcombe 95 percent
    interval, to three decimals, is above 0 and the third otherwise. The comparison runs on exact
    fractions, so a drop of exactly 0.10 counts as the drop. When ``d`` is above the margin and the
    lower end, to three decimals, is below the margin, the sentence says that the interval does not
    exclude a larger drop. A side with no scored run leaves the outcome not evaluated.
    """
    _hit_stratum(stratum)
    _proportion(k_h, n_h)
    _proportion(k_r, n_r)
    scope = _where()
    counts = f"arm H hit {k_h} of {n_h} scored runs and {reference} hit {k_r} of {n_r}"
    if n_h == 0 or n_r == 0:
        return (
            f"The outcome on {BOXES_OF_STRATUM[stratum]} is not evaluated ({scope}): {counts}, "
            "and the comparison needs a scored run on both sides."
        )
    at_drop = Fraction(k_h, n_h) - Fraction(k_r, n_r) <= -Fraction(str(MARGIN))
    difference, lower, upper = newcombe_difference(k_r, n_r, k_h, n_h)
    if at_drop:
        phrase = LATER_CALLS_ADD_HITS
    elif _rounded(lower) > 0:
        phrase = HITS_MORE
    else:
        phrase = REACHES_RATE
    margin = f"{-MARGIN:.2f}"
    text = (
        f"On {BOXES_OF_STRATUM[stratum]} ({scope}) {counts}. The difference arm H minus "
        f"{reference} is {_rounded(difference):+.3f} (Newcombe 95% "
        f"[{_rounded(lower):.3f}, {_rounded(upper):.3f}]), "
        f"{'at or below' if at_drop else 'above'} the margin of {margin}: {phrase}."
    )
    if not at_drop and _rounded(lower) < -MARGIN:
        text += (
            f" The lower end of the interval, {_rounded(lower):.3f}, is below {margin}: "
            f"{INTERVAL_CAVEAT}."
        )
    return text


def baseline_sentence_v7(stratum: str, k: int, n: int) -> str:
    """The sentence the registration allows for arm H against the sequential Bayesian optimiser.

    The optimiser's registered rate, to three decimals, is compared with the Wilson 95 percent
    interval of arm H: a lower end strictly above the rate reads above, an upper end strictly below
    it reads below, and anything else detects no difference. A run count of zero is not evaluated.
    """
    _hit_stratum(stratum)
    _proportion(k, n)
    scope = _where()
    if n == 0:
        return (
            f"Arm H on {BOXES_OF_STRATUM[stratum]} is not evaluated against the sequential "
            f"Bayesian optimiser ({scope}): it has no scored run."
        )
    hits, attempts = SEQUENTIAL[stratum]
    rate = round(hits / attempts, 3)
    lower, upper = wilson_interval(k, n)
    if lower > rate:
        phrase = ABOVE_SEQUENTIAL
    elif upper < rate:
        phrase = BELOW_SEQUENTIAL
    else:
        phrase = NO_DIFFERENCE_SEQUENTIAL
    return (
        f"On {BOXES_OF_STRATUM[stratum]} ({scope}) arm H hit {k} of {n} scored runs, Wilson 95% "
        f"[{lower:.3f}, {upper:.3f}], against the rate {rate:.3f} of the sequential Bayesian "
        f"optimiser ({hits} of {attempts} attempts): {phrase}."
    )


def one_pass_sentence_v7(stratum: str, k: int, n: int, best_rate: float) -> str:
    """The sentence of rung v5 for one arm against the best one-pass baseline, with the v7 scope.

    Arm H is above the baselines only when the lower end of its Wilson 95 percent interval, to three
    decimals, is strictly greater than the best baseline rate, to three decimals.
    """
    _hit_stratum(stratum)
    _proportion(k, n)
    scope = _where()
    if n == 0:
        return (
            f"Arm H on {BOXES_OF_STRATUM[stratum]} is not evaluated against the best one-pass "
            f"baseline ({scope}): it has no scored run."
        )
    lower, _ = wilson_interval(k, n)
    rate = round(best_rate, 3)
    head = f"On {BOXES_OF_STRATUM[stratum]} ({scope}) arm H hit {k} of {n} scored runs"
    if lower > rate:
        return (
            f"{head}: the lower end of its Wilson 95% interval, {lower:.3f}, exceeds the best "
            f"no-model baseline rate, {rate:.3f}: arm H is above the baselines on those boxes and "
            "nowhere else."
        )
    return (
        f"{head}: the lower end of its Wilson 95% interval, {lower:.3f}, does not exceed the best "
        f"no-model baseline rate, {rate:.3f}: the result is comparable to or lower than the best "
        "no-model baseline."
    )


def false_alarm_sentence_v7(false_alarms: int, scored: int) -> str:
    """The sentence about the false alarms of arm H on the near-miss boxes.

    It says that no scored near-miss run was a false alarm, or names the count when one occurred, or
    says the count is not evaluated when no near-miss run is scored.
    """
    _proportion(false_alarms, scored)
    scope = _scope("near_miss")
    counts = f"{false_alarms} of {scored} scored runs"
    if scored == 0:
        return (
            f"No near-miss run is scored ({counts}), so the false alarms of arm H are not "
            f"evaluated ({scope})."
        )
    if false_alarms == 0:
        return f"No scored near-miss run of arm H was a false alarm ({counts}; {scope})."
    return (
        f"A false alarm occurred on the near-miss boxes in arm H ({counts}; {scope}). A false "
        "alarm is a measured violated pose on a box that the oracle labels negative."
    )
