# SPDX-License-Identifier: EUPL-1.2
"""Generate ``docs/analyst-baselines-adaptive.md`` from the stored adaptive-baseline results.

The page compares the analyst of rungs v4 and v5 with four no-model optimisers that read their own
results: differential evolution, batch and sequential Bayesian optimisation and a multistart
Nelder-Mead search (``scripts/eval_baselines_adaptive.py``). The generator is offline and
deterministic. It reads ``assets/evaluation/adaptive/results.json``, checks it against the settings
and the ensemble files, reuses the Wilson interval and the registered sentences of
``scripts/analyst_eval_v5.py`` and ``scripts/analyst_eval.py`` and writes the same bytes for the
same input. It imports no CAD kernel, opens no socket and calls no model.

    .venv/bin/python scripts/make_adaptive_baselines_report.py

``--recompute`` measures every baseline again, stores the results and then writes the page.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import statistics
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


AD = _sibling("eval_baselines_adaptive")
V5 = _sibling("analyst_eval_v5")
EV = V5.EV

DEFAULT_RESULTS = Path("assets/evaluation/adaptive/results.json")
DEFAULT_OUT = Path("docs/analyst-baselines-adaptive.md")
BOXES_PER_SET = 40
V4_DATE = "2026-12-03"
V4_EFFORT = "low"
# How long the full recomputation took, from the run that stored the committed results.
RECOMPUTE_NOTE = "3 minutes 28 seconds with 4 workers on the development laptop"

# The analyst numbers, copied from the committed reports and checked against them by a test.
# ``per_box`` is the number of runs that the registered plan gives each box.
ANALYST: dict[str, dict[str, Any]] = {
    "n1": {
        "stratum": "n1 needle",
        "source": "docs/analyst-evaluation-v5.md",
        "per_box": 5,
        "arms": {
            "S": {
                "name": "analyst arm S",
                "prompt": "prompt of the tag eval-v4",
                "k": 86,
                "n": 97,
                "boxes_hit": 20,
                "boxes": 20,
                "median": 11.0,
            },
            "U": {
                "name": "analyst arm U",
                "prompt": "prompt of the tag eval-v5",
                "k": 77,
                "n": 97,
                "boxes_hit": 20,
                "boxes": 20,
                "median": 7.0,
            },
        },
    },
    "e1": {
        "stratum": "e1 positive",
        "source": "docs/analyst-evaluation-v5.md",
        "per_box": 5,
        "arms": {
            "S": {
                "name": "analyst arm S",
                "prompt": "prompt of the tag eval-v4",
                "k": 83,
                "n": 96,
                "boxes_hit": 19,
                "boxes": 20,
                "median": 3.0,
            },
            "U": {
                "name": "analyst arm U",
                "prompt": "prompt of the tag eval-v5",
                "k": 82,
                "n": 97,
                "boxes_hit": 19,
                "boxes": 20,
                "median": 3.5,
            },
        },
    },
    "v4": {
        "stratum": "cell C positives",
        "source": "docs/analyst-evaluation.md",
        "per_box": 3,
        "arms": {
            "C": {
                "name": "analyst cell C",
                "prompt": "prompt of the tag eval-v4",
                "k": 47,
                "n": 52,
                "boxes_hit": 19,
                "boxes": 20,
                "median": 5.0,
            },
        },
    },
}

SET_HEADINGS = {
    "n1": ("n1 needle boxes", "n1 near-miss boxes"),
    "e1": ("e1 positive boxes", "e1 negative boxes"),
    "v4": ("v4 cell C positive boxes", "v4 cell C negative boxes"),
}
SET_NOTES = {
    "n1": "20 needle boxes (label positive) and 20 near-miss boxes (label negative). This set "
    "carries the claim that the analyst is above the baselines.",
    "e1": "20 positive and 20 negative boxes drawn at random.",
    "v4": "20 positive and 20 negative boxes drawn at random. The analyst ran on the prompt of "
    "the tag eval-v4 and the record counts come from cell C of rung v4.",
}
SHAPE_LABEL = {"batches of 8": "batches of 8", "sequential": "one pose per step"}
REFERENCE_SHAPE = "non-adaptive"
BATCH_METHODS = tuple(m for m in AD.METHODS if AD.SHAPE[m] == "batches of 8")


# --- reading the stored results ---


def check_results(results: Mapping[str, Any]) -> None:
    """Refuse results from other settings, a set of the wrong size or a hit on a negative box."""
    if results.get("schema") != AD.SCHEMA:
        raise ValueError(f"the results have schema {results.get('schema')!r}, expected {AD.SCHEMA}")
    seeds = results["config"]["seeds"]
    if results["config"] != AD.config(seeds) or results["config_sha256"] != AD.config_sha256(seeds):
        raise ValueError(
            "the results come from other settings than the ones in "
            "scripts/eval_baselines_adaptive.py: recompute them"
        )
    for set_id in AD.SETS:
        item = results["sets"][set_id]
        if len(item["boxes"]) != BOXES_PER_SET:
            raise ValueError(
                f"set {set_id} holds {len(item['boxes'])} boxes, its ensemble holds "
                f"{BOXES_PER_SET} boxes"
            )
        for row in item["boxes"]:
            AD.assert_no_negative_hit(row)


def load_results(root: Path = ROOT, path: Path | None = None) -> dict[str, Any]:
    """Read the stored results, check each ensemble file against its hash and check the results."""
    source = Path(path) if path is not None else Path(root) / DEFAULT_RESULTS
    results: dict[str, Any] = json.loads(source.read_text(encoding="utf-8"))
    for set_id, relative in AD.SETS.items():
        digest = hashlib.sha256((Path(root) / relative).read_bytes()).hexdigest()
        if results["sets"][set_id]["ensemble_sha256"] != digest:
            raise ValueError(
                f"the ensemble file {relative} changed since the results were made: recompute them"
            )
    check_results(results)
    return results


# --- the numbers of the page ---


def _rows(results: Mapping[str, Any], set_id: str, label: str) -> list[Mapping[str, Any]]:
    return [row for row in results["sets"][set_id]["boxes"] if row["label"] == label]


def pooled(rows: Sequence[Mapping[str, Any]], group: str, name: str) -> tuple[int, int]:
    """Hits and attempts of one method over the rows: every seed of every box is an attempt."""
    return (
        sum(row[group][name]["k"] for row in rows),
        sum(row[group][name]["n"] for row in rows),
    )


def median_of_counts(counts: Sequence[int]) -> float | None:
    """The median pose index (1 to 24) of a histogram, or ``None`` when it holds no hit."""
    poses = [index + 1 for index, count in enumerate(counts) for _ in range(count)]
    if not poses:
        return None
    middle = len(poses) // 2
    return float(poses[middle]) if len(poses) % 2 else (poses[middle - 1] + poses[middle]) / 2


def expected_boxes_hit(shares: Sequence[float], attempts: int) -> float:
    """Expected boxes with at least one hit in ``attempts`` independent tries, from box shares."""
    return sum(1.0 - (1.0 - share) ** attempts for share in shares)


def interval_sentence(analyst: tuple[float, float], baseline: tuple[float, float]) -> str:
    """Compare two Wilson intervals: a difference needs intervals that do not overlap."""
    if analyst[0] > baseline[1]:
        return "The Wilson intervals do not overlap: the analyst is above the baseline."
    if analyst[1] < baseline[0]:
        return "The Wilson intervals do not overlap: the analyst is below the baseline."
    return "The Wilson intervals overlap: no difference was detected."


def _number(value: float | None) -> str:
    return "n/a" if value is None else f"{value:g}"


def _small(value: float) -> str:
    """A small number as the text prints it elsewhere: ``1e-5``, not ``1e-05``."""
    return f"{value:g}".replace("e-0", "e-")


def _share(k: int, n: int) -> str:
    return f"{k / n:.3f}"


def _wilson(k: int, n: int) -> str:
    low, high = V5.wilson_interval(k, n)
    return f"[{low:.3f}, {high:.3f}]"


def _best(rows: Sequence[Mapping[str, Any]], methods: Sequence[str]) -> tuple[str, int, int]:
    """The method with the highest pooled share; a tie goes to the first in ``methods``."""
    best_name, best_k, best_n = methods[0], *pooled(rows, "methods", methods[0])
    for name in methods[1:]:
        k, n = pooled(rows, "methods", name)
        if k * best_n > best_k * n:
            best_name, best_k, best_n = name, k, n
    return best_name, best_k, best_n


# --- the tables ---


def _table(header: Sequence[str], rows: Sequence[Sequence[str]]) -> list[str]:
    lines = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    lines += ["| " + " | ".join(row) + " |" for row in rows]
    return lines


def _attempt_table(results: Mapping[str, Any], set_id: str) -> list[str]:
    rows = _rows(results, set_id, "positive")
    seeds = results["config"]["seeds"]
    per_box = ANALYST[set_id]["per_box"]
    body: list[list[str]] = []
    for arm in ANALYST[set_id]["arms"].values():
        body.append(
            [
                arm["name"],
                f"3 calls of {AD.BATCH} poses ({arm['prompt']})",
                f"{arm['k']} of {arm['n']}",
                _share(arm["k"], arm["n"]),
                _wilson(arm["k"], arm["n"]),
                f"{arm['boxes_hit']} of {arm['boxes']} scored boxes, {per_box} runs per box",
                "n/a",
                "n/a",
                _number(arm["median"]),
            ]
        )
    for name in (*AD.METHODS, *AD.REFERENCE_METHODS):
        adaptive = name in AD.METHODS
        group = "methods" if adaptive else "reference"
        k, n = pooled(rows, group, name)
        shares = [row[group][name]["k"] / row[group][name]["n"] for row in rows]
        with_hit = sum(1 for share in shares if share > 0)
        if adaptive:
            histogram = [0] * AD.BUDGET
            for row in rows:
                for index, count in enumerate(row["methods"][name]["first_hit_counts"]):
                    histogram[index] += count
            first = _number(median_of_counts(histogram))
            shape = SHAPE_LABEL[AD.SHAPE[name]]
            if name == "bo_seq":
                shape += ", upper bound"
        else:
            first, shape = "n/a", REFERENCE_SHAPE
        body.append(
            [
                f"`{name}`",
                shape,
                f"{k} of {n}",
                _share(k, n),
                _wilson(k, n),
                f"{with_hit} of {len(rows)}",
                f"{expected_boxes_hit(shares, per_box):.1f}",
                f"{min(shares):.3f} / {statistics.median(shares):.3f} / {max(shares):.3f}",
                first,
            ]
        )
    header = [
        "Method",
        "Interaction",
        "Hits",
        "Share",
        "Wilson 95%",
        f"Boxes with a hit in {seeds} seeds",
        f"Expected boxes with a hit in {per_box} attempts",
        "Per-box share min / median / max",
        "Median pose of first hit",
    ]
    return _table(header, body)


def _box_table(results: Mapping[str, Any], set_id: str) -> list[str]:
    names = (*AD.METHODS, *AD.REFERENCE_METHODS)
    body = []
    for row in _rows(results, set_id, "positive"):
        cells = [row["id"], f"{row['oracle_min_gap_mm']:.3f}"]
        for name in names:
            entry = row["methods" if name in AD.METHODS else "reference"][name]
            cells.append(f"{entry['k'] / entry['n']:.3f}")
        body.append(cells)
    return _table(["Box", "Oracle floor (mm)", *(f"`{name}`" for name in names)], body)


def _set_section(results: Mapping[str, Any], set_id: str) -> list[str]:
    item = results["sets"][set_id]
    positive_title = SET_HEADINGS[set_id][0]
    rows = _rows(results, set_id, "positive")
    best_name, best_k, best_n = _best(rows, AD.METHODS)
    low, high = V5.wilson_interval(best_k, best_n)
    seeds = results["config"]["seeds"]
    lines = [
        f"### {positive_title}",
        "",
        f"Ensemble `{item['ensemble']}` (seed {item['seed']}): {SET_NOTES[set_id]} The analyst "
        f"numbers come from `{ANALYST[set_id]['source']}`.",
        "",
        f"Attempts per method: {seeds} seeds on each of {len(rows)} boxes, {best_n} in all.",
        "",
        *_attempt_table(results, set_id),
        "",
        f"Best adaptive baseline: `{best_name}`, {best_k} of {best_n} attempts, share "
        f"{_share(best_k, best_n)}, Wilson 95% [{low:.3f}, {high:.3f}].",
        "",
        f"#### {positive_title}, hit share per box",
        "",
        *_box_table(results, set_id),
        "",
    ]
    return lines


def _negative_section(results: Mapping[str, Any]) -> list[str]:
    body = []
    for set_id in AD.SETS:
        rows = _rows(results, set_id, "negative")
        counts = [pooled(rows, "methods", name) for name in AD.METHODS]
        closest = min(row["methods"][name]["min_gap_mm"] for row in rows for name in AD.METHODS)
        body.append(
            [
                SET_HEADINGS[set_id][1],
                str(len(rows)),
                *(f"{k} of {n}" for k, n in counts),
                f"{closest:.3f}",
            ]
        )
    return _table(
        ["Set", "Boxes", *(f"`{name}`" for name in AD.METHODS), "Smallest gap measured (mm)"],
        body,
    )


# --- the claim sentences ---


def _claim_block(
    results: Mapping[str, Any], set_id: str, methods: Sequence[str], intro: str
) -> list[str]:
    rows = _rows(results, set_id, "positive")
    name, k_base, n_base = _best(rows, methods)
    base_interval = V5.wilson_interval(k_base, n_base)
    lines = [
        f"{intro} `{name}`, {k_base} of {n_base} attempts, share {_share(k_base, n_base)}, "
        f"Wilson 95% [{base_interval[0]:.3f}, {base_interval[1]:.3f}].",
        "",
    ]
    item = ANALYST[set_id]
    for arm, held in item["arms"].items():
        if set_id == "v4":
            sentence = EV.claim_rule(
                held["k"],
                held["n"],
                k_base / n_base,
                model=EV.MODEL_ID,
                effort=V4_EFFORT,
                date=V4_DATE,
                boxes=len(rows),
            )["sentence"]
        else:
            sentence = V5.baseline_sentence(
                arm, held["k"], held["n"], k_base / n_base, item["stratum"]
            )
        analyst_interval = V5.wilson_interval(held["k"], held["n"])
        lines += [f"{sentence} {interval_sentence(analyst_interval, base_interval)}", ""]
    return lines


def _claim_section(results: Mapping[str, Any]) -> list[str]:
    lines = [
        "The sentences below come from `baseline_sentence` in `scripts/analyst_eval_v5.py` and, "
        "for cell C of rung v4, from `claim_rule` in `scripts/analyst_eval.py`. Each compares "
        "the lower end of the analyst's Wilson 95% interval with the pooled share of the best "
        "baseline, to three decimals. The line after each sentence compares the two Wilson "
        "intervals, because the evaluation discipline requires non-overlapping intervals for a "
        "claim of a difference. The first block of each set uses the best of all four adaptive "
        "methods, `bo_seq` included. The second block uses the best method that works in "
        "batches of 8 like the analyst: `de24` or `bo_batch`.",
        "",
    ]
    for set_id in AD.SETS:
        lines += [f"### {SET_HEADINGS[set_id][0]}", ""]
        lines += _claim_block(results, set_id, AD.METHODS, "Best of the four adaptive methods:")
        lines += _claim_block(
            results, set_id, BATCH_METHODS, "Best of the methods that work in batches of 8:"
        )
    return lines


# --- the page ---


def _settings_table() -> list[str]:
    rows = [
        ("Poses per box and run", f"{AD.BUDGET}"),
        ("Seeds per box", f"0 to {AD.SEEDS - 1} ({AD.SEEDS})"),
        ("Batch size", f"{AD.BATCH}"),
        ("Candidates for the Bayesian methods", f"{AD.N_CANDIDATES} scrambled Sobol points"),
        ("Kernel lengths tried (box units)", ", ".join(f"{v:g}" for v in AD.LENGTH_SCALES)),
        ("Kernel jitter", _small(AD.JITTER)),
        ("Differential evolution population", f"{AD.DE_POPULATION}"),
        ("Differential evolution rounds", f"{AD.DE_GENERATIONS}"),
        ("Differential evolution crossover", f"{AD.DE_CROSSOVER}"),
        (
            "Differential evolution mutation factor",
            f"drawn from [{AD.DE_MUTATION[0]}, {AD.DE_MUTATION[1]}] once per round",
        ),
        ("Nelder-Mead starts", f"{AD.NM_STARTS}"),
        ("Poses per Nelder-Mead start", f"{AD.NM_START_BUDGET}"),
        ("Nelder-Mead first step (box units)", f"{AD.NM_STEP}"),
        ("Requirement", f"{AD.GEN.REQUIREMENT_MM} mm"),
        ("Ambiguity band", f"{_small(AD.GEN.AMBIGUITY_BAND_MM)} mm"),
    ]
    return _table(["Setting", "Value"], [[a, b] for a, b in rows])


def render(results: Mapping[str, Any]) -> str:
    """The whole page, ending with one newline. It is deterministic for fixed results."""
    check_results(results)
    seeds = results["config"]["seeds"]
    budget, batch = AD.BUDGET, AD.BATCH
    lines = [
        "# Adaptive no-model baselines",
        "",
        "This page measures four no-model optimisers that read their own results, on the boxes "
        "of the analyst evaluation. The file is generated by "
        "`scripts/make_adaptive_baselines_report.py` from "
        f"`{DEFAULT_RESULTS}`. Do not edit it by hand.",
        "",
        "## Purpose",
        "",
        "The analyst evaluation compares a language model with simple baselines: a declared "
        "grid, a scripted three-round procedure, seeded random sampling, Sobol sampling and a "
        "small differential evolution. The v5 report finds the analyst above those baselines on "
        "the needle boxes. A reader can answer that a stronger optimiser would close the gap: "
        "one that reads every gap it measures and chooses its next poses from those gaps. This "
        f"page measures four such optimisers on the boxes the analyst saw, under the analyst's "
        f"budget of {budget} poses per box. Code-written sentences say whether the claim holds "
        "against them.",
        "",
        "An attempt is one try on one box. A run of the analyst is one attempt and a seed of a "
        "baseline is one attempt: both are the same kind of unit. The tables compare the share "
        "of attempts whose smallest measured gap is below the requirement. Box counts appear as "
        "well. They depend on the number of attempts per box (5 or 3 analyst runs, "
        f"{seeds} seeds), so no sentence uses them. The attempt tables give the expected box "
        "count at the analyst's number of attempts per box, computed from the per-box shares, "
        "so a box count compares like with like.",
        "",
        "## Methods and exact configurations",
        "",
        "Every method follows the same rules:",
        "",
        "- The search space is the unit square of the box. The pose log maps it onto the angle "
        "and the offset by a straight-line scale.",
        f"- A run measures at most {budget} poses of one box. The pose log raises an error on "
        f"the {budget + 1}th. Every run used {budget}.",
        "- A run sees the gap of its own earlier poses. It sees no other seed, no other box and "
        "no model.",
        "- The pose log clips every point into the unit square before it measures, so every pose "
        "lies inside the box. Clipping happens in this one place.",
        f"- A hit is a smallest measured gap below the {AD.GEN.REQUIREMENT_MM} mm requirement by "
        f"more than the {_small(AD.GEN.AMBIGUITY_BAND_MM)} mm ambiguity band. The verifier "
        "calls such a pose `violated`, and `scripts/eval_baselines.py` uses the same rule.",
        "- The oracle is `reference_clearance_mm` through `make_eval_ensemble.gap_mm`. The "
        "kernel matches it to 1e-14 mm. No method calls the kernel.",
        f"- A run uses all {budget} poses even after a hit. The hit status stays the same.",
        f"- Seeds run from 0 to {seeds - 1}. A seed and a stream number feed the numpy "
        "`SeedSequence`. Each use has its own stream (the Sobol start, the candidates, "
        "differential evolution, the Nelder-Mead starts), so two methods never share draws.",
        "- Sobol points come from `scipy.stats.qmc.Sobol` with scrambling. The adaptive methods "
        "need numpy and two SciPy functions, `qmc.Sobol` and `special.ndtr`. The repository "
        "already pins both libraries.",
        "",
        *_settings_table(),
        "",
        f"- `de24` (batches of {batch}): differential evolution in three rounds of "
        f"{AD.DE_POPULATION}, {budget} poses in all. Round 1 is a Latin hypercube of "
        f"{AD.DE_POPULATION} points. Rounds 2 and 3 each build {AD.DE_POPULATION} trial points "
        "from the population of the round before, with the best/1/bin strategy, so a round is a "
        "batch that sees none of its own results. A trial replaces its parent when its gap is "
        "no larger. The repository's differential evolution (`de_repo` below) has population 6 "
        "and four rounds. That does not fit three calls of 8, so `de24` takes its place in this "
        "comparison.",
        f"- `bo_batch` (batches of {batch}): batch Bayesian optimisation with the analyst's "
        f"interaction shape. Round 1 measures {batch} scrambled Sobol points. Rounds 2 and 3 "
        f"each pick {batch} points one at a time from {AD.N_CANDIDATES} scrambled Sobol "
        "candidates, choosing the highest expected improvement for a minimised gap. Inside a "
        "round the constant-liar rule applies: each pick joins the Gaussian process with the "
        "smallest gap measured so far as its pretended result. That lowers the variance around "
        "the pick and spreads the next picks out. The picks of a round see none of their own "
        "results.",
        "- `bo_seq` (one pose per step): the same Gaussian process and acquisition. It measures "
        f"{batch} Sobol points, then takes {budget - batch} steps of one pose each, {budget} "
        "poses in all. It sees the result of every pose before it picks the next one, which the "
        "analyst does not (the analyst sees three batches). It serves as an upper bound for "
        "adaptivity. It is not a fair match for the analyst.",
        "- Gaussian process: zero mean, unit variance after standardising the measured gaps, a "
        "radial basis kernel and a jitter on the diagonal. Each round or step picks the kernel "
        "length from the listed values by the highest log marginal likelihood of the poses "
        "measured so far. The code fits nothing else. The acquisition is expected improvement "
        "below the smallest standardised gap measured.",
        f"- `local_multistart` (one pose per step): {AD.NM_STARTS} Nelder-Mead starts of "
        f"{AD.NM_START_BUDGET} poses, {budget} poses in all. A start takes one scrambled Sobol "
        f"point as its first vertex and adds a step of {AD.NM_STEP} box units along the angle "
        "and along the offset for the other two vertices (a step towards the inside if it would "
        "leave the square). It then reflects, expands, contracts or shrinks until its poses run "
        "out.",
        "- `random`, `sobol` and `de_repo` come from `scripts/eval_baselines.py`: uniform random "
        "poses, scrambled Sobol poses and SciPy differential evolution with population 6 and 3 "
        "iterations. They do not read their results. The page runs them again on the positive "
        "boxes with the same seeds. The pooled counts of `random` and `sobol` equal the counts "
        "in the v4 and v5 reports, and the count of `de_repo` equals the one in the v4 report "
        "(the v5 report prints no differential evolution). This shows that the harness reads "
        "the same boxes and seeds as those reports. A test checks the equalities.",
        "",
        "## Results",
        "",
        "Each set shows the analyst numbers from the committed reports, then the baselines on "
        "the same boxes. The Wilson interval treats every attempt as independent. Attempts on "
        "one box are correlated, as the per-box tables show.",
        "",
    ]
    for set_id in AD.SETS:
        lines += _set_section(results, set_id)
    lines += [
        "## Negative boxes",
        "",
        "The oracle labels these boxes negative: no pose in their boxes has a gap below the "
        "requirement. A baseline hit there would disagree with the oracle. The generator stops "
        "with an error when any method reports a hit on a negative box, and the page renderer "
        "refuses stored results that hold one. No baseline hit one. Each cell counts hits over "
        f"{seeds} seeds on each of 20 boxes.",
        "",
        *_negative_section(results),
        "",
        "## Claim sentences",
        "",
        *_claim_section(results),
        "## Limits",
        "",
        "- The analytic oracle replaces the CAD kernel. The kernel matches it to 1e-14 mm on "
        "this fixture and no baseline calls the kernel, so a kernel failure cannot show up here.",
        "- The hyperparameters are fixed and not tuned per box. The kernel length comes from a "
        "grid of four values by marginal likelihood, and the other constants are common "
        "defaults. Nothing was tuned on these boxes. A tuned optimiser could score higher.",
        "- The page covers one fixture (the rotating pin), one model and two prompts. The three "
        "ensembles come from one generator. The result says nothing about other mechanisms.",
        "- The analyst numbers come from other runs, recorded in the committed reports on the "
        "dates they state. This page copies them and a test compares them with the reports. The "
        "baselines come from a separate measurement, so the two sides share the boxes and the "
        "oracle but no run.",
        "- The comparison sets a run of the analyst against a seed of a baseline. Each is one "
        "attempt on one box. The analyst has 52 to 97 scored runs per set and a baseline has "
        "6000 attempts, so the baseline intervals are narrow. Both intervals ignore the spread "
        "between boxes.",
        f"- The analyst used at most {budget} poses in three calls. `bo_seq` and "
        "`local_multistart` see every result before they choose the next pose. They serve as an "
        "upper bound for adaptivity and are not a fair match for the analyst.",
        "- The stored results round gaps to 9 decimals. A floating-point difference between "
        "processors could move a pick, and so a count, in a rare tie. The recomputation test "
        "compares the stored counts for equality.",
        "",
        "## Reproduction",
        "",
        "The page renders offline from the stored results in seconds:",
        "",
        "```sh",
        ".venv/bin/python scripts/make_adaptive_baselines_report.py",
        ".venv/bin/python -m pytest tests/test_eval_baselines_adaptive.py "
        "tests/test_make_adaptive_baselines_report.py -q",
        "```",
        "",
        f"The full recomputation measures every baseline again with {seeds} seeds, stores the "
        f"results and writes the page. It took {RECOMPUTE_NOTE}. No seed was dropped to fit the "
        "time. Its output must equal the committed files byte for byte:",
        "",
        "```sh",
        ".venv/bin/python scripts/make_adaptive_baselines_report.py --recompute --jobs 4",
        "git diff --exit-code assets/evaluation/adaptive/results.json "
        "docs/analyst-baselines-adaptive.md",
        "```",
        "",
        "The baselines use the analytic oracle and numpy. They spend no provider quota, open no "
        "socket and load no CAD kernel.",
    ]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--results", type=Path, default=ROOT / DEFAULT_RESULTS)
    parser.add_argument("--out", type=Path, default=ROOT / DEFAULT_OUT)
    parser.add_argument("--recompute", action="store_true", help="measure every baseline again")
    parser.add_argument("--jobs", type=int, default=4, help="workers of --recompute")
    args = parser.parse_args(argv)
    try:
        if args.recompute:
            fresh = AD.compute_results(ROOT, seeds=AD.SEEDS, jobs=args.jobs)
            args.results.parent.mkdir(parents=True, exist_ok=True)
            args.results.write_text(AD.render_results(fresh), encoding="utf-8")
        text = render(load_results(ROOT, args.results))
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    except Exception as exc:
        print(f"!! {type(exc).__name__}: {exc}")
        return 2
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
