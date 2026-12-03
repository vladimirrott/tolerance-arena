# SPDX-License-Identifier: EUPL-1.2
"""The typed gateway between a model's tool calls and the verifier (spec sections 8.4 and 8.5).

Each tool takes the raw JSON value the model produced. Nothing is coerced and no annotation is
trusted: the gateway checks keys, types, cardinality and the fixture bounds itself, charges the
budget before it does any work, and returns plain JSON. A measured number can only come from
``verify.evaluate``. The campaign outcome is derived here from stored verdicts, never from text
the model wrote.

The phase deadline is checked before each scenario of a batch, not inside a kernel query. A
query already running ends at the worker's own deadline (10 s), so a batch can overrun the
allowance by up to that much. Results measured before the deadline stay stored.

``search_failure`` (needs the search issue) and ``propose_revision`` (needs the repair issue) are
not implemented here yet; ``describe_problem`` lists no supported search methods until they are.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import re
import threading
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from tolerance_arena import verify as v
from tolerance_arena.agents.budget import Budget, BudgetExhausted
from tolerance_arena.oracle import ANGLE_RANGE_DEG, OFFSET_RANGE_MM

MAX_RESULT_BYTES = 16 * 1024
MAX_EVIDENCE_IDS = 8
LAST_REQUEST_INSTRUCTION = (
    "One model request remains after this tool result. Make your next reply the final answer "
    "through the structured output tool, and do not call another tool."
)
# The two ablations of rung v6. Both switches are off by default, and then every byte a tool result
# carries is what it carried at tag eval-v5. ``omit_coverage`` drops the coverage block.
# ``withhold_results`` returns the result id and the status of each pose and this notice, nothing
# else: the pose is still measured and stored, and the harness scores the stored measurement.
WITHHELD_NOTICE = (
    "This experiment withholds the gap values, the verdicts and the coverage block from tool "
    "results: every pose was measured and stored, and only the result id and the status come back."
)
ABLATIONS = ("none", "omit_coverage", "withhold_results")


def ablation_switches(name: object) -> dict[str, bool]:
    """The gateway switches that the ablation ``name`` selects. Another name raises ValueError."""
    if type(name) is not str or name not in ABLATIONS:
        raise ValueError(f"unknown ablation {name!r}: use one of {', '.join(ABLATIONS)}")
    return {
        "omit_coverage": name == "omit_coverage",
        "withhold_results": name == "withhold_results",
    }


def _switch(name: str, value: object) -> bool:
    if type(value) is not bool:
        raise ValueError(f"{name} must be True or False, got {value!r}")
    return value


def compact_json(payload: object) -> str:
    """The one JSON form a tool result takes: compact, and never NaN or infinity."""
    return json.dumps(payload, allow_nan=False, separators=(",", ":"))


_SCENARIO_KEYS = frozenset({"angle_deg", "offset_mm"})

# The offset is written as text because Groq drops the minus sign of a negative number in a tool
# call for qwen/qwen3.8-27b (docs/groq-negative-number-defect.md). One pattern serves the tool
# schema and the parser: an optional minus sign, ASCII digits and an optional fraction. No
# exponent, space, plus sign, unit, nan or inf.
OFFSET_TEXT_PATTERN = r"^-?[0-9]+(\.[0-9]+)?$"
_OFFSET_TEXT = re.compile(OFFSET_TEXT_PATTERN)


def parse_offset_text(text: str) -> float:
    """The number a signed decimal text spells. Any other text raises ``InvalidScenario``."""
    if _OFFSET_TEXT.fullmatch(text) is None:
        raise v.InvalidScenario(
            "offset_mm text must be signed decimal text: an optional minus sign, digits and an "
            'optional fraction, such as "-1.2"'
        )
    return float(text)


class InvalidBox(ValueError):
    """A declared parameter box the run refuses to start with."""


def _checked_range(name: str, raw: object, fixture: tuple[float, float]) -> tuple[float, float]:
    """A (low, high) pair of finite real numbers, low < high, inside the fixture bounds."""
    if not isinstance(raw, tuple | list) or len(raw) != 2:
        raise InvalidBox(f"{name} range must be a pair (low, high)")
    bounds: list[object] = list(raw)
    if any(type(x) not in (int, float) for x in bounds):
        raise InvalidBox(f"{name} range must hold real numbers")
    low, high = float(bounds[0]), float(bounds[1])  # type: ignore[arg-type]
    if not (math.isfinite(low) and math.isfinite(high)):
        raise InvalidBox(f"{name} range must be finite")
    if not low < high:
        raise InvalidBox(f"{name} range is empty: low {low} is not below high {high}")
    if low < fixture[0] or high > fixture[1]:
        raise InvalidBox(f"{name} range {low} to {high} is outside the fixture {fixture}")
    return low, high


@dataclass(frozen=True)
class ParameterBox:
    """The angle and offset ranges one analyst run may search: a subset of the fixture bounds.

    The default is the whole fixture. The verifier keeps the full bounds (``validate_scenario``);
    the box only narrows what the gateway accepts and what the baseline grid samples.
    """

    angle_deg: tuple[float, float] = ANGLE_RANGE_DEG
    offset_mm: tuple[float, float] = OFFSET_RANGE_MM

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "angle_deg", _checked_range("angle", self.angle_deg, ANGLE_RANGE_DEG)
        )
        object.__setattr__(
            self, "offset_mm", _checked_range("offset", self.offset_mm, OFFSET_RANGE_MM)
        )

    def contains(self, scenario: v.Scenario) -> bool:
        return (
            self.angle_deg[0] <= scenario.angle_deg <= self.angle_deg[1]
            and self.offset_mm[0] <= scenario.offset_mm <= self.offset_mm[1]
        )

    def as_json(self) -> dict[str, list[float]]:
        return {"angle_deg": list(self.angle_deg), "offset_mm": list(self.offset_mm)}


class ToolRejected(Exception):
    """A tool call the gateway refused. ``code`` is stable; ``message`` is safe to show a model."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def result_id(scenario: v.Scenario) -> str:
    """A stable id for the scenario. ``+ 0.0`` folds -0.0 into 0.0 so one pose has one id."""
    canonical = json.dumps(
        {"angle_deg": scenario.angle_deg + 0.0, "offset_mm": scenario.offset_mm + 0.0},
        sort_keys=True,
        separators=(",", ":"),
    )
    return "res-" + hashlib.sha256(canonical.encode()).hexdigest()[:16]


def coverage_summary(measured: Sequence[Mapping[str, Any]], box: ParameterBox) -> dict[str, Any]:
    """The AT-05 coverage block, computed from stored verifier results.

    Only a completed query counts. Distinct poses are distinct ``(angle_deg, offset_mm)`` pairs,
    so a repeat inside a batch or across batches counts once. For a declared range ``[lo, hi]``
    with ``w = (hi - lo) / 3`` the bins are ``[lo, lo + w)``, ``[lo + w, lo + 2w)`` and
    ``[lo + 2w, hi]``. An end is unsampled only when no measured pose lies exactly on it.
    """
    completed = [row for row in measured if row["gap_mm"] is not None]
    distinct = list({(row["angle_deg"], row["offset_mm"]): row for row in completed}.values())

    def parameter(name: str, low: float, high: float) -> dict[str, Any]:
        values = [row[name] for row in distinct]
        width = (high - low) / 3
        thirds = [0, 0, 0]
        for value in values:
            if value < low + width:
                thirds[0] += 1
            elif value < low + 2 * width:
                thirds[1] += 1
            else:
                thirds[2] += 1
        ends = [
            label
            for label, edge in (("low", low), ("high", high))
            if not any(value == edge for value in values)
        ]
        return {
            "min": min(values) if values else None,
            "max": max(values) if values else None,
            "thirds": thirds,
            "unsampled_ends": ends,
        }

    smallest = (
        min(distinct, key=lambda row: (row["gap_mm"], row["result_id"])) if distinct else None
    )
    return {
        "distinct_poses": len(distinct),
        "angle_deg": parameter("angle_deg", *box.angle_deg),
        "offset_mm": parameter("offset_mm", *box.offset_mm),
        "smallest_gap": (
            None
            if smallest is None
            else {key: smallest[key] for key in ("result_id", "angle_deg", "offset_mm", "gap_mm")}
        ),
    }


def _payload_hash(raw: object) -> str:
    try:
        text = json.dumps(raw, sort_keys=True, separators=(",", ":"), default=repr)
    except (TypeError, ValueError):
        text = repr(raw)
    return hashlib.sha256(text.encode()).hexdigest()


class Gateway:
    """The only path from a model to the verifier. One instance serves one phase."""

    def __init__(
        self,
        *,
        budget: Budget,
        measure: v.MeasureFn,
        box: ParameterBox | None = None,
        omit_coverage: bool = False,
        withhold_results: bool = False,
    ) -> None:
        self._budget = budget
        self._box = box or ParameterBox()
        self._measure = measure
        self._omit_coverage = _switch("omit_coverage", omit_coverage)
        self._withhold_results = _switch("withhold_results", withhold_results)
        # ``_work`` serialises whole tool calls that measure. ``_lock`` guards the stored results
        # and is held only to copy or insert one, so the controller can read the outcome while a
        # kernel query is in flight.
        self._work = threading.Lock()
        self._lock = threading.Lock()
        self._results: dict[str, v.ClearanceResult] = {}
        self._deliveries: dict[str, tuple[str, dict[str, Any]]] = {}

    @property
    def budget(self) -> Budget:
        return self._budget

    @property
    def box(self) -> ParameterBox:
        return self._box

    # --- shared helpers -----------------------------------------------------------------------

    def _charge_dispatch(self) -> None:
        try:
            self._budget.charge_tool_dispatch()
        except BudgetExhausted as exc:
            raise ToolRejected("budget_exhausted", f"{exc.resource} exhausted") from exc

    @staticmethod
    def _bounded(payload: dict[str, Any]) -> dict[str, Any]:
        size = len(compact_json(payload).encode())
        if size > MAX_RESULT_BYTES:
            raise ToolRejected(
                "result_too_large", f"the result is {size} bytes; the limit is {MAX_RESULT_BYTES}"
            )
        return payload

    @staticmethod
    def _with_last_request_notice(
        payload: dict[str, Any], budget: Mapping[str, Mapping[str, float]]
    ) -> dict[str, Any]:
        """Add the notice only to the tool result built with one model request left.

        The current request is already charged when a tool runs, so one request left means the
        next reply is the last one the run can send. Earlier results carry neither key.
        """
        remaining = budget["model_requests"]["limit"] - budget["model_requests"]["used"]
        if remaining == 1:
            payload["requests_remaining"] = 1
            payload["instruction"] = LAST_REQUEST_INSTRUCTION
        return payload

    @staticmethod
    def _exact_keys(raw: object, keys: frozenset[str], tool: str) -> dict[str, Any]:
        if type(raw) is not dict:
            raise ToolRejected("invalid_request", f"{tool} takes a JSON object")
        unknown = sorted(set(raw) - keys)
        missing = sorted(keys - set(raw))
        if unknown or missing:
            raise ToolRejected(
                "invalid_request",
                f"{tool} arguments: unknown {unknown or 'none'}, missing {missing or 'none'}",
            )
        return raw

    # --- describe_problem ---------------------------------------------------------------------

    def describe_problem(self, raw: object) -> dict[str, Any]:
        self._charge_dispatch()
        self._exact_keys(raw, frozenset(), "describe_problem")
        snapshot = self._budget.snapshot()
        return self._bounded(
            self._with_last_request_notice(
                {
                    "fixture": "rotating_pin_v1",
                    "units": {"angle": "degrees", "length": "millimetres"},
                    "parameters": {
                        "angle_deg": {
                            "range": list(self._box.angle_deg),
                            "meaning": "arm angle of the pin",
                        },
                        "offset_mm": {
                            "range": list(self._box.offset_mm),
                            "meaning": "radial shift of the obstacle from its nominal position",
                        },
                    },
                    "requirement": {
                        "minimum_clearance_mm": v.MINIMUM_CLEARANCE_MM,
                        "checked_pair": list(v.CHECKED_PAIR),
                        "meaning": "surface-to-surface gap, in millimetres, at least this large",
                    },
                    "supported_search_methods": [],
                    "budget": snapshot,
                },
                snapshot,
            )
        )

    # --- evaluate_scenarios -------------------------------------------------------------------

    def evaluate_scenarios(self, raw: object, *, request_id: str | None = None) -> dict[str, Any]:
        """Measure 1 to 8 scenarios. ``request_id`` is application-issued, never model-issued.

        The deadline is checked before each scenario. A scenario the deadline cut off keeps its
        credit (it was reserved with the batch); the ones measured before it stay stored.
        """
        digest = _payload_hash(raw)
        with self._work:
            if request_id is not None and request_id in self._deliveries:
                recorded_digest, recorded = self._deliveries[request_id]
                if recorded_digest != digest:
                    self._charge_dispatch()
                    raise ToolRejected(
                        "request_id_conflict", f"request {request_id} was used with other arguments"
                    )
                return copy.deepcopy(recorded)  # a retried delivery: no new work, no new debit
            self._charge_dispatch()
            batch = self._batch(raw)
            try:
                self._budget.reserve_credits(len(batch))
            except BudgetExhausted as exc:
                raise ToolRejected("budget_exhausted", f"{exc.resource} exhausted") from exc
            results = self._measure_batch(batch)
            snapshot = self._budget.snapshot()
            payload = self._evaluation_payload(results, snapshot)
            output = self._bounded(self._with_last_request_notice(payload, snapshot))
            if request_id is not None:
                self._deliveries[request_id] = (digest, copy.deepcopy(output))
            return output

    def _evaluation_payload(
        self, results: list[dict[str, Any]], snapshot: dict[str, dict[str, float]]
    ) -> dict[str, Any]:
        """What the model reads of a batch. The stored results always keep every measured value."""
        if self._withhold_results:
            return {
                "results": [self._withheld_row(row) for row in results],
                "withheld": WITHHELD_NOTICE,
                "budget": snapshot,
            }
        if self._omit_coverage:
            return {"results": results, "budget": snapshot}
        return {
            "results": results,
            "coverage": coverage_summary(self.measured(), self._box),
            "budget": snapshot,
        }

    @staticmethod
    def _withheld_row(row: dict[str, Any]) -> dict[str, Any]:
        """The id and the status of an evaluated pose. A rejected input keeps its problem text."""
        if row["status"] != "evaluated":
            return row
        return {"index": row["index"], "status": row["status"], "result_id": row["result_id"]}

    def _batch(self, raw: object) -> list[object]:
        body = self._exact_keys(raw, frozenset({"scenarios"}), "evaluate_scenarios")
        scenarios = body["scenarios"]
        limit = self._budget.limits.max_batch
        if type(scenarios) is not list:
            raise ToolRejected("invalid_request", "scenarios must be a list")
        if not 1 <= len(scenarios) <= limit:
            raise ToolRejected(
                "invalid_request", f"send 1 to {limit} scenarios, not {len(scenarios)}"
            )
        return scenarios

    def _measure_batch(self, batch: list[object]) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for index, item in enumerate(batch):
            try:
                self._budget.check_time()
            except BudgetExhausted as exc:
                raise ToolRejected("budget_exhausted", f"{exc.resource} exhausted") from exc
            rows.append(self._one(index, item))
        return rows

    def _one(self, index: int, item: object) -> dict[str, Any]:
        try:
            scenario = self._scenario(item)
            if not self._box.contains(scenario):
                raise v.InvalidScenario(
                    "the scenario is outside the declared box: angle_deg "
                    f"{self._box.angle_deg[0]} to {self._box.angle_deg[1]}, offset_mm "
                    f"{self._box.offset_mm[0]} to {self._box.offset_mm[1]}"
                )
        except v.InvalidScenario as exc:
            self._budget.note_invalid_proposal()
            return {"index": index, "status": "invalid", "problem": str(exc)}
        key = result_id(scenario)
        with self._lock:
            known = self._results.get(key)
        if known is not None and known.minimum_distance_mm is not None:
            self._budget.note_cache_hit()
            return self._summary(index, key, known, cache_hit=True)
        # A failed query is not cached: it may be transient, so it is measured again and charged.
        self._budget.note_native_call()
        result = v.evaluate(scenario, self._measure)
        with self._lock:
            self._results[key] = result
        return self._summary(index, key, result, cache_hit=False)

    @staticmethod
    def _scenario(item: object) -> v.Scenario:
        if type(item) is not dict or set(item) != _SCENARIO_KEYS:
            raise v.InvalidScenario("a scenario is an object with exactly angle_deg and offset_mm")
        offset = item["offset_mm"]
        if type(offset) is str:
            offset = parse_offset_text(offset)
        return v.validate_scenario(item["angle_deg"], offset)

    @staticmethod
    def _native_code(result: v.ClearanceResult) -> str | None:
        """The failure as a code. A fixture error carries free text, which never reaches a model."""
        error = result.native_error
        if error is not None and error.startswith("fixture"):
            return "fixture_check_failed"
        return error

    @staticmethod
    def _summary(
        index: int, key: str, result: v.ClearanceResult, *, cache_hit: bool
    ) -> dict[str, Any]:
        return {
            "index": index,
            "status": "evaluated",
            "result_id": key,
            "angle_deg": result.scenario.angle_deg,
            "offset_mm": result.scenario.offset_mm,
            "verdict": result.requirement_verdict,
            "reason_codes": list(result.reason_codes),
            "gap_mm": result.minimum_distance_mm,
            "minimum_clearance_mm": result.minimum_clearance_mm,
            "native_error": Gateway._native_code(result),
            "cache_hit": cache_hit,
        }

    # --- read_evidence ------------------------------------------------------------------------

    def read_evidence(self, raw: object) -> dict[str, Any]:
        self._charge_dispatch()
        body = self._exact_keys(raw, frozenset({"ids"}), "read_evidence")
        ids = body["ids"]
        if type(ids) is not list or not 1 <= len(ids) <= MAX_EVIDENCE_IDS:
            raise ToolRejected(
                "invalid_request", f"ids must be a list of 1 to {MAX_EVIDENCE_IDS} strings"
            )
        if any(type(i) is not str for i in ids):
            raise ToolRejected("invalid_request", "every id must be a string")
        evidence = [self._evidence(i) for i in ids]
        snapshot = self._budget.snapshot()
        payload: dict[str, Any] = {"evidence": evidence}
        if self._withhold_results:
            payload = {
                "evidence": [{"id": row["id"], "status": row["status"]} for row in evidence],
                "withheld": WITHHELD_NOTICE,
            }
        return self._bounded(self._with_last_request_notice(payload, snapshot))

    def _evidence(self, key: str) -> dict[str, Any]:
        with self._lock:
            result = self._results.get(key)
        if result is None:
            return {"id": key[:64], "status": "not_found"}
        return self._evidence_for(result, key)

    @staticmethod
    def _evidence_for(result: v.ClearanceResult, key: str) -> dict[str, Any]:
        return {
            "id": key,
            "status": "found",
            "scenario": {
                "angle_deg": result.scenario.angle_deg,
                "offset_mm": result.scenario.offset_mm,
            },
            "verdict": result.requirement_verdict,
            "reason_codes": list(result.reason_codes),
            "gap_mm": result.minimum_distance_mm,
            "relation": result.relation,
            "native_error": Gateway._native_code(result),
            "provenance": {
                "checked_pair": list(result.checked_pair),
                "minimum_clearance_mm": result.minimum_clearance_mm,
                "oracle_tolerance_mm": result.settings.oracle_tolerance_mm,
                "ambiguity_band_mm": result.settings.ambiguity_band_mm,
            },
        }

    # --- what the controller reads ------------------------------------------------------------

    def evidence_ids(self) -> frozenset[str]:
        """Ids of results whose kernel query completed: the allowlist a cited id is checked against.

        A failed query stays stored and readable, but it carries no measured gap, so it is not
        evidence an analysis may cite (spec 8.4: a completed verifier status).
        """
        with self._lock:
            return frozenset(
                key for key, r in self._results.items() if r.minimum_distance_mm is not None
            )

    def measured(self) -> tuple[dict[str, Any], ...]:
        """The stored results as plain rows, sorted by id, for the run record."""
        with self._lock:
            return tuple(
                {
                    "result_id": key,
                    "angle_deg": result.scenario.angle_deg,
                    "offset_mm": result.scenario.offset_mm,
                    "verdict": result.requirement_verdict,
                    "gap_mm": result.minimum_distance_mm,
                }
                for key, result in sorted(self._results.items())
            )

    def outcome(self) -> v.Conclusion:
        """The campaign outcome, derived from stored verdicts. Nothing measured is never a pass."""
        with self._lock:
            verdicts = [r.requirement_verdict for r in self._results.values()]
        if not verdicts:
            return "inconclusive"
        return v.aggregate_conclusion(verdicts)
