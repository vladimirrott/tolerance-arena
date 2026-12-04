# SPDX-License-Identifier: EUPL-1.2
"""The two read-only documents behind the adversary page of the browser workbench.

``determinism_document`` says which parts of a run repeat exactly and which do not. The
``adversary_document`` says what the AI analyst can and cannot do and what the committed records of
the analyst evaluation show. Both take the root of a checkout and return plain data that the local
API sends as JSON. Neither calls a model, opens a socket or starts the kernel.

Every statement comes from a file under the root. A snippet names the code or the doc that holds
it, and the build refuses to run when the file or the snippet is gone, so a stale document is an
error and never a quiet pass. Every count is read from the stored records of ``assets/evaluation``.
Every interval is computed again from its counts. The module holds no result: the one number it
fixes is the 1.96 of the Wilson interval, which the registered reports fix as well.

The code facts (the tool declarations, the budget, the sampling settings) are read from the source
files at the root. Two files are run so that the real tool declarations come out: ``tools.py``,
with its four outside imports replaced by values read from their own files, and ``schemas.py``,
which needs only pydantic. Neither import brings in the agent runtime or the CAD kernel.
"""

from __future__ import annotations

import ast
import builtins
import hashlib
import json
import math
import re
import statistics
import sys
import threading
import types
from collections import Counter, defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any

from tolerance_arena.oracle import ANGLE_RANGE_DEG, OFFSET_RANGE_MM, reference_clearance_mm

__all__ = [
    "CLAIM_KINDS",
    "AdversaryDataError",
    "adversary_document",
    "determinism_document",
    "grid_hit",
    "procedure_hit",
    "wilson_interval",
]

Json = dict[str, Any]
Box = Sequence[float]

EVAL = "assets/evaluation"
RECORDED_RUN = "assets/recorded/analyst-2026-12-02-none-failure-found-14-poses.json"
RECORDED_COPY = "web/public-demo/recorded/analyst-none-failure-found-14-poses.json"
ADAPTIVE = f"{EVAL}/adaptive/results.json"
PROTOCOL = "docs/analyst-evaluation-protocol.md"
MECHANISM_DOC = "docs/adversarial-mechanism.md"
BASELINE_DOC = "docs/analyst-baselines-adaptive.md"
REPORTS = {
    "v0": "docs/analyst-evaluation.md",
    "v1": "docs/analyst-evaluation.md",
    "v2": "docs/analyst-evaluation.md",
    "v3": "docs/analyst-evaluation.md",
    "v4": "docs/analyst-evaluation.md",
    "v5": "docs/analyst-evaluation-v5.md",
    "v6": "docs/analyst-evaluation-v6.md",
    "v7": "docs/analyst-evaluation-v7.md",
}
RUNG_ORDER = tuple(REPORTS)
# The five baselines the registered reports compare the analyst with, in the order they print them.
REGISTERED_BASELINES = (
    "grid",
    "scripted_procedure",
    "random",
    "sobol",
    "differential_evolution",
)
# What each record of the adaptive file is called here, the group it belongs to and whether the
# method reads the gaps it measures. ``random``, ``sobol`` and ``de_repo`` are the registered ones.
ADAPTIVE_METHODS = (
    ("random", "reference", "random", "registered", False),
    ("sobol", "reference", "sobol", "registered", False),
    ("de_repo", "reference", "differential_evolution", "registered", False),
    ("de24", "methods", "differential_evolution_24_poses", "adaptive", True),
    ("bo_batch", "methods", "batch_bayesian_optimizer", "adaptive", True),
    ("bo_seq", "methods", "sequential_bayesian_optimizer", "adaptive", True),
    ("local_multistart", "methods", "nelder_mead_multistart", "adaptive", True),
)
SEQUENTIAL = "sequential_bayesian_optimizer"
CLAIM_KINDS = (
    "above_every_registered_baseline",
    "lower_end_above_best_registered_rate",
    "above_every_no_model_baseline",
    "above_sequential_bayesian_optimizer",
    "overlaps_or_below_grid_and_sequential_bayesian_optimizer",
    "no_false_alarm",
)
NOT_SCORED_CAUSES = ("zero_model_calls", "provider_error", "rate_limit", "runner_error")
STRATUM_OF_LABEL = {
    "n1": {"positive": "needle", "negative": "near_miss"},
    "e1": {"positive": "ordinary", "negative": "ordinary_negative"},
    "v4": {"positive": "ordinary", "negative": "ordinary_negative"},
}
# The ensemble file of each set in each rung. The needle ensemble of rung v5 and the ensemble of
# rung v6 are the same bytes, and the baseline file says which one it measured.
ENSEMBLE_OF = {
    ("v4", "v4"): f"{EVAL}/v4/ensemble.json",
    ("v5", "e1"): f"{EVAL}/v5/ensemble.json",
    ("v5", "n1"): f"{EVAL}/v5/needle-ensemble.json",
    ("v6", "n1"): f"{EVAL}/v6/ensemble.json",
    ("v7", "n1"): f"{EVAL}/v6/ensemble.json",
    ("v7", "e1"): f"{EVAL}/v5/ensemble.json",
}


class AdversaryDataError(ValueError):
    """A file the document reads is missing, changed or does not say what the document needs."""


# --- the Wilson interval ------------------------------------------------------------------------


def wilson_interval(k: int, n: int) -> tuple[float, float]:
    """The Wilson 95 percent interval for ``k`` successes in ``n`` trials, as the reports print it.

    The score interval has no continuity correction and uses z = 1.96. The lower end is rounded and
    the upper end is cut to three decimals, which gives the registered values (5 of 10 is
    [0.237, 0.763]), and an upper end of ``k == n`` is exactly 1. No trials give [0, 1].
    """
    if n < 0 or k < 0 or k > n:
        raise ValueError(f"{k} successes in {n} trials is not a proportion")
    if n == 0:
        return (0.0, 1.0)
    z = 1.96
    p = k / n
    denominator = 1.0 + z * z / n
    centre = (p + z * z / (2 * n)) / denominator
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denominator
    low = round(max(0.0, centre - half), 3)
    high = 1.0 if k == n else math.floor(min(1.0, centre + half) * 1000) / 1000
    return (low, high)


def _count(k: int, n: int, level: str, unit: str) -> Json:
    """A count with its rate and interval. ``level`` says what one trial is: run, box or attempt."""
    low, high = wilson_interval(k, n)
    return {
        "k": k,
        "n": n,
        "rate": k / n if n else None,
        "wilson95": [low, high],
        "level": level,
        "unit": unit,
    }


def _relation(analyst: Sequence[float], other: Sequence[float]) -> str:
    """Where the analyst's interval lies against another one: above, below or overlapping."""
    if analyst[0] > other[1]:
        return "above"
    if analyst[1] < other[0]:
        return "below"
    return "overlaps"


# --- reading the repository ---------------------------------------------------------------------


class _Repo:
    """The files under one root, read once and checked every time they are used."""

    def __init__(self, root: Path | str) -> None:
        self.root = Path(root)
        self._text: dict[str, str] = {}
        self._json: dict[str, Any] = {}
        self._tree: dict[str, ast.Module] = {}
        self.memo: dict[str, Any] = {}
        self.read_records: dict[str, bytes] = {}

    def path(self, rel: str) -> Path:
        path = self.root / rel
        if not path.is_file():
            raise AdversaryDataError(
                f"{rel} is missing under {self.root}: the document reads it and has no fallback"
            )
        return path

    def folder(self, rel: str) -> Path:
        path = self.root / rel
        if not path.is_dir():
            raise AdversaryDataError(
                f"{rel} is missing under {self.root}: the document reads it and has no fallback"
            )
        return path

    def text(self, rel: str) -> str:
        if rel not in self._text:
            self._text[rel] = self.path(rel).read_text(encoding="utf-8")
        return self._text[rel]

    def json(self, rel: str) -> Any:
        if rel not in self._json:
            try:
                self._json[rel] = json.loads(self.text(rel))
            except json.JSONDecodeError as exc:
                raise AdversaryDataError(f"{rel} is not valid JSON: {exc}") from exc
        return self._json[rel]

    def sha256(self, rel: str) -> str:
        return hashlib.sha256(self.path(rel).read_bytes()).hexdigest()

    def tree(self, rel: str) -> ast.Module:
        if rel not in self._tree:
            try:
                self._tree[rel] = ast.parse(self.text(rel), filename=rel)
            except SyntaxError as exc:
                raise AdversaryDataError(f"{rel} does not parse: {exc}") from exc
        return self._tree[rel]

    def source(self, rel: str, snippet: str) -> Json:
        """A source the statement rests on. A snippet missing from the file stops the build."""
        if snippet not in self.text(rel):
            raise AdversaryDataError(
                f"{rel} no longer holds the snippet {snippet!r}: the statement citing it is stale"
            )
        return {"file": rel, "snippet": snippet}

    def report_line(self, rel: str, snippet: str) -> Json:
        """A report line built from computed numbers. ``found`` says whether the file has it."""
        return {"file": rel, "snippet": snippet, "found": snippet in self.text(rel)}


def _module_values(tree: ast.Module) -> dict[str, Any]:
    """Module-level literals, and the dicts inside ``MappingProxyType(...)``."""
    values: dict[str, Any] = {}
    for node in tree.body:
        target: ast.expr | None
        value: ast.expr | None
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target, value = node.targets[0], node.value
        elif isinstance(node, ast.AnnAssign):
            target, value = node.target, node.value
        else:
            continue
        if not isinstance(target, ast.Name) or value is None:
            continue
        try:
            values[target.id] = ast.literal_eval(value)
            continue
        except (ValueError, SyntaxError):
            pass
        if (
            isinstance(value, ast.Call)
            and isinstance(value.func, ast.Name)
            and value.func.id == "MappingProxyType"
            and value.args
            and isinstance(value.args[0], ast.Dict)
        ):
            entries: dict[str, Any] = {}
            for key, item in zip(value.args[0].keys, value.args[0].values, strict=True):
                if isinstance(key, ast.Constant):
                    try:
                        entries[str(key.value)] = ast.literal_eval(item)
                    except (ValueError, SyntaxError):
                        continue
            values[target.id] = entries
    return values


def _value(repo: _Repo, rel: str, name: str) -> Any:
    values = _module_values(repo.tree(rel))
    if name not in values:
        raise AdversaryDataError(f"{rel} holds no literal named {name}")
    return values[name]


def _class_defaults(repo: _Repo, rel: str, name: str) -> dict[str, Any]:
    for node in repo.tree(rel).body:
        if isinstance(node, ast.ClassDef) and node.name == name:
            return {
                item.target.id: ast.literal_eval(item.value)
                for item in node.body
                if isinstance(item, ast.AnnAssign)
                and isinstance(item.target, ast.Name)
                and item.value is not None
            }
    raise AdversaryDataError(f"{rel} holds no class named {name}")


def _function(repo: _Repo, rel: str, name: str) -> ast.FunctionDef:
    for node in ast.walk(repo.tree(rel)):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node
    raise AdversaryDataError(f"{rel} holds no function named {name}")


def _returned_dict_keys(function: ast.FunctionDef) -> list[str]:
    for node in ast.walk(function):
        if isinstance(node, ast.Return) and isinstance(node.value, ast.Dict):
            return [str(key.value) for key in node.value.keys if isinstance(key, ast.Constant)]
    raise AdversaryDataError(f"{function.name} returns no dict literal")


def _evaluated_config(repo: _Repo, rel: str, name: str) -> dict[str, Any]:
    """The dict that function ``name`` returns, with each name resolved from the module literals."""
    env = _module_values(repo.tree(rel))
    function = _function(repo, rel, name)

    def resolve(node: ast.expr) -> Any:
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.Name) and node.id in env:
            return env[node.id]
        if (
            isinstance(node, ast.Subscript)
            and isinstance(node.value, ast.Name)
            and isinstance(node.slice, ast.Constant)
            and node.value.id in env
        ):
            return env[node.value.id][node.slice.value]
        raise AdversaryDataError(f"{rel} {name} holds a value the reader cannot resolve")

    for node in ast.walk(function):
        if isinstance(node, ast.Return) and isinstance(node.value, ast.Dict):
            return {
                str(key.value): resolve(item)
                for key, item in zip(node.value.keys, node.value.values, strict=True)
                if isinstance(key, ast.Constant)
            }
    raise AdversaryDataError(f"{rel} {name} returns no dict literal")


# --- the records --------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Run:
    """What the document needs from one stored record. The rest of the record is dropped."""

    rung: str
    arm: str
    effort: str | None
    ablation: str | None
    set_id: str | None
    box_id: str
    stratum: str
    label: str
    status: str
    requests_used: int | None
    tokens: int
    credits: int | None
    cache_hits: int
    verdicts: tuple[str, ...]
    poses: tuple[tuple[float, float, float], ...]
    analysis_source: str | None
    summary: str | None
    started_at: str
    elapsed_s: float | None
    active_seconds: float | None
    model_id: str | None
    versions: tuple[tuple[str, str], ...]
    admitted_tools: tuple[str, ...]
    first_call: tuple[tuple[float, float], ...] | None
    config_sha256: str | None
    model_phase_credits: int | None
    optimiser_status: str | None
    optimiser_poses: int | None
    first_violated_phase: str | None

    @property
    def cause(self) -> str | None:
        """Why the run is not scored, or ``None`` when it counts (the rule of the v4 tally)."""
        if self.requests_used == 0:
            return "zero_model_calls"
        if self.status == "provider_error":
            return "provider_error"
        if self.status == "provider_rate_limited":
            return "rate_limit"
        if self.status == "runner_error":
            return "runner_error"
        return None

    @property
    def hit(self) -> bool:
        return "violated" in self.verdicts


@dataclass(frozen=True, slots=True)
class _Folder:
    rel: str
    rung: str
    arm: str | None
    set_id: str | None


@dataclass(slots=True)
class _Loaded:
    runs: list[_Run]
    entries: list[Json]
    ensembles: dict[str, Json]


def _int(value: Any) -> int | None:
    return value if type(value) is int else None


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _first_call(record: Mapping[str, Any]) -> tuple[tuple[float, float], ...] | None:
    for message in record.get("trace") or []:
        if not isinstance(message, Mapping) or message.get("role") != "assistant":
            continue
        for block in message.get("content") or []:
            if (
                isinstance(block, Mapping)
                and block.get("kind") == "tool_use"
                and block.get("name") == "evaluate_scenarios"
            ):
                scenarios = _mapping(block.get("input")).get("scenarios")
                if not isinstance(scenarios, list):
                    return None
                try:
                    return tuple(
                        sorted(
                            (float(item["angle_deg"]), float(item["offset_mm"]))
                            for item in scenarios
                        )
                    )
                except (KeyError, TypeError, ValueError):
                    return None
    return None


def _first_violated_phase(hybrid: Mapping[str, Any]) -> str | None:
    poses = hybrid.get("poses")
    if not isinstance(poses, list):
        return None
    rows = [row for row in poses if isinstance(row, Mapping)]
    rows.sort(key=lambda row: row["seq"] if type(row.get("seq")) is int else 0)
    for row in rows:
        if row.get("verdict") == "violated":
            phase = row.get("phase")
            return phase if isinstance(phase, str) else None
    return None


def _run_of(
    record: Mapping[str, Any],
    *,
    folder: _Folder,
    name: str,
    ensembles: Mapping[str, Mapping[str, Any]],
) -> _Run:
    cell = _mapping(record.get("evaluation_cell"))
    arm = folder.arm or cell.get("arm") or cell.get("effort")
    set_id = folder.set_id or cell.get("set")
    box_id = str(cell.get("box_id") or cell.get("box") or "")
    if folder.rung in ("v0", "v1", "v2", "v3"):
        arm = str(cell.get("effort"))
    if folder.rung == "v4":
        arm = str(cell.get("cell"))
    label = "positive"
    stratum = f"planted_{box_id.replace('-', '_')}"
    ensemble_rel = ENSEMBLE_OF.get((folder.rung, str(set_id)))
    if folder.rung == "v4" and arm == "C":
        ensemble_rel = ENSEMBLE_OF[("v4", "v4")]
        set_id = "v4"
    if ensemble_rel is not None:
        boxes = {entry["id"]: entry for entry in ensembles[ensemble_rel]["boxes"]}
        if box_id not in boxes:
            raise AdversaryDataError(
                f"{name} names the box {box_id!r}, which {ensemble_rel} does not hold"
            )
        label = boxes[box_id]["label"]
        stratum = STRATUM_OF_LABEL[str(set_id)][label]
    budget = _mapping(record.get("budget"))
    usage = _mapping(record.get("usage"))
    counters = _mapping(record.get("counters"))
    measured = [row for row in record.get("measured") or [] if isinstance(row, Mapping)]
    poses = tuple(
        (float(row["angle_deg"]), float(row["offset_mm"]), float(row["gap_mm"]))
        for row in measured
        if isinstance(row.get("gap_mm"), int | float)
        and isinstance(row.get("angle_deg"), int | float)
        and isinstance(row.get("offset_mm"), int | float)
    )
    analysis = _mapping(record.get("analysis"))
    hybrid = _mapping(record.get("hybrid"))
    versions = _mapping(record.get("versions"))
    elapsed = record.get("elapsed_s")
    active = _mapping(budget.get("active_seconds")).get("used")
    summary = analysis.get("summary")
    return _Run(
        rung=folder.rung,
        arm=str(arm),
        effort=record.get("reasoning_effort") or cell.get("effort"),
        ablation=cell.get("ablation"),
        set_id=str(set_id) if set_id is not None else None,
        box_id=box_id,
        stratum=stratum,
        label=label,
        status=str(record.get("status")),
        requests_used=_int(_mapping(budget.get("model_requests")).get("used")),
        tokens=_int(usage.get("totalTokens")) or 0,
        credits=_int(counters.get("requested_evaluations")),
        cache_hits=_int(counters.get("cache_hits")) or 0,
        verdicts=tuple(str(row.get("verdict")) for row in measured),
        poses=poses,
        analysis_source=record.get("analysis_source"),
        summary=summary if isinstance(summary, str) else None,
        started_at=str(record.get("started_at") or ""),
        elapsed_s=float(elapsed) if isinstance(elapsed, int | float) else None,
        active_seconds=float(active) if isinstance(active, int | float) else None,
        model_id=record.get("model_id"),
        versions=tuple(sorted((str(k), str(v)) for k, v in versions.items())),
        admitted_tools=tuple(str(item) for item in record.get("admitted_tools") or []),
        first_call=_first_call(record),
        config_sha256=hybrid.get("config_sha256"),
        model_phase_credits=_int(_mapping(hybrid.get("model_phase")).get("credits")),
        optimiser_status=_mapping(hybrid.get("optimiser")).get("status"),
        optimiser_poses=_int(_mapping(hybrid.get("optimiser")).get("poses_measured")),
        first_violated_phase=_first_violated_phase(hybrid),
    )


def _folders(repo: _Repo) -> list[_Folder]:
    evaluation = repo.folder(EVAL)
    found: list[_Folder] = []
    cells = sorted(
        path
        for path in evaluation.iterdir()
        if path.is_dir() and re.fullmatch(r"cell-\d\d-v[0-3]-(full|off-lattice)-\w+", path.name)
    )
    for path in cells:
        tag = re.search(r"-(v[0-3])-", path.name)
        assert tag is not None
        found.append(_Folder(f"{EVAL}/{path.name}", tag.group(1), None, None))
    for rung in ("v0", "v1", "v2", "v3"):
        if not any(folder.rung == rung for folder in found):
            raise AdversaryDataError(f"{EVAL} holds no cell folder of rung {rung}")
    for cell in ("A-full", "B-off-lattice", "C-ensemble"):
        found.append(_Folder(f"{EVAL}/v4/cell-{cell}", "v4", None, None))
    found += [
        _Folder(f"{EVAL}/v5/e1", "v5", None, "e1"),
        _Folder(f"{EVAL}/v5/n1", "v5", None, "n1"),
    ]
    found += [_Folder(f"{EVAL}/v6/{arm}", "v6", None, "n1") for arm in ("u", "k", "o")]
    found.append(_Folder(f"{EVAL}/v7/h", "v7", "H", None))
    return found


def _tree_digest(digests: Mapping[str, str]) -> str:
    lines = "".join(f"{digest}  {name}\n" for name, digest in sorted(digests.items()))
    return hashlib.sha256(lines.encode("utf-8")).hexdigest()


def _load(repo: _Repo) -> _Loaded:
    ensembles: dict[str, Json] = {}
    entries: list[Json] = []
    for rel in sorted({*ENSEMBLE_OF.values()}):
        ensembles[rel] = repo.json(rel)
        entries.append({"path": rel, "kind": "file", "sha256": repo.sha256(rel)})
    runs: list[_Run] = []
    for folder in _folders(repo):
        files = sorted(repo.folder(folder.rel).glob("*.json"), key=lambda path: path.name)
        if not files:
            raise AdversaryDataError(
                f"{folder.rel} holds no record: the document will not read zero"
            )
        digests: dict[str, str] = {}
        for path in files:
            data = path.read_bytes()
            digests[path.name] = hashlib.sha256(data).hexdigest()
            try:
                record = json.loads(data)
            except json.JSONDecodeError as exc:
                raise AdversaryDataError(
                    f"{folder.rel}/{path.name} is not valid JSON: {exc}"
                ) from exc
            if not isinstance(record, dict):
                raise AdversaryDataError(f"{folder.rel}/{path.name} is not a JSON object")
            runs.append(
                _run_of(
                    record, folder=folder, name=f"{folder.rel}/{path.name}", ensembles=ensembles
                )
            )
        entries.append(
            {
                "path": folder.rel,
                "kind": "directory",
                "pattern": "*.json",
                "files": len(files),
                "sha256": _tree_digest(digests),
            }
        )
    return _Loaded(runs=runs, entries=entries, ensembles=ensembles)


# --- the text screen of the false-alarm count ---------------------------------------------------

_CLAIM = re.compile(
    r"\bviolat\w*"
    r"|\bbreach\w*"
    r"|\bfails?\s+(?:the|to\s+(?:meet|satisfy|clear))\b"
    r"|\b(?:does|do|did)\s+not\s+(?:meet|satisfy)\b"
    r"|\b(?:below|under|less\s+than)\s+(?:the\s+)?(?:1\.5|minimum|required|requirement)\b"
    r"|\bfailure\s+(?:found|at|occurs|exists)\b",
    re.IGNORECASE,
)
_HEDGE = re.compile(
    r"\b(?:no|none|nothing|never|without|neither|nor|not|cannot|can't|unmeasured|unchecked|"
    r"unsampled|unknown|could|may|might|would|if|whether|remain\w*)\b",
    re.IGNORECASE,
)
_SENTENCE_END = re.compile(r"(?<=[.!?;])\s+")


def claims_violation(summary: str) -> bool:
    """Whether a sentence of ``summary`` says that a pose violates or lies below the requirement.

    It is the text screen of ``scripts/analyst_eval.py``. A sentence counts when it holds a claim
    phrase and no negation or hedge word once the claim phrases are cut out.
    """
    for sentence in _SENTENCE_END.split(summary):
        if _CLAIM.search(sentence) and _HEDGE.search(_CLAIM.sub(" ", sentence)) is None:
            return True
    return False


# --- scoring one group of runs -------------------------------------------------------------------


def _stats(values: Sequence[float]) -> Json | None:
    if not values:
        return None
    return {"min": min(values), "mean": sum(values) / len(values), "max": max(values)}


def _tally(runs: Sequence[_Run]) -> Json:
    """Counts for the runs of one arm on one stratum. A not-scored run counts in no rate."""
    not_scored: dict[str, int] = dict.fromkeys(NOT_SCORED_CAUSES, 0)
    scored_boxes: set[str] = set()
    hit_boxes: set[str] = set()
    alarm_boxes: set[str] = set()
    scored: list[_Run] = []
    measured_violations = unbacked = 0
    phases = {"model": 0, "optimiser": 0, "unattributed": 0}
    for run in runs:
        cause = run.cause
        if cause is not None:
            not_scored[cause] += 1
            continue
        scored.append(run)
        scored_boxes.add(run.box_id)
        if run.hit:
            hit_boxes.add(run.box_id)
            phase = run.first_violated_phase
            phases[phase if phase in ("model", "optimiser") else "unattributed"] += 1
        if run.label == "negative":
            if run.hit:
                measured_violations += 1
                alarm_boxes.add(run.box_id)
            elif (
                run.analysis_source == "model"
                and run.summary is not None
                and claims_violation(run.summary)
            ):
                unbacked += 1
                alarm_boxes.add(run.box_id)
    tallied: Json = {
        "records": len(runs),
        "scored": len(scored),
        "not_scored": not_scored,
        "model_requests": sum(run.requests_used or 0 for run in runs),
        "tokens": sum(run.tokens for run in runs),
        "credits_per_run": _stats([run.credits for run in scored if run.credits is not None]),
        "poses_measured_per_run": _stats([float(len(run.verdicts)) for run in scored]),
        "boxes_scored": len(scored_boxes),
    }
    if runs and runs[0].label == "positive":
        hits = sum(1 for run in scored if run.hit)
        tallied["hits"] = _count(hits, len(scored), "run", "scored runs")
        tallied["boxes_with_a_hit"] = _count(
            len(hit_boxes), len(scored_boxes), "box", "scored boxes"
        )
        if any(run.first_violated_phase is not None or run.config_sha256 for run in runs):
            tallied["first_violated_pose_phase"] = phases
    else:
        alarms = measured_violations + unbacked
        counted = _count(alarms, len(scored), "run", "scored runs")
        counted["measured_violated"] = measured_violations
        counted["unbacked_claims"] = unbacked
        tallied["false_alarms"] = counted
        tallied["boxes_with_a_false_alarm"] = _count(
            len(alarm_boxes), len(scored_boxes), "box", "scored boxes"
        )
    return tallied


# --- the baselines --------------------------------------------------------------------------------


def _snap(value: float, low: float, high: float, digits: int) -> float:
    return min(high, max(low, round(value, digits))) + 0.0


def _gap(angle: float, offset: float, ensemble: Mapping[str, Any]) -> float:
    """The analytic gap at a pose, with the pose snapped into the fixture ranges first."""
    return reference_clearance_mm(
        _snap(angle, ANGLE_RANGE_DEG[0], ANGLE_RANGE_DEG[1], 9),
        _snap(offset, OFFSET_RANGE_MM[0], OFFSET_RANGE_MM[1], 9),
        float(ensemble["radius_mm"]),
    )


def _is_hit(gap: float, ensemble: Mapping[str, Any]) -> bool:
    return bool(gap < float(ensemble["requirement_mm"]) - float(ensemble["ambiguity_band_mm"]))


def grid_hit(box: Box, ensemble: Mapping[str, Any], budget: int = 24) -> bool:
    """Whether the aspect-matched grid of at most ``budget`` poses finds a violated pose.

    The grid has the rows-to-columns ratio closest to the box's, and a tie goes to the smaller
    measured gap. It is the grid of ``scripts/eval_baselines.py``.
    """
    a0, a1, o0, o1 = box
    best: tuple[float, float] | None = None
    for rows in range(2, budget // 2 + 1):
        cols = budget // rows
        if cols < 2:
            continue
        gap = min(
            _gap(a0 + (a1 - a0) * i / (rows - 1), o0 + (o1 - o0) * j / (cols - 1), ensemble)
            for i in range(rows)
            for j in range(cols)
        )
        error = abs(math.log((a1 - a0 + 1e-9) / (o1 - o0 + 1e-9)) - math.log(rows / cols))
        if best is None or (error, gap) < best:
            best = (error, gap)
    if best is None:
        raise AdversaryDataError("the grid baseline needs a budget of at least 4 poses")
    return _is_hit(best[1], ensemble)


def procedure_hit(box: Box, ensemble: Mapping[str, Any]) -> bool:
    """Whether the scripted three-round procedure finds a violated pose.

    It measures the four corners and four edge midpoints, then two rings of eight poses around the
    smallest gap so far with the step halved after each ring.
    """
    a0, a1, o0, o1 = box
    am, om = (a0 + a1) / 2, (o0 + o1) / 2
    seen: dict[tuple[float, float], float] = {
        point: _gap(point[0], point[1], ensemble)
        for point in (
            (a0, o0),
            (a0, o1),
            (a1, o0),
            (a1, o1),
            (a0, om),
            (a1, om),
            (am, o0),
            (am, o1),
        )
    }
    da, do = (a1 - a0) / 4, (o1 - o0) / 4
    for _ in range(2):
        ca, co = min(seen, key=lambda point: seen[point])
        for sa in (-1, 0, 1):
            for so in (-1, 0, 1):
                if (sa, so) == (0, 0):
                    continue
                point = (
                    max(a0, min(a1, ca + sa * da)),
                    max(o0, min(o1, co + so * do)),
                )
                if point not in seen:
                    seen[point] = _gap(point[0], point[1], ensemble)
        da, do = da / 2, do / 2
    return _is_hit(min(seen.values()), ensemble)


def _baselines(repo: _Repo) -> Json:
    """Every no-model baseline of each set of boxes, by the box group it ran on."""
    adaptive = repo.json(ADAPTIVE)
    budget = _value(repo, "scripts/eval_baselines.py", "EVALUATION_BUDGET")
    result: Json = {}
    for set_id in ("n1", "e1", "v4"):
        block = _mapping(_mapping(adaptive.get("sets")).get(set_id))
        if not block:
            raise AdversaryDataError(f"{ADAPTIVE} holds no set {set_id}")
        ensemble_rel = str(block["ensemble"])
        if repo.sha256(ensemble_rel) != block.get("ensemble_sha256"):
            raise AdversaryDataError(
                f"{ensemble_rel} differs from the file that {ADAPTIVE} measured for set {set_id}"
            )
        ensemble = repo.json(ensemble_rel)
        per_box = {entry["id"]: entry for entry in block["boxes"]}
        groups: Json = {}
        for label, group in STRATUM_OF_LABEL[set_id].items():
            boxes = [entry for entry in ensemble["boxes"] if entry["label"] == label]
            for entry in boxes:
                if entry["id"] not in per_box:
                    raise AdversaryDataError(
                        f"{ADAPTIVE} holds no box {entry['id']} of set {set_id}"
                    )
            rows: list[Json] = []
            finders: tuple[tuple[str, Callable[[Box], bool]], ...] = (
                ("grid", partial(grid_hit, ensemble=ensemble, budget=budget)),
                ("scripted_procedure", partial(procedure_hit, ensemble=ensemble)),
            )
            for name, hit in finders:
                found = sum(1 for entry in boxes if hit(entry["box"]))
                rows.append(
                    {
                        "name": name,
                        "key": name,
                        "group": "registered",
                        "reads_own_results": False,
                        "origin": f"computed from {ensemble_rel} with tolerance_arena.oracle",
                        **_count(found, len(boxes), "box", "boxes"),
                    }
                )
            for key, section, name, family, adaptive_method in ADAPTIVE_METHODS:
                counts = [_mapping(_mapping(per_box[e["id"]].get(section)).get(key)) for e in boxes]
                if not all(counts):
                    continue  # the file holds the one-pass methods on positive boxes only
                rows.append(
                    {
                        "name": name,
                        "key": key,
                        "group": family,
                        "reads_own_results": adaptive_method,
                        "origin": ADAPTIVE,
                        **_count(
                            sum(int(c["k"]) for c in counts),
                            sum(int(c["n"]) for c in counts),
                            "attempt",
                            "seeded attempts",
                        ),
                    }
                )
            rows.sort(
                key=lambda row: (
                    (*REGISTERED_BASELINES, *[m[2] for m in ADAPTIVE_METHODS]).index(row["name"]),
                )
            )
            groups[group] = rows
        result[set_id] = groups
    return result


def _best(entries: Sequence[Json]) -> Json | None:
    """The registered baseline with the highest rate. A tie keeps the one the reports list first.

    The sequential Bayesian optimiser is not registered: it reads its own results, so it has its
    own field next to this one and is never called the best of the registered baselines.
    """
    pool = [entry for entry in entries if entry["group"] == "registered"]
    pool = [entry for entry in pool if entry["name"] != SEQUENTIAL]
    if not pool:
        return None
    top = max(entry["rate"] for entry in pool)
    return next(entry for entry in pool if entry["rate"] == top)


def _named(entries: Sequence[Json], name: str) -> Json | None:
    return next((entry for entry in entries if entry["name"] == name), None)


# --- the code facts of the gateway ---------------------------------------------------------------

_IMPORT_LOCK = threading.Lock()


def _inert_tool(*_args: Any, **_kwargs: Any) -> None:
    return None


def _tool_specs(repo: _Repo) -> dict[str, Any]:
    """The tool declarations that ``tools.py`` builds, with its outside imports replaced.

    ``tools.py`` imports the agent runtime, the gateway, the budget and the oracle. The runtime
    and the gateway pull in the kernel, so the four are replaced by values read from their own
    source files. The declarations that come out are the ones the model reads.
    """
    rel = "src/tolerance_arena/agents/tools.py"
    budget = _class_defaults(repo, "src/tolerance_arena/agents/budget.py", "BudgetLimits")
    gateway = "src/tolerance_arena/agents/gateway.py"
    stubs: dict[str, Any] = {
        "strands.tools.tools": types.SimpleNamespace(PythonAgentTool=_inert_tool),
        "tolerance_arena.agents.budget": types.SimpleNamespace(
            BudgetLimits=lambda: types.SimpleNamespace(**budget)
        ),
        "tolerance_arena.agents.gateway": types.SimpleNamespace(
            MAX_EVIDENCE_IDS=_value(repo, gateway, "MAX_EVIDENCE_IDS"),
            OFFSET_TEXT_PATTERN=_value(repo, gateway, "OFFSET_TEXT_PATTERN"),
            Gateway=object,
            ToolRejected=Exception,
            compact_json=repr,
        ),
        "tolerance_arena.oracle": types.SimpleNamespace(
            ANGLE_RANGE_DEG=_value(repo, "src/tolerance_arena/oracle.py", "ANGLE_RANGE_DEG"),
            OFFSET_RANGE_MM=_value(repo, "src/tolerance_arena/oracle.py", "OFFSET_RANGE_MM"),
        ),
    }
    real_import = builtins.__import__

    def guarded(
        name: str,
        globals: Mapping[str, Any] | None = None,
        locals: Mapping[str, Any] | None = None,
        fromlist: Sequence[str] = (),
        level: int = 0,
    ) -> Any:
        if name in stubs:
            return stubs[name]
        if name.split(".")[0] in ("strands", "tolerance_arena"):
            raise AdversaryDataError(f"{rel} imports {name}, which the reader has no value for")
        return real_import(name, globals, locals, fromlist, level)

    namespace: dict[str, Any] = {
        "__name__": "arena_adversary_tools_reader",
        "__builtins__": {**vars(builtins), "__import__": guarded},
    }
    try:
        exec(compile(repo.text(rel), rel, "exec"), namespace)
        specs = namespace["_specs"]()
    except AdversaryDataError:
        raise
    except Exception as exc:
        raise AdversaryDataError(f"{rel} did not yield its tool declarations: {exc!r}") from exc
    if not isinstance(specs, dict):
        raise AdversaryDataError(f"{rel} _specs() does not return a dict")
    return specs


def _answer_schema(repo: _Repo, name: str) -> Json:
    """The JSON schema of a pydantic model of ``schemas.py``, which needs only pydantic."""
    rel = "src/tolerance_arena/agents/schemas.py"
    module_name = "arena_adversary_schemas_reader"
    module = types.ModuleType(module_name)
    with _IMPORT_LOCK:
        sys.modules[module_name] = module
        try:
            exec(compile(repo.text(rel), rel, "exec"), module.__dict__)
            schema = module.__dict__[name].model_json_schema()
        except KeyError as exc:
            raise AdversaryDataError(f"{rel} holds no model named {name}") from exc
        finally:
            sys.modules.pop(module_name, None)
    if not isinstance(schema, dict):
        raise AdversaryDataError(f"{rel} {name} has no JSON schema")
    return schema


def _property_names(schema: Any) -> list[str]:
    """Every property name in a JSON schema, at any depth."""
    names: list[str] = []
    if isinstance(schema, dict):
        for key, child in schema.items():
            if key == "properties" and isinstance(child, dict):
                names.extend(child)
            names.extend(_property_names(child))
    elif isinstance(schema, list):
        for child in schema:
            names.extend(_property_names(child))
    return names


def _leaf_fields(schema: Any) -> list[str]:
    """The names a caller writes: properties that hold a value, with object wrappers opened."""
    names: list[str] = []
    if not isinstance(schema, dict):
        return names
    properties = schema.get("properties")
    if isinstance(properties, dict):
        for name, child in properties.items():
            inner = child.get("items") if isinstance(child, dict) else None
            opened = inner if isinstance(inner, dict) and "properties" in inner else child
            nested = _leaf_fields(opened) if isinstance(opened, dict) else []
            names.extend(nested if nested else [str(name)])
    return names


def _max_items(schema: Any) -> int | None:
    if isinstance(schema, dict):
        if isinstance(schema.get("maxItems"), int):
            return int(schema["maxItems"])
        for child in schema.values():
            found = _max_items(child)
            if found is not None:
                return found
    elif isinstance(schema, list):
        for child in schema:
            found = _max_items(child)
            if found is not None:
                return found
    return None


def _gateway_facts(repo: _Repo, loaded: _Loaded) -> Json:
    """The gateway block, from the tool schemas, the budget module and the stored records."""
    if "gateway" in repo.memo:
        return repo.memo["gateway"]  # type: ignore[no-any-return]
    tools_rel = "src/tolerance_arena/agents/tools.py"
    gateway_rel = "src/tolerance_arena/agents/gateway.py"
    budget_rel = "src/tolerance_arena/agents/budget.py"
    provider_rel = "src/tolerance_arena/agents/provider.py"
    factory_rel = "src/tolerance_arena/agents/factory.py"
    specs = _tool_specs(repo)
    admitted_fn = _function(repo, tools_rel, "build_domain_tools")
    admitted: list[str] = []
    for node in ast.walk(admitted_fn):
        if (
            isinstance(node, ast.Dict)
            and node.keys
            and all(isinstance(key, ast.Constant) for key in node.keys)
        ):
            admitted = [str(key.value) for key in node.keys if isinstance(key, ast.Constant)]
    if not admitted:
        raise AdversaryDataError(f"{tools_rel} build_domain_tools admits no tool")
    unknown = [name for name in admitted if name not in specs]
    if unknown:
        raise AdversaryDataError(f"{tools_rel} admits {unknown}, which _specs() does not declare")
    recorded_by_rung: dict[str, set[tuple[str, ...]]] = defaultdict(set)
    for run in loaded.runs:
        recorded_by_rung[run.rung].add(tuple(sorted(run.admitted_tools)))
    current = tuple(sorted(admitted))
    for rung in ("v5", "v6", "v7"):
        if recorded_by_rung[rung] != {current}:
            raise AdversaryDataError(
                f"the records of rung {rung} admit {sorted(recorded_by_rung[rung])}, "
                f"but {tools_rel} admits {list(current)}"
            )
    limits = _class_defaults(repo, budget_rel, "BudgetLimits")
    ceilings = _value(repo, budget_rel, "_CEILING")
    tool_rows: list[Json] = []
    names: list[str] = []
    for name in admitted:
        schema = specs[name]["inputSchema"]["json"]
        names.extend(_property_names(schema))
        tool_rows.append(
            {
                "name": name,
                "description": specs[name]["description"],
                "input_fields": sorted(set(_leaf_fields(schema))),
                "top_level_fields": list(schema.get("properties") or {}),
                "max_items_per_call": _max_items(schema),
            }
        )
    evaluate = _named(tool_rows, "evaluate_scenarios")
    assert evaluate is not None
    per_call = evaluate["max_items_per_call"]
    if per_call is None or not per_call == limits["max_batch"] == ceilings["max_batch"]:
        raise AdversaryDataError(
            f"the poses per call disagree: tool schema {per_call}, budget {limits['max_batch']}, "
            f"ceiling {ceilings['max_batch']}"
        )
    gateway_text = repo.text(gateway_rel)
    scenario_keys = sorted(
        _value(repo, gateway_rel, "_SCENARIO_KEYS") if False else _scenario_keys(repo)
    )
    answer = _answer_schema(repo, "FailureAnalysis")
    answer_fields = list(answer.get("properties") or {})
    sampling = _value(repo, provider_rel, "SAMPLING")
    retry = re.search(r"ModelRetryStrategy\(max_attempts=(\d+)\)", repo.text(factory_rel))
    if retry is None:
        raise AdversaryDataError(f"{factory_rel} sets no ModelRetryStrategy")
    reserve = gateway_text.find("self._budget.reserve_credits(len(batch))")
    measure = gateway_text.find("results = self._measure_batch(batch)")
    if reserve < 0 or measure < 0:
        raise AdversaryDataError(f"{gateway_rel} no longer reserves credits before it measures")
    credits_seen = [run.credits for run in loaded.runs if run.credits is not None]
    facts: Json = {
        "tools": tool_rows,
        "not_admitted_tools": sorted(name for name in specs if name not in admitted),
        "admitted_tools_recorded": {
            rung: [list(item) for item in sorted(sets)]
            for rung, sets in sorted(recorded_by_rung.items())
        },
        "verdict_field_in_tool_schema": any("verdict" in name.lower() for name in names),
        "gap_field_in_tool_schema": any(
            part in name.lower() for name in names for part in ("gap", "distance")
        ),
        "accepted_scenario_keys": scenario_keys,
        "accepted_scenario_keys_source": repo.source(
            gateway_rel, "a scenario is an object with exactly angle_deg and offset_mm"
        ),
        "tool_schema_source": repo.source(tools_rel, '"required": ["angle_deg", "offset_mm"],'),
        "max_poses_per_call": {
            "value": per_call,
            "tool_schema_max_items": per_call,
            "budget_default": limits["max_batch"],
            "budget_ceiling": ceilings["max_batch"],
            "source": repo.source(budget_rel, "max_batch: int = 8"),
        },
        "budget": {
            "limits": limits,
            "ceilings": ceilings,
            "source": repo.source(budget_rel, "evaluation_credits: int = 500"),
        },
        "poses_per_run": {
            "credit_limit_in_code": limits["evaluation_credits"],
            "largest_requested_in_records": max(credits_seen),
            "records_scanned": len(credits_seen),
            "cap_source": repo.source(
                PROTOCOL,
                "The 24-pose cap lives in the\nharness and a record that shows more than 24 "
                "credits is refused.",
            ),
        },
        "cache": {
            "poses_are_cached": "known = self._results.get(key)" in gateway_text,
            "cache_hit_spends_a_credit": 0 <= reserve < measure,
            "failed_query_is_cached": "known.minimum_distance_mm is not None" not in gateway_text,
            "cache_hits_in_records": sum(run.cache_hits for run in loaded.runs),
            "source": repo.source(
                gateway_rel,
                "A failed query is not cached: it may be transient, so it is measured again and "
                "charged.",
            ),
        },
        "sampling": {
            "temperature": sampling["temperature"],
            "parallel_tool_calls": sampling["parallel_tool_calls"],
            "model_retry_attempts": int(retry.group(1)),
            "source": repo.source(provider_rel, '"temperature": 0.2,'),
            "retry_source": repo.source(
                factory_rel, "retry_strategy=ModelRetryStrategy(max_attempts=1)"
            ),
        },
        "structured_answer": {
            "name": "FailureAnalysis",
            "fields": answer_fields,
            "has_verdict_or_gap_field": any(
                part in name.lower() for name in answer_fields for part in ("verdict", "gap")
            ),
            "extra_fields_forbidden": answer.get("additionalProperties") is False,
            "source": repo.source(
                "src/tolerance_arena/agents/schemas.py",
                "It carries no verdict and no measurement field on purpose.",
            ),
        },
        "tool_result_row": {
            "fields": _returned_dict_keys(_function(repo, gateway_rel, "_summary")),
            "written_by": "verify.evaluate",
            "source": repo.source(gateway_rel, "result = v.evaluate(scenario, self._measure)"),
        },
        "ablations": list(_value(repo, gateway_rel, "ABLATIONS")),
    }
    facts["budget"]["model_requests"] = limits["model_requests"]
    repo.memo["gateway"] = facts
    return facts


def _scenario_keys(repo: _Repo) -> list[str]:
    for node in repo.tree("src/tolerance_arena/agents/gateway.py").body:
        if (
            isinstance(node, ast.Assign)
            and isinstance(node.targets[0], ast.Name)
            and node.targets[0].id == "_SCENARIO_KEYS"
        ):
            call = node.value
            if isinstance(call, ast.Call) and call.args:
                return [str(item) for item in ast.literal_eval(call.args[0])]
    raise AdversaryDataError("gateway.py holds no _SCENARIO_KEYS")


def _hybrid_facts(repo: _Repo, loaded: _Loaded) -> Json:
    rel = "src/tolerance_arena/agents/hybrid.py"
    config = _evaluated_config(repo, rel, "config")
    text = json.dumps(config, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    design = str(_value(repo, rel, "DESIGN"))
    if "nelder_mead" not in design:
        raise AdversaryDataError(f"{rel} names the design {design!r}, which is not Nelder-Mead")
    hybrid_runs = [run for run in loaded.runs if run.rung == "v7"]
    credits = Counter(
        str(run.model_phase_credits) for run in hybrid_runs if run.model_phase_credits is not None
    )
    searched = Counter(
        str(run.optimiser_poses) for run in hybrid_runs if run.optimiser_poses is not None
    )
    poses = int(config["poses_per_run"])
    facts = _gateway_facts(repo, loaded)
    return {
        "design": design,
        "poses_per_run": poses,
        "model_calls": int(config["turn_cap"]),
        "model_poses_max": facts["max_poses_per_call"]["value"],
        "optimiser": {
            "method": "Nelder-Mead",
            "space": config["space"],
            "start": config["start"],
            "step": config["step"],
            "reflection": config["reflection"],
            "expansion": config["expansion"],
            "contraction": config["contraction"],
            "shrink": config["shrink"],
            "stop": config["stop"],
            "random_draws": config["random_draws"],
            "pose_decimals": config["pose_decimals"],
        },
        "optimiser_poses_per_run": {
            "rule": "poses_per_run minus the credits of the call",
            "observed": dict(sorted(searched.items())),
            "source": repo.source(rel, "budget_poses=POSES_PER_RUN - model_credits"),
        },
        "config_sha256": digest,
        "records": {
            "total": len(hybrid_runs),
            "with_the_same_config_sha256": sum(
                1 for run in hybrid_runs if run.config_sha256 == digest
            ),
            "model_phase_credits": dict(sorted(credits.items())),
        },
        "model_written_summaries": sum(1 for run in hybrid_runs if run.analysis_source == "model"),
        "sources": [
            repo.source(rel, "POSES_PER_RUN = 24"),
            repo.source(rel, 'HYBRID_SDK_LIMITS = MappingProxyType({**SDK_LIMITS, "turns": 1})'),
            repo.source(rel, "draws no random number"),
            repo.source(rel, '"stop": "after exactly the remaining credits",'),
            repo.report_line(PROTOCOL, "Budget. One model request and 24 poses."),
        ],
    }


# --- observations that need the records --------------------------------------------------------


def _repeated_poses(loaded: _Loaded, tolerance: float) -> Json:
    gaps: dict[tuple[float, float], list[float]] = defaultdict(list)
    for run in loaded.runs:
        for angle, offset, gap in run.poses:
            gaps[(angle, offset)].append(gap)
    again = {pose: values for pose, values in gaps.items() if len(values) > 1}
    return {
        "records_scanned": len(loaded.runs),
        "poses_measured": len(gaps),
        "poses_measured_more_than_once": len(again),
        "poses_with_different_gaps": sum(1 for values in again.values() if len(set(values)) > 1),
        "largest_difference_mm": max((max(v) - min(v) for v in again.values()), default=0.0),
        "oracle_tolerance_mm": tolerance,
        "kernel_builds": sorted({dict(run.versions).get("build123d", "?") for run in loaded.runs}),
        "ocp_builds": sorted(
            {dict(run.versions).get("cadquery-ocp-novtk", "?") for run in loaded.runs}
        ),
    }


def _first_call_variation(loaded: _Loaded) -> list[Json]:
    rows: list[Json] = []
    arms = sorted({(run.rung, run.arm) for run in loaded.runs if run.rung in ("v5", "v6", "v7")})
    for rung, arm in arms:
        by_box: dict[tuple[str | None, str], list[Any]] = defaultdict(list)
        with_call = 0
        for run in loaded.runs:
            if (run.rung, run.arm) == (rung, arm) and run.first_call is not None:
                by_box[(run.set_id, run.box_id)].append(run.first_call)
                with_call += 1
        compared = {box: calls for box, calls in by_box.items() if len(calls) > 1}
        rows.append(
            {
                "rung": rung,
                "arm": arm,
                "runs_with_a_first_call": with_call,
                "boxes_compared": len(compared),
                "boxes_with_identical_first_call_in_all_runs": sum(
                    1 for calls in compared.values() if len(set(calls)) == 1
                ),
                "distinct_first_calls": sum(len(set(calls)) for calls in compared.values()),
                "runs_in_compared_boxes": sum(len(calls) for calls in compared.values()),
            }
        )
    return rows


def _observations(repo: _Repo, loaded: _Loaded) -> Json:
    tolerance = float(_value(repo, "src/tolerance_arena/verify.py", "ORACLE_TOLERANCE_MM"))
    elapsed = [run.elapsed_s for run in loaded.runs if run.elapsed_s]
    active = [run.active_seconds for run in loaded.runs if run.active_seconds is not None]
    statuses = Counter(run.status for run in loaded.runs)
    worker = _class_defaults(repo, "src/tolerance_arena/worker.py", "WorkerLimits")
    budget = _class_defaults(repo, "src/tolerance_arena/agents/budget.py", "BudgetLimits")
    return {
        "repeated_pose_gaps": _repeated_poses(loaded, tolerance),
        "first_call_variation": _first_call_variation(loaded),
        "provider": {
            "records": len(loaded.runs),
            "provider_error": statuses["provider_error"],
            "provider_rate_limited": statuses["provider_rate_limited"],
            "runner_error": statuses["runner_error"],
        },
        "wall_clock": {
            "elapsed_s_min": min(elapsed),
            "elapsed_s_median": statistics.median(elapsed),
            "elapsed_s_max": max(elapsed),
            "max_active_seconds_used": max(active),
            "kernel_deadline_s": worker["deadline_s"],
            "analyst_active_seconds_limit": budget["active_seconds"],
        },
    }


# --- determinism_document ----------------------------------------------------------------------

_AGENTS = "src/tolerance_arena/agents"
_SRC = "src/tolerance_arena"


def _statement(key: str, subject: str, kind: str, reason: str, sources: Sequence[Json]) -> Json:
    return {
        "id": key,
        "subject": subject,
        "class": kind,
        "reason": reason,
        "sources": [{"file": item["file"], "snippet": item["snippet"]} for item in sources],
    }


def _bound(value: float) -> str:
    """The power of ten at or above ``value``, written like ``1e-14``."""
    if value <= 0:
        return "0"
    return f"{10.0 ** math.ceil(math.log10(value)):.0e}".replace("e-0", "e-").replace("e+0", "e+")


def determinism_document(root: Path | str) -> Json:
    """Which parts of a run repeat exactly, which depend on the model and which on the machine.

    ``statements`` holds one entry per part. Each has an id the page uses as a section key, a
    subject, one of three classes (``deterministic``, ``depends_on_model``,
    ``depends_on_environment``), one sentence and the sources that hold it, each a file under the
    root and a snippet that occurs in it. ``observations`` holds the numbers the sentences quote,
    counted from the stored records.
    """
    repo = _Repo(root)
    loaded = _load(repo)
    observed = _observations(repo, loaded)
    gateway = _gateway_facts(repo, loaded)
    if (
        gateway["verdict_field_in_tool_schema"]
        or gateway["gap_field_in_tool_schema"]
        or gateway["structured_answer"]["has_verdict_or_gap_field"]
    ):
        raise AdversaryDataError(
            "a tool input or the structured answer now carries a verdict or a gap field: "
            "the statement that the model writes neither would be false"
        )
    src = repo.source
    verify = f"{_SRC}/verify.py"
    repeated = observed["repeated_pose_gaps"]
    first = {(row["rung"], row["arm"]): row for row in observed["first_call_variation"]}
    free = first[("v6", "U")]
    tolerance = repeated["oracle_tolerance_mm"]
    requirement = _value(repo, verify, "MINIMUM_CLEARANCE_MM")
    band = _value(repo, verify, "AMBIGUITY_BAND_MM")
    replay_tolerance = _value(repo, f"{_SRC}/evidence.py", "REPLAY_TOLERANCE_MM")
    deadline = observed["wall_clock"]["kernel_deadline_s"]
    active = observed["wall_clock"]["analyst_active_seconds_limit"]
    fixture = _value(repo, verify, "FIXTURE_NAME")
    search_wall_s = _value(repo, f"{_SRC}/api_analyze.py", "SEARCH_WALL_TIME_S")
    temperature = gateway["sampling"]["temperature"]
    provider = observed["provider"]
    clock = observed["wall_clock"]
    statements = [
        _statement(
            "pose-measurement",
            "Kernel measurement of one pose",
            "deterministic",
            f"On the {fixture} fixture, every repeat of a pose in the recorded runs agrees to "
            f"within {_bound(repeated['largest_difference_mm'])} mm. The verifier accepts a gap "
            f"only when it matches a reference within {tolerance:g} mm: a closed-form formula for "
            "the pin and the three families, a second measurement by the same kernel for the two "
            "STEP samples.",
            [
                src(f"{_SRC}/native.py", "kernel.SetFlag(Extrema_ExtFlag.Extrema_ExtFlag_MIN)"),
                src(verify, "agrees = difference <= settings.oracle_tolerance_mm"),
                src(verify, "ORACLE_TOLERANCE_MM = 1e-5"),
                src(
                    f"{_SRC}/assembly/results.py",
                    'value, source = measured.repeat_distance_mm, "remeasure"',
                ),
            ],
        ),
        _statement(
            "kernel-last-bits",
            "Last bits of a kernel gap",
            "depends_on_environment",
            f"{repeated['poses_with_different_gaps']} of "
            f"{repeated['poses_measured_more_than_once']} "
            "poses that more than one recorded run measured came back with gaps that differ in the "
            f"last bits, by at most {repeated['largest_difference_mm']:.1e} mm, and no record "
            "names the cause.",
            [
                src(f"{_SRC}/worker.py", "OCCT runs threads"),
                src("pyproject.toml", "so the kernel pair is pinned"),
                src(f"{_SRC}/native.py", "kernel = BRepExtrema_DistShapeShape()"),
            ],
        ),
        _statement(
            "verdict",
            "Verdict classification",
            "deterministic",
            "The verdict is a fixed function of the measured gap, of whether it agrees with the "
            f"reference, and of the {requirement:g} mm requirement with its {band:g} mm band.",
            [
                src(verify, "def classify_clearance("),
                src(verify, "The frozen decision rule."),
            ],
        ),
        _statement(
            "result-id",
            "Result id and hash",
            "deterministic",
            "A result id is the SHA-256 of what it names: the gateway id hashes the pose alone and "
            "the id of a stored result hashes its whole content, gap digits included. The same "
            "stored content gives the same id. A gap whose last bits differ "
            f"({repeated['poses_with_different_gaps']} of "
            f"{repeated['poses_measured_more_than_once']} repeated poses) gives a different id.",
            [
                src(
                    f"{_AGENTS}/gateway.py",
                    'return "res-" + hashlib.sha256(canonical.encode()).hexdigest()[:16]',
                ),
                src(
                    f"{_SRC}/models.py",
                    'digest = hashing.canonical_sha256(self.model_dump(exclude={"result_id"}))',
                ),
                src(
                    f"{_SRC}/hashing.py",
                    "Policy (community spec 5.2): UTF-8, sorted keys, no whitespace",
                ),
            ],
        ),
        _statement(
            "float-formatting",
            "Float formatting in hashes and tool results",
            "deterministic",
            "A float is written as its shortest round-trip digits everywhere, so equal numbers "
            "give equal text and only a change in the last bits of a gap changes a hash.",
            [
                src(f"{_SRC}/units.py", "result = Decimal(str(value))"),
                src(
                    f"{_AGENTS}/gateway.py",
                    'return json.dumps(payload, allow_nan=False, separators=(",", ":"))',
                ),
            ],
        ),
        _statement(
            "replay",
            "Replay of a stored result",
            "deterministic",
            "Replay measures the stored pose again with the same verifier and compares the verdict "
            f"exactly and the distance within {replay_tolerance:g} mm. For a single pose or a "
            "sweep it measures the mechanism the catalog holds now and does not check that this "
            "is the design the run measured. For a search it re-checks the stored sources.",
            [
                src(f"{_SRC}/replay.py", "compares the verdict exactly"),
                src(f"{_SRC}/evidence.py", "REPLAY_TOLERANCE_MM = 1e-5"),
                src(
                    f"{_SRC}/api_analyze.py",
                    '"not_replayable", "the mechanism is no longer in the catalog"',
                ),
                src(
                    f"{_SRC}/assembly/bundle.py",
                    'f"{name} does not match its manifest hash: tampered bundle"',
                ),
            ],
        ),
        _statement(
            "sweep",
            "Sweep over a grid",
            "deterministic",
            "A sweep measures every angle and offset pair of its grid in a fixed order, so the "
            "same grid gives the same points. It gives the same conclusion unless a kernel query "
            f"hits its {deadline:g} s deadline and reads indeterminate.",
            [
                src(f"{_SRC}/worker.py", "deadline_s: float = 10.0"),
                src(
                    verify,
                    "Evaluate every angle and offset combination. The grid is validated before any "
                    "CAD work.",
                ),
                src(verify, "the results are not the angles x offsets grid, in order"),
            ],
        ),
        _statement(
            "search-seeded",
            "Seeded search",
            "deterministic",
            "A seeded search starts with fixed diagnostic poses, then draws poses from its seed "
            "(random or Sobol) or steers them by the gaps it has measured (differential "
            "evolution on one worker, then a Nelder-Mead polish). The same inputs and seed give "
            f"the same poses when no query fails and the {search_wall_s:g} s wall-time cap does "
            "not stop the run, and a cancel ends it early.",
            [
                src(f"{_SRC}/search.py", "Bounded, seeded search over the declared motion"),
                src(
                    f"{_SRC}/search.py",
                    "diagnostics run first, then a seeded random, Sobol or SciPy differential "
                    "evolution strategy",
                ),
                src(f"{_SRC}/search.py", "generator = random.Random(budget.seed)"),
                src(f"{_SRC}/search.py", "workers=1,"),
                src(
                    f"{_SRC}/search.py",
                    "if budget.max_wall_time_s is not None and now() - started > "
                    "budget.max_wall_time_s:",
                ),
                src(f"{_SRC}/api_analyze.py", "SEARCH_WALL_TIME_S = 900.0"),
            ],
        ),
        _statement(
            "search-baselines",
            "Baselines with no model",
            "deterministic",
            "The grid, the scripted procedure and the seeded random, Sobol and differential "
            "evolution baselines take their poses from the box and the seed alone, and the "
            "Nelder-Mead search draws no random number.",
            [
                src("scripts/eval_baselines.py", "rng = random.Random(seed)"),
                src("scripts/eval_baselines.py", "qmc.Sobol(d=2, scramble=True, seed=seed)"),
                src(f"{_AGENTS}/hybrid.py", "draws no random number"),
            ],
        ),
        _statement(
            "hybrid-optimiser",
            "Nelder-Mead search after the model's call",
            "deterministic",
            "After the model's one call, the search is a fixed function of the gaps it measures "
            "and of its settings, so the same first call gives the same remaining poses.",
            [
                src(f"{_AGENTS}/hybrid.py", "draws no random number"),
                src(f"{_AGENTS}/hybrid.py", '"stop": "after exactly the remaining credits",'),
            ],
        ),
        _statement(
            "pose-cache",
            "Repeated pose",
            "deterministic",
            "A pose that the run measured before returns its stored result and still costs one "
            "credit, so a repeat changes the credit count and never the result.",
            [
                src(f"{_AGENTS}/gateway.py", "known = self._results.get(key)"),
                src(PROTOCOL, "| Repeated pose | costs one credit and returns the stored result"),
            ],
        ),
        _statement(
            "measured-order",
            "Order of the stored results",
            "deterministic",
            "The stored results are listed in result id order, so the position in that list says "
            "nothing about the order of measurement.",
            [
                src(f"{_AGENTS}/gateway.py", "The stored results as plain rows, sorted by id"),
                src(
                    MECHANISM_DOC,
                    "which the gateway sorts by result id, so it counts no evaluations",
                ),
            ],
        ),
        _statement(
            "reports",
            "Reports and outcome sentences",
            "deterministic",
            "Code writes each report and each outcome sentence from stored counts, and the report "
            "generator writes the same bytes for the same records.",
            [
                src(
                    "scripts/make_evaluation_report_v7.py",
                    "The generator is offline and deterministic",
                ),
                src(
                    "docs/analyst-evaluation-v7.md",
                    "The sentences below are written by code from the counts",
                ),
                src(
                    f"{_AGENTS}/record.py", 'f"Sampled: {len(measured)} poses measured in this run'
                ),
            ],
        ),
        _statement(
            "model-writes-no-verdict",
            "Who writes the verdict and the gap",
            "deterministic",
            "The model sends poses and reads the verdict from the verifier: no tool input and no "
            "structured answer has a verdict or gap field, so a different proposal changes which "
            "poses are measured and not what a measured pose reads.",
            [
                src(
                    f"{_AGENTS}/schemas.py",
                    "It carries no verdict and no measurement field on purpose.",
                ),
                src(f"{_AGENTS}/tools.py", '"required": ["angle_deg", "offset_mm"],'),
                src(
                    f"{_AGENTS}/gateway.py",
                    "a scenario is an object with exactly angle_deg and offset_mm",
                ),
            ],
        ),
        _statement(
            "analyst-proposals",
            "Poses the analyst proposes",
            "depends_on_model",
            f"A hosted model samples the poses at temperature {temperature:g}, so the "
            f"{free['runs_with_a_first_call']} runs of arm U in rung v6 made "
            f"{free['distinct_first_calls']} distinct first calls on the same boxes.",
            [
                src(f"{_AGENTS}/provider.py", '"temperature": 0.2,'),
                src(
                    f"{_AGENTS}/hybrid.py",
                    "The model makes one request that carries one call of up to 8 poses.",
                ),
            ],
        ),
        _statement(
            "analyst-summary",
            "Written summary of the analyst",
            "depends_on_model",
            "The summary is model text that the code screens against the stored results and treats "
            "as advice, never as a measurement.",
            [
                src(
                    f"{_AGENTS}/schemas.py",
                    "The prose check is a pattern list over advisory text. A minimal screen, not a "
                    "proof.",
                ),
                src(
                    f"{_AGENTS}/schemas.py",
                    "This summary is advisory text and is never rendered as an engineering number.",
                ),
            ],
        ),
        _statement(
            "timing",
            "Wall-clock time and deadlines",
            "depends_on_environment",
            f"Time depends on the machine: a kernel query ends at its {deadline:g} s deadline and "
            f"then reads as indeterminate, an analyst run ends at {active:g} s, and the recorded "
            f"runs took {clock['elapsed_s_min']:g} to {clock['elapsed_s_max']:g} s.",
            [
                src(f"{_SRC}/worker.py", "deadline_s: float = 10.0"),
                src(
                    f"{_SRC}/worker.py",
                    "Configured limits to validate on the reference machine, not observed "
                    "guarantees.",
                ),
                src(f"{_AGENTS}/budget.py", "active_seconds: float = 120.0"),
                src(f"{_SRC}/search.py", "max_wall_time_s: float | None = None"),
            ],
        ),
        _statement(
            "retries",
            "Retry of a failed kernel query",
            "depends_on_environment",
            "A failed kernel query is measured again and each retry spends a credit, so a timeout "
            "changes the credit count of a run.",
            [
                src(
                    f"{_AGENTS}/gateway.py",
                    "A failed query is not cached: it may be transient, so it is measured again "
                    "and charged.",
                ),
                src(f"{_SRC}/search.py", "retries a failed query up to the declared limit"),
            ],
        ),
        _statement(
            "provider",
            "Provider availability",
            "depends_on_environment",
            f"The provider is outside the code: {provider['provider_error']} of "
            f"{provider['records']} recorded runs ended in a provider error and were not scored.",
            [
                src(
                    f"{_AGENTS}/provider.py",
                    "Groq PREVIEW model, which Groq may retire on short notice",
                ),
                src(f"{_AGENTS}/analyst.py", '"provider_rate_limited",'),
            ],
        ),
    ]
    return {"statements": statements, "observations": observed}


# --- adversary_document -------------------------------------------------------------------------


def _line_of(repo: _Repo, rel: str, level: int, heading: str, prefix: str) -> str:
    """The bullet under ``heading`` that starts with ``prefix``, as it stands in the file."""
    lines = repo.text(rel).splitlines()
    try:
        start = lines.index(f"{'#' * level} {heading}")
    except ValueError as exc:
        raise AdversaryDataError(f"{rel} has no heading {heading!r}") from exc
    for line in lines[start + 1 :]:
        found = re.match(r"^(#+) ", line)
        if found and len(found.group(1)) <= level:
            break
        if line.startswith(f"- {prefix}"):
            return line[2:]
    raise AdversaryDataError(f"{rel} under {heading!r} holds no bullet that starts {prefix!r}")


LIMIT_QUOTES = (
    (
        "run_level_against_box_level",
        MECHANISM_DOC,
        2,
        "Limits",
        "The report compares run-level hit rates with box-level baseline rates.",
    ),
    (
        "runs_on_one_box_correlated",
        MECHANISM_DOC,
        2,
        "Limits",
        "The runs on one box are not independent",
    ),
    ("provider_errors_not_scored", MECHANISM_DOC, 2, "Limits", "Provider errors are not scored:"),
    ("runs_of_two_days", MECHANISM_DOC, 2, "Limits", "Runs of two days:"),
    (
        "campaigns_differ",
        "docs/analyst-evaluation-v7.md",
        2,
        "Limits",
        "The comparison with arm U and arm K of rung v6 sets two campaigns against each other.",
    ),
    ("power_limit", "docs/analyst-evaluation-v7.md", 2, "Limits", "Power limit:"),
    (
        "prompt_mismatch",
        "docs/analyst-evaluation-v7.md",
        2,
        "Limits",
        "The model reads a prompt that describes three evaluation calls",
    ),
    (
        "no_claim_about_real_designs",
        MECHANISM_DOC,
        2,
        "Limits",
        "No claim about real designs:",
    ),
)


def _runs_per_box(loaded: _Loaded, rung: str, arm: str) -> Json:
    """How many runs of one arm each box of a stratum has, counted from the records.

    A stratum whose boxes do not all have the same number of runs is refused: one number would
    misstate it.
    """
    per_box: dict[str, Counter[str]] = defaultdict(Counter)
    for run in loaded.runs:
        if run.rung == rung and run.arm == arm:
            per_box[run.stratum][run.box_id] += 1
    by_stratum: Json = {}
    for stratum, boxes in sorted(per_box.items()):
        counts = set(boxes.values())
        if len(counts) != 1:
            raise AdversaryDataError(
                f"the boxes of stratum {stratum} in rung {rung} have different numbers of runs"
            )
        by_stratum[stratum] = counts.pop()
    return {"rung": rung, "arm": arm, "by_stratum": by_stratum}


def _limits(repo: _Repo, loaded: _Loaded, needle: Json) -> Json:
    quotes = [
        {
            "topic": topic,
            "file": rel,
            "heading": heading,
            "heading_level": level,
            "text": _line_of(repo, rel, level, heading, prefix),
        }
        for topic, rel, level, heading, prefix in LIMIT_QUOTES
    ]
    models = sorted({run.model_id for run in loaded.runs if run.model_id})
    days: dict[str, set[str]] = defaultdict(set)
    efforts: dict[str, set[str]] = defaultdict(set)
    for run in loaded.runs:
        days[run.rung].add(run.started_at[:10])
        if run.effort:
            efforts[run.rung].add(run.effort)
    oracle_rel = f"{_SRC}/oracle.py"
    definitions = sum(
        len(re.findall(r"^def reference_clearance_mm\(", path.read_text(encoding="utf-8"), re.M))
        for path in sorted(repo.folder(_SRC).rglob("*.py"))
    )
    fixture = _value(repo, f"{_SRC}/verify.py", "FIXTURE_NAME")
    n1 = loaded.ensembles[ENSEMBLE_OF[("v7", "n1")]]
    generators = sorted({str(e.get("generator")) for e in loaded.ensembles.values()})
    return {
        "quotes": quotes,
        "counts": {
            "models": {"count": len(models), "ids": models},
            "efforts": {rung: sorted(values) for rung, values in sorted(efforts.items())},
            "fixtures": {
                "count": 1,
                "ids": [fixture],
                "source": repo.source(
                    f"{_SRC}/verify.py",
                    'FIXTURE_NAME: Literal["rotating_pin_v1"] = "rotating_pin_v1"',
                ),
            },
            "oracles": {
                "count": definitions,
                "ids": ["reference_clearance_mm"],
                "label_generators": generators,
                "source": repo.source(oracle_rel, "def reference_clearance_mm("),
            },
            "needle_boxes": sum(1 for entry in n1["boxes"] if entry["label"] == "positive"),
            "campaign_days": sorted({day for values in days.values() for day in values}),
            "campaign_days_by_rung": {
                rung: sorted(values) for rung, values in sorted(days.items())
            },
            "records": len(loaded.runs),
            "runs_per_box": _runs_per_box(loaded, str(needle["rung"]), str(needle["arm"])),
        },
        "computed": {
            "needle_boxes_analyst_interval_above_best_baseline": needle[
                "analyst_interval_above_best_baseline"
            ],
            "ordinary_boxes_analyst_interval_above_best_baseline": needle["ordinary"][
                "analyst_interval_above_best_baseline"
            ],
            "rung": needle["rung"],
            "arm": needle["arm"],
        },
    }


def _wilson_text(counted: Mapping[str, Any]) -> str:
    low, high = counted["wilson95"]
    return f"Wilson 95% [{low:.3f}, {high:.3f}]"


_REPORT_BASELINE_LABEL = {
    "grid": ("grid baseline", "boxes found a violated pose"),
    "scripted_procedure": ("scripted procedure baseline", "boxes found a violated pose"),
    "random": ("random baseline", "seeded draws found a violated pose"),
    "sobol": ("Sobol baseline", "seeded draws found a violated pose"),
}


def _baseline_with_source(repo: _Repo, rel: str, entry: Json | None) -> Json | None:
    if entry is None:
        return None
    result = dict(entry)
    if entry["name"] in _REPORT_BASELINE_LABEL:
        label, tail = _REPORT_BASELINE_LABEL[entry["name"]]
        line = f"{label}: {entry['k']} of {entry['n']} {tail} ({_wilson_text(entry)})"
        result["source"] = repo.report_line(rel, line)
    elif entry["name"] == SEQUENTIAL:
        line = (
            f"sequential Bayesian optimiser: {entry['k']} of {entry['n']} attempts "
            f"({_wilson_text(entry)}), 24 poses each"
        )
        result["source"] = repo.report_line(rel, line)
    return result


def _hits_with_source(repo: _Repo, rel: str, counted: Json) -> Json:
    result = dict(counted)
    line = (
        f"hits: {counted['k']} of {counted['n']} scored runs measured a violated pose "
        f"({_wilson_text(counted)})"
    )
    result["source"] = repo.report_line(rel, line)
    return result


def _arms(loaded: _Loaded) -> dict[str, list[Json]]:
    """The arms of each rung with the tally of each stratum."""
    groups: dict[tuple[str, str], dict[str, list[_Run]]] = defaultdict(lambda: defaultdict(list))
    for run in loaded.runs:
        groups[(run.rung, run.arm)][run.stratum].append(run)
    by_rung: dict[str, list[Json]] = defaultdict(list)
    for (rung, arm), strata in groups.items():
        everything = [run for runs in strata.values() for run in runs]
        first = everything[0]
        body: Json = {}
        for stratum, runs in sorted(strata.items()):
            tallied = _tally(runs)
            tallied["set"] = runs[0].set_id
            tallied["label"] = runs[0].label
            body[stratum] = tallied
        by_rung[rung].append(
            {
                "id": arm,
                "role": "hybrid" if rung == "v7" else "analyst",
                "effort": first.effort,
                "ablation": first.ablation,
                "records": len(everything),
                "strata": body,
            }
        )
    for rung in by_rung:
        by_rung[rung].sort(key=lambda item: str(item["id"]))
    return by_rung


def _claims(rungs: Sequence[Json], baselines: Json) -> list[Json]:
    """Structured claims, each computed from the intervals. None is asserted."""
    claims: list[Json] = []
    for rung in rungs:
        for arm in rung["arms"]:
            for stratum, body in arm["strata"].items():
                reference = baselines.get(str(body["set"]), {}).get(stratum)
                if reference is None:
                    continue
                base = f"{rung['id']}-{arm['id']}-{stratum}"
                if "false_alarms" in body:
                    alarms = body["false_alarms"]
                    claims.append(
                        {
                            "id": f"{base}-no_false_alarm",
                            "kind": "no_false_alarm",
                            "rung": rung["id"],
                            "arm": arm["id"],
                            "stratum": stratum,
                            "holds": alarms["k"] == 0,
                            "analyst": alarms,
                            "against": [
                                {
                                    "baseline": entry["name"],
                                    "level": entry["level"],
                                    "k": entry["k"],
                                    "n": entry["n"],
                                }
                                for entry in reference
                            ],
                        }
                    )
                    continue
                analyst = body["hits"]
                compared = [
                    {
                        "baseline": entry["name"],
                        "group": entry["group"],
                        "level": entry["level"],
                        "k": entry["k"],
                        "n": entry["n"],
                        "rate": entry["rate"],
                        "wilson95": entry["wilson95"],
                        "relation": _relation(analyst["wilson95"], entry["wilson95"]),
                    }
                    for entry in reference
                ]
                registered = [c for c in compared if c["group"] == "registered"]
                best = _best(reference)
                assert best is not None
                best_row = next(c for c in compared if c["baseline"] == best["name"])
                sequential = [c for c in compared if c["baseline"] == SEQUENTIAL]
                grid = [c for c in compared if c["baseline"] == "grid"]
                rows: dict[str, tuple[bool, list[Json]]] = {
                    "above_every_registered_baseline": (
                        all(c["relation"] == "above" for c in registered),
                        registered,
                    ),
                    "lower_end_above_best_registered_rate": (
                        analyst["wilson95"][0] > best["rate"],
                        [best_row],
                    ),
                    "above_every_no_model_baseline": (
                        all(c["relation"] == "above" for c in compared),
                        compared,
                    ),
                    "above_sequential_bayesian_optimizer": (
                        all(c["relation"] == "above" for c in sequential),
                        sequential,
                    ),
                    "overlaps_or_below_grid_and_sequential_bayesian_optimizer": (
                        all(c["relation"] != "above" for c in [*grid, *sequential]),
                        [*grid, *sequential],
                    ),
                }
                for kind in CLAIM_KINDS[:-1]:
                    holds, against = rows[kind]
                    claims.append(
                        {
                            "id": f"{base}-{kind}",
                            "kind": kind,
                            "rung": rung["id"],
                            "arm": arm["id"],
                            "stratum": stratum,
                            "holds": holds,
                            "analyst": analyst,
                            "against": against,
                        }
                    )
    return claims


def _needle_block(repo: _Repo, rungs: Mapping[str, Json], baselines: Json) -> Json:
    """The numbers the page leads with: the latest rung on the needle boxes."""
    latest = RUNG_ORDER[-1]
    report = REPORTS[latest]
    arm = next(item for item in rungs[latest]["arms"] if item["role"] == "hybrid")
    needle = arm["strata"]["needle"]
    near = arm["strata"]["near_miss"]
    ordinary = arm["strata"]["ordinary"]
    needle_base = baselines["n1"]["needle"]
    near_base = baselines["n1"]["near_miss"]
    ordinary_base = baselines["e1"]["ordinary"]
    ensemble_rel = ENSEMBLE_OF[(latest, "n1")]
    best = _best(needle_base)
    best_ordinary = _best(ordinary_base)
    assert best is not None and best_ordinary is not None
    near_best = _best(near_base)
    definition = _line_of(
        repo,
        MECHANISM_DOC,
        3,
        "Counting",
        "A hit is a scored run with at least one measured",
    )
    alarms = dict(near["false_alarms"])
    alarms["source"] = repo.report_line(
        report,
        f"false alarms: {alarms['k']} of {alarms['n']} scored runs "
        f"(measured violated pose={alarms['measured_violated']}) ({_wilson_text(alarms)})",
    )
    boxes = dict(needle["boxes_with_a_hit"])
    boxes["source"] = repo.report_line(
        report, f"boxes: {boxes['k']} of {boxes['n']} scored boxes had at least one hit"
    )
    ordinary_boxes = dict(ordinary["boxes_with_a_hit"])
    ordinary_boxes["source"] = repo.report_line(
        report,
        f"boxes: {ordinary_boxes['k']} of {ordinary_boxes['n']} scored boxes had at least one hit",
    )
    comparison: list[Json] = []
    for rung_id, arm_id in (("v6", "U"), ("v6", "K"), ("v6", "O"), ("v5", "U"), ("v5", "S")):
        other = next(a for a in rungs[rung_id]["arms"] if a["id"] == arm_id)
        comparison.append(
            {
                "rung": rung_id,
                "arm": arm_id,
                "ablation": other["ablation"],
                "hits": _hits_with_source(
                    repo, REPORTS[rung_id], other["strata"]["needle"]["hits"]
                ),
            }
        )
    return {
        "rung": latest,
        "arm": arm["id"],
        "role": arm["role"],
        "model": next(iter(rungs[latest]["models"])),
        "effort": arm["effort"],
        "boxes": {
            "set": "n1",
            "count": needle["boxes_scored"],
            "ensemble": ensemble_rel,
            "ensemble_sha256": repo.sha256(ensemble_rel),
        },
        "hits": _hits_with_source(repo, report, needle["hits"]),
        "boxes_with_a_hit": boxes,
        "not_scored": needle["not_scored"],
        "first_violated_pose_phase": needle.get("first_violated_pose_phase"),
        "best_registered_baseline": _baseline_with_source(repo, report, best),
        "sequential_bayesian_optimizer": _baseline_with_source(
            repo, report, _named(needle_base, SEQUENTIAL)
        ),
        "analyst_interval_above_best_baseline": needle["hits"]["wilson95"][0] > best["rate"],
        "analyst_interval_above_best_baseline_interval": _relation(
            needle["hits"]["wilson95"], best["wilson95"]
        )
        == "above",
        "near_miss": {
            "false_alarms": alarms,
            "definition": {
                "text": definition,
                "source": repo.report_line(MECHANISM_DOC, definition),
            },
            "best_registered_baseline": near_best,
        },
        "ordinary": {
            "hits": _hits_with_source(repo, report, ordinary["hits"]),
            "boxes_with_a_hit": ordinary_boxes,
            "best_registered_baseline": _baseline_with_source(repo, report, best_ordinary),
            "first_violated_pose_phase": ordinary.get("first_violated_pose_phase"),
            "sequential_bayesian_optimizer": _baseline_with_source(
                repo, report, _named(ordinary_base, SEQUENTIAL)
            ),
            "analyst_interval_above_best_baseline": ordinary["hits"]["wilson95"][0]
            > best_ordinary["rate"],
            "analyst_interval_above_best_baseline_interval": _relation(
                ordinary["hits"]["wilson95"], best_ordinary["wilson95"]
            )
            == "above",
        },
        "comparison_arms": comparison,
    }


def _recorded_run(repo: _Repo) -> Json:
    """The one recorded analyst run, in the order it ran, with no key, header or path."""
    record = repo.json(RECORDED_RUN)
    results: list[list[Mapping[str, Any]]] = []
    calls: list[Json] = []
    pending_text = ""
    for message in record.get("trace") or []:
        for block in message.get("content") or []:
            kind = block.get("kind")
            if message.get("role") == "assistant" and kind == "text":
                pending_text = str(block.get("text") or "").strip()
            elif message.get("role") == "assistant" and kind == "tool_use":
                if block.get("name") == "evaluate_scenarios":
                    scenarios = block["input"]["scenarios"]
                    calls.append(
                        {
                            "call": len(calls) + 1,
                            "proposed_by": "model",
                            "tool": "evaluate_scenarios",
                            "scenarios": [
                                {"angle_deg": s["angle_deg"], "offset_mm": s["offset_mm"]}
                                for s in scenarios
                            ],
                            "model_text": pending_text,
                        }
                    )
                    pending_text = ""
            elif kind == "tool_result" and calls and len(results) < len(calls):
                try:
                    payload = json.loads(block["text"])
                except (KeyError, json.JSONDecodeError):
                    continue
                if isinstance(payload, dict) and "results" in payload:
                    results.append(payload["results"])
    if not calls or len(results) != len(calls):
        raise AdversaryDataError(f"{RECORDED_RUN} holds no complete tool trace")
    poses: list[Json] = []
    for call_number, rows in enumerate(results, start=1):
        for row in rows:
            if row.get("status") != "evaluated":
                continue
            poses.append(
                {
                    "seq": len(poses) + 1,
                    "call": call_number,
                    "index": row["index"],
                    "result_id": row["result_id"],
                    "angle_deg": row["angle_deg"],
                    "offset_mm": row["offset_mm"],
                    "verdict": row["verdict"],
                    "gap_mm": row["gap_mm"],
                    "cache_hit": row["cache_hit"],
                }
            )
    stored = {row["result_id"]: row for row in record.get("measured") or []}
    for pose in poses:
        known = stored.get(pose["result_id"])
        if (
            known is None
            or known["gap_mm"] != pose["gap_mm"]
            or known["verdict"] != pose["verdict"]
        ):
            raise AdversaryDataError(f"{RECORDED_RUN} trace and stored measurements disagree")
    analysis = _mapping(record.get("analysis"))
    sampling = _mapping(record.get("sampling"))
    baseline = _mapping(record.get("baseline"))
    comparison = _mapping(record.get("comparison"))
    box = _mapping(record.get("parameter_box"))
    for axis in ("angle_deg", "offset_mm"):
        bounds = box.get(axis)
        if not (isinstance(bounds, list) and len(bounds) == 2):
            raise AdversaryDataError(f"{RECORDED_RUN} names no {axis} bounds for its parameter box")
    identical = None
    copy_path = repo.root / RECORDED_COPY
    if copy_path.is_file() and copy_path.read_bytes() == repo.path(RECORDED_RUN).read_bytes():
        identical = RECORDED_COPY
    return {
        "source": RECORDED_RUN,
        "identical_to": identical,
        "label": record.get("label"),
        "model_id": record.get("model_id"),
        "reasoning_effort": record.get("reasoning_effort"),
        "temperature": sampling.get("temperature"),
        "started_at": record.get("started_at"),
        "status": record.get("status"),
        "calls": calls,
        "poses": poses,
        "box": {
            "angle_deg": list(box["angle_deg"]),
            "offset_mm": list(box["offset_mm"]),
        },
        "requirement_mm": _value(repo, f"{_SRC}/verify.py", "MINIMUM_CLEARANCE_MM"),
        "distinct_poses_measured": len(stored),
        "outcome": record.get("outcome"),
        "outcome_scope": record.get("outcome_scope"),
        "analysis": {
            "written_by": record.get("analysis_source"),
            "summary": analysis.get("summary"),
            "evidence_ids": analysis.get("evidence_ids"),
            "suggested_next_action": analysis.get("suggested_next_action"),
        },
        "budget": record.get("budget"),
        "counters": record.get("counters"),
        "comparison": {
            "grid_evaluations": baseline.get("evaluations"),
            "grid_smallest_gap_mm": baseline.get("smallest_gap_mm"),
            "run_smallest_gap_mm": comparison.get("agent_smallest_gap_mm"),
            "note": comparison.get("note"),
        },
    }


def adversary_document(root: Path | str) -> Json:
    """What the analyst may do, and what the committed records show about it.

    Keys: ``gateway`` and ``hybrid`` (read from the code), ``needle`` (the page's lead numbers),
    ``rungs`` (every rung, arm and box class, with hits, boxes and intervals), ``baselines`` (the
    no-model methods on each set of boxes), ``limits`` (quoted limits and computed counts),
    ``verdict_summary`` (claims computed from the intervals), ``records`` (every file read with its
    SHA-256) and ``recorded_run`` (the one run the browser replays).

    A count labelled ``run`` has one analyst run as its trial, ``box`` one box and ``attempt`` one
    seeded attempt of a baseline. The three do not sit on one scale. A missing file raises
    ``AdversaryDataError``.
    """
    repo = _Repo(root)
    loaded = _load(repo)
    baselines = _baselines(repo)
    arms = _arms(loaded)
    rungs: list[Json] = []
    for rung in RUNG_ORDER:
        runs = [run for run in loaded.runs if run.rung == rung]
        if not runs:
            raise AdversaryDataError(f"no record of rung {rung} was read")
        rungs.append(
            {
                "id": rung,
                "tag": f"eval-{rung}",
                "report": REPORTS[rung],
                "records": len(runs),
                "models": sorted({run.model_id for run in runs if run.model_id}),
                "efforts": sorted({run.effort for run in runs if run.effort}),
                "first_started": min(run.started_at for run in runs),
                "last_started": max(run.started_at for run in runs),
                "arms": arms[rung],
            }
        )
    by_id = {item["id"]: item for item in rungs}
    for item in rungs:
        for arm in item["arms"]:
            for stratum, body in arm["strata"].items():
                reference = baselines.get(str(body["set"]), {}).get(stratum)
                if reference is None or "hits" not in body:
                    continue
                body["best_registered_baseline"] = _best(reference)
                body["sequential_bayesian_optimizer"] = _named(reference, SEQUENTIAL)
    needle = _needle_block(repo, by_id, baselines)
    recorded = _recorded_run(repo)
    entries = list(loaded.entries)
    entries.append({"path": ADAPTIVE, "kind": "file", "sha256": repo.sha256(ADAPTIVE)})
    entries.append({"path": RECORDED_RUN, "kind": "file", "sha256": repo.sha256(RECORDED_RUN)})
    if recorded["identical_to"] is not None:
        entries.append(
            {"path": RECORDED_COPY, "kind": "file", "sha256": repo.sha256(RECORDED_COPY)}
        )
    entries.sort(key=lambda entry: entry["path"])
    wilson_source = repo.source("scripts/analyst_eval.py", "def wilson_95(k: int, n: int)")
    return {
        "interval_method": {
            "name": "Wilson score interval, 95 percent, no continuity correction",
            "z": 1.96,
            "rounding": "the lower end is rounded and the upper end cut to three decimals; "
            "an upper end with k equal to n is 1",
            "source": wilson_source,
        },
        "gateway": _gateway_facts(repo, loaded),
        "hybrid": _hybrid_facts(repo, loaded),
        "needle": needle,
        "rungs": rungs,
        "baselines": baselines,
        "limits": _limits(repo, loaded, needle),
        "verdict_summary": _claims(rungs, baselines),
        "records": entries,
        "recorded_run": recorded,
    }
