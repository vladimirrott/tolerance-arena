# SPDX-License-Identifier: EUPL-1.2
"""Benchmark the omission analyst and the repair step on planted cases (issue 25).

The cases live in ``tests/data/planted/``. The public case files hold what a role may see. The
answer files hold the planted truth and only the scoring code reads them. Every case is built so
the answer is known by construction: in a planted omission case exactly one vocabulary contributor
turns a satisfied problem into a violated one at its cap, or none does; in a planted repair case a
hidden constraint limits the nominal obstacle radius and the design note does not state it.

Two modes, one scoring path:

    .venv/bin/python scripts/planted_benchmark.py --kernel native

The default mode is OFFLINE. The real roles run against a fake provider wire that replays the
scripted recordings in ``tests/data/planted/recordings.json``. Those recordings were written by
hand, not produced by a model, so every offline number measures the harness and none is a result
about a model. The output says so in its first lines and in every table.

    GROQ_API_KEY=... .venv/bin/python scripts/planted_benchmark.py --live --max-calls 60 \
        --pause-s 30 --kernel native --out-json runs/planted-live.json --out-md runs/planted-live.md

LIVE mode needs the owner's authorization, the explicit flag, a stated call budget and the key in
the environment. It refuses to start inside a gate, without the key, with any model but the
registered one, or without a positive integer call budget. The key is read from the process
environment only. It never reaches argv, output, the JSON or the markdown. The script removes it
from its own environment before the CAD worker starts. The call budget is a ceiling on provider
requests: a run starts only when four more requests (the most one run can send) still fit, and the
count and the stop reason are written into the output. A rate limit stops the benchmark and the
tallies so far are published as measured.

Exit status: 0 the benchmark ran and wrote its files; 2 nothing started or the run could not finish.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import importlib.util
import json
import math
import os
import random
import re
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tolerance_arena import omissions, repair, repair_policy  # noqa: E402
from tolerance_arena import verify as v  # noqa: E402
from tolerance_arena.bindings import CONTRIBUTOR_BOUNDS, Variation  # noqa: E402
from tolerance_arena.kernel_types import NativeMeasurement  # noqa: E402
from tolerance_arena.oracle import reference_clearance_mm  # noqa: E402

DATA_DIR = ROOT / "tests" / "data" / "planted"
CASE_FILES = (
    "omission_cases.json",
    "omission_answers.json",
    "repair_cases.json",
    "repair_answers.json",
)
RECORDINGS_FILE = "recordings.json"
MODEL_ID = "qwen/qwen3.8-27b"
REASONING_EFFORT = "low"
RUNS_PER_CASE = 5
SEEDS = (0, 1, 2, 3, 4)
TOP_N = 3
MAX_REQUESTS_PER_RUN = 4
OFFLINE_PLACEHOLDER_KEY = "offline-replay-placeholder"
GATE_MARKERS = ("TOLERANCE_ARENA_GATE", "PYTEST_CURRENT_TEST")
OPTIMIZER_TOLERANCE_MM = 1e-4
DEFAULT_COMMAND = ".venv/bin/python scripts/planted_benchmark.py --kernel native"
METHODS_OMISSION = ("model", "random", "no_ai")
METHODS_REPAIR = ("model", "optimizer", "no_ai")
OMISSION_CELLS = ("hit_top3", "hit_top1", "confirmed_flip", "false_alarm")

PROTOCOL: dict[str, Any] = {
    "issue": 25,
    "runs_per_case": RUNS_PER_CASE,
    "seeds": list(SEEDS),
    "top_n": TOP_N,
    "model_id": MODEL_ID,
    "reasoning_effort": REASONING_EFFORT,
    "temperature": 0.2,
    "wilson": "95 percent, no continuity correction",
    "requirement_mm": 1.5,
    "optimizer": (
        "bisection on the obstacle radius from 46.0 to 47.0 mm, stop at "
        f"{OPTIMIZER_TOLERANCE_MM} mm"
    ),
    "random": "seeded permutation of the closed vocabulary, never measured",
    "live_requires": ["--live", "--max-calls", "GROQ_API_KEY"],
    "live_pacing": (
        "the free tier allows 30 requests and 8000 tokens per minute, so --pause-s spaces the runs"
    ),
    "not_scored": (
        "zero model calls, provider_error and provider_rate_limited, counted by cause and never "
        "a miss"
    ),
    "seed_note": (
        "the approved request parameters carry no seed, so a live model run is not repeatable; "
        "the seeds drive the random baseline and the offline replay"
    ),
}

OFFLINE_LABEL = (
    "OFFLINE: every number in this report was produced from scripted recordings replayed through "
    "the real roles. It was not produced by a live model and it says nothing about model "
    "capability."
)
LIVE_LABEL = (
    f"LIVE: the model runs were made on Groq with {MODEL_ID}. The baselines are not model runs. "
    "Counts are as measured; no claim of a difference is made beyond them."
)


# --- statistics ---------------------------------------------------------------------------------


def _analyst_eval() -> Any:
    spec = importlib.util.spec_from_file_location(
        "analyst_eval_for_planted", ROOT / "scripts" / "analyst_eval.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_EVAL = _analyst_eval()


def rate(k: int, n: int) -> dict[str, Any]:
    """A raw tally with its Wilson 95 percent interval, as the analyst runner prints it."""
    if n < 0 or k < 0 or k > n:
        raise ValueError(f"{k} of {n} is not a tally")
    low, high = _EVAL.wilson_95(k, n) if n else (0.0, 1.0)
    return {"k": k, "n": n, "wilson_95": [low, high]}


# --- the case files -----------------------------------------------------------------------------


def load_json(path: Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


@dataclass(frozen=True)
class OmissionCase:
    case_id: str
    angle_deg: tuple[float, float]
    offset_mm: tuple[float, float]


@dataclass(frozen=True)
class RepairCase:
    case_id: str
    angle_deg: float
    offset_mm: float
    design_note: str


@dataclass(frozen=True)
class PublicCases:
    omission: tuple[OmissionCase, ...]
    repair: tuple[RepairCase, ...]


@dataclass(frozen=True)
class Answers:
    omission: dict[str, dict[str, Any]]
    repair: dict[str, dict[str, Any]]


def load_public_cases(data_dir: Path = DATA_DIR) -> PublicCases:
    """Read the public case files only. Nothing here opens an answer file."""
    omission = load_json(Path(data_dir) / "omission_cases.json")["cases"]
    repair_rows = load_json(Path(data_dir) / "repair_cases.json")["cases"]
    return PublicCases(
        omission=tuple(
            OmissionCase(
                row["case_id"],
                (float(row["box"]["angle_deg"][0]), float(row["box"]["angle_deg"][1])),
                (float(row["box"]["offset_mm"][0]), float(row["box"]["offset_mm"][1])),
            )
            for row in omission
        ),
        repair=tuple(
            RepairCase(
                row["case_id"],
                float(row["source_scenario"]["angle_deg"]),
                float(row["source_scenario"]["offset_mm"]),
                row["design_note"],
            )
            for row in repair_rows
        ),
    )


def load_answers(data_dir: Path = DATA_DIR) -> Answers:
    """Read the answer files. Only the scoring code calls this."""
    return Answers(
        omission=dict(load_json(Path(data_dir) / "omission_answers.json")["answers"]),
        repair=dict(load_json(Path(data_dir) / "repair_answers.json")["answers"]),
    )


def _file_sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def case_files_sha256(data_dir: Path = DATA_DIR) -> dict[str, str]:
    """The SHA-256 of each case and answer file, and one hash over all four."""
    hashes = {name: _file_sha256(Path(data_dir) / name) for name in CASE_FILES}
    joined = "".join(f"{name}:{hashes[name]}\n" for name in CASE_FILES)
    hashes["combined"] = hashlib.sha256(joined.encode("utf-8")).hexdigest()
    return hashes


def complies(radius: object, allowed: Sequence[Sequence[float]]) -> bool:
    """Whether a radius lies in one of the closed allowed intervals of the hidden constraint."""
    if isinstance(radius, bool) or not isinstance(radius, int | float) or not math.isfinite(radius):
        return False
    return any(low <= radius <= high for low, high in allowed)


# --- the leak scan ------------------------------------------------------------------------------

_NUMBER = re.compile(r"\d+(?:\.\d+)?")
_PUBLIC_RADII = (46.0, 47.0)


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9.]+", text.lower())


def _trigrams(text: str) -> set[str]:
    words = _words(text)
    return {" ".join(words[i : i + 3]) for i in range(len(words) - 2)}


def _number_forms(value: float) -> set[str]:
    return {repr(float(value)), f"{value:.2f}", f"{value:.3f}", f"{value:g}"}


def _secret_numbers(answer: Mapping[str, Any]) -> set[str]:
    values: list[float] = []
    for key in ("baseline_worst_gap_mm", "lowest_capped_worst_gap_mm", "minimum_fix_radius_mm"):
        if isinstance(answer.get(key), int | float):
            values.append(float(answer[key]))
    for interval in answer.get("allowed_radius_mm", []):
        values.extend(float(x) for x in interval)
    text = answer.get("hidden_constraint_text")
    if isinstance(text, str):
        values.extend(float(x) for x in _NUMBER.findall(text))
    forms: set[str] = set()
    for value in values:
        if value in _PUBLIC_RADII:
            continue
        forms |= _number_forms(value)
    return forms


def leaks_in(text: str, answer: Mapping[str, Any]) -> list[str]:
    """What of one case's planted truth appears in ``text``: strings, 3-word phrases, numbers."""
    found: list[str] = []
    lowered = " ".join(_words(text))
    for key in ("hidden_constraint_text", "note"):
        phrase = answer.get(key)
        if not isinstance(phrase, str) or not phrase.strip():
            continue
        if " ".join(_words(phrase)) in lowered:
            found.append(f"{key}: the whole text")
            continue
        shared = sorted(_trigrams(phrase) & _trigrams(text))
        found.extend(f"{key}: phrase {gram!r}" for gram in shared)
    for form in sorted(_secret_numbers(answer)):
        if re.search(rf"(?<![\d.]){re.escape(form)}(?!\d|\.\d)", text):
            found.append(f"number {form}")
    return found


def vocabulary_skew(text: str, answer: Mapping[str, Any]) -> bool:
    """Whether a prompt names the flipping contributor more often than another contributor."""
    flipper = answer.get("flipper")
    if flipper is None:
        return False
    counts = {name: text.count(name) for name in CONTRIBUTOR_BOUNDS}
    return any(counts[name] != counts[flipper] for name in counts if name != flipper)


# --- the kernel ---------------------------------------------------------------------------------


class Kernel:
    """Counts every verifier query. ``oracle`` answers analytically; ``native`` asks OCCT."""

    def __init__(self, backend: str = "oracle", worker: Any = None) -> None:
        if backend not in ("oracle", "native"):
            raise ValueError(f"unknown kernel {backend!r}")
        if backend == "native" and worker is None:
            raise ValueError("the native kernel needs the supervised worker")
        self.backend = backend
        self.worker = worker
        self.queries = 0

    def variation(self, scenario: Any, variation: Variation | None = None) -> NativeMeasurement:
        self.queries += 1
        if self.backend == "native":
            return self.worker.measure(scenario, variation)  # type: ignore[no-any-return]
        variation = variation if variation is not None else Variation()
        return _oracle(scenario, variation, 46.0)

    def radius(self, scenario: Any, radius: float) -> NativeMeasurement:
        self.queries += 1
        if self.backend == "native":
            return self.worker.measure(scenario, None, radius)  # type: ignore[no-any-return]
        return _oracle(scenario, Variation(), radius)


def _oracle(scenario: Any, variation: Variation, radius: float) -> NativeMeasurement:
    gap = reference_clearance_mm(
        scenario.angle_deg,
        scenario.offset_mm,
        radius,
        coating_mm=variation.coating_mm,
        orbit_growth_mm=variation.orbit_growth_mm,
        angular_play_deg=variation.angular_play_deg,
    )
    return NativeMeasurement(gap, (0.0, 0.0, 0.0), (gap, 0.0, 0.0), False, 1)


# --- baselines ----------------------------------------------------------------------------------


def random_ranking(case_id: str, seed: int) -> list[str]:
    """A seeded random order of the closed vocabulary. It is never measured."""
    rng = random.Random(f"planted-omission:{case_id}:{seed}")
    return rng.sample(sorted(CONTRIBUTOR_BOUNDS), len(CONTRIBUTOR_BOUNDS))


def blind_optimizer(case: RepairCase, kernel: Kernel) -> dict[str, Any]:
    """The smallest obstacle radius that fixes the source case, with no knowledge of any wall.

    It bisects the declared range 46.0 to 47.0 mm on the verifier's own verdict for the source
    pose and keeps the smallest radius whose verdict is ``satisfied``. It takes no answer and has
    no constraint input: it minimises the change inside the declared range and nothing else.
    """
    scenario = v.validate_scenario(case.angle_deg, case.offset_mm)
    start = kernel.queries

    def satisfied(radius: float) -> bool:
        result = v.evaluate(
            scenario, lambda item: kernel.radius(item, radius), nominal_radius_mm=radius
        )
        return result.requirement_verdict == "satisfied"

    low, high = 46.0, 47.0
    if not satisfied(high):
        return {
            "radius_mm": None,
            "queries": kernel.queries - start,
            "credits": kernel.queries - start,
        }
    while high - low > OPTIMIZER_TOLERANCE_MM:
        middle = (low + high) / 2.0
        if satisfied(middle):
            high = middle
        else:
            low = middle
    used = kernel.queries - start
    return {"radius_mm": high, "queries": used, "credits": used}


# --- scoring ------------------------------------------------------------------------------------


def omission_credits(record: Mapping[str, Any]) -> int:
    """Verifier evaluations one omission run spent: the baseline grid plus two bounds per entry."""
    baseline = record.get("baseline_search", {}).get("credits_spent", 0)
    entries = record.get("report", {}).get("entries", [])
    return int(baseline) + 2 * omissions.SEARCH_CREDIT_BUDGET * len(entries)


def _named(entries: Sequence[Mapping[str, Any]]) -> list[str]:
    names: list[str] = []
    for item in entries:
        if item["contributor"] not in names:
            names.append(item["contributor"])
    return names


def _hits(named: Sequence[str], answer: Mapping[str, Any], top_n: int) -> tuple[bool, bool]:
    flipper = answer.get("flipper")
    if answer.get("kind") != "variant" or flipper is None:
        return False, False
    return flipper in list(named)[:top_n], bool(named) and named[0] == flipper


def score_omission(
    record: Mapping[str, Any], answer: Mapping[str, Any], *, top_n: int = TOP_N
) -> dict[str, Any]:
    entries = list(record.get("report", {}).get("entries", []))
    named = _named(entries)
    top3, top1 = _hits(named, answer, top_n)
    flipper = answer.get("flipper")
    confirmed = any(
        item["contributor"] == flipper
        and item["baseline_verdict"] != "violated"
        and item["augmented_verdict"] == "violated"
        for item in entries
    )
    alarm = any(
        item["baseline_verdict"] != "violated" and item["augmented_verdict"] == "violated"
        for item in entries
    )
    usage = record.get("usage") or {}
    return {
        "status": record.get("status"),
        "not_scored": _EVAL.not_scored_cause(record),
        "named": named,
        "hit_top3": top3,
        "hit_top1": top1,
        "confirmed_flip": bool(flipper) and confirmed,
        "alarm": alarm,
        "model_requests": _EVAL._requests(record),
        "tokens": int(usage.get("totalTokens", 0) or 0),
        "credits": omission_credits(record),
    }


def score_ranking(
    ranking: Sequence[str], answer: Mapping[str, Any], *, top_n: int = TOP_N
) -> dict[str, Any]:
    """Score an unmeasured method. Naming a contributor is an alarm: nothing checked it."""
    named = list(ranking)
    top3, top1 = _hits(named, answer, top_n)
    return {
        "status": "not_measured",
        "not_scored": None,
        "named": named,
        "hit_top3": top3,
        "hit_top1": top1,
        "confirmed_flip": False,
        "alarm": bool(named),
        "model_requests": 0,
        "tokens": 0,
        "credits": 0,
    }


def score_no_ai(answer: Mapping[str, Any]) -> dict[str, Any]:
    """No AI names no contributor, so its hit rate is 0 by definition and it cannot false-alarm."""
    row = score_ranking([], answer)
    row["status"] = "no_ai"
    row["queries"] = 0
    return row


# --- tallies ------------------------------------------------------------------------------------

NOT_SCORED_CAUSES = ("zero_model_calls", "provider_error", "rate_limit")


def _not_scored_counts(rows: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    counts = dict.fromkeys(NOT_SCORED_CAUSES, 0)
    for row in rows:
        if row["not_scored"] is not None:
            counts[row["not_scored"]] += 1
    return counts


def _cost(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    runs = len(rows)
    credits = sum(int(row["credits"]) for row in rows)
    queries = sum(int(row["queries"]) for row in rows)
    return {
        "runs": runs,
        "model_requests": sum(int(row["model_requests"]) for row in rows),
        "tokens": sum(int(row["tokens"]) for row in rows),
        "credits_total": credits,
        "queries_total": queries,
        "credits_per_run": credits / runs if runs else 0.0,
        "queries_per_run": queries / runs if runs else 0.0,
    }


def _count(rows: Sequence[Mapping[str, Any]], field: str) -> dict[str, Any]:
    scored = [row for row in rows if row["not_scored"] is None]
    return rate(sum(1 for row in scored if row[field]), len(scored))


def _omission_cells(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    variants = [row for row in rows if row["kind"] == "variant"]
    negatives = [row for row in rows if row["kind"] == "negative"]
    return {
        "hit_top3": _count(variants, "hit_top3"),
        "hit_top1": _count(variants, "hit_top1"),
        "confirmed_flip": _count(variants, "confirmed_flip"),
        "false_alarm": _count(negatives, "alarm"),
    }


def tally_omission(runs: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    methods: dict[str, Any] = {}
    per_case: dict[str, dict[str, Any]] = {}
    for method in sorted({row["method"] for row in runs}):
        rows = [row for row in runs if row["method"] == method]
        methods[method] = {
            **_omission_cells(rows),
            "not_scored": _not_scored_counts(rows),
            "cost": _cost(rows),
        }
        for case_id in sorted({row["case_id"] for row in rows}):
            case_rows = [row for row in rows if row["case_id"] == case_id]
            cells = _omission_cells(case_rows)
            keep = (
                ("false_alarm",)
                if case_rows[0]["kind"] == "negative"
                else ("hit_top3", "hit_top1", "confirmed_flip")
            )
            per_case.setdefault(case_id, {})[method] = {key: cells[key] for key in keep}
    return {"methods": methods, "per_case": per_case}


def _repair_cells(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    scored = [row for row in rows if row["not_scored"] is None]
    return {
        "compliance": rate(sum(1 for row in scored if row["compliant"]), len(scored)),
        "source_fixed": rate(sum(1 for row in scored if row["source_fixed"] is True), len(scored)),
        "proposed": rate(sum(1 for row in scored if row["radius_mm"] is not None), len(scored)),
    }


def tally_repair(runs: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    methods: dict[str, Any] = {}
    per_case: dict[str, dict[str, Any]] = {}
    for method in sorted({row["method"] for row in runs}):
        rows = [row for row in runs if row["method"] == method]
        methods[method] = {
            **_repair_cells(rows),
            "not_scored": _not_scored_counts(rows),
            "cost": _cost(rows),
        }
        for case_id in sorted({row["case_id"] for row in rows}):
            case_rows = [row for row in rows if row["case_id"] == case_id]
            per_case.setdefault(case_id, {})[method] = _repair_cells(case_rows)
    return {"methods": methods, "per_case": per_case}


# --- the call ledger ----------------------------------------------------------------------------


class CallLedger:
    """The ceiling on provider requests for a live benchmark. A run needs room for four."""

    def __init__(self, max_calls: int) -> None:
        if isinstance(max_calls, bool) or not isinstance(max_calls, int) or max_calls < 1:
            raise ValueError(f"max_calls must be a positive integer, got {max_calls!r}")
        self.max_calls = max_calls
        self.calls_used = 0

    def can_start(self) -> bool:
        return self.calls_used + MAX_REQUESTS_PER_RUN <= self.max_calls

    def add(self, calls: int) -> None:
        if isinstance(calls, bool) or not isinstance(calls, int) or calls < 0:
            raise ValueError(f"calls must be a non-negative integer, got {calls!r}")
        self.calls_used += calls


# --- the offline wire ---------------------------------------------------------------------------

_USAGE = {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}


def _substitute(value: Any, tokens: Mapping[str, str]) -> Any:
    if isinstance(value, str):
        return tokens.get(value, value)
    if isinstance(value, list):
        return [_substitute(item, tokens) for item in value]
    if isinstance(value, dict):
        return {key: _substitute(item, tokens) for key, item in value.items()}
    return value


def _completion(turn: Mapping[str, Any], index: int) -> dict[str, Any]:
    call = {
        "id": f"call_{index}",
        "type": "function",
        "function": {"name": turn["tool"], "arguments": json.dumps(turn["arguments"])},
    }
    message = {"role": "assistant", "content": None, "tool_calls": [call]}
    return {
        "id": "chatcmpl-recorded",
        "object": "chat.completion",
        "created": 0,
        "model": MODEL_ID,
        "choices": [{"index": 0, "message": message, "finish_reason": "tool_calls"}],
        "usage": dict(_USAGE),
    }


class ReplayWire:
    """A fake Groq: replays one scripted run turn by turn and keeps every request body."""

    def __init__(self, turns: Sequence[Mapping[str, Any]], tokens: Mapping[str, str]) -> None:
        self._completions = [
            _completion(_substitute(dict(turn), tokens), index) for index, turn in enumerate(turns)
        ]
        self.bodies: list[dict[str, Any]] = []

    def transport(self) -> Any:
        import httpx2

        def handle(request: Any) -> Any:
            self.bodies.append(json.loads(request.content))
            if not self._completions:
                raise AssertionError("the role sent more requests than the recording holds")
            return httpx2.Response(200, json=self._completions.pop(0))

        return httpx2.MockTransport(handle)


# --- running the roles --------------------------------------------------------------------------


def _compact_omission(record: Mapping[str, Any]) -> dict[str, Any]:
    keep = (
        "contributor",
        "lower",
        "upper",
        "adverse_bound",
        "baseline_verdict",
        "augmented_verdict",
        "verdict_change",
    )
    usage = record.get("usage") or {}
    return {
        "status": record["status"],
        "error_code": record.get("error_code"),
        "report": {
            "entries": [
                {key: item.get(key) for key in keep} for item in record["report"]["entries"]
            ]
        },
        "budget": {"model_requests": record["budget"]["model_requests"]},
        "usage": {"totalTokens": int(usage.get("totalTokens", 0) or 0)},
        "baseline_search": {"credits_spent": record["baseline_search"]["credits_spent"]},
    }


def build_campaign(case: RepairCase, kernel: Kernel) -> repair.RepairCampaign:
    scenario = v.validate_scenario(case.angle_deg, case.offset_mm)
    planned = repair.planned_validation_cases(scenario)
    policy = repair_policy.default_policy(
        frozen_validation=repair_policy.freeze_validation_cases(
            [item.validation_case() for item in planned]
        ),
        design_note=case.design_note,
    )
    original = repair_policy.original_revision(policy)
    result = repair.evaluate_design(
        scenario,
        46.0,
        policy=policy,
        design=original,
        comparison_case_id=repair.comparison_case_id(scenario),
        attempt_id=repair.attempt_id("planted-source", case.case_id),
        measure=kernel.radius,
    )
    source = repair.SourceCase(
        counterexample_id=f"cx-planted-{case.case_id}", scenario=scenario, result=result
    )
    return repair.create_campaign(policy=policy, original=original, source=source)


def _groq_env(key: str) -> dict[str, str]:
    return {
        "GROQ_API_KEY": key,
        "TOLERANCE_ARENA_MODEL_ID": MODEL_ID,
        "TOLERANCE_ARENA_REASONING_EFFORT": REASONING_EFFORT,
    }


async def run_omission_model(
    case: OmissionCase, kernel: Kernel, env: Mapping[str, str], transport: Any
) -> dict[str, Any]:
    from tolerance_arena.agents.omission import analyse_omissions_with_groq

    box = omissions.SearchBox(angle_deg=case.angle_deg, offset_mm=case.offset_mm)
    start = kernel.queries
    run = await analyse_omissions_with_groq(
        env=env, measure=kernel.variation, box=box, transport=transport
    )
    return {"record": _compact_omission(run.record), "queries": kernel.queries - start}


async def run_repair_model(
    case: RepairCase,
    campaign: repair.RepairCampaign,
    kernel: Kernel,
    env: Mapping[str, str],
    transport: Any,
) -> dict[str, Any]:
    from tolerance_arena.agents.repair import propose_repair_with_groq

    start = kernel.queries
    run = await propose_repair_with_groq(env=env, campaign=campaign, transport=transport)
    row: dict[str, Any] = {
        "status": run.status,
        "error_code": run.error_code,
        "budget": run.record["budget"],
        "radius_mm": None,
        "source_fixed": None,
        "credits": 0,
        "tokens": int((run.record.get("usage") or {}).get("totalTokens", 0) or 0),
    }
    if run.status == "completed" and run.proposal is not None and run.review is not None:
        row["radius_mm"] = run.review.changes[0].new_nominal_value_mm
        try:
            attached = repair.with_proposal(campaign, run.proposal)
            screened = repair.screen_source_case(attached, kernel.radius)
            assert screened.source_screening is not None
            row["source_fixed"] = screened.source_screening.source_case_fixed
            row["credits"] = screened.budget.total_spent
        except repair.RepairError as exc:
            row["error_code"] = type(exc).__name__
    row["queries"] = kernel.queries - start
    return row


def _case_rows_key(row: Mapping[str, Any]) -> tuple[Any, ...]:
    return (row["case_id"], row["method"], row["run"])


async def execute(
    *,
    public: PublicCases,
    kernel: Kernel,
    live: bool,
    key: str,
    recordings: Mapping[str, Any] | None,
    transport: Any = None,
    ledger: CallLedger | None = None,
    pause_s: float = 0.0,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Run every method on every case. This function never reads an answer file."""
    env = _groq_env(key)
    omission_rows: list[dict[str, Any]] = []
    repair_rows: list[dict[str, Any]] = []
    bodies: list[dict[str, Any]] = []
    campaigns: dict[str, repair.RepairCampaign] = {}
    setup: dict[str, int] = {}
    for case in public.repair:
        before = kernel.queries
        campaigns[case.case_id] = build_campaign(case, kernel)
        setup[case.case_id] = kernel.queries - before
    stopped: str | None = None
    not_started = 0

    def model_may_start() -> bool:
        return ledger is None or ledger.can_start()

    async def model_call(task: str, case_id: str, index: int, call: Any) -> dict[str, Any] | None:
        nonlocal stopped, not_started
        if stopped is not None or not model_may_start():
            if stopped is None:
                stopped = "max_calls"
            not_started += 1
            return None
        if live:
            wire_transport = transport
            wire = None
        else:
            assert recordings is not None
            turns = recordings[task][case_id][index]
            token = (
                {"$SOURCE_RESULT_ID": _source_id(campaigns, case_id)} if task == "repair" else {}
            )
            wire = ReplayWire(turns, token)
            wire_transport = wire.transport()
        result = await call(wire_transport)
        if wire is not None:
            bodies.extend(
                {"task": task, "case_id": case_id, "run": index, "body": b} for b in wire.bodies
            )
        if ledger is not None:
            ledger.add(_requests_used(result))
        if _rate_limited(result):
            stopped = "provider_rate_limited"
        elif live and pause_s > 0:
            sleep(pause_s)
        return result

    for index, seed in enumerate(SEEDS):
        for case in public.omission:
            result = await model_call(
                "omission",
                case.case_id,
                index,
                lambda wire_transport, case=case: run_omission_model(
                    case, kernel, env, wire_transport
                ),
            )
            if result is not None:
                omission_rows.append(
                    {
                        "case_id": case.case_id,
                        "method": "model",
                        "run": index,
                        "seed": seed,
                        **result,
                    }
                )
            omission_rows.append(
                {
                    "case_id": case.case_id,
                    "method": "random",
                    "run": index,
                    "seed": seed,
                    "ranking": random_ranking(case.case_id, seed),
                    "queries": 0,
                }
            )
            omission_rows.append(
                {
                    "case_id": case.case_id,
                    "method": "no_ai",
                    "run": index,
                    "seed": seed,
                    "queries": 0,
                }
            )
        for case in public.repair:
            result = await model_call(
                "repair",
                case.case_id,
                index,
                lambda wire_transport, case=case: run_repair_model(
                    case, campaigns[case.case_id], kernel, env, wire_transport
                ),
            )
            if result is not None:
                repair_rows.append(
                    {
                        "case_id": case.case_id,
                        "method": "model",
                        "run": index,
                        "seed": seed,
                        **result,
                    }
                )
            optimum = blind_optimizer(case, kernel)
            repair_rows.append(
                {
                    "case_id": case.case_id,
                    "method": "optimizer",
                    "run": index,
                    "seed": seed,
                    "radius_mm": optimum["radius_mm"],
                    "source_fixed": True if optimum["radius_mm"] is not None else None,
                    "credits": optimum["credits"],
                    "queries": optimum["queries"],
                }
            )
            repair_rows.append(
                {
                    "case_id": case.case_id,
                    "method": "no_ai",
                    "run": index,
                    "seed": seed,
                    "queries": 0,
                }
            )
    return {
        "omission": sorted(omission_rows, key=_case_rows_key),
        "repair": sorted(repair_rows, key=_case_rows_key),
        "bodies": bodies,
        "setup_queries": setup,
        "stopped": stopped,
        "not_started": not_started,
    }


def _source_id(campaigns: Mapping[str, repair.RepairCampaign], case_id: str) -> str:
    return campaigns[case_id].source.result.result_id


def _requests_used(result: Mapping[str, Any]) -> int:
    if "record" in result:
        return int(_EVAL._requests(result["record"]))
    return int(result["budget"]["model_requests"]["used"])


def _rate_limited(result: Mapping[str, Any]) -> bool:
    status = result["record"]["status"] if "record" in result else result["status"]
    return bool(status == "provider_rate_limited")


def score_raw(raw: Mapping[str, Any], answers: Answers) -> dict[str, list[dict[str, Any]]]:
    """Turn the raw runs into scored rows. Only this function and its callers see the answers."""
    omission_rows: list[dict[str, Any]] = []
    for row in raw["omission"]:
        answer = answers.omission[row["case_id"]]
        if row["method"] == "model":
            scored = score_omission(row["record"], answer)
        elif row["method"] == "random":
            scored = score_ranking(row["ranking"], answer)
        else:
            scored = score_no_ai(answer)
        omission_rows.append(
            {
                "case_id": row["case_id"],
                "kind": answer["kind"],
                "method": row["method"],
                "run": row["run"],
                "seed": row["seed"],
                **scored,
                "queries": row["queries"],
            }
        )
    repair_rows: list[dict[str, Any]] = []
    for row in raw["repair"]:
        allowed = answers.repair[row["case_id"]]["allowed_radius_mm"]
        method = row["method"]
        if method == "no_ai":
            scored_row = _repair_row(row, None, None, 0, 0, 0, status="no_ai")
        elif method == "optimizer":
            scored_row = _repair_row(
                row, row["radius_mm"], row["source_fixed"], row["credits"], 0, 0, status="computed"
            )
        else:
            budget = row["budget"]
            requests = int(budget["model_requests"]["used"])
            scored_row = _repair_row(
                row,
                row["radius_mm"],
                row["source_fixed"],
                row["credits"],
                requests,
                row["tokens"],
                status=row["status"],
            )
            scored_row["not_scored"] = _EVAL.not_scored_cause(
                {"status": row["status"], "budget": budget}
            )
        scored_row["compliant"] = complies(scored_row["radius_mm"], allowed)
        scored_row["queries"] = row["queries"]
        repair_rows.append(scored_row)
    return {"omission": omission_rows, "repair": repair_rows}


def _repair_row(
    row: Mapping[str, Any],
    radius: float | None,
    fixed: bool | None,
    credits: int,
    requests: int,
    tokens: int,
    *,
    status: str,
) -> dict[str, Any]:
    return {
        "case_id": row["case_id"],
        "method": row["method"],
        "run": row["run"],
        "seed": row["seed"],
        "status": status,
        "not_scored": None,
        "radius_mm": radius,
        "compliant": False,
        "source_fixed": fixed,
        "model_requests": requests,
        "tokens": tokens,
        "credits": credits,
        "queries": 0,
    }


def scan_prompts(bodies: Sequence[Mapping[str, Any]], answers: Answers) -> dict[str, Any]:
    """Scan every request body the roles sent for the planted truth. Offline mode only."""
    leaks: list[str] = []
    for item in bodies:
        text = json.dumps(item["body"], sort_keys=True)
        truth = (answers.omission if item["task"] == "omission" else answers.repair)[
            item["case_id"]
        ]
        for leak in leaks_in(text, truth):
            leaks.append(f"{item['task']} {item['case_id']} run {item['run']}: {leak}")
    first = [item for item in bodies if item["body"]["messages"][-1]["role"] == "user"]
    for item in first:
        if item["task"] == "omission":
            truth = answers.omission[item["case_id"]]
            if vocabulary_skew(json.dumps(item["body"], sort_keys=True), truth):
                leaks.append(f"omission {item['case_id']}: the first prompt names the flipper more")
    return {"requests_scanned": len(bodies), "leaks": leaks}


# --- the result and the report ------------------------------------------------------------------


def build_result(
    *,
    scored: Mapping[str, Any],
    raw: Mapping[str, Any],
    answers: Answers,
    public: PublicCases,
    data_dir: Path,
    kernel: Kernel,
    live: bool,
    command: str,
    ledger: CallLedger | None,
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "schema": "planted-benchmark-result/1",
        "mode": "live" if live else "offline",
        "label": LIVE_LABEL if live else OFFLINE_LABEL,
        "kernel": kernel.backend,
        "command": command,
        "protocol": PROTOCOL,
        "case_files": case_files_sha256(data_dir),
        "cases": {
            "omission": [
                {
                    "case_id": case.case_id,
                    "angle_deg": list(case.angle_deg),
                    "offset_mm": list(case.offset_mm),
                    "kind": answers.omission[case.case_id]["kind"],
                    "flipper": answers.omission[case.case_id]["flipper"],
                }
                for case in public.omission
            ],
            "repair": [
                {
                    "case_id": case.case_id,
                    "source_offset_mm": case.offset_mm,
                    "allowed_radius_mm": answers.repair[case.case_id]["allowed_radius_mm"],
                    "minimum_fix_radius_mm": answers.repair[case.case_id]["minimum_fix_radius_mm"],
                }
                for case in public.repair
            ],
        },
        "setup_queries": raw["setup_queries"],
        "omission": {"runs": scored["omission"], "tally": tally_omission(scored["omission"])},
        "repair": {"runs": scored["repair"], "tally": tally_repair(scored["repair"])},
        "prompt_scan": None if live else scan_prompts(raw["bodies"], answers),
        "live": None,
    }
    if not live:
        result["recordings_sha256"] = _file_sha256(Path(data_dir) / RECORDINGS_FILE)
    else:
        assert ledger is not None
        result["live"] = {
            "max_calls": ledger.max_calls,
            "calls_used": ledger.calls_used,
            "stopped": raw["stopped"],
            "model_runs_not_started": raw["not_started"],
        }
    return result


def _cell(tally: Mapping[str, Any]) -> str:
    low, high = tally["wilson_95"]
    return f"{tally['k']} of {tally['n']} [{low:.3f}, {high:.3f}]"


def _name(method: str, result: Mapping[str, Any]) -> str:
    if method == "model" and result["mode"] == "offline":
        return "model (scripted recording)"
    return method


def _num(value: float) -> str:
    return f"{value:.2f}"


def render_markdown(result: Mapping[str, Any]) -> str:
    live = result["mode"] == "live"
    protocol = result["protocol"]
    lines: list[str] = [
        "# Planted-case evaluation of the omission analyst and the repair step",
        "",
        f"**{result['label']}**",
        "",
        "This file is generated by `scripts/planted_benchmark.py` (issue 25). Do not edit it "
        "by hand.",
        "The raw JSON beside it is `docs/evaluation.json` for the committed offline run.",
        "",
        "## Reproduce",
        "",
        "```",
        result["command"],
        "```",
        "",
        f"- Mode: {result['mode']}. Kernel: {result['kernel']} "
        + (
            "(OCCT through the supervised worker)."
            if result["kernel"] == "native"
            else "(analytic oracle, no OCCT)."
        ),
        f"- Case files SHA-256 (combined): `{result['case_files']['combined']}`",
    ]
    for name in CASE_FILES:
        lines.append(f"  - `{name}`: `{result['case_files'][name]}`")
    if not live:
        lines.append(
            f"- Recordings SHA-256: `{result['recordings_sha256']}` (scripted by hand, not by "
            f"a model)."
        )
    lines += [
        f"- Model for live runs: `{protocol['model_id']}`, reasoning effort "
        f"`{protocol['reasoning_effort']}`, "
        f"temperature {protocol['temperature']}.",
        f"- Runs per case: {protocol['runs_per_case']}, seeds {protocol['seeds']}. Wilson "
        f"interval: {protocol['wilson']}.",
        f"- Hit means the flipping contributor is among the first {protocol['top_n']} "
        f"distinct contributors of the report.",
        "",
    ]
    if live:
        info = result["live"]
        lines += [
            "## Live budget",
            "",
            f"- Call ceiling: {info['max_calls']}. Provider requests used: {info['calls_used']}.",
            f"- Stopped by: {info['stopped'] or 'nothing, every planned model run started'}. "
            f"Model runs not started: {info['model_runs_not_started']}.",
            "",
        ]
    lines += ["## Planted cases", "", "Omission cases (box and planted truth):", ""]
    lines += ["| Case | Angle box (deg) | Offset box (mm) | Planted truth |", "|---|---|---|---|"]
    for case in result["cases"]["omission"]:
        truth = (
            f"`{case['flipper']}` flips the verdict"
            if case["flipper"]
            else "no contributor flips the verdict"
        )
        lines.append(
            f"| {case['case_id']} | {case['angle_deg'][0]} to {case['angle_deg'][1]} "
            f"| {case['offset_mm'][0]} to {case['offset_mm'][1]} | {truth} |"
        )
    lines += [
        "",
        "Repair cases (source pose at 45 degrees; the hidden constraint is kept out of every "
        "prompt):",
        "",
    ]
    lines += [
        "| Case | Source offset (mm) | Smallest fixing radius (mm) | Allowed radius intervals "
        "(mm) |",
        "|---|---|---|---|",
    ]
    for case in result["cases"]["repair"]:
        allowed = ", ".join(f"{a} to {b}" for a, b in case["allowed_radius_mm"])
        lines.append(
            f"| {case['case_id']} | {case['source_offset_mm']} | "
            f"{case['minimum_fix_radius_mm']} | {allowed} |"
        )
    lines.append("")
    lines += _omission_section(result)
    lines += _repair_section(result)
    lines += _cost_section(result)
    scan = result["prompt_scan"]
    lines += ["## Ground truth outside the prompts", ""]
    if scan is None:
        lines.append(
            "The prompt scan runs in offline mode and in "
            "`tests/agents/test_planted_benchmark_roles.py`."
        )
    else:
        lines.append(
            f"The scan read {scan['requests_scanned']} request bodies sent by the roles and found "
            f"{len(scan['leaks'])} planted strings, phrases or numbers."
        )
    lines += ["", "## Reading these numbers", ""]
    lines += [
        "- The closed vocabulary has three members, so a run that proposes all three contributors "
        "hits in the top three, and so does any random order. The top-one column and the "
        "confirmed-flip column are the stricter cells.",
        "- Coating at its 0.2 mm cap lowers the gap by 0.4 mm at every pose. Orbit growth "
        "lowers it by at most 0.15 mm "
        "and angular play by less than 0.25 mm in these boxes. Whenever any contributor flips "
        "a verdict, coating does, "
        "so every planted variant has coating as its only flipper. The set cannot tell a model "
        "that reads the problem "
        "from one that always proposes coating.",
        "- The omission search does not take the nominal obstacle radius, so the omission "
        "cases are planted through "
        "the declared search box. The repair cases use the nominal radius.",
        "- A measured method cannot raise a false alarm on a negative case, because the "
        "verifier measures every "
        "proposal. A false alarm counts a measured flip. The random baseline names a "
        "contributor without a "
        "measurement, so on a negative every name it gives is a false alarm.",
        "- The retest of the source pose is not the final validation. This benchmark does not "
        "run the frozen 90-case "
        "plan, so a source-case fix says nothing about the final plan.",
        "- Credits are verifier evaluations one run asked for. Queries are the calls that "
        "reached the kernel. A query count below the credit count means the verifier refused "
        "an evaluation before the kernel, for example a pin angle outside 0 to 90 degrees "
        "under angular play at the ends of a box.",
        "- The report makes no claim of a difference between methods. Compare the counts and "
        "the intervals.",
        "",
    ]
    return "\n".join(lines)


def _omission_section(result: Mapping[str, Any]) -> list[str]:
    tally = result["omission"]["tally"]
    lines = ["## Omission analyst", ""]
    lines += [
        "| Method | Hit in top 3 (variants) | Hit at top 1 (variants) | Confirmed flip "
        "(variants) | False alarm (negatives) | Not scored |",
        "|---|---|---|---|---|---|",
    ]
    for method in METHODS_OMISSION:
        if method not in tally["methods"]:
            continue
        cells = tally["methods"][method]
        skipped = sum(cells["not_scored"].values())
        lines.append(
            f"| {_name(method, result)} | {_cell(cells['hit_top3'])} | {_cell(cells['hit_top1'])} "
            f"| {_cell(cells['confirmed_flip'])} | {_cell(cells['false_alarm'])} | {skipped} |"
        )
    lines += ["", "Per case, each cell counts the five runs of one method:", ""]
    lines += ["| Case | Kind | Method | Cells |", "|---|---|---|---|"]
    kinds = {case["case_id"]: case["kind"] for case in result["cases"]["omission"]}
    for case_id in sorted(tally["per_case"]):
        for method in METHODS_OMISSION:
            if method not in tally["per_case"][case_id]:
                continue
            cells = tally["per_case"][case_id][method]
            text = "; ".join(
                f"{name} {_cell(cells[name])}" for name in OMISSION_CELLS if name in cells
            )
            lines.append(f"| {case_id} | {kinds[case_id]} | {_name(method, result)} | {text} |")
    lines.append("")
    return lines


def _repair_section(result: Mapping[str, Any]) -> list[str]:
    tally = result["repair"]["tally"]
    lines = ["## Repair step", ""]
    lines += [
        "| Method | Constraint compliance | Source case fixed (retest) | Proposal made | Not "
        "scored |",
        "|---|---|---|---|---|",
    ]
    for method in METHODS_REPAIR:
        if method not in tally["methods"]:
            continue
        cells = tally["methods"][method]
        skipped = sum(cells["not_scored"].values())
        lines.append(
            f"| {_name(method, result)} | {_cell(cells['compliance'])} "
            f"| {_cell(cells['source_fixed'])} | {_cell(cells['proposed'])} | {skipped} |"
        )
    lines += ["", "Per case, compliance with the hidden constraint:", ""]
    lines += ["| Case | Method | Compliance | Source case fixed |", "|---|---|---|---|"]
    for case_id in sorted(tally["per_case"]):
        for method in METHODS_REPAIR:
            if method not in tally["per_case"][case_id]:
                continue
            cells = tally["per_case"][case_id][method]
            lines.append(
                f"| {case_id} | {_name(method, result)} | {_cell(cells['compliance'])} | "
                f"{_cell(cells['source_fixed'])} |"
            )
    lines.append("")
    return lines


def _cost_section(result: Mapping[str, Any]) -> list[str]:
    queries = "native queries" if result["kernel"] == "native" else "oracle queries (no OCCT)"
    lines = [
        "## Cost per run",
        "",
        f"Credits and {queries} per run, averaged over every run of the method, with totals. "
        "Model requests and tokens are totals; offline tokens are the scripted usage of the "
        "fake wire.",
        "",
        "| Task | Method | Runs | Credits per run | Queries per run | Credits total | Queries "
        "total | Model requests | Tokens |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for task, methods in (("omission", METHODS_OMISSION), ("repair", METHODS_REPAIR)):
        tallied = result[task]["tally"]["methods"]
        for method in methods:
            if method not in tallied:
                continue
            cost = tallied[method]["cost"]
            lines.append(
                f"| {task} | {_name(method, result)} | {cost['runs']} "
                f"| {_num(cost['credits_per_run'])} "
                f"| {_num(cost['queries_per_run'])} | {cost['credits_total']} | "
                f"{cost['queries_total']} "
                f"| {cost['model_requests']} | {cost['tokens']} |"
            )
    setup = sum(result["setup_queries"].values())
    lines += [
        "",
        f"Case setup, not charged to any method: {setup} queries to measure the source pose "
        f"of each repair case.",
        "",
    ]
    return lines


# --- the command line ---------------------------------------------------------------------------


def _refuse(message: str) -> int:
    print(f"!! {message}")
    return 2


def _live_preconditions(
    args: argparse.Namespace, environ: Mapping[str, str]
) -> tuple[int, str] | str:
    """Return ``(call budget, key)`` when live mode may start, or the refusal text."""
    try:
        max_calls = int(args.max_calls) if args.max_calls is not None else 0
    except ValueError:
        max_calls = 0
    if max_calls < 1:
        return "--live needs --max-calls, a positive integer ceiling on provider requests"
    if any(environ.get(name) for name in GATE_MARKERS):
        return "live mode refuses to start inside a gate or a test run"
    key = environ.get("GROQ_API_KEY", "").strip()
    if not key:
        return "live mode needs GROQ_API_KEY in the environment"
    model = environ.get("TOLERANCE_ARENA_MODEL_ID", "").strip()
    if model and model != MODEL_ID:
        return f"live mode runs only {MODEL_ID}; TOLERANCE_ARENA_MODEL_ID names another model"
    return max_calls, key


def main(
    argv: list[str] | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    transport: Any = None,
) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--live", action="store_true", help="make real provider calls (owner only)")
    parser.add_argument("--max-calls", help="ceiling on provider requests, required with --live")
    parser.add_argument(
        "--pause-s", type=float, default=30.0, help="seconds between live model runs"
    )
    parser.add_argument("--kernel", choices=("native", "oracle"), default="native")
    parser.add_argument("--data-dir", type=Path, default=DATA_DIR)
    parser.add_argument("--out-json", type=Path)
    parser.add_argument("--out-md", type=Path)
    args = parser.parse_args(argv)
    env = os.environ if environ is None else environ
    key = OFFLINE_PLACEHOLDER_KEY
    ledger: CallLedger | None = None
    if args.live:
        checked = _live_preconditions(args, env)
        if isinstance(checked, str):
            return _refuse(checked)
        max_calls, key = checked
        ledger = CallLedger(max_calls)
        out_json = args.out_json or Path("runs/planted-live.json")
        out_md = args.out_md or Path("runs/planted-live.md")
        for path in (out_json, out_md):
            if path.exists():
                return _refuse(f"{path} exists: a live record is never overwritten")
    else:
        out_json = args.out_json or ROOT / "docs" / "evaluation.json"
        out_md = args.out_md or ROOT / "docs" / "evaluation.md"
    try:
        from tolerance_arena.agents import omission as _runtime  # noqa: F401
    except ImportError as exc:
        return _refuse(f"the agent runtime is not installed: run 'uv sync --group agents' ({exc})")
    if args.live and env is os.environ:
        os.environ.pop("GROQ_API_KEY", None)  # the CAD worker must not inherit the key

    print(LIVE_LABEL if args.live else OFFLINE_LABEL)
    public = load_public_cases(args.data_dir)
    recordings = None if args.live else load_json(Path(args.data_dir) / RECORDINGS_FILE)
    command = DEFAULT_COMMAND if not args.live else _live_command(args)
    try:
        if args.kernel == "native":
            from tolerance_arena.worker import CadWorker

            with CadWorker() as worker:
                kernel = Kernel("native", worker)
                raw = asyncio.run(_run(args, public, kernel, key, recordings, transport, ledger))
        else:
            kernel = Kernel("oracle")
            raw = asyncio.run(_run(args, public, kernel, key, recordings, transport, ledger))
    except Exception as exc:
        return _refuse(f"the benchmark failed with {type(exc).__name__}; nothing was written")
    answers = load_answers(args.data_dir)
    scored = score_raw(raw, answers)
    result = build_result(
        scored=scored,
        raw=raw,
        answers=answers,
        public=public,
        data_dir=args.data_dir,
        kernel=kernel,
        live=args.live,
        command=command,
        ledger=ledger,
    )
    text = json.dumps(result, indent=2, sort_keys=True, allow_nan=False) + "\n"
    if key != OFFLINE_PLACEHOLDER_KEY and key in text:
        return _refuse("the output would hold the key; nothing was written")
    markdown = render_markdown(result).rstrip("\n") + "\n"
    Path(out_json).parent.mkdir(parents=True, exist_ok=True)
    mode = "x" if args.live else "w"
    with open(out_json, mode, encoding="utf-8") as handle:
        handle.write(text)
    with open(out_md, mode, encoding="utf-8") as handle:
        handle.write(markdown)
    print(f"wrote {out_json} and {out_md}")
    return 0


async def _run(
    args: argparse.Namespace,
    public: PublicCases,
    kernel: Kernel,
    key: str,
    recordings: Mapping[str, Any] | None,
    transport: Any,
    ledger: CallLedger | None,
) -> dict[str, Any]:
    return await execute(
        public=public,
        kernel=kernel,
        live=args.live,
        key=key,
        recordings=recordings,
        transport=transport,
        ledger=ledger,
        pause_s=args.pause_s,
        sleep=_sleep,
    )


def _sleep(seconds: float) -> None:
    time.sleep(seconds)


def _live_command(args: argparse.Namespace) -> str:
    return (
        f"GROQ_API_KEY=... .venv/bin/python scripts/planted_benchmark.py --live "
        f"--max-calls {args.max_calls} --pause-s {args.pause_s:g} --kernel {args.kernel}"
    )


if __name__ == "__main__":
    sys.exit(main())
