# SPDX-License-Identifier: EUPL-1.2
"""The omission analyst's deterministic half (issue 22).

The model proposes contributors the declared problem leaves out. This module validates each
proposal against the closed vocabulary and its caps, measures the worst-case gap with the
contributor at its adverse bound through the same verifier as every other result, ranks the
measured effects, and renders the report. It imports no CAD library, provider SDK, web server or
network, so a stored bundle replays with the model disabled.

A contributor is an assumption, not a measured property of a part. The search is a bounded grid:
it covers its declared points and says nothing about the space between them. Every number in the
rendered report is read from the stored record; the renderer computes no engineering value.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from tolerance_arena import hashing
from tolerance_arena import models as m
from tolerance_arena import verify as v
from tolerance_arena.bindings import CONTRIBUTOR_BOUNDS, Variation
from tolerance_arena.oracle import ANGLE_RANGE_DEG, OFFSET_RANGE_MM

ASSUMPTION_LABEL = "assumption, not validated"
OMISSION_SCHEMA_VERSION = "1.0"
OMISSION_KIND = "omission_report"
OMISSION_FILE = "omission.json"
SEARCH_ANGLES = 7
SEARCH_OFFSETS = 3
SEARCH_CREDIT_BUDGET = SEARCH_ANGLES * SEARCH_OFFSETS
MAX_PROPOSALS = 8
MAX_RATIONALE_CHARS = 500
REPLAY_TOLERANCE_MM = 1e-9
NO_CLAIM_TEXT = (
    "Each contributor is an assumption, not validated. No contributor is asserted to be present "
    "in hardware. The model proposes candidates and the verifier measures them; no claim of AI "
    "advantage over numerical search is made."
)
_CLAIM = re.compile(
    r"\b(?:real|actual|physical)\s+part\b"
    r"|\bexists?\b"
    r"|\bbeat(?:s)?\b[^.]{0,40}\bsearch\b"
    r"|\boutperform\w*\b"
    r"|\bbetter\s+than\s+(?:\w+\s+){0,2}search\b"
    r"|\bfaster\s+than\b"
    r"|\bcertif\w*\b",
    re.IGNORECASE,
)


class OmissionError(ValueError):
    """An omission proposal, record or bundle is malformed or outside its declared bounds."""


class SearchBudgetExhausted(OmissionError):
    """The fixed search budget cannot pay for the declared grid."""


@dataclass(frozen=True)
class SearchBox:
    """The angle and offset ranges one omission run searches: a subset of the fixture bounds."""

    angle_deg: tuple[float, float] = ANGLE_RANGE_DEG
    offset_mm: tuple[float, float] = OFFSET_RANGE_MM

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "angle_deg", _checked_range("angle", self.angle_deg, ANGLE_RANGE_DEG)
        )
        object.__setattr__(
            self, "offset_mm", _checked_range("offset", self.offset_mm, OFFSET_RANGE_MM)
        )

    def as_json(self) -> dict[str, list[float]]:
        return {"angle_deg": list(self.angle_deg), "offset_mm": list(self.offset_mm)}


def _checked_range(name: str, raw: object, fixture: tuple[float, float]) -> tuple[float, float]:
    if not isinstance(raw, tuple | list) or len(raw) != 2:
        raise OmissionError(f"{name} range must be a pair (low, high)")
    low_raw, high_raw = raw
    if type(low_raw) not in (int, float) or type(high_raw) not in (int, float):
        raise OmissionError(f"{name} range must hold real numbers, not booleans or strings")
    low, high = float(low_raw), float(high_raw)
    if not (math.isfinite(low) and math.isfinite(high)):
        raise OmissionError(f"{name} range must be finite")
    if not low < high:
        raise OmissionError(f"{name} range is empty or reversed: {low} to {high}")
    if low < fixture[0] or high > fixture[1]:
        raise OmissionError(f"{name} range {low} to {high} leaves the fixture {fixture}")
    return low, high


@dataclass(frozen=True)
class Proposal:
    """A validated proposal: one contributor and an inclusive range inside its cap."""

    contributor: str
    lower: float
    upper: float
    rationale: str

    def as_json(self) -> dict[str, Any]:
        return {
            "status": "accepted",
            "contributor": self.contributor,
            "lower": self.lower,
            "upper": self.upper,
            "rationale": self.rationale,
        }


@dataclass(frozen=True)
class RejectedProposal:
    """A refused proposal and the stable reason. Raw values stay out of the report."""

    code: str
    reason: str
    contributor: str | None = None
    lower: object = None
    upper: object = None
    rationale: object = None

    def as_json(self) -> dict[str, Any]:
        return {
            "status": "rejected",
            "contributor": self.contributor,
            "code": self.code,
            "reason": self.reason,
        }


def _finite_bound(raw: object) -> float | None:
    if isinstance(raw, bool) or not isinstance(raw, int | float) or not math.isfinite(raw):
        return None
    return float(raw)


def validate_proposal(raw: object) -> Proposal | RejectedProposal:
    """Validate one raw model proposal. Nothing is coerced and nothing is clamped."""
    if type(raw) is not dict:
        return RejectedProposal("invalid_request", "a proposal must be a JSON object")
    keys = {"contributor", "lower", "upper", "rationale"}
    if set(raw) != keys:
        return RejectedProposal(
            "invalid_request",
            f"a proposal needs exactly {sorted(keys)}; "
            f"unknown {sorted(set(raw) - keys) or 'none'}, "
            f"missing {sorted(keys - set(raw)) or 'none'}",
        )
    contributor = raw["contributor"]
    if type(contributor) is not str or contributor not in CONTRIBUTOR_BOUNDS:
        return RejectedProposal(
            "unknown_contributor",
            f"{contributor!r} is outside the closed vocabulary {sorted(CONTRIBUTOR_BOUNDS)}",
            contributor=contributor if type(contributor) is str else None,
            lower=raw["lower"],
            upper=raw["upper"],
            rationale=raw["rationale"],
        )
    low_cap, high_cap = CONTRIBUTOR_BOUNDS[contributor]
    lower = _finite_bound(raw["lower"])
    upper = _finite_bound(raw["upper"])
    if lower is None or upper is None:
        return RejectedProposal(
            "invalid_bound",
            f"{contributor} bounds must be finite real numbers, not booleans or strings",
            contributor=contributor,
            lower=raw["lower"],
            upper=raw["upper"],
            rationale=raw["rationale"],
        )
    if not low_cap <= lower <= high_cap or not low_cap <= upper <= high_cap:
        return RejectedProposal(
            "outside_cap",
            f"{contributor} range leaves the cap [{low_cap}, {high_cap}]",
            contributor=contributor,
            lower=lower,
            upper=upper,
            rationale=raw["rationale"],
        )
    if lower > upper:
        return RejectedProposal(
            "reversed_bounds",
            f"{contributor} lower bound is above its upper bound",
            contributor=contributor,
            lower=lower,
            upper=upper,
            rationale=raw["rationale"],
        )
    rationale = raw["rationale"]
    if (
        type(rationale) is not str
        or not rationale.strip()
        or len(rationale.strip()) > MAX_RATIONALE_CHARS
    ):
        return RejectedProposal(
            "invalid_rationale",
            f"{contributor} rationale must be 1 to {MAX_RATIONALE_CHARS} characters",
            contributor=contributor,
            lower=lower,
            upper=upper,
            rationale=rationale,
        )
    return Proposal(contributor, lower, upper, rationale.strip())


def summary_claim(text: object) -> str | None:
    """The first phrase that claims a real contributor or an AI advantage, if any."""
    if type(text) is not str:
        return None
    match = _CLAIM.search(text)
    return match[0] if match else None


def _variation_json(variation: Variation) -> dict[str, float]:
    return {
        "coating_mm": variation.coating_mm,
        "orbit_growth_mm": variation.orbit_growth_mm,
        "angular_play_deg": variation.angular_play_deg,
    }


def omission_result_id(scenario: v.Scenario, variation: Variation) -> str:
    """A stable id for one scenario and contributor set, distinct from a nominal result."""
    payload = {
        "angle_deg": scenario.angle_deg + 0.0,
        "offset_mm": scenario.offset_mm + 0.0,
        "variation": _variation_json(variation),
    }
    return "res-" + hashing.canonical_sha256(payload)[:16]


def default_grid(box: SearchBox) -> tuple[tuple[float, ...], tuple[float, ...]]:
    """Seven angles including both ends and three offsets including both ends and the middle."""
    low, high = box.angle_deg
    angles = tuple(
        low + (high - low) * index / (SEARCH_ANGLES - 1) for index in range(SEARCH_ANGLES)
    )
    low_mm, high_mm = box.offset_mm
    offsets = (low_mm, low_mm + (high_mm - low_mm) / 2, high_mm)
    return angles, offsets


def _invalid_row(scenario: v.Scenario, variation: Variation, problem: str) -> dict[str, Any]:
    return {
        "result_id": omission_result_id(scenario, variation),
        "status": "invalid",
        "angle_deg": scenario.angle_deg,
        "offset_mm": scenario.offset_mm,
        "variation": _variation_json(variation),
        "gap_mm": None,
        "reference_gap_mm": None,
        "abs_difference_mm": None,
        "minimum_clearance_mm": v.MINIMUM_CLEARANCE_MM,
        "verdict": "indeterminate",
        "reason_codes": ["invalid_scenario"],
        "relation": "unknown",
        "native_error": None,
        "problem": problem[:200],
    }


def _measured_row(
    scenario: v.Scenario, variation: Variation, result: v.ClearanceResult
) -> dict[str, Any]:
    return {
        "result_id": omission_result_id(scenario, variation),
        "status": "evaluated",
        "angle_deg": scenario.angle_deg,
        "offset_mm": scenario.offset_mm,
        "variation": _variation_json(variation),
        "gap_mm": result.minimum_distance_mm,
        "reference_gap_mm": result.reference_distance_mm,
        "abs_difference_mm": result.abs_difference_mm,
        "minimum_clearance_mm": result.minimum_clearance_mm,
        "verdict": result.requirement_verdict,
        "reason_codes": list(result.reason_codes),
        "relation": result.relation,
        "native_error": result.native_error,
    }


def _worst(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any] | None:
    completed = [row for row in rows if row["gap_mm"] is not None]
    if not completed:
        return None
    return dict(min(completed, key=lambda row: (row["gap_mm"], row["result_id"])))


def bounded_search(
    measure: Any,
    *,
    box: SearchBox,
    variation: Variation | None = None,
    angles: Sequence[float] | None = None,
    offsets: Sequence[float] | None = None,
    credit_budget: int = SEARCH_CREDIT_BUDGET,
) -> dict[str, Any]:
    """Measure the declared grid with a fixed credit budget and return the worst case.

    ``measure`` takes ``(scenario, variation)``. ``None`` uses the verifier's own in-process
    kernel path. A grid that costs more than ``credit_budget`` is refused before any query.
    """
    variation = variation if variation is not None else Variation()
    if not isinstance(variation, Variation):
        raise OmissionError(f"variation must be a Variation, got {type(variation).__name__}")
    if angles is None or offsets is None:
        default_angles, default_offsets = default_grid(box)
        angles = default_angles if angles is None else tuple(angles)
        offsets = default_offsets if offsets is None else tuple(offsets)
    angles, offsets = tuple(angles), tuple(offsets)
    if not angles or not offsets:
        raise OmissionError("the search grid is empty")
    needed = len(angles) * len(offsets)
    if (
        isinstance(credit_budget, bool)
        or not isinstance(credit_budget, int)
        or credit_budget < needed
    ):
        raise SearchBudgetExhausted(
            f"the fixed budget {credit_budget!r} cannot pay for {needed} evaluations"
        )
    rows: list[dict[str, Any]] = []
    for angle in angles:
        for offset in offsets:
            scenario = v.validate_scenario(angle, offset)
            try:
                if measure is None:
                    result = v.evaluate(scenario, None, variation=variation)
                else:
                    result = v.evaluate(
                        scenario, lambda item: measure(item, variation), variation=variation
                    )
            except (ValueError, v.InvalidScenario) as exc:
                rows.append(_invalid_row(scenario, variation, str(exc)))
                continue
            rows.append(_measured_row(scenario, variation, result))
    worst = _worst(rows)
    scope = (
        f"Sampled bounded grid only: {len(rows)} points ({len(angles)} angles x "
        f"{len(offsets)} offsets), fixed credit budget {credit_budget}. It says nothing about "
        "poses between grid points, other occurrence pairs or the assembly."
    )
    return {
        "method": "bounded_grid",
        "angles_deg": list(angles),
        "offsets_mm": list(offsets),
        "variation": _variation_json(variation),
        "credits_budget": credit_budget,
        "credits_spent": len(rows),
        "results": rows,
        "worst": worst,
        "scope": scope,
    }


def _baseline_summary(baseline: Mapping[str, Any]) -> dict[str, Any]:
    worst = baseline.get("worst")
    if not isinstance(worst, Mapping):
        return {
            "result_id": None,
            "gap_mm": None,
            "verdict": "indeterminate",
            "angle_deg": None,
            "offset_mm": None,
        }
    return {
        "result_id": worst["result_id"],
        "gap_mm": worst["gap_mm"],
        "verdict": worst["verdict"],
        "angle_deg": worst["angle_deg"],
        "offset_mm": worst["offset_mm"],
    }


def _adverse(
    searches: Sequence[tuple[str, float, Mapping[str, Any]]],
) -> tuple[str, float, Mapping[str, Any]]:
    def key(item: tuple[str, float, Mapping[str, Any]]) -> tuple[float, int]:
        worst = item[2].get("worst")
        gap = worst["gap_mm"] if isinstance(worst, Mapping) else None
        return (gap if gap is not None else math.inf, 0 if item[0] == "lower" else 1)

    return min(searches, key=key)


def measure_proposals(
    proposals: Sequence[Proposal | RejectedProposal],
    measure: Any,
    *,
    box: SearchBox,
    baseline: Mapping[str, Any] | None = None,
    angles: Sequence[float] | None = None,
    offsets: Sequence[float] | None = None,
    credit_budget: int = SEARCH_CREDIT_BUDGET,
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    """Measure each accepted proposal at both bounds and keep the adverse one.

    The baseline is measured once with zero contributors. Each bound gets a fresh fixed budget.
    Returns the baseline search, the measured entries and the rejected entries.
    """
    if baseline is None:
        baseline = bounded_search(
            measure, box=box, angles=angles, offsets=offsets, credit_budget=credit_budget
        )
    base = _baseline_summary(baseline)
    entries: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    for proposal in proposals:
        if isinstance(proposal, RejectedProposal):
            rejected.append(proposal.as_json())
            continue
        if not isinstance(proposal, Proposal):
            raise OmissionError(f"unknown proposal type {type(proposal).__name__}")
        searches = []
        for label, value in (("lower", proposal.lower), ("upper", proposal.upper)):
            variation = Variation(**{proposal.contributor: value})
            search = bounded_search(
                measure,
                box=box,
                variation=variation,
                angles=angles,
                offsets=offsets,
                credit_budget=credit_budget,
            )
            searches.append((label, value, search))
        bound, value, adverse = _adverse(searches)
        worst = adverse.get("worst")
        augmented_gap = worst["gap_mm"] if isinstance(worst, Mapping) else None
        augmented_verdict = worst["verdict"] if isinstance(worst, Mapping) else "indeterminate"
        base_gap = base["gap_mm"]
        shift = (
            base_gap - augmented_gap if base_gap is not None and augmented_gap is not None else None
        )
        change = (
            f"{base['verdict']} -> {augmented_verdict}"
            if base["verdict"] != augmented_verdict
            else None
        )
        entries.append(
            {
                "status": "measured",
                "contributor": proposal.contributor,
                "lower": proposal.lower,
                "upper": proposal.upper,
                "label": ASSUMPTION_LABEL,
                "adverse_bound": bound,
                "adverse_value": value,
                "baseline_gap_mm": base_gap,
                "baseline_verdict": base["verdict"],
                "baseline_result_id": base["result_id"],
                "baseline_angle_deg": base["angle_deg"],
                "baseline_offset_mm": base["offset_mm"],
                "augmented_gap_mm": augmented_gap,
                "augmented_verdict": augmented_verdict,
                "augmented_result_id": worst["result_id"] if isinstance(worst, Mapping) else None,
                "augmented_angle_deg": worst["angle_deg"] if isinstance(worst, Mapping) else None,
                "augmented_offset_mm": worst["offset_mm"] if isinstance(worst, Mapping) else None,
                "shift_mm": shift,
                "verdict_change": change,
            }
        )
    return dict(baseline), entries, rejected


def build_report(
    *,
    box: SearchBox,
    baseline: Mapping[str, Any],
    entries: Sequence[Mapping[str, Any]],
    rejected: Sequence[Mapping[str, Any]],
    policy_hash: str,
    design_hash: str,
) -> dict[str, Any]:
    """The ranked report. Ranking reads the stored shift; the renderer computes nothing."""
    ranked = sorted(
        (dict(entry) for entry in entries),
        key=lambda entry: (
            entry["shift_mm"] is None,
            -(entry["shift_mm"] if entry["shift_mm"] is not None else 0.0),
            entry["contributor"],
            entry["lower"],
            entry["upper"],
        ),
    )
    return {
        "title": "Omission report: pin vs obstacle",
        "label": ASSUMPTION_LABEL,
        "problem": {
            "box": box.as_json(),
            "minimum_clearance_mm": v.MINIMUM_CLEARANCE_MM,
            "policy_hash": policy_hash,
            "design_hash": design_hash,
        },
        "baseline": _baseline_summary(baseline),
        "entries": ranked,
        "rejected": [dict(item) for item in rejected],
        "scope": baseline["scope"],
        "notes": NO_CLAIM_TEXT,
    }


def build_omission_record(
    *,
    box: SearchBox,
    proposals: Sequence[Proposal | RejectedProposal],
    baseline: Mapping[str, Any],
    entries: Sequence[Mapping[str, Any]],
    rejected: Sequence[Mapping[str, Any]],
    policy_hash: str,
    design_hash: str,
    extra: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """The stored bundle: the validated proposals, the searches and the rendered report."""
    report = build_report(
        box=box,
        baseline=baseline,
        entries=entries,
        rejected=rejected,
        policy_hash=policy_hash,
        design_hash=design_hash,
    )
    record: dict[str, Any] = {
        "schema_version": OMISSION_SCHEMA_VERSION,
        "kind": OMISSION_KIND,
        "problem": {
            "box": box.as_json(),
            "minimum_clearance_mm": v.MINIMUM_CLEARANCE_MM,
            "policy_hash": policy_hash,
            "design_hash": design_hash,
        },
        "search": {
            "method": "bounded_grid",
            "angles": SEARCH_ANGLES,
            "offsets": SEARCH_OFFSETS,
            "credit_budget": SEARCH_CREDIT_BUDGET,
        },
        "proposals": [proposal.as_json() for proposal in proposals],
        "baseline_search": dict(baseline),
        "report": report,
    }
    if extra:
        record.update(extra)
    return record


def validate_record(record: object) -> Mapping[str, Any]:
    if not isinstance(record, Mapping):
        raise OmissionError("an omission record must be a JSON object")
    if record.get("kind") != OMISSION_KIND:
        raise OmissionError(f"kind must be {OMISSION_KIND!r}")
    if record.get("schema_version") != OMISSION_SCHEMA_VERSION:
        raise OmissionError(f"schema_version must be {OMISSION_SCHEMA_VERSION!r}")
    for key in ("problem", "proposals", "baseline_search", "report"):
        if key not in record:
            raise OmissionError(f"the record has no {key}")
    if not isinstance(record["proposals"], list):
        raise OmissionError("proposals must be a list")
    for key in ("problem", "baseline_search", "report"):
        if not isinstance(record[key], Mapping):
            raise OmissionError(f"{key} must be an object")
    return record


def report_from_record(record: object) -> Mapping[str, Any]:
    validate_record(record)
    assert isinstance(record, Mapping)
    report = record["report"]
    if not isinstance(report, Mapping):
        raise OmissionError("report must be an object")
    return report


def _show(value: object) -> str:
    if isinstance(value, str):
        return value
    if value is None:
        return "none"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return json.dumps(value, allow_nan=False)
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


def render_text(report: Mapping[str, Any]) -> str:
    """Render the stored report. No arithmetic and no model text."""
    problem = report["problem"]
    baseline = report["baseline"]
    lines = [
        str(report["title"]),
        f"label: {report['label']}",
        f"requirement: pin-obstacle gap >= {_show(problem['minimum_clearance_mm'])} mm",
        f"policy_sha256: {_show(problem['policy_hash'])}",
        f"design_sha256: {_show(problem['design_hash'])}",
        f"baseline_gap_mm: {_show(baseline['gap_mm'])}",
        f"baseline_verdict: {_show(baseline['verdict'])}",
        f"baseline_result_id: {_show(baseline['result_id'])}",
        f"baseline_pose: angle_deg={_show(baseline['angle_deg'])} "
        f"offset_mm={_show(baseline['offset_mm'])}",
        f"scope: {_show(report['scope'])}",
        "ranked contributors:",
    ]
    entries = report["entries"]
    if not entries:
        lines.append("  none")
    for index, entry in enumerate(entries, start=1):
        lines.extend(
            [
                f"  {index}. {_show(entry['contributor'])} range "
                f"{_show(entry['lower'])} to {_show(entry['upper'])}",
                f"     label: {_show(entry['label'])}",
                f"     adverse_bound: {_show(entry['adverse_bound'])} "
                f"({_show(entry['adverse_value'])})",
                f"     baseline_gap_mm: {_show(entry['baseline_gap_mm'])} "
                f"({_show(entry['baseline_verdict'])}, {_show(entry['baseline_result_id'])})",
                f"     augmented_gap_mm: {_show(entry['augmented_gap_mm'])} "
                f"({_show(entry['augmented_verdict'])}, {_show(entry['augmented_result_id'])})",
                f"     shift_mm: {_show(entry['shift_mm'])}",
                f"     verdict_change: {_show(entry['verdict_change'])}",
            ]
        )
    rejected = report["rejected"]
    if rejected:
        lines.append("rejected proposals:")
        for item in rejected:
            lines.append(
                f"  - contributor: {_show(item.get('contributor'))} "
                f"code: {_show(item['code'])} reason: {_show(item['reason'])}"
            )
    lines.append(f"notes: {_show(report['notes'])}")
    return "\n".join(lines) + "\n"


def render_json(report: Mapping[str, Any]) -> str:
    return json.dumps(report, indent=2, allow_nan=False) + "\n"


def write_bundle(directory: str | Path, record: Mapping[str, Any]) -> Path:
    """Write ``omission.json`` exclusively. An existing bundle is never overwritten."""
    validate_record(record)
    root = Path(directory)
    root.mkdir(parents=True, exist_ok=True)
    path = root / OMISSION_FILE
    with path.open("x", encoding="utf-8") as handle:
        handle.write(json.dumps(record, indent=2, allow_nan=False) + "\n")
    return path


def load_bundle(directory: str | Path) -> dict[str, Any]:
    root = Path(directory)
    path = root / OMISSION_FILE
    if not root.is_dir() or not path.is_file():
        raise OmissionError(f"{root} is not an omission bundle: {OMISSION_FILE} is missing")
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise OmissionError(f"{path} cannot be read: {exc}") from exc
    validate_record(record)
    return dict(record)


def _same_number(stored: object, replayed: object) -> bool:
    if stored is None or replayed is None:
        return stored is None and replayed is None
    if (
        isinstance(stored, bool)
        or isinstance(replayed, bool)
        or not isinstance(stored, int | float)
        or not isinstance(replayed, int | float)
    ):
        return stored == replayed
    return math.isclose(float(stored), float(replayed), rel_tol=0.0, abs_tol=REPLAY_TOLERANCE_MM)


def replay_record(record: object, measure: Any) -> dict[str, Any]:
    """Re-measure the stored proposals with no model and compare every reported number."""
    validate_record(record)
    assert isinstance(record, Mapping)
    problem = record["problem"]
    stored_baseline = record["baseline_search"]
    box = SearchBox(**problem["box"])
    baseline = bounded_search(
        measure,
        box=box,
        angles=stored_baseline["angles_deg"],
        offsets=stored_baseline["offsets_mm"],
        credit_budget=stored_baseline["credits_budget"],
    )
    accepted: list[Proposal] = []
    for raw in record["proposals"]:
        if not isinstance(raw, Mapping) or raw.get("status") != "accepted":
            continue
        proposal = validate_proposal(
            {
                "contributor": raw.get("contributor"),
                "lower": raw.get("lower"),
                "upper": raw.get("upper"),
                "rationale": raw.get("rationale"),
            }
        )
        if not isinstance(proposal, Proposal):
            raise OmissionError(f"stored proposal is no longer valid: {proposal.reason}")
        accepted.append(proposal)
    _, entries, _ = measure_proposals(
        accepted,
        measure,
        box=box,
        baseline=baseline,
        angles=stored_baseline["angles_deg"],
        offsets=stored_baseline["offsets_mm"],
        credit_budget=stored_baseline["credits_budget"],
    )
    checks: list[dict[str, Any]] = []
    mismatches: list[str] = []

    def check(name: str, stored: object, replayed: object) -> None:
        match = (
            _same_number(stored, replayed)
            if isinstance(stored, (int, float)) or stored is None
            else stored == replayed
        )
        checks.append({"name": name, "stored": stored, "replayed": replayed, "match": match})
        if not match:
            mismatches.append(f"{name}: stored {stored!r}, replayed {replayed!r}")

    stored_base = record["report"]["baseline"]
    replayed_base = _baseline_summary(baseline)
    for field_name in ("gap_mm", "verdict", "result_id", "angle_deg", "offset_mm"):
        check(f"baseline.{field_name}", stored_base.get(field_name), replayed_base.get(field_name))
    stored_entries = {
        (entry["contributor"], entry["lower"], entry["upper"]): entry
        for entry in record["report"]["entries"]
    }
    replayed_keys: set[tuple[object, object, object]] = set()
    for entry in entries:
        key = (entry["contributor"], entry["lower"], entry["upper"])
        replayed_keys.add(key)
        stored_entry = stored_entries.get(key)
        if stored_entry is None:
            mismatches.append(f"entry {key}: no stored report line")
            continue
        for field_name in (
            "baseline_gap_mm",
            "baseline_verdict",
            "baseline_result_id",
            "augmented_gap_mm",
            "augmented_verdict",
            "augmented_result_id",
            "shift_mm",
            "verdict_change",
            "adverse_bound",
        ):
            check(
                f"{key[0]}[{key[1]} to {key[2]}].{field_name}",
                stored_entry.get(field_name),
                entry.get(field_name),
            )
    for key in stored_entries.keys() - replayed_keys:
        mismatches.append(f"entry {key}: stored report line was not replayed")
    return {
        "reproduced": not mismatches,
        "checks": checks,
        "mismatches": mismatches,
        "baseline": replayed_base,
        "entries": entries,
    }


def render_replay_text(replay: Mapping[str, Any]) -> str:
    lines = [
        "ToleranceArena omission replay",
        f"reproduced: {'true' if replay['reproduced'] else 'false'}",
        f"baseline_gap_mm: {_show(replay['baseline']['gap_mm'])}",
        f"baseline_verdict: {_show(replay['baseline']['verdict'])}",
        "entries:",
    ]
    for entry in replay["entries"]:
        lines.append(
            f"  - {_show(entry['contributor'])}: augmented_gap_mm "
            f"{_show(entry['augmented_gap_mm'])}, verdict {_show(entry['augmented_verdict'])}, "
            f"shift_mm {_show(entry['shift_mm'])}"
        )
    if replay["mismatches"]:
        lines.append("mismatches:")
        lines.extend(f"  - {_show(item)}" for item in replay["mismatches"])
    return "\n".join(lines) + "\n"


@dataclass(frozen=True)
class ProblemRevision:
    """A problem plus one adopted contributor. The original spec is never modified."""

    schema_version: str
    parent_revision_id: str | None
    base_policy_hash: str
    base_design_hash: str
    contributor: str
    lower: float
    upper: float
    revision_id: str = field(init=False)

    def __post_init__(self) -> None:
        digest = hashing.canonical_sha256(
            {
                "schema_version": self.schema_version,
                "parent_revision_id": self.parent_revision_id,
                "base_policy_hash": self.base_policy_hash,
                "base_design_hash": self.base_design_hash,
                "contributor": self.contributor,
                "lower": self.lower,
                "upper": self.upper,
            }
        )
        object.__setattr__(self, "revision_id", f"problem-{digest}")

    def as_json(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "revision_id": self.revision_id,
            "parent_revision_id": self.parent_revision_id,
            "base_policy_hash": self.base_policy_hash,
            "base_design_hash": self.base_design_hash,
            "contributor": self.contributor,
            "lower": self.lower,
            "upper": self.upper,
        }


def adopt_contributor(
    spec: Any, proposal: Proposal | RejectedProposal, *, parent_revision_id: str | None = None
) -> ProblemRevision:
    """Adopt one validated contributor as a new problem revision, leaving ``spec`` untouched."""
    if not isinstance(proposal, Proposal):
        reason = proposal.reason if isinstance(proposal, RejectedProposal) else "not a proposal"
        raise OmissionError(f"only a validated proposal can be adopted: {reason}")
    design = m.DesignRevision.from_spec(spec)
    return ProblemRevision(
        schema_version=OMISSION_SCHEMA_VERSION,
        parent_revision_id=parent_revision_id,
        base_policy_hash=spec.policy_hash(),
        base_design_hash=design.geometry_hash,
        contributor=proposal.contributor,
        lower=proposal.lower,
        upper=proposal.upper,
    )
