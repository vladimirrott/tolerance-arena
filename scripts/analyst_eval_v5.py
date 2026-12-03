# SPDX-License-Identifier: EUPL-1.2
"""The pure, offline part of rung v5 of the analyst evaluation (issue 65).

The registration is "Amendment 2026-12-03: rung v5" in ``docs/analyst-evaluation-protocol.md``.
Two arms run on the same boxes: arm S uses the commit of the tag ``eval-v4``, arm U the commit of
the tag ``eval-v5``, which differs from it only in the prompt. This module holds what the runner and
the report share: the constants, the run plan, the tally of one stratum, the Newcombe interval for
the difference of two arms and the sentences the registration allows. It imports no CAD kernel and
no model and makes no network call. The tally, the Wilson interval, the cost estimate and the
registration lookup come from ``scripts/analyst_eval.py`` and are not copied here.
"""

from __future__ import annotations

import importlib.util
import math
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


EV = _sibling("analyst_eval")

V5_AMENDMENT_HEADING = "## Amendment 2026-12-03: rung v5"
# Arm S is the commit of the first tag, arm U the commit of the second. Arm S runs first in a pair.
ARMS = {"S": "eval-v4", "U": "eval-v5"}
V5_EFFORT = "low"
V5_RUNS_PER_BOX = 5
SETS = ("e1", "n1")
V5_BOXES_PER_SET = 40
# Arm U may hit this much less often than arm S (a share, so 0.10 is 10 percentage points) and
# still count as planning without the script.
MARGIN = 0.10
# The analyst budget on main: a child that wrote no record may have made every request.
MAX_REQUESTS_PER_RUN = 4
# The two outcome phrases of the registration, word for word.
PLANS_WITHOUT_SCRIPT = "the model plans without the script on these boxes"
PROMPT_CARRIES_RESULT = "the sampling procedure in the prompt carries the result"
# Per set: the stratum name and the oracle label of its boxes. A needle box is positive and a
# near-miss box is negative, so the label alone fixes the stratum inside one set.
STRATA = {
    "e1": (("positive", "positive"), ("negative", "negative")),
    "n1": (("needle", "positive"), ("near_miss", "negative")),
}


def v5_run_name(arm: str, set_id: str, box_id: str, run: int) -> str:
    """The stem of a v5 record file: arm, set, box and run index."""
    return f"v5-{arm}-{set_id}-{box_id}-run{run}"


def stratum_of(set_id: str, label: str) -> str:
    """The stratum a box of ``label`` belongs to in ``set_id``, for example ``needle`` in ``n1``."""
    if set_id not in STRATA:
        raise ValueError(f"unknown set {set_id!r}: use one of {', '.join(SETS)}")
    for name, stratum_label in STRATA[set_id]:
        if stratum_label == label:
            return name
    raise ValueError(f"box label {label!r} is neither positive nor negative")


def label_of(set_id: str, stratum: str) -> str:
    """The oracle label of the boxes of ``stratum`` in ``set_id``: ``needle`` is ``positive``."""
    if set_id not in STRATA:
        raise ValueError(f"unknown set {set_id!r}: use one of {', '.join(SETS)}")
    for name, label in STRATA[set_id]:
        if name == stratum:
            return label
    raise ValueError(f"set {set_id} has no stratum {stratum!r}")


def v5_plan(ensemble: Mapping[str, Any], set_id: str) -> list[dict[str, Any]]:
    """The 400 planned runs of one set in the registered order.

    Each box in ensemble order, each run index 1 to 5, and inside that both arms, S then U. A
    pair of runs on one box therefore sits side by side, so a stop leaves both arms with the same
    boxes. The set holds exactly 40 boxes. When a box carries a ``kind``, it must name the stratum
    that its label and the set give, so a needle file cannot run as ``e1`` by mistake.
    """
    if set_id not in SETS:
        raise ValueError(f"unknown set {set_id!r}: use one of {', '.join(SETS)}")
    entries = list(ensemble["boxes"])
    if len(entries) != V5_BOXES_PER_SET:
        raise ValueError(
            f"the registration fixes {V5_BOXES_PER_SET} boxes per set, found {len(entries)}"
        )
    seen: set[str] = set()
    plan: list[dict[str, Any]] = []
    for entry in entries:
        box_id = entry["id"]
        if box_id in seen:
            raise ValueError(f"the ensemble repeats the box id {box_id!r}")
        seen.add(box_id)
        stratum = stratum_of(set_id, entry["label"])
        kind = entry.get("kind")
        if kind is not None and kind != stratum:
            raise ValueError(
                f"box {box_id} has kind {kind!r}, but a {entry['label']} box of set {set_id} "
                f"belongs to the {stratum!r} stratum"
            )
        for run in range(1, V5_RUNS_PER_BOX + 1):
            for arm in ARMS:
                plan.append(
                    {
                        "name": v5_run_name(arm, set_id, box_id, run),
                        "arm": arm,
                        "set": set_id,
                        "box_id": box_id,
                        "box": tuple(entry["box"]),
                        "label": entry["label"],
                        "stratum": stratum,
                        "run": run,
                    }
                )
    return plan


def tally_stratum(
    records: Sequence[Mapping[str, Any]],
    label: str,
    *,
    protocol_committed_at: datetime | None = None,
) -> dict[str, Any]:
    """Counts for the records of one arm on one stratum, all boxes of one oracle ``label``.

    It is the tally of rung v4: a hit on a positive box is a scored run with a measured violated
    pose, a false alarm on a negative box is a scored run with a measured violated pose or an
    unbacked model claim, and a not-scored run counts in neither. With ``protocol_committed_at``
    set, a record that started before the amendment is refused.
    """
    return dict(EV.v4_tally(records, label, protocol_committed_at=protocol_committed_at))


def run_cost_usd(record: Mapping[str, Any]) -> float:
    """The estimated cost of one record, as the spend ledger charges it.

    A record with usage costs its tokens at the registered prices, a record with requests and no
    usage costs the fallback per request, and a child that wrote no record may have made every
    request of its budget.
    """
    if record.get("status") == "runner_error":
        return MAX_REQUESTS_PER_RUN * float(EV.FALLBACK_USD_PER_REQUEST)
    return float(EV.record_cost_usd(record))


def amendment_commit_time(repo: Path) -> datetime:
    """The committer time of the first commit that adds the v5 amendment heading to the protocol."""
    try:
        return EV.amendment_commit_time(repo, V5_AMENDMENT_HEADING)
    except ValueError as exc:
        raise ValueError(
            f"the v5 amendment {V5_AMENDMENT_HEADING!r} has no commit in "
            f"{EV.PROTOCOL_PATH}: commit it before any v5 run"
        ) from exc


def wilson_interval(k: int, n: int) -> tuple[float, float]:
    """The Wilson 95 percent interval of ``analyst_eval.wilson_95``, with a perfect arm fixed.

    ``wilson_95`` floors its upper end to three decimals. For some ``n`` the float sum for
    ``k == n`` lands a hair under 1 and the floor turns it into 0.999, below the estimate itself
    (100 of 100 is one of them). The upper end of ``k == n`` is exactly 1.
    """
    low, high = EV.wilson_95(k, n)
    if n > 0 and k == n:
        high = 1.0
    return (low, high)


def _proportion(k: int, n: int) -> float:
    if n < 0 or not 0 <= k <= n:
        raise ValueError(f"{k} successes in {n} trials is not a proportion")
    return k / n if n else 0.0


def newcombe_difference(k1: int, n1: int, k2: int, n2: int) -> tuple[float, float, float]:
    """The difference ``p2 - p1`` and its Newcombe hybrid score 95 percent interval (method 10).

    Arm 1 has ``k1`` of ``n1`` and arm 2 has ``k2`` of ``n2``. The interval joins the Wilson
    interval ``(l1, u1)`` of ``p1`` and ``(l2, u2)`` of ``p2``:

        lower = (p2 - p1) - sqrt((p2 - l2)^2 + (u1 - p1)^2)
        upper = (p2 - p1) + sqrt((u2 - p2)^2 + (p1 - l1)^2)

    The Wilson bounds are the ones ``wilson_interval`` returns, to three decimals, so the
    interval agrees with the intervals in the report and differs from the unrounded method by less
    than 0.001. An arm with no trial has no proportion: the difference is ``nan`` and the interval
    is the widest possible one, ``[-1, 1]``, as ``wilson_95`` answers ``[0, 1]`` for no trial.
    """
    p1 = _proportion(k1, n1)
    p2 = _proportion(k2, n2)
    if n1 == 0 or n2 == 0:
        return (math.nan, -1.0, 1.0)
    low1, high1 = wilson_interval(k1, n1)
    low2, high2 = wilson_interval(k2, n2)
    difference = p2 - p1
    lower = difference - math.sqrt((p2 - low2) ** 2 + (high1 - p1) ** 2)
    upper = difference + math.sqrt((high2 - p2) ** 2 + (p1 - low1) ** 2)
    return (difference, lower, upper)


def outcome_sentence(k_s: int, n_s: int, k_u: int, n_u: int, stratum: str) -> str:
    """The sentence the registration allows for one positive stratum, from the counts of both arms.

    Arm U hits ``k_u`` of ``n_u`` scored runs and arm S hits ``k_s`` of ``n_s``. When
    ``k_u / n_u >= k_s / n_s - MARGIN`` the sentence says that the model plans without the script on
    these boxes. When arm U is lower by more, it says that the sampling procedure in the prompt
    carries the result. The comparison runs on exact fractions, so a drop of exactly the margin
    counts as inside it. An arm with no scored run leaves the outcome not evaluated.
    """
    _proportion(k_s, n_s)
    _proportion(k_u, n_u)
    counts = f"arm U hit {k_u} of {n_u} scored runs and arm S hit {k_s} of {n_s}"
    if n_s == 0 or n_u == 0:
        return (
            f"The outcome on the {stratum} boxes is not evaluated: {counts}, and the comparison "
            "needs a scored run in both arms."
        )
    points = f"{MARGIN * 100:.0f} percentage points"
    if Fraction(k_u, n_u) >= Fraction(k_s, n_s) - Fraction(str(MARGIN)):
        return (
            f"On the {stratum} boxes {counts}. Arm U is at least as high as arm S minus "
            f"{points}: {PLANS_WITHOUT_SCRIPT}."
        )
    return (
        f"On the {stratum} boxes {counts}. Arm U is lower than arm S by more than {points}: "
        f"{PROMPT_CARRIES_RESULT}."
    )


def baseline_sentence(arm: str, k: int, n: int, best_baseline_rate: float, stratum: str) -> str:
    """The sentence the registration allows for one arm and one positive stratum.

    The analyst is above the baselines on those boxes and nowhere else only when the lower end of
    the arm's Wilson 95 percent interval, to three decimals, is strictly greater than the best
    no-model baseline rate on the same boxes, to three decimals. Otherwise the result is
    comparable to or lower than the best no-model baseline. An arm with no scored run is not
    evaluated.
    """
    _proportion(k, n)
    subject = f"Arm {arm} on the {stratum} boxes"
    if n == 0:
        return f"{subject} is not evaluated: it has no scored run."
    lower, _ = wilson_interval(k, n)
    rate = round(best_baseline_rate, 3)
    if lower > rate:
        return (
            f"{subject}: the lower end of its Wilson 95% interval, {lower:.3f}, exceeds the best "
            f"no-model baseline rate, {rate:.3f}: the analyst is above the baselines on those "
            "boxes and nowhere else."
        )
    return (
        f"{subject}: the lower end of its Wilson 95% interval, {lower:.3f}, does not exceed the "
        f"best no-model baseline rate, {rate:.3f}: the result is comparable to or lower than the "
        "best no-model baseline."
    )
