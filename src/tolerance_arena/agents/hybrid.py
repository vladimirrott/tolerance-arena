# SPDX-License-Identifier: EUPL-1.2
"""Rung v7, arm H: one model call, then a deterministic Nelder-Mead search.

The registration is "Amendment 2026-12-04: rung v7" in ``docs/analyst-evaluation-protocol.md``.
The model makes one request that carries one call of up to 8 poses. The SDK turn cap of 1 ends the
agent loop there: the model reads no result, writes no final answer and writes no verdict. A bounded
Nelder-Mead search then spends the rest of the 24-pose budget from the lowest-gap pose of that
call. Every pose of both phases goes through one ``Gateway``: the same box check, cache, kernel
worker, result id and store. The outcome and the terminal summary come from the stored results.

The search is a function of the gaps it measures and draws no random number. It works in the unit
square of the box, so ``nelder_mead`` knows nothing about the gateway and an offline simulation can
call it with an oracle in place of the kernel.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from types import MappingProxyType
from typing import Any

import httpx2

from tolerance_arena import verify as v
from tolerance_arena.agents.analyst import SDK_LIMITS, analyse_with_groq
from tolerance_arena.agents.budget import Budget, BudgetExhausted
from tolerance_arena.agents.gateway import Gateway, ParameterBox, ToolRejected
from tolerance_arena.agents.provider import GroqSettings, MissingCredentials, read_groq_settings
from tolerance_arena.agents.record import baseline_grid, numerical_baseline, run_record, scrub

ARM = "H"
DESIGN = "one_model_call_then_nelder_mead"
# The whole run: the model's call and the search share these evaluation credits.
POSES_PER_RUN = 24
# The first vertex step along each axis of the unit square, and the coefficients of the search.
STEP = 0.25
REFLECTION = 1.0
EXPANSION = 2.0
CONTRACTION = 0.5
SHRINK = 0.5
# A pose with no measured gap scores worse than any measured gap, as in ``search.py``.
FAILED_GAP = 1e6
POSE_DECIMALS = 6
MOVES = ("simplex", "reflect", "expand", "contract", "shrink")
# The caps of rung v6 with one turn: the loop ends after the first model request and its tool call.
HYBRID_SDK_LIMITS = MappingProxyType({**SDK_LIMITS, "turns": 1})
# A model phase that ended on its own cap is the designed end of the first phase.
DESIGNED_END = ("budget_exhausted", "limit_turns")

Unit = tuple[float, float]
MeasureUnit = Callable[[Unit, str], float | None]


def config() -> dict[str, Any]:
    """Every setting that decides a pose of the search, as plain data."""
    return {
        "poses_per_run": POSES_PER_RUN,
        "turn_cap": HYBRID_SDK_LIMITS["turns"],
        "space": "unit square of the box",
        "start": "lowest-gap completed pose of the model's call, a tie to the smaller result id",
        "step": STEP,
        "reflection": REFLECTION,
        "expansion": EXPANSION,
        "contraction": CONTRACTION,
        "shrink": SHRINK,
        "failed_gap_mm": FAILED_GAP,
        "pose_decimals": POSE_DECIMALS,
        "stop": "after exactly the remaining credits",
        "random_draws": 0,
    }


def config_sha256() -> str:
    """The SHA-256 of the settings, so a stored record can say which settings produced it."""
    text = json.dumps(config(), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# --- the search ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class Probe:
    """One pose of the search: which move proposed it, where, and the gap it measured."""

    move: str
    unit: Unit
    gap: float


def _score(raw: float | None) -> float:
    """The measured gap, or ``FAILED_GAP`` when the pose has none or the number is not finite."""
    if raw is None or raw != raw or raw in (float("inf"), float("-inf")):
        return FAILED_GAP
    return float(raw)


def _clip(point: Sequence[float]) -> Unit:
    return (min(1.0, max(0.0, point[0])), min(1.0, max(0.0, point[1])))


def nelder_mead(measure: MeasureUnit, start: Unit, start_gap: float, budget: int) -> list[Probe]:
    """A Nelder-Mead search that measures exactly ``budget`` poses, a shrink included.

    ``start`` is a point of the unit square whose gap ``start_gap`` is already known, so no pose
    goes to measure it again. The other two vertices step ``STEP`` along each axis, towards the
    inside when the step would leave the square. ``measure(unit, move)`` returns the gap of the pose
    at the clipped point ``unit`` and may return ``None`` for a failed query. The search is the one
    of ``local_multistart`` in ``scripts/eval_baselines_adaptive.py``.
    """
    probes: list[Probe] = []

    def probe(move: str, point: Sequence[float]) -> tuple[Unit, float]:
        unit = _clip(point)
        gap = _score(measure(unit, move))
        probes.append(Probe(move, unit, gap))
        return unit, gap

    if budget < 1:
        return probes
    simplex: list[tuple[Unit, float]] = [(start, _score(start_gap))]
    for axis in (0, 1):
        if len(probes) >= budget:
            return probes
        step = STEP if start[axis] + STEP <= 1.0 else -STEP
        corner = (start[0] + step, start[1]) if axis == 0 else (start[0], start[1] + step)
        simplex.append(probe("simplex", corner))
    while len(probes) < budget:
        simplex.sort(key=lambda vertex: vertex[1])
        (best, best_gap), (middle, middle_gap), (worst, worst_gap) = simplex
        centre = ((best[0] + middle[0]) / 2.0, (best[1] + middle[1]) / 2.0)
        reflected = probe(
            "reflect",
            (
                centre[0] + REFLECTION * (centre[0] - worst[0]),
                centre[1] + REFLECTION * (centre[1] - worst[1]),
            ),
        )
        if reflected[1] < best_gap:
            if len(probes) >= budget:
                simplex[2] = reflected
                break
            expanded = probe(
                "expand",
                (
                    centre[0] + EXPANSION * (centre[0] - worst[0]),
                    centre[1] + EXPANSION * (centre[1] - worst[1]),
                ),
            )
            simplex[2] = expanded if expanded[1] < reflected[1] else reflected
        elif reflected[1] < middle_gap:
            simplex[2] = reflected
        else:
            if len(probes) >= budget:
                break
            target = reflected[0] if reflected[1] < worst_gap else worst
            contracted = probe(
                "contract",
                (
                    centre[0] + CONTRACTION * (target[0] - centre[0]),
                    centre[1] + CONTRACTION * (target[1] - centre[1]),
                ),
            )
            if contracted[1] < min(reflected[1], worst_gap):
                simplex[2] = contracted
                continue
            shrunk = [simplex[0]]
            for vertex, gap in simplex[1:]:
                if len(probes) < budget:
                    shrunk.append(
                        probe(
                            "shrink",
                            (
                                best[0] + SHRINK * (vertex[0] - best[0]),
                                best[1] + SHRINK * (vertex[1] - best[1]),
                            ),
                        )
                    )
                else:
                    shrunk.append((vertex, gap))
            simplex = shrunk
    return probes


def pose_of(unit: Unit, box: ParameterBox) -> tuple[float, float]:
    """The pose at ``unit`` of ``box``: 6 decimals, held inside the box."""
    (angle_low, angle_high), (offset_low, offset_high) = box.angle_deg, box.offset_mm
    angle = round((1.0 - unit[0]) * angle_low + unit[0] * angle_high, POSE_DECIMALS) + 0.0
    offset = round((1.0 - unit[1]) * offset_low + unit[1] * offset_high, POSE_DECIMALS) + 0.0
    return (
        min(max(angle, angle_low), angle_high),
        min(max(offset, offset_low), offset_high),
    )


def unit_of(angle_deg: float, offset_mm: float, box: ParameterBox) -> Unit:
    """The point of the unit square that a pose of ``box`` sits at."""
    (angle_low, angle_high), (offset_low, offset_high) = box.angle_deg, box.offset_mm
    return (
        (angle_deg - angle_low) / (angle_high - angle_low),
        (offset_mm - offset_low) / (offset_high - offset_low),
    )


# --- the gateway --------------------------------------------------------------------------------


class HybridGateway(Gateway):
    """The gateway of arm H: a pose method for the harness's own search and a log of every pose.

    The model's tools are those of ``Gateway`` and carry its default switches, so the first request
    of a run is the first request of arm U. ``measure_pose`` is the one addition: it measures one
    pose for the search through the same box check, cache, kernel and store as a model pose, spends
    one evaluation credit and charges no tool dispatch. The log keeps each pose measured by either
    phase in request order.
    """

    def __init__(self, *, budget: Budget, measure: v.MeasureFn, box: ParameterBox | None = None):
        super().__init__(budget=budget, measure=measure, box=box)
        self._log_lock = threading.Lock()
        self._poses: list[dict[str, Any]] = []
        self._phase = "model"
        self._move: str | None = None

    def _one(self, index: int, item: object) -> dict[str, Any]:
        row = super()._one(index, item)
        if row["status"] == "evaluated":
            with self._log_lock:
                self._poses.append(
                    {
                        "seq": len(self._poses) + 1,
                        "phase": self._phase,
                        "move": self._move,
                        "result_id": row["result_id"],
                        "angle_deg": row["angle_deg"],
                        "offset_mm": row["offset_mm"],
                        "verdict": row["verdict"],
                        "gap_mm": row["gap_mm"],
                        "cache_hit": row["cache_hit"],
                    }
                )
        return row

    def measure_pose(self, angle_deg: float, offset_mm: float, *, move: str) -> dict[str, Any]:
        """Measure one pose for the search. A spent resource raises ``ToolRejected``."""
        with self._work:
            try:
                self._budget.reserve_credits(1)
            except BudgetExhausted as exc:
                raise ToolRejected("budget_exhausted", f"{exc.resource} exhausted") from exc
            self._phase, self._move = "optimiser", move
            try:
                return self._one(0, {"angle_deg": angle_deg, "offset_mm": offset_mm})
            finally:
                self._phase, self._move = "model", None

    def pose_log(self) -> tuple[dict[str, Any], ...]:
        """Every measured pose in request order, with the phase that asked for it."""
        with self._log_lock:
            return tuple(dict(row) for row in self._poses)


# --- the second phase ---------------------------------------------------------------------------


def run_optimiser(
    gateway: HybridGateway, box: ParameterBox, *, budget_poses: int
) -> dict[str, Any]:
    """Spend ``budget_poses`` credits on the search and describe what happened, as plain data.

    The start vertex is the lowest-gap completed pose stored so far, a tie going to the smaller
    result id. Without one the search does not start. A resource that runs out ends the search and
    the outcome names it.
    """
    completed = [row for row in gateway.measured() if row["gap_mm"] is not None]
    outcome: dict[str, Any] = {
        "status": "ran",
        "budget": budget_poses,
        "start": None,
        "stop_reason": None,
        "poses_measured": 0,
    }
    if not completed:
        return {**outcome, "status": "no_start_pose"}
    best = min(completed, key=lambda row: (row["gap_mm"], row["result_id"]))
    outcome["start"] = {key: best[key] for key in ("result_id", "angle_deg", "offset_mm", "gap_mm")}
    if budget_poses < 1:
        return {**outcome, "status": "no_credit_left"}
    measured = 0

    def measure(unit: Unit, move: str) -> float | None:
        nonlocal measured
        angle, offset = pose_of(unit, box)
        row = gateway.measure_pose(angle, offset, move=move)
        measured += 1
        return row["gap_mm"] if row["status"] == "evaluated" else None

    start = _clip(unit_of(best["angle_deg"], best["offset_mm"], box))
    try:
        nelder_mead(measure, start, best["gap_mm"], budget_poses)
        outcome["stop_reason"] = "budget"
    except ToolRejected as exc:
        outcome["stop_reason"] = (
            str(exc).removesuffix(" exhausted") if exc.code == "budget_exhausted" else exc.code
        )
    outcome["poses_measured"] = measured
    return outcome


# --- the record ---------------------------------------------------------------------------------


async def execute_hybrid(
    *,
    env: Mapping[str, str],
    measure: v.MeasureFn,
    transport: httpx2.AsyncBaseTransport | None = None,
    box: ParameterBox | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """One recorded run of arm H: the model's call, the search, the baseline, then the record.

    The record has the schema of ``record.run_record`` and two more keys: ``hybrid`` and
    ``dry_run``. Its status is ``hybrid_completed`` when the first phase ended on its turn cap, and
    otherwise the status of the first phase (a provider error, for example, which is not scored).
    """
    box = box or ParameterBox()
    started_at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    clock = time.monotonic()
    budget = Budget()
    gateway = HybridGateway(budget=budget, measure=measure, box=box)
    run = await analyse_with_groq(
        env=env, gateway=gateway, budget=budget, transport=transport, limits=HYBRID_SDK_LIMITS
    )
    model_credits = budget.counters()["requested_evaluations"]
    optimiser = run_optimiser(gateway, box, budget_poses=POSES_PER_RUN - model_credits)
    settings: GroqSettings | None
    try:
        settings = read_groq_settings(env)
        secrets = [settings.api_key]
    except MissingCredentials:
        settings, secrets = None, []
    try:
        baseline = numerical_baseline(measure, *baseline_grid(box))
    except Exception as exc:  # the paid run must survive a baseline that cannot be measured
        baseline = {"error": type(exc).__name__}
    final = replace(
        run,
        budget=gateway.budget.snapshot(),
        counters=gateway.budget.counters(),
        outcome=gateway.outcome(),
        evidence_ids=tuple(sorted(gateway.evidence_ids())),
    )
    record = run_record(
        final,
        settings=settings,
        measured=gateway.measured(),
        baseline=baseline,
        box=box,
        ablation="none",
        started_at=started_at,
        elapsed_s=time.monotonic() - clock,
        secrets=secrets,
    )
    if (run.status, run.error_code) == DESIGNED_END:
        record["status"], record["error_code"] = "hybrid_completed", None
    poses = gateway.pose_log()
    record["hybrid"] = scrub(
        {
            "arm": ARM,
            "design": DESIGN,
            "config": config(),
            "config_sha256": config_sha256(),
            "model_phase": {
                "status": run.status,
                "error_code": run.error_code,
                "credits": model_credits,
                "poses": sum(1 for row in poses if row["phase"] == "model"),
            },
            "optimiser": optimiser,
            "poses": list(poses),
        },
        secrets,
    )
    record["dry_run"] = dry_run
    return record


# --- the dry run --------------------------------------------------------------------------------

DRY_RUN_ENV = MappingProxyType(
    {"GROQ_API_KEY": "dry-run-stub-model-no-key", "TOLERANCE_ARENA_MODEL_ID": "qwen/qwen3.8-27b"}
)
_DECLARED = re.compile(
    r"angle_deg: (-?[0-9.]+) to (-?[0-9.]+) degrees\s*\n?\s*-? ?"
    r"offset_mm: (-?[0-9.]+) to (-?[0-9.]+) mm"
)


def _flatten(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(
            str(part.get("text", "")) if isinstance(part, Mapping) else str(part)
            for part in content
        )
    return ""


def stub_scenarios(angle: tuple[float, float], offset: tuple[float, float]) -> list[dict[str, Any]]:
    """The 8 fixed poses of the stub model for a declared box: four corners, four edge midpoints."""
    (a0, a1), (o0, o1) = angle, offset
    am, om = (a0 + a1) / 2.0, (o0 + o1) / 2.0
    points = [(a0, o0), (a0, o1), (a1, o0), (a1, o1), (am, o0), (am, o1), (a0, om), (a1, om)]

    def held(value: float, low: float, high: float) -> float:
        return min(max(round(value, 3), low), high) + 0.0

    return [
        {"angle_deg": held(a, a0, a1), "offset_mm": f"{held(o, o0, o1):.3f}"} for a, o in points
    ]


def dry_run_transport() -> httpx2.MockTransport:
    """A stub model on the wire: one answer with 8 fixed poses of the declared box, then nothing.

    It opens no socket. A second request raises, because arm H sends one.
    """
    served = {"requests": 0}

    def handle(request: httpx2.Request) -> httpx2.Response:
        served["requests"] += 1
        if served["requests"] > 1:
            raise AssertionError("the stub model answers one request only")
        body = json.loads(request.content)
        text = "\n".join(
            _flatten(message.get("content"))
            for message in body.get("messages", [])
            if message.get("role") == "user"
        )
        found = _DECLARED.search(text)
        if found is None:
            raise AssertionError("the first message declares no parameter box")
        a0, a1, o0, o1 = (float(group) for group in found.groups())
        call = {
            "id": "call_1",
            "type": "function",
            "function": {
                "name": "evaluate_scenarios",
                "arguments": json.dumps({"scenarios": stub_scenarios((a0, a1), (o0, o1))}),
            },
        }
        message = {"role": "assistant", "content": None, "tool_calls": [call]}
        completion = {
            "id": "chatcmpl-dry-run",
            "object": "chat.completion",
            "created": 0,
            "model": "dry-run",
            "choices": [{"index": 0, "message": message, "finish_reason": "tool_calls"}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
        }
        return httpx2.Response(200, json=completion)

    return httpx2.MockTransport(handle)
