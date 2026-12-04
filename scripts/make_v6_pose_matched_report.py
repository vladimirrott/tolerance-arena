# SPDX-License-Identifier: EUPL-1.2
"""Generate ``docs/analyst-v6-pose-matched.md`` from the stored records of rung v6.

The v6 report compares the hit rates of three arms, and the arms measured different numbers of
poses: arm O made one call of 8 poses in most runs, the other two arms measured about 20. This page
counts a run as a hit when one of its first 8, 16 or 24 poses is violated, so that the arms and the
no-model baselines meet at equal pose counts. The generator is offline and deterministic. It reads
the records of the three arms, the records of arm U of rung v5 on the same boxes and the stored
results of the adaptive baselines, reuses the loaders, the tally, the Wilson and Newcombe intervals
of the v5 and v6 scripts and the seeded baselines of ``scripts/eval_baselines.py``, and writes the
same bytes for the same input. It imports no CAD kernel, opens no socket and calls no model.

    .venv/bin/python scripts/make_v6_pose_matched_report.py --repo .
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import random
import statistics
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from scipy.stats import qmc

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parent


def _sibling(name: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


V6 = _sibling("analyst_eval_v6")
EV = V6.EV
V6REPORT = _sibling("make_evaluation_report_v6")
V5REPORT = _sibling("make_evaluation_report_v5")
ADAPT = _sibling("make_adaptive_baselines_report")
BASE = V5REPORT.eval_baselines()
AD = ADAPT.AD

DEFAULT_OUT = Path("docs/analyst-v6-pose-matched.md")
DEFAULT_RECORDS_ROOT = Path("assets/evaluation/v6")
DEFAULT_ENSEMBLE = Path("assets/evaluation/v6/ensemble.json")
DEFAULT_V5_ENSEMBLE = Path("assets/evaluation/v5/needle-ensemble.json")
DEFAULT_V5_RECORDS = Path("assets/evaluation/v5/n1")
ADAPTIVE_SET = "n1"
# The pose counts of the page. The first is the size of the first call of every run, and the last is
# the budget of a run: the model gets 4 requests, so at most 3 calls of 8 poses.
POSES = (8, 16, 24)
FIRST_BATCH = POSES[0]
BUDGET = POSES[-1]
SEEDS = BASE.RANDOM_SEEDS
SHORT_RUNS = "Runs with fewer poses"
# How the page names each source of attempts.
ARM_ROWS = (
    ("U", "arm U (control)"),
    ("K", "arm K (no coverage block)"),
    ("O", "arm O (results withheld)"),
)
REFERENCE_ROW = "arm U of rung v5 (reference, other campaign)"
BASELINE_ROWS = (
    ("random", "random sampling"),
    ("sobol", "Sobol sampling"),
    ("bayes", "batch Bayesian optimiser"),
)


# --- the order of the poses ---------------------------------------------------------------------


def _name(record: Mapping[str, Any]) -> str:
    cell = record.get("evaluation_cell")
    if not isinstance(cell, Mapping):
        return "a record"
    return f"arm {cell.get('arm')} box {cell.get('box_id')} run {cell.get('run')}"


def _calls(record: Mapping[str, Any]) -> list[list[str]]:
    """The evaluated result ids of each ``evaluate_scenarios`` result, in the order of the calls."""
    trace = record.get("trace")
    if not isinstance(trace, list):
        raise ValueError(f"{_name(record)} has no trace: the order of its poses is unknown")
    calls: list[list[str]] = []
    for message in trace:
        content = message.get("content") if isinstance(message, Mapping) else None
        for row in content if isinstance(content, list) else []:
            if not isinstance(row, Mapping) or row.get("kind") != "tool_result":
                continue
            text = row.get("text")
            if row.get("status") != "success" or not isinstance(text, str):
                continue
            if text.startswith('{"results":'):
                results = json.loads(text)["results"]
                calls.append([r["result_id"] for r in results if r.get("status") == "evaluated"])
    return calls


def pose_order(record: Mapping[str, Any]) -> list[str]:
    """The ids of the measured poses in the order the model asked for them.

    The ``measured`` list of a record is sorted by result id, so it holds no order. The order comes
    from the trace: call by call and pose by pose, each id at its first place. The ids found this
    way must equal the ids of ``measured``, and a record where they differ is refused.
    """
    order = list(dict.fromkeys(value for call in _calls(record) for value in call))
    measured = {row["result_id"] for row in EV._measured(record) if isinstance(row, Mapping)}
    if set(order) != measured:
        raise ValueError(
            f"{_name(record)}: the trace lists {len(order)} poses and `measured` lists "
            f"{len(measured)}, and the ids differ"
        )
    return order


def violated_in_order(record: Mapping[str, Any]) -> list[bool]:
    """Whether each measured pose is violated, in the order the model asked for the poses."""
    verdicts = {row["result_id"]: row.get("verdict") for row in EV._measured(record)}
    return [verdicts[value] == "violated" for value in pose_order(record)]


def first_violated_pose(record: Mapping[str, Any]) -> int | None:
    """The 1-based place of the first violated pose in the order requested, or ``None``."""
    found = violated_in_order(record)
    return found.index(True) + 1 if True in found else None


def first_call_poses(record: Mapping[str, Any]) -> int:
    """The distinct poses that the first call to ``evaluate_scenarios`` measured."""
    calls = _calls(record)
    return len(set(calls[0])) if calls else 0


# --- the counts of the arms ---------------------------------------------------------------------


def _scored(records: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    return [record for record in records if EV.v4_not_scored_cause(record) is None]


def _box_of(record: Mapping[str, Any]) -> Any:
    cell = record.get("evaluation_cell")
    return cell.get("box_id") if isinstance(cell, Mapping) else None


def arm_rows(
    records: Sequence[Mapping[str, Any]], poses: Sequence[int] = POSES
) -> dict[int, dict[str, Any]]:
    """For each pose count m the scored runs with a violated pose among their first m poses.

    A run with fewer than m poses counts with the poses it has, and ``short`` says how many such
    runs there are. ``boxes_hit`` counts the boxes with at least one such run.
    """
    flags = [(_box_of(record), violated_in_order(record)) for record in _scored(records)]
    rows: dict[int, dict[str, Any]] = {}
    for m in poses:
        rows[m] = {
            "k": sum(1 for _, found in flags if any(found[:m])),
            "n": len(flags),
            "short": sum(1 for _, found in flags if len(found) < m),
            "boxes_hit": len({box for box, found in flags if any(found[:m])}),
            "boxes": len({box for box, _ in flags}),
        }
    return rows


def median_first_pose(records: Sequence[Mapping[str, Any]]) -> float | None:
    """The median first violated pose over the scored runs with a hit, in request order."""
    firsts = [first for record in _scored(records) if (first := first_violated_pose(record))]
    return statistics.median(firsts) if firsts else None


def first_call_count(records: Sequence[Mapping[str, Any]], poses: int = FIRST_BATCH) -> int:
    """The scored runs whose first call alone measured at least ``poses`` distinct poses."""
    return sum(1 for record in _scored(records) if first_call_poses(record) >= poses)


def beyond_first_batch(records: Sequence[Mapping[str, Any]]) -> int:
    """The scored runs that measured more poses than the first batch."""
    return sum(1 for record in _scored(records) if len(pose_order(record)) > FIRST_BATCH)


def most_poses(records: Sequence[Mapping[str, Any]]) -> int:
    """The largest number of poses that one scored run measured."""
    return max((len(pose_order(record)) for record in _scored(records)), default=0)


def check_against_tally(name: str, rows: Mapping[int, Mapping[str, Any]], tally: Mapping[str, Any]):
    """Refuse counts at the budget that differ from the tally of the report.

    The budget count is the whole run only when no run measured more poses than the budget, so a
    difference means that a run measured more, or that a record changed.
    """
    last = rows[BUDGET]
    if (last["k"], last["n"]) != (tally["k"], tally["n"]):
        raise ValueError(
            f"{name}: the hits within {BUDGET} poses are {last['k']} of {last['n']} and the tally "
            f"counts {tally['k']} of {tally['n']}: a run measured more than {BUDGET} poses, or a "
            "record changed"
        )


# --- the baselines ------------------------------------------------------------------------------


def random_hits(
    box: Sequence[float], *, seeds: Sequence[int] = range(SEEDS), poses: Sequence[int] = POSES
) -> dict[int, int]:
    """Seeds whose first m uniform poses hold a violated one, for each m.

    Each seed draws the 24 poses of ``scripts/eval_baselines.py`` from ``random.Random(seed)``, so
    the first m poses are the first m of that stream.
    """
    a0, a1, o0, o1 = box
    counts = dict.fromkeys(poses, 0)
    for seed in seeds:
        rng = random.Random(seed)
        gaps = [BASE.GEN.gap_mm(rng.uniform(a0, a1), rng.uniform(o0, o1)) for _ in range(BUDGET)]
        for m in poses:
            counts[m] += int(BASE.is_hit(min(gaps[:m])))
    return counts


def sobol_hits(
    box: Sequence[float], *, seeds: Sequence[int] = range(SEEDS), poses: Sequence[int] = POSES
) -> dict[int, int]:
    """Seeds whose first m scrambled Sobol poses hold a violated one, for each m."""
    a0, a1, o0, o1 = box
    counts = dict.fromkeys(poses, 0)
    for seed in seeds:
        samples = qmc.Sobol(d=2, scramble=True, seed=seed).random_base2(m=5)
        points = qmc.scale(samples[:BUDGET], [a0, o0], [a1, o1])
        gaps = [BASE.GEN.gap_mm(float(p[0]), float(p[1])) for p in points]
        for m in poses:
            counts[m] += int(BASE.is_hit(min(gaps[:m])))
    return counts


def _pooled(per_box: Sequence[Mapping[int, int]], seeds: int) -> dict[int, dict[str, Any]]:
    return {
        m: {
            "k": sum(counts[m] for counts in per_box),
            "n": seeds * len(per_box),
            "short": None,
            "boxes_hit": sum(1 for counts in per_box if counts[m] > 0),
            "boxes": len(per_box),
        }
        for m in POSES
    }


def _needle(ensemble: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    return [entry for entry in ensemble["boxes"] if entry["label"] == "positive"]


def random_rows(ensemble: Mapping[str, Any]) -> dict[int, dict[str, Any]]:
    """Random sampling at each pose count, pooled over 300 seeds on each needle box."""
    return _pooled([random_hits(entry["box"]) for entry in _needle(ensemble)], SEEDS)


def sobol_rows(ensemble: Mapping[str, Any]) -> dict[int, dict[str, Any]]:
    """Sobol sampling at each pose count, pooled over 300 seeds on each needle box."""
    return _pooled([sobol_hits(entry["box"]) for entry in _needle(ensemble)], SEEDS)


def bayes_rows(adaptive: Mapping[str, Any], ensemble: Mapping[str, Any]) -> dict[int, Any]:
    """The batch Bayesian optimiser at each pose count, from its stored first-hit histograms.

    ``first_hit_counts[i]`` is the number of seeds whose first violated pose is pose ``i + 1``, so
    the seeds with a hit within m poses are the sum of its first m entries. The stored boxes must
    be the needle boxes of the ensemble, and each histogram must sum to the stored count.
    """
    needle = _needle(ensemble)
    stored = [row for row in adaptive["sets"][ADAPTIVE_SET]["boxes"] if row["label"] == "positive"]
    if [(row["id"], list(row["box"])) for row in stored] != [
        (entry["id"], list(entry["box"])) for entry in needle
    ]:
        raise ValueError("the stored boxes of the batch optimiser are not the needle boxes")
    per_box: list[dict[int, int]] = []
    seeds = {row["methods"]["bo_batch"]["n"] for row in stored}
    if len(seeds) != 1:
        raise ValueError(f"the boxes of the batch optimiser have different seed counts: {seeds}")
    for row in stored:
        entry = row["methods"]["bo_batch"]
        counts = entry["first_hit_counts"]
        if len(counts) != BUDGET or sum(counts) != entry["k"]:
            raise ValueError(f"box {row['id']}: the first-hit histogram does not sum to its count")
        per_box.append({m: sum(counts[:m]) for m in POSES})
    return _pooled(per_box, seeds.pop())


# --- the sentences ------------------------------------------------------------------------------


def _proportion(k: int, n: int) -> None:
    if n < 0 or not 0 <= k <= n:
        raise ValueError(f"{k} successes in {n} trials is not a proportion")


def _rounded(value: float) -> float:
    """Three decimals, with no negative zero, so a tiny negative number prints as 0.000."""
    return round(value, 3) + 0.0


def difference_sentence(
    x: tuple[str, str],
    y: tuple[str, str],
    k_x: int,
    n_x: int,
    k_y: int,
    n_y: int,
    poses: int,
) -> str:
    """Whether the share of ``x`` with a hit within ``poses`` poses differs from that of ``y``.

    ``x`` and ``y`` are a name and a short name each. The difference is x minus y with its Newcombe
    95% interval. An interval whose ends, read as printed to three decimals, lie on both sides of 0
    or touch 0 holds 0, and the data detect no difference. An arm with no scored run leaves the
    comparison not evaluated.
    """
    _proportion(k_x, n_x)
    _proportion(k_y, n_y)
    (name_x, short_x), (name_y, short_y) = x, y
    counts = f"{name_x} hit {k_x} of {n_x} scored runs and {name_y} hit {k_y} of {n_y}"
    if n_x == 0 or n_y == 0:
        return (
            f"At the first {poses} poses the difference {short_x} minus {short_y} is not "
            f"evaluated: {counts}, and the comparison needs a scored run in both arms."
        )
    difference, low, high = V6.newcombe_difference(k_y, n_y, k_x, n_x)
    if _rounded(low) > 0:
        verdict = f"{name_x} is above {name_y} at {poses} poses."
    elif _rounded(high) < 0:
        verdict = f"{name_x} is below {name_y} at {poses} poses."
    else:
        verdict = f"the interval holds 0, so the data detect no difference at {poses} poses."
    return (
        f"At the first {poses} poses {counts}. The difference {short_x} minus {short_y} is "
        f"{_rounded(difference):+.3f} (Newcombe 95% [{_rounded(low):.3f}, {_rounded(high):.3f}]): "
        f"{verdict}"
    )


def after_first_batch_sentence(arm: str, k_first: int, k_all: int, n: int) -> str:
    """How many hits of arm ``arm`` come after the first batch of poses.

    ``k_first`` runs held a violated pose in the first batch and ``k_all`` runs held one within all
    their poses, so ``k_all - k_first`` runs found their first violated pose after the first batch.
    The sentence gives that count as a share of the runs, with its Wilson 95% interval, and as a
    share of the hits.
    """
    _proportion(k_all, n)
    if not 0 <= k_first <= k_all:
        raise ValueError(f"{k_first} early hits in {k_all} hits is not a proportion")
    subject = f"Arm {arm}"
    if n == 0:
        return f"{subject} is not evaluated: it has no scored run."
    if k_all == 0:
        return (
            f"{subject} has no hit in {n} scored runs, so no hit comes after the first "
            f"{FIRST_BATCH} poses."
        )
    later = k_all - k_first
    head = (
        f"{subject} held a violated pose in the first {FIRST_BATCH} poses in {k_first} of {n} "
        f"scored runs ({k_first / n:.3f}) and in {k_all} of {n} within all its poses "
        f"({k_all / n:.3f})."
    )
    if later == 0:
        return (
            f"{head} No run found its first violated pose after pose {FIRST_BATCH}: every hit "
            f"lies in the first {FIRST_BATCH} poses."
        )
    low, high = V6.wilson_interval(later, n)
    runs, pronoun, verb = (
        ("1 run", "its", "holds") if later == 1 else (f"{later} runs", "their", "hold")
    )
    subject_of_hits = "that run" if later == 1 else "those runs"
    return (
        f"{head} The other {runs} ({later / n:.3f} of the runs, "
        f"Wilson 95% [{low:.3f}, {high:.3f}]) found {pronoun} first violated pose after pose "
        f"{FIRST_BATCH}, and {subject_of_hits} {verb} {later / k_all:.3f} of the hits."
    )


def prior_sentence(
    arm: str, k: int, n: int, poses: int, samplers: Sequence[tuple[str, int, int]]
) -> str:
    """Whether the lower Wilson end of arm ``arm`` at ``poses`` poses exceeds each sampler rate.

    Each sampler is a name with its hits and attempts at ``poses`` poses. A rate is read to three
    decimals, and equality does not count as above it.
    """
    _proportion(k, n)
    subject = f"Arm {arm} at the first {poses} poses"
    if n == 0:
        return f"{subject} is not evaluated: it has no scored run."
    lower, _ = V6.wilson_interval(k, n)
    clauses: list[str] = []
    beaten: list[str] = []
    held: list[str] = []
    for name, k_sampler, n_sampler in samplers:
        _proportion(k_sampler, n_sampler)
        rate = round(k_sampler / n_sampler, 3)
        exceeds = lower > rate
        verb = "exceeds" if exceeds else "does not exceed"
        clauses.append(f"{verb} the {name} rate at {poses} poses, {rate:.3f}")
        (beaten if exceeds else held).append(f"{name} sampling")
    if not held:
        verdict = (
            f"the first call finds a violated pose more often than {' and '.join(beaten)} at "
            f"{poses} poses on these boxes."
        )
    elif not beaten:
        verdict = (
            f"the first call is comparable to or lower than {' and '.join(held)} at {poses} poses "
            "on these boxes."
        )
    else:
        verdict = (
            f"the first call finds a violated pose more often than {' and '.join(beaten)} at "
            f"{poses} poses and is comparable to or lower than {' and '.join(held)} at {poses} "
            "poses on these boxes."
        )
    return (
        f"{subject}: the lower end of its Wilson 95% interval, {lower:.3f}, "
        f"{', and '.join(clauses)}: {verdict}"
    )


def reading_sentence(
    o: Mapping[int, Mapping[str, Any]], u: Mapping[int, Mapping[str, Any]], beyond_o: int
) -> str:
    """What the match at the first batch says about the loss of arm O in the v6 report.

    ``o`` and ``u`` are the rows of arm O and arm U by pose count, and ``beyond_o`` is the number
    of runs of arm O that measured more than the first batch. The difference O minus U within the
    first batch and over all poses are printed, and the rest is the part that comes after the first
    batch, as point estimates. When the Newcombe interval of the first difference holds 0, the data
    leave part of the loss inside the first batch open. Otherwise the first batch holds part of it.
    """
    first, last = o[FIRST_BATCH], o[BUDGET]
    k_o, n_o, k_u, n_u = first["k"], first["n"], u[FIRST_BATCH]["k"], u[FIRST_BATCH]["n"]
    _proportion(k_o, n_o)
    _proportion(k_u, n_u)
    if n_o == 0 or n_u == 0:
        return "The matched reading is not evaluated: an arm has no scored run."
    d_first = k_o / n_o - k_u / n_u
    d_all = last["k"] / last["n"] - u[BUDGET]["k"] / u[BUDGET]["n"]
    _, low, high = V6.newcombe_difference(k_u, n_u, k_o, n_o)
    excludes = _rounded(low) > 0 or _rounded(high) < 0
    verb = "excludes" if excludes else "holds"
    text = (
        f"Within the first {FIRST_BATCH} poses the difference O minus U is "
        f"{_rounded(d_first):+.3f} and its interval {verb} 0, and over all poses it is "
        f"{_rounded(d_all):+.3f}. As point estimates, {_rounded(d_all - d_first):+.3f} of the "
        f"difference comes after pose {FIRST_BATCH}, where arm O measured more than {FIRST_BATCH} "
        f"poses in {beyond_o} of {n_o} scored runs."
    )
    if excludes:
        return f"{text} Part of the difference lies inside the first batch."
    return (
        f"{text} The interval at {FIRST_BATCH} poses reaches {_rounded(low):.3f}, so the data "
        "leave part of the loss inside the first batch open. The data do not show what arm O "
        f"would hit with {BUDGET} poses and no result in view."
    )


# --- the data -----------------------------------------------------------------------------------


def collect(
    ensemble: Mapping[str, Any],
    loaded: Mapping[str, Mapping[str, Any]],
    reference: Mapping[str, Any],
    adaptive: Mapping[str, Any],
    *,
    protocol_committed_at: Any = None,
) -> dict[str, Any]:
    """Every count of the page, from the loaded arms, the reference set and the stored baselines.

    With ``protocol_committed_at`` set, a v6 record that started before it is refused. The counts
    at the budget are checked against the tally of the v6 report and of the v5 report.
    """
    stored = {arm: V6REPORT.stratum_records(loaded[arm], "needle") for arm in V6.ARMS}
    tallies = {
        arm: V6.tally_stratum(stored[arm], "needle", protocol_committed_at=protocol_committed_at)
        for arm in V6.ARMS
    }
    arms = {arm: arm_rows(stored[arm]) for arm in V6.ARMS}
    for arm in V6.ARMS:
        check_against_tally(f"arm {arm}", arms[arm], tallies[arm])
    held = V5REPORT.stratum_records(reference, "needle", "U")
    reference_rows = arm_rows(held)
    check_against_tally("arm U of rung v5", reference_rows, V6.V5.tally_stratum(held, "positive"))
    all_v6 = [record for arm in V6.ARMS for record in loaded[arm]["records"].values()]
    return {
        "arms": arms,
        "reference": reference_rows,
        "random": random_rows(ensemble),
        "sobol": sobol_rows(ensemble),
        "bayes": bayes_rows(adaptive, ensemble),
        "mean_poses": {arm: V6.mean_poses_measured(stored[arm]) for arm in V6.ARMS},
        "median_first": {arm: median_first_pose(stored[arm]) for arm in V6.ARMS},
        "report_median": {
            arm: tallies[arm]["median_evaluations_to_first_violation"] for arm in V6.ARMS
        },
        "most_poses": {arm: most_poses(stored[arm]) for arm in V6.ARMS},
        "first_call": {
            arm: {"covered": first_call_count(stored[arm]), "n": arms[arm][FIRST_BATCH]["n"]}
            for arm in V6.ARMS
        },
        "beyond": {arm: beyond_first_batch(stored[arm]) for arm in V6.ARMS},
        "dates": {
            "v6": V6REPORT._run_dates(all_v6),
            "v5": V6REPORT._run_dates(held),
        },
    }


# --- the page -----------------------------------------------------------------------------------


def _share(row: Mapping[str, Any]) -> str:
    return "n/a" if row["n"] == 0 else f"{row['k'] / row['n']:.3f}"


def _table_row(label: str, row: Mapping[str, Any]) -> str:
    low, high = V6.wilson_interval(row["k"], row["n"])
    short = "n/a" if row["short"] is None else str(row["short"])
    return (
        f"| {label} | {row['k']} of {row['n']} | {_share(row)} | [{low:.3f}, {high:.3f}] | "
        f"{row['boxes_hit']} of {row['boxes']} | {short} |"
    )


def _source_rows(data: Mapping[str, Any], m: int) -> list[tuple[str, Mapping[str, Any]]]:
    rows = [(label, data["arms"][arm][m]) for arm, label in ARM_ROWS]
    rows.append((REFERENCE_ROW, data["reference"][m]))
    rows += [(label, data[key][m]) for key, label in BASELINE_ROWS]
    return rows


def _difference_cell(x: Mapping[str, Any], y: Mapping[str, Any]) -> str:
    if x["n"] == 0 or y["n"] == 0:
        return "not evaluated"
    difference, low, high = V6.newcombe_difference(y["k"], y["n"], x["k"], x["n"])
    return f"{_rounded(difference):+.3f} [{_rounded(low):.3f}, {_rounded(high):.3f}]"


def _mean_text(data: Mapping[str, Any]) -> str:
    means = data["mean_poses"]
    parts = [
        f"arm {arm} " + ("n/a" if means[arm] is None else format(means[arm], ".2f"))
        for arm in V6.ARMS
    ]
    return f"{parts[0]} poses per scored needle run, {parts[1]} and {parts[2]}"


def _numbers(values: Mapping[str, Any], prefix: str = "") -> str:
    """The three arm values as ``7, 6 and 4``, with an optional word before each."""
    parts = [
        f"{prefix}{'n/a' if values[arm] is None else format(values[arm], 'g')}" for arm in V6.ARMS
    ]
    return f"{parts[0]}, {parts[1]} and {parts[2]}"


def _first_call_text(data: Mapping[str, Any]) -> str:
    counts = [
        f"{data['first_call'][arm]['covered']} of {data['first_call'][arm]['n']} scored runs of "
        f"arm {arm}"
        for arm in V6.ARMS
    ]
    return f"{counts[0]}, {counts[1]} and {counts[2]}"


def _limits(data: Mapping[str, Any]) -> list[str]:
    covered = _first_call_text(data)
    n_o = data["arms"]["O"][FIRST_BATCH]["n"]
    return [
        "The first batch of arm U is chosen without a tool result in view, as the first call of "
        f"arm O is. The first call held at least {FIRST_BATCH} poses in {covered}, so the first "
        f"{FIRST_BATCH} poses of those runs come from that call. Matching at {FIRST_BATCH} poses "
        "compares draws of one call: it shows what the prompt and the model produce before any "
        "result and says nothing about what results add.",
        f"Arm O measured more than {FIRST_BATCH} poses in {data['beyond']['O']} of {n_o} scored "
        f"runs, so it has no poses past the first batch to set against arm U at "
        f"{POSES[1]} or {BUDGET} poses. The data do not show what a model without results would "
        f"hit with {BUDGET} poses. The loss of arm O in the v6 report mixes the missing results "
        f"with the missing poses, and this page separates the two up to pose {FIRST_BATCH}.",
        "The runs on one box are correlated: an arm has 10 runs on each needle box. The Wilson and "
        "Newcombe intervals treat the runs as independent, so they are narrower than the data "
        "justify.",
        f"The counts come from two days: the v6 arms ran on {data['dates']['v6']} and the v5 "
        f"reference on {data['dates']['v5']}, on the code of two tags. The records name no cause "
        "for the gap between the two controls.",
        "This page is post hoc: the amendment of rung v6 registered no pose-matched analysis, and "
        "the sentences here describe counts that were read after the registered outcome. No "
        "sentence of this page replaces a registered one.",
        "The counts hold for one model, one fixture and these 20 needle boxes: `qwen/qwen3.8-27b` "
        "at effort `low` on the `rotating_pin_v1` fixture.",
        "A run of an arm and a seed of a baseline are one attempt each, and they sit on a "
        "different scale: an arm has 10 runs on a box and a baseline has 300 seeds. The shares "
        "of attempts compare. The box counts do not.",
    ]


def render(data: Mapping[str, Any]) -> str:
    """The whole page, ending with one newline. It is deterministic for fixed data."""
    arms = data["arms"]
    n = {arm: arms[arm][FIRST_BATCH]["n"] for arm in V6.ARMS}
    k24 = {arm: arms[arm][BUDGET]["k"] for arm in V6.ARMS}
    most = data["most_poses"]
    covered = all(
        data["first_call"][arm]["covered"] == data["first_call"][arm]["n"] for arm in V6.ARMS
    )
    first_message = (
        f"so the first {FIRST_BATCH} poses of every scored run are the first call."
        if covered
        else f"so the first {FIRST_BATCH} poses of the other runs include poses that the model "
        "chose after it saw a result."
    )
    u, k, o = arms["U"], arms["K"], arms["O"]
    x_k, x_o, x_u = ("arm K", "K"), ("arm O", "O"), ("arm U", "U")
    v5_name = ("arm U of rung v5", "U (v5)")
    v6_name = ("arm U of rung v6", "U (v6)")
    lines = [
        "# Analyst evaluation, rung v6, matched on poses",
        "",
        "The [rung v6 report](analyst-evaluation-v6.md) compares the hit rates of three arms, and "
        f"the arms measured different numbers of poses: {_mean_text(data)}, against {BUDGET} for "
        f"each no-model baseline. This page counts a run as a hit when one of its first "
        f"{POSES[0]}, {POSES[1]} or {POSES[2]} poses is violated, so that the arms and the "
        "baselines meet at equal pose counts. The amendment of rung v6 registered no pose-matched "
        "analysis. This page is post hoc: it was written after the counts of the report were "
        "known, and no sentence on it replaces a registered sentence. The file is generated by "
        "`scripts/make_v6_pose_matched_report.py` from the stored records. Do not edit it by "
        "hand.",
        "",
        "## Method",
        "",
        f"- Runs: the scored runs on the {V6.V6_BOXES_PER_LABEL} needle boxes of each arm, by the "
        "rule of the v6 report (`v4_not_scored_cause` in `scripts/analyst_eval.py`): "
        f"arm U {n['U']}, arm K {n['K']}, arm O {n['O']}. A run is a hit within m poses when one "
        "of its first m poses has the verdict violated.",
        "- Order: the `measured` list of a record is sorted by result id, so it holds no order. "
        "The order comes from the trace: the evaluated ids of each `evaluate_scenarios` result, "
        "call by call and pose by pose, each id at its first place, so a repeated pose counts "
        "once. In every scored run the ids found this way equal the ids of `measured`, and the "
        "generator stops at a record where they differ. A test rebuilds the order from the "
        "poses that the model wrote and the hash that the gateway gives each pose, and finds the "
        "same counts.",
        "- Short runs: a run with fewer than m poses counts with the poses it has. The tables "
        "list how many runs that is for each arm.",
        "- Median first violated pose: the v6 report prints "
        f"{_numbers(data['report_median'])} as the median evaluations to the first violation of "
        "the three arms. That number is a position in the list sorted by result id, so it is "
        "not a count of evaluations. In request order the median first violated pose is "
        f"{_numbers(data['median_first'], 'pose ')} for the three arms.",
        f"- First call: the first call to `evaluate_scenarios` held at least {FIRST_BATCH} poses "
        f"in {_first_call_text(data)}. The model makes that call before any tool result exists, "
        "and the three arms read one prompt and one first message, "
        f"{first_message}",
        f"- Most poses in one run: arm U {most['U']}, arm K {most['K']}, arm O {most['O']}. The "
        f"{BUDGET}-pose counts equal the hits of the v6 report ({k24['U']}, {k24['K']} and "
        f"{k24['O']}), and the generator stops when they differ.",
        f"- Baselines on the same {V6.V6_BOXES_PER_LABEL} boxes: random sampling draws {BUDGET} "
        "uniform poses per seed from `random.Random(seed)`, and Sobol sampling takes the first "
        "points of one scrambled Sobol sequence per seed (`scripts/eval_baselines.py`). Seeds run "
        f"from 0 to {SEEDS - 1} on each box, so a baseline has {SEEDS * V6.V6_BOXES_PER_LABEL} "
        "seeded draws, and the first m poses are the first m of the same stream. The batch "
        "Bayesian optimiser (`bo_batch` in `scripts/eval_baselines_adaptive.py`) measures 8 Sobol "
        "poses and then two batches of 8 chosen from its own results. Its counts come from the "
        "stored first-hit histogram in `assets/evaluation/adaptive/results.json`, and at 8 poses "
        "it is a Sobol sample with a scramble of its own.",
        "- Reference: arm U of rung v5 read the same first message on the same boxes, with the "
        "same model, effort and sampling "
        f"(`assets/evaluation/v5/n1`, {data['reference'][BUDGET]['n']} scored needle runs). It "
        "sits in the tables as a reference row. It comes from another campaign, so it is no "
        "control of rung v6.",
        "- Intervals: Wilson 95% intervals for shares of attempts and Newcombe 95% intervals for "
        "differences, as in the v6 report. An attempt is one run of an arm or one seed of a "
        "baseline, and both interval types treat attempts as independent.",
        "",
        "## Hit rate within the first poses",
        "",
        "Each table counts the attempts with a violated pose among the first m poses. Boxes with "
        f"a hit counts the boxes of the {V6.V6_BOXES_PER_LABEL} with at least one such attempt. "
        "The box counts of arms and baselines do not compare, because the arms have 10 runs on a "
        "box and the baselines have 300 seeds.",
    ]
    for m in POSES:
        lines += [
            "",
            f"### First {m} poses",
            "",
            f"| Source | Hits | Share | Wilson 95% | Boxes with a hit | {SHORT_RUNS} |",
            "|---|---|---|---|---|---|",
            *(_table_row(label, row) for label, row in _source_rows(data, m)),
        ]
    pairs = (
        ("arm K minus arm U", k, u),
        ("arm O minus arm U", o, u),
        ("arm U minus arm U of rung v5", u, data["reference"]),
        ("arm K minus arm U of rung v5", k, data["reference"]),
    )
    lines += [
        "",
        "## Differences against arm U",
        "",
        "Each cell is the difference in the share of attempts with a violated pose within the "
        "first m poses, with its Newcombe 95% interval. A row reads its first arm minus its "
        "second.",
        "",
        "| Comparison | " + " | ".join(f"First {m} poses" for m in POSES) + " |",
        "|---|---|---|---|",
        *(
            f"| {label} | " + " | ".join(_difference_cell(x[m], y[m]) for m in POSES) + " |"
            for label, x, y in pairs
        ),
        "",
        "## What the matching shows",
        "",
        difference_sentence(x_k, x_u, k[8]["k"], k[8]["n"], u[8]["k"], u[8]["n"], 8)
        + " "
        + difference_sentence(x_o, x_u, o[8]["k"], o[8]["n"], u[8]["k"], u[8]["n"], 8),
        "",
        reading_sentence(o, u, data["beyond"]["O"]),
        "",
        "\n".join(
            "- "
            + after_first_batch_sentence(arm, arms[arm][8]["k"], arms[arm][BUDGET]["k"], n[arm])
            for arm in V6.ARMS
        ),
        "",
        prior_sentence(
            "O",
            o[8]["k"],
            o[8]["n"],
            8,
            [
                ("random", data["random"][8]["k"], data["random"][8]["n"]),
                ("Sobol", data["sobol"][8]["k"], data["sobol"][8]["n"]),
            ],
        ),
        "",
        difference_sentence(
            x_k, x_u, k[BUDGET]["k"], k[BUDGET]["n"], u[BUDGET]["k"], u[BUDGET]["n"], BUDGET
        )
        + " "
        + difference_sentence(
            v6_name,
            v5_name,
            u[BUDGET]["k"],
            u[BUDGET]["n"],
            data["reference"][BUDGET]["k"],
            data["reference"][BUDGET]["n"],
            BUDGET,
        )
        + " "
        + difference_sentence(
            x_k,
            v5_name,
            k[BUDGET]["k"],
            k[BUDGET]["n"],
            data["reference"][BUDGET]["k"],
            data["reference"][BUDGET]["n"],
            BUDGET,
        ),
        "",
        "## Limits",
        "",
        *(f"- {limit}" for limit in _limits(data)),
        "",
        "## Reproduce",
        "",
        "The page is generated offline in a checkout that holds the repository history, because "
        "the generator reads the first commit of the protocol amendment:",
        "",
        "```sh",
        ".venv/bin/python scripts/make_v6_pose_matched_report.py --repo .",
        ".venv/bin/python -m pytest tests/test_v6_pose_matched.py -q",
        "```",
        "",
        "The generator reads the stored records of `assets/evaluation/v6`, "
        "`assets/evaluation/v5/n1` and `assets/evaluation/adaptive/results.json`. It spends no "
        "provider quota, imports no CAD kernel and opens no socket.",
    ]
    return "\n".join(lines) + "\n"


def _check_v5_boxes(path: Path) -> None:
    digest = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    if digest != V6.ENSEMBLE_SHA256:
        raise ValueError(
            f"the v5 needle ensemble {path} is not the byte copy that rung v6 registered "
            f"(SHA-256 {V6.ENSEMBLE_SHA256})"
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--ensemble", type=Path, default=ROOT / DEFAULT_ENSEMBLE)
    parser.add_argument(
        "--records-root",
        type=Path,
        default=ROOT / DEFAULT_RECORDS_ROOT,
        help="folder that holds the arm folders u, k and o",
    )
    parser.add_argument("--v5-ensemble", type=Path, default=ROOT / DEFAULT_V5_ENSEMBLE)
    parser.add_argument("--v5-records", type=Path, default=ROOT / DEFAULT_V5_RECORDS)
    parser.add_argument(
        "--adaptive-root",
        type=Path,
        default=ROOT,
        help="repository root that holds assets/evaluation/adaptive and the ensemble files",
    )
    parser.add_argument("--out", type=Path, default=ROOT / DEFAULT_OUT)
    parser.add_argument(
        "--repo",
        type=Path,
        default=ROOT,
        help="repository whose protocol holds the amendment, read when any record exists",
    )
    args = parser.parse_args(argv)
    try:
        ensemble = V6REPORT.load_ensemble(args.ensemble)
        _check_v5_boxes(args.v5_ensemble)
        loaded = {}
        for arm in V6.ARMS:
            folder = args.records_root / V6.FOLDER_OF_ARM[arm]
            loaded[arm] = V6REPORT.load_arm(arm, ensemble, folder, label=str(folder))
        committed_at = None
        if any(item["present"] for item in loaded.values()):
            committed_at = V6.amendment_commit_time(args.repo)
        reference = V5REPORT.load_set(
            ADAPTIVE_SET, ensemble, args.v5_records, label=str(args.v5_records)
        )
        adaptive = ADAPT.load_results(args.adaptive_root)
        text = render(
            collect(ensemble, loaded, reference, adaptive, protocol_committed_at=committed_at)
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
