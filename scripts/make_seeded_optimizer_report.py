# SPDX-License-Identifier: EUPL-1.2
"""Generate ``docs/analyst-seeded-optimizer.md`` from the stored results of the seeded simulation.

The page compares an optimiser that starts from the first call of the analyst with the analyst
alone and with the optimiser alone (``scripts/seeded_optimizer_sim.py``). The protocol section of
the page was committed before the simulation ran: the generator copies it unchanged from the page
it overwrites, and a test pins it to the registered digest. The generator is offline and
deterministic. It reads ``assets/evaluation/seeded/results.json``, checks it against the settings,
the ensembles, the stored analyst records, the committed adaptive baselines and the committed
analyst counts, and writes the same bytes for the same input. It imports no CAD kernel, opens no
socket and calls no model.

    .venv/bin/python scripts/make_seeded_optimizer_report.py

``--recompute`` runs the simulation again, stores the results and then writes the page.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import sys
from collections.abc import Mapping, Sequence
from fractions import Fraction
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


SIM = _sibling("seeded_optimizer_sim")
V5 = SIM.V5
ADAPT = SIM.ADAPT

DEFAULT_RESULTS = Path("assets/evaluation/seeded/results.json")
DEFAULT_OUT = Path("docs/analyst-seeded-optimizer.md")
PROTOCOL_HEADING = "## Protocol"
# How long the full simulation took, from the run that stored the committed results.
RECOMPUTE_NOTE = "about 3 minutes 20 seconds with 3 workers on the development laptop"

# The margin of the protocol: a difference is above it when the lower end of its Newcombe interval,
# read as printed to three decimals, is greater than 0.02. Equality does not count.
MARGIN = 0.02
VARIANT_NAMES = {"bo": "sequential Bayesian optimiser", "nm": "Nelder-Mead search"}
# The phrases of the protocol, word for word. ``{name}`` is a name from ``VARIANT_NAMES``.
ABOVE_BOTH = "the seeded {name} is above both the analyst alone and the {name} alone on these boxes"
ABOVE_OPTIMISER = (
    "the seeded {name} is above the {name} alone, and the data do not show it above the analyst "
    "alone"
)
ABOVE_ANALYST = (
    "the seeded {name} is above the analyst alone, and the data do not show it above the {name} "
    "alone"
)
ABOVE_NEITHER = (
    "the data do not show the seeded {name} above the analyst alone or above the {name} alone"
)
PRIOR_ABOVE = "the first call of the analyst gives the {name} more than 8 random poses do"
PRIOR_BELOW = "8 random poses give the {name} more than the first call of the analyst does"
PRIOR_EVEN = (
    "the data do not separate the first call of the analyst from 8 random poses as the start of "
    "the {name}"
)
SET_TITLES = {
    "n1": "v5 n1 needle boxes",
    "e1": "v5 e1 positive boxes",
    "v4": "v4 cell C positive boxes",
}
SET_LABELS = {"n1": "v5 n1 needle", "e1": "v5 e1 positive", "v4": "v4 cell C positive"}
SOURCE_LABELS = {"S": "arm S", "U": "arm U", "C": "cell C"}


# --- the protocol ---


def protocol_section(text: str) -> str:
    """The protocol section of a page: its heading up to the next second-level heading."""
    start = text.find(PROTOCOL_HEADING)
    if start < 0:
        raise ValueError(
            f"the page has no protocol section: no line starts with {PROTOCOL_HEADING}"
        )
    rest = text[start + 1 :]
    end = rest.find("\n## ")
    section = text[start:] if end < 0 else text[start : start + 1 + end]
    return section.rstrip("\n") + "\n"


# --- the outcome functions: pure, from counts ---


def rounded(value: float) -> float:
    """Three decimals, with no negative zero, so a tiny negative number prints as 0.000."""
    return round(value, 3) + 0.0


def above_margin(lower: float) -> bool:
    """Whether a lower end, read as printed to three decimals, is greater than the margin."""
    return Fraction(str(rounded(lower))) > Fraction(str(MARGIN))


def below_margin(upper: float) -> bool:
    """Whether an upper end, read as printed to three decimals, is less than minus the margin."""
    return Fraction(str(rounded(upper))) < -Fraction(str(MARGIN))


def _proportion(k: int, n: int) -> None:
    if n < 0 or not 0 <= k <= n:
        raise ValueError(f"{k} successes in {n} trials is not a proportion")


def _difference(base: tuple[int, int], seeded: tuple[int, int]) -> tuple[float, float, float]:
    """Seeded minus base with its Newcombe 95% interval, as the v5 script computes it."""
    return V5.newcombe_difference(base[0], base[1], seeded[0], seeded[1])


def _difference_text(difference: tuple[float, float, float]) -> str:
    value, lower, upper = difference
    return f"{rounded(value):+.3f} (Newcombe 95% [{rounded(lower):.3f}, {rounded(upper):.3f}])"


def outcome_sentence(
    name: str,
    stratum: str,
    source: str,
    hybrid: tuple[int, int],
    analyst: tuple[int, int],
    alone: tuple[int, int],
) -> str:
    """The sentence the protocol allows for one source and one optimiser, from the counts.

    ``hybrid``, ``analyst`` and ``alone`` are hits and attempts of the seeded optimiser, of the
    analyst alone and of the optimiser alone. Each difference is the seeded rate minus the rate of
    the comparator, with its Newcombe 95% interval. It is above the margin when the lower end, as
    printed to three decimals, is greater than 0.02. Two such tests pick one of four phrases. A
    count with no attempt leaves the outcome not evaluated.
    """
    for k, n in (hybrid, analyst, alone):
        _proportion(k, n)
    where = f"On the {stratum} boxes, with the first calls of {source}"
    if 0 in (hybrid[1], analyst[1], alone[1]):
        return (
            f"{where.replace('On', 'The outcome on', 1)}, is not evaluated for the seeded "
            f"{name}: the comparison needs at least one attempt in each of the three counts."
        )
    vs_analyst, vs_alone = _difference(analyst, hybrid), _difference(alone, hybrid)
    over_analyst, over_alone = above_margin(vs_analyst[1]), above_margin(vs_alone[1])
    if over_analyst and over_alone:
        phrase = ABOVE_BOTH
    elif over_alone:
        phrase = ABOVE_OPTIMISER
    elif over_analyst:
        phrase = ABOVE_ANALYST
    else:
        phrase = ABOVE_NEITHER
    return (
        f"{where}, the seeded {name} hit {hybrid[0]} of {hybrid[1]} attempts, the analyst alone "
        f"hit {analyst[0]} of {analyst[1]} scored runs and the {name} alone hit {alone[0]} of "
        f"{alone[1]} attempts. The difference seeded minus analyst alone is "
        f"{_difference_text(vs_analyst)}, and the difference seeded minus {name} alone is "
        f"{_difference_text(vs_alone)}. Read against the margin of {MARGIN:.2f}: "
        f"{phrase.format(name=name)}."
    )


def prior_sentence(
    name: str,
    stratum: str,
    source: str,
    hybrid: tuple[int, int],
    random_seeded: tuple[int, int],
) -> str:
    """The sentence the protocol allows for the first call against 8 random poses, from counts.

    The difference is the seeded rate minus the rate of the same optimiser seeded with 8 random
    poses. A lower end above the margin picks the first phrase, an upper end below minus the margin
    the second, and anything else the third. A count with no attempt leaves it not evaluated.
    """
    for k, n in (hybrid, random_seeded):
        _proportion(k, n)
    where = f"On the {stratum} boxes, with the first calls of {source}"
    if 0 in (hybrid[1], random_seeded[1]):
        return (
            f"{where.replace('On', 'The comparison with random poses on', 1)}, is not evaluated "
            f"for the seeded {name}: it needs at least one attempt in each count."
        )
    difference = _difference(random_seeded, hybrid)
    if above_margin(difference[1]):
        phrase = PRIOR_ABOVE
    elif below_margin(difference[2]):
        phrase = PRIOR_BELOW
    else:
        phrase = PRIOR_EVEN
    return (
        f"{where}, the seeded {name} hit {hybrid[0]} of {hybrid[1]} attempts and the {name} seeded "
        f"with 8 random poses hit {random_seeded[0]} of {random_seeded[1]} attempts. The "
        f"difference seeded minus random-seeded is {_difference_text(difference)}. Read against "
        f"the margin of {MARGIN:.2f}: {phrase.format(name=name)}."
    )


# --- reading the stored results ---


def check_results(results: Mapping[str, Any]) -> None:
    """Refuse results from other settings, other box counts or other seed counts."""
    if results.get("schema") != SIM.SCHEMA:
        raise ValueError(
            f"the results have schema {results.get('schema')!r}, expected {SIM.SCHEMA}"
        )
    if results.get("config") != SIM.config() or results.get("config_sha256") != SIM.config_sha256():
        raise ValueError(
            "the results come from other settings than the ones in "
            "scripts/seeded_optimizer_sim.py: recompute them"
        )
    for set_id in SIM.SETS:
        item = results["sets"][set_id]
        if any(row["n"] != SIM.SEEDS_PER_BOX for row in item["controls"]):
            raise ValueError(f"a control of set {set_id} ran other than {SIM.SEEDS_PER_BOX} seeds")
        if tuple(item["arms"]) != SIM.ARMS[set_id]:
            raise ValueError(f"set {set_id} holds the arms {tuple(item['arms'])}")
        for arm, held in item["arms"].items():
            for run in held["runs"]:
                if run["bo_n"] != SIM.SEEDS_PER_RUN[set_id]:
                    raise ValueError(
                        f"a run of set {set_id} arm {arm} ran {run['bo_n']} seeds, the "
                        f"protocol fixes {SIM.SEEDS_PER_RUN[set_id]} seeds per run"
                    )


def load_results(root: Path = ROOT, path: Path | None = None) -> dict[str, Any]:
    """Read the stored results and check every input they came from.

    The ensemble files must hash as they did, the scored records must give the same runs and the
    same first calls, the analyst counts must equal the committed counts, and the controls seeded
    with 8 Sobol poses must equal the committed counts of the sequential optimiser on every box.
    """
    source = Path(path) if path is not None else Path(root) / DEFAULT_RESULTS
    results: dict[str, Any] = json.loads(source.read_text(encoding="utf-8"))
    for set_id, relative in SIM.SETS.items():
        digest = hashlib.sha256((Path(root) / relative).read_bytes()).hexdigest()
        if results["sets"][set_id]["ensemble_sha256"] != digest:
            raise ValueError(
                f"the ensemble file {relative} changed since the results were made: recompute them"
            )
    check_results(results)
    adaptive = ADAPT.load_results(Path(root))
    for set_id in SIM.SETS:
        item = results["sets"][set_id]
        ensemble = json.loads((Path(root) / SIM.SETS[set_id]).read_text(encoding="utf-8"))
        runs = SIM.load_runs(Path(root), set_id, ensemble)
        for arm, held in item["arms"].items():
            _check_arm(set_id, arm, held, runs[arm])
        SIM.assert_reproduces_adaptive(set_id, item["controls"], adaptive)
    return results


def _check_arm(
    set_id: str, arm: str, held: Mapping[str, Any], fresh: Sequence[Mapping[str, Any]]
) -> None:
    where = f"set {set_id} arm {arm}"
    if [(r["box_id"], r["run"]) for r in held["runs"]] != [(r["box_id"], r["run"]) for r in fresh]:
        raise ValueError(
            f"the stored runs of {where} are not the scored records: {len(held['runs'])} runs "
            f"stored, {len(fresh)} scored in the records"
        )
    for stored, row in zip(held["runs"], fresh, strict=True):
        if stored["analyst_hit"] != row["analyst_hit"]:
            raise SIM.ReproductionError(
                f"the analyst alone differs from the record of {where} box {row['box_id']} run "
                f"{row['run']}"
            )
    SIM.assert_matches_analyst(set_id, arm, held["runs"])
    if held["first_calls_sha256"] != SIM.first_calls_sha256(fresh):
        raise ValueError(f"the first calls of {where} changed since the results were made")
    if held["provenance"] != SIM.provenance(fresh):
        raise ValueError(f"the provenance of {where} differs from the records")
    if held["check"] != SIM.compare_with_oracle([r for row in fresh for r in row["results"]]):
        raise ValueError(f"the oracle check of {where} differs from a recomputation")


# --- the numbers of the page ---


def _pooled(rows: Sequence[Mapping[str, Any]], key: str) -> int:
    return sum(int(row[key]) for row in rows)


def _cap(text: str) -> str:
    return text[0].upper() + text[1:]


def _share(k: int, n: int) -> str:
    return f"{k / n:.3f}"


def _wilson(k: int, n: int) -> str:
    low, high = V5.wilson_interval(k, n)
    return f"[{low:.3f}, {high:.3f}]"


def _difference_cell(base: tuple[int, int], seeded: tuple[int, int]) -> str:
    value, lower, upper = _difference(base, seeded)
    return f"{rounded(value):+.3f} [{rounded(lower):.3f}, {rounded(upper):.3f}]"


def _table(header: Sequence[str], rows: Sequence[Sequence[str]]) -> list[str]:
    lines = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    lines += ["| " + " | ".join(row) + " |" for row in rows]
    return lines


def _counts(item: Mapping[str, Any]) -> dict[str, Any]:
    """Every pooled count of one box set: the controls, and each source and optimiser."""
    controls = item["controls"]
    pooled: dict[str, Any] = {
        "n_controls": _pooled(controls, "n"),
        "eight_random": _pooled(controls, "eight_random"),
        "eight_sobol": _pooled(controls, "eight_sobol"),
    }
    for key in SIM.OPTIMISERS:
        for kind in SIM.SEEDINGS:
            pooled[f"{key}_{kind}"] = _pooled(controls, f"{key}_{kind}")
    sources: dict[str, Any] = {}
    for arm, held in item["arms"].items():
        rows = held["runs"]
        sources[arm] = {
            "runs": len(rows),
            "analyst": (sum(1 for r in rows if r["analyst_hit"]), len(rows)),
            "first_call": (sum(1 for r in rows if r["first_call_hit"]), len(rows)),
            "bo": (_pooled(rows, "bo_k"), _pooled(rows, "bo_n")),
            "nm": (sum(1 for r in rows if r["nm_hit"]), len(rows)),
        }
    pooled["sources"] = sources
    return pooled


def _hit_table(counts: Mapping[str, Any]) -> list[str]:
    body: list[list[str]] = []

    def row(label: str, unit: str, k: int, n: int) -> None:
        body.append([label, unit, f"{k} of {n}", _share(k, n), _wilson(k, n)])

    sources = counts["sources"]
    n_c = counts["n_controls"]
    for arm, found in sources.items():
        row(f"analyst alone, {SOURCE_LABELS[arm]}", "scored runs", *found["analyst"])
    for arm, found in sources.items():
        row(f"first call alone, {SOURCE_LABELS[arm]}", "scored runs", *found["first_call"])
    row("8 random poses alone", "attempts", counts["eight_random"], n_c)
    row("8 Sobol poses alone", "attempts", counts["eight_sobol"], n_c)
    for key, name in VARIANT_NAMES.items():
        for arm, found in sources.items():
            row(
                f"{_cap(name)} seeded with the first call, {SOURCE_LABELS[arm]}",
                "attempts" if key == "bo" else "scored runs",
                *found[key],
            )
        row(
            f"{_cap(name)} alone (seeded with 8 Sobol poses)",
            "attempts",
            counts[f"{key}_sobol"],
            n_c,
        )
        row(f"{_cap(name)} seeded with 8 random poses", "attempts", counts[f"{key}_random"], n_c)
    return _table(["Source", "Unit", "Hits", "Share", "Wilson 95%"], body)


def _difference_table(counts: Mapping[str, Any]) -> list[str]:
    body = []
    n_c = counts["n_controls"]
    for key, name in VARIANT_NAMES.items():
        for arm, found in counts["sources"].items():
            seeded = found[key]
            body.append(
                [
                    _cap(name),
                    SOURCE_LABELS[arm],
                    _difference_cell(found["analyst"], seeded),
                    _difference_cell((counts[f"{key}_sobol"], n_c), seeded),
                    _difference_cell((counts[f"{key}_random"], n_c), seeded),
                ]
            )
    header = ["Optimiser", "Source", "Analyst alone", "Optimiser alone", "Random-seeded"]
    return _table(header, body)


def _sentences(counts: Mapping[str, Any], set_id: str) -> list[str]:
    stratum = SET_TITLES[set_id].removesuffix(" boxes")
    n_c = counts["n_controls"]
    lines: list[str] = []
    for arm, found in counts["sources"].items():
        source = SOURCE_LABELS[arm]
        for key, name in VARIANT_NAMES.items():
            alone = (counts[f"{key}_sobol"], n_c)
            random = (counts[f"{key}_random"], n_c)
            lines += [
                outcome_sentence(name, stratum, source, found[key], found["analyst"], alone),
                "",
                prior_sentence(name, stratum, source, found[key], random),
                "",
            ]
    return lines


def _box_table(item: Mapping[str, Any]) -> list[str]:
    header = ["Box", "Oracle floor (mm)"]
    for arm in item["arms"]:
        header += [
            f"Analyst alone, {SOURCE_LABELS[arm]}",
            f"Seeded sequential, {SOURCE_LABELS[arm]}",
        ]
    header += ["Sequential optimiser alone", "Sequential optimiser, 8 random poses"]
    body = []
    for control in item["controls"]:
        cells = [control["id"], f"{control['oracle_min_gap_mm']:.3f}"]
        for held in item["arms"].values():
            rows = [r for r in held["runs"] if r["box_id"] == control["id"]]
            if rows:
                analyst = sum(1 for r in rows if r["analyst_hit"])
                seeded_k, seeded_n = _pooled(rows, "bo_k"), _pooled(rows, "bo_n")
                cells += [_share(analyst, len(rows)), _share(seeded_k, seeded_n)]
            else:
                cells += ["n/a", "n/a"]
        cells += [
            _share(control["bo_sobol"], control["n"]),
            _share(control["bo_random"], control["n"]),
        ]
        body.append(cells)
    return _table(header, body)


def _set_section(item: Mapping[str, Any], set_id: str) -> list[str]:
    title = SET_TITLES[set_id]
    counts = _counts(item)
    seeds = SIM.SEEDS_PER_RUN[set_id]
    arms = "; ".join(
        f"{SOURCE_LABELS[arm]} has {found['runs']} scored runs with {seeds} seeds each, which "
        f"makes {found['bo'][1]} sequential attempts and {found['runs']} Nelder-Mead attempts"
        for arm, found in counts["sources"].items()
    )
    return [
        f"### {title}",
        "",
        f"Ensemble `{item['ensemble']}` (seed {item['seed']}). Each control runs "
        f"{SIM.SEEDS_PER_BOX} seeds on each of {len(item['controls'])} positive boxes, "
        f"{counts['n_controls']} attempts in all. Seeded attempts: {arms}.",
        "",
        *_hit_table(counts),
        "",
        f"#### Differences, seeded minus comparator, {title}",
        "",
        "Each cell is the difference in hit share with its Newcombe 95% interval.",
        "",
        *_difference_table(counts),
        "",
        f"#### Sentences, {title}",
        "",
        *_sentences(counts, set_id),
        f"#### Hit share per box, {title}",
        "",
        "The analyst columns count hits over the scored runs on the box, the seeded column over "
        "their sequential attempts, the last two columns over 300 seeds.",
        "",
        *_box_table(item),
        "",
    ]


def _data_check(results: Mapping[str, Any]) -> list[str]:
    body = []
    total = {"poses": 0, "differ": 0, "over": 0, "in_band": 0}
    largest = 0.0
    for set_id in SIM.SETS:
        for arm, held in results["sets"][set_id]["arms"].items():
            check = held["check"]
            label = (
                SET_LABELS[set_id] if arm == "C" else f"{SET_LABELS[set_id]}, {SOURCE_LABELS[arm]}"
            )
            body.append(
                [
                    label,
                    str(check["poses"]),
                    str(check["differ"]),
                    f"{check['max_abs_diff_mm']:.2e}",
                    str(check["over_tolerance"]),
                    str(check["verdict_disagreements"]),
                    str(check["in_band"]),
                ]
            )
            total["poses"] += check["poses"]
            total["differ"] += check["differ"]
            total["over"] += check["over_tolerance"]
            total["in_band"] += check["in_band"]
            largest = max(largest, check["max_abs_diff_mm"])
    header = [
        "Source",
        "Poses checked",
        "Differ from the oracle",
        "Largest difference (mm)",
        "Over the tolerance",
        "Verdict disagreements",
        "On the requirement",
    ]
    return [
        "## Data check",
        "",
        "Every recorded first call holds 8 poses with the gaps that the verifier returned. The "
        "simulation recomputed each of these gaps with the analytic oracle and stops on a "
        f"difference above {ADAPT._small(SIM.ORACLE_TOLERANCE_MM)} mm, and on a pose where the "
        "stored verdict, the stored gap and the oracle gap disagree on the hit rule. The "
        "table counts the poses of each source. A pose on the requirement carries the verdict "
        "`indeterminate` and counts as no hit.",
        "",
        *_table(header, body),
        "",
        f"In all, {total['poses']} poses were checked: {total['differ']} differ from the oracle at "
        f"all, the largest difference is {largest:.2e} mm, {total['over']} differ by more than "
        f"the tolerance of {ADAPT._small(SIM.ORACLE_TOLERANCE_MM)} mm, and {total['in_band']} sit "
        "on the requirement.",
        "",
    ]


def _provenance(results: Mapping[str, Any]) -> tuple[str, str, str, str]:
    found = [
        held["provenance"] for item in results["sets"].values() for held in item["arms"].values()
    ]
    models = {p["model_id"] for p in found}
    efforts = {p["reasoning_effort"] for p in found}
    if len(models) != 1 or len(efforts) != 1:
        raise ValueError("the stored runs name more than one model or reasoning effort")
    return (
        models.pop(),
        efforts.pop(),
        min(p["first_run"] for p in found),
        max(p["last_run"] for p in found),
    )


def _limits(results: Mapping[str, Any]) -> list[str]:
    model, effort, first, last = _provenance(results)
    days = f"one day ({first})" if first == last else f"the days from {first} to {last}"
    comparisons = len(SIM.OPTIMISERS) * 3
    sources = sum(len(item["arms"]) for item in results["sets"].values())
    return [
        "## Limits",
        "",
        "- The analytic oracle replaces the CAD kernel for every pose after the first call. The "
        "stored kernel gaps of the first calls agree with the oracle within "
        f"{ADAPT._small(SIM.ORACLE_TOLERANCE_MM)} mm, and no pose of the simulation reaches the "
        "kernel, so a kernel failure cannot show up here.",
        f"- The first calls come from one model, `{model}` at reasoning effort {effort}, and from "
        f"runs of {days}: one model and one day of first calls. Another model, another effort or "
        "another day can write other first calls.",
        "- The optimisers use fixed hyperparameters, the ones of "
        "`scripts/eval_baselines_adaptive.py` (four kernel lengths, 2048 candidates, a step of "
        "0.25 box units for the Nelder-Mead search). Nothing was tuned on these boxes, and a tuned "
        "optimiser could score higher or lower.",
        "- The simulation is post hoc: it runs on stored records and makes no new model run. The "
        "protocol fixes the comparisons and the sentences before any seeded number existed, but "
        "the records, the adaptive baselines and the first-call hit counts were known when it "
        "was written.",
        "- The analyst alone gives run-level rates, one attempt per scored run. The optimiser rows "
        "give attempt-level rates over seeds. The seeded sequential attempts of one run share "
        "its 8 first-call poses, and the attempts on one box share the box, so the Wilson and "
        "Newcombe intervals, which treat attempts as independent, are narrower than the data "
        "justify.",
        "- The seeded optimiser needs the first call, which is one model request of a recorded "
        "run, so it has a model cost that the optimiser alone does not have. The page compares "
        "hit rates and makes no claim about speed or cost.",
        "- The simulation covers positive boxes only. No negative box was simulated, so the page "
        "says nothing about false alarms.",
        f"- The page compares {sources} sources, {len(SIM.OPTIMISERS)} optimisers and 3 "
        f"comparisons each ({sources * comparisons} outcome and prior sentences) with no "
        "correction for multiple comparisons.",
        "",
    ]


def _reproduction() -> list[str]:
    return [
        "## Reproduction",
        "",
        "The page renders offline from the stored results. The generator also reads the stored "
        "analyst records, the ensembles and `assets/evaluation/adaptive/results.json`, and "
        "refuses results that disagree with them:",
        "",
        "```sh",
        ".venv/bin/python scripts/make_seeded_optimizer_report.py",
        ".venv/bin/python -m pytest tests/test_seeded_optimizer_sim.py "
        "tests/test_make_seeded_optimizer_report.py -q",
        "```",
        "",
        "The full recomputation runs the simulation again, stores the results and writes the page. "
        f"It took {RECOMPUTE_NOTE}. No seed was dropped to fit the time. Its output must equal "
        "the committed files byte for byte:",
        "",
        "```sh",
        ".venv/bin/python scripts/make_seeded_optimizer_report.py --recompute --jobs 4",
        "git diff --exit-code assets/evaluation/seeded/results.json "
        "docs/analyst-seeded-optimizer.md",
        "```",
        "",
        "The simulation uses the analytic oracle and numpy. It spends no provider quota, opens no "
        "socket and loads no CAD kernel.",
    ]


# --- the page ---


def render(results: Mapping[str, Any], protocol: str) -> str:
    """The whole page, ending with one newline. It is deterministic for fixed inputs."""
    check_results(results)
    lines = [
        "# Analyst-seeded optimiser",
        "",
        "This page asks whether an optimiser that starts from the first call of the analyst "
        "finds a violated pose in more attempts than the analyst alone and than the same "
        "optimiser alone. The protocol below was committed before the simulation ran, and the "
        "sections after it come from `assets/evaluation/seeded/results.json`, which "
        "`scripts/seeded_optimizer_sim.py` writes from the stored analyst records. The file is "
        "generated by `scripts/make_seeded_optimizer_report.py`. Do not edit it by hand.",
        "",
        protocol.rstrip("\n"),
        "",
        *_data_check(results),
        "## Results",
        "",
        "The unit is the attempt. Every sentence below comes from `outcome_sentence` or "
        "`prior_sentence` in `scripts/make_seeded_optimizer_report.py`, which pick a phrase of "
        "the protocol from the counts. The hypothesis holds for a source only when the phrase "
        "`above both the analyst alone and the sequential Bayesian optimiser alone` appears for "
        "the sequential optimiser on that source. The Wilson ends follow `wilson_95` of "
        "`scripts/analyst_eval.py`: the lower end is rounded and the upper end is truncated to "
        "three decimals, so a share can sit a thousandth above the upper end printed beside it.",
        "",
    ]
    for set_id in SIM.SETS:
        lines += _set_section(results["sets"][set_id], set_id)
    lines += _limits(results)
    lines += _reproduction()
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--results", type=Path, default=ROOT / DEFAULT_RESULTS)
    parser.add_argument("--out", type=Path, default=ROOT / DEFAULT_OUT)
    parser.add_argument(
        "--protocol-from",
        type=Path,
        default=ROOT / DEFAULT_OUT,
        help="the page whose protocol section the output keeps",
    )
    parser.add_argument("--recompute", action="store_true", help="run the simulation again")
    parser.add_argument("--jobs", type=int, default=4, help="workers of --recompute")
    args = parser.parse_args(argv)
    try:
        protocol = protocol_section(args.protocol_from.read_text(encoding="utf-8"))
        if args.recompute:
            fresh = SIM.compute_results(ROOT, jobs=args.jobs)
            args.results.parent.mkdir(parents=True, exist_ok=True)
            args.results.write_text(SIM.render_results(fresh), encoding="utf-8")
        text = render(load_results(ROOT, args.results), protocol)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    except Exception as exc:
        print(f"!! {type(exc).__name__}: {exc}")
        return 2
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
