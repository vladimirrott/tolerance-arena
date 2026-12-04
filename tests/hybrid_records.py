# SPDX-License-Identifier: EUPL-1.2
"""Records of arm H as the stored files of rung v7 look, built without a kernel or a model.

The tests of the v7 harness (the pure module, the runner and the report) share these builders. A
record has the schema of ``record.run_record`` plus the keys ``hybrid`` and ``dry_run``. The config
hash is the registered one, written out on purpose: ``tests/test_hybrid_registration.py`` compares
it with the hash the code computes.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

CONFIG_SHA256 = "e958e1fda0a5dabfeb91b66b800c5837b47f174618d499fda819a9514a93cc10"
STARTED = "2026-12-04T12:00:00Z"

EVALUATION = (
    '{"results":[{"index":0,"status":"evaluated","result_id":"res-0000000000000001",'
    '"angle_deg":1.0,"offset_mm":0.0,"verdict":"satisfied","reason_codes":[],"gap_mm":2.0,'
    '"minimum_clearance_mm":1.5,"native_error":null,"cache_hit":false}],'
    '"coverage":{"distinct_poses":1},"budget":{}}'
)


def trace(text: str = EVALUATION) -> list[dict[str, Any]]:
    """What the model read: the first message, its one call and the result of that call."""
    return [
        {"role": "user", "content": [{"kind": "text", "text": "first message"}]},
        {"role": "assistant", "content": [{"kind": "tool_use", "name": "evaluate_scenarios"}]},
        {"role": "user", "content": [{"kind": "tool_result", "status": "success", "text": text}]},
    ]


def h_record(
    *,
    model: Sequence[str] = ("satisfied",) * 8,
    optimiser: Sequence[str] = ("satisfied",) * 16,
    status: str = "hybrid_completed",
    error_code: str | None = None,
    requests: int = 1,
    usage: tuple[int, int] | None = (1000, 100),
    dry_run: bool = False,
    box: tuple[float, float, float, float] = (1.0, 49.1, -1.16, 0.52),
    optimiser_status: str = "ran",
    started_at: str = STARTED,
    with_trace: bool = True,
) -> dict[str, Any]:
    """One stored record of arm H. ``model`` and ``optimiser`` list the verdict of each pose."""
    poses: list[dict[str, Any]] = []
    for phase, verdicts in (("model", model), ("optimiser", optimiser)):
        for verdict in verdicts:
            seq = len(poses) + 1
            poses.append(
                {
                    "seq": seq,
                    "phase": phase,
                    "move": None if phase == "model" else "reflect",
                    "result_id": f"res-{seq:016x}",
                    "angle_deg": 1.0 + seq / 10,
                    "offset_mm": 0.0,
                    "verdict": verdict,
                    "gap_mm": 1.0 if verdict == "violated" else 2.0,
                    "cache_hit": False,
                }
            )
    measured = [
        {key: pose[key] for key in ("result_id", "angle_deg", "offset_mm", "verdict", "gap_mm")}
        for pose in poses
    ]
    a0, a1, o0, o1 = box
    return {
        "status": status,
        "stop_reason": "limit_turns" if status == "hybrid_completed" else None,
        "error_code": error_code,
        "started_at": started_at,
        "outcome": "failure_found" if "violated" in [*model, *optimiser] else "no_failure_found",
        "budget": {
            "evaluation_credits": {"used": len(poses), "limit": 500},
            "model_requests": {"used": requests, "limit": 4},
            "tool_dispatches": {"used": 1 if model else 0, "limit": 8},
            "agent_invocations": {"used": 1, "limit": 1},
        },
        "measured": measured,
        "usage": (
            None
            if usage is None
            else {"inputTokens": usage[0], "outputTokens": usage[1], "totalTokens": sum(usage)}
        ),
        "analysis": {
            "summary": "Measured poses.",
            "evidence_ids": [],
            "suggested_next_action": "stop",
        },
        "analysis_source": "harness",
        "parameter_box": {"angle_deg": [a0, a1], "offset_mm": [o0, o1]},
        "ablation": "none",
        "trace": trace() if with_trace else [],
        "hybrid": {
            "arm": "H",
            "design": "one_model_call_then_nelder_mead",
            "config_sha256": CONFIG_SHA256,
            "model_phase": {
                "status": "budget_exhausted" if status == "hybrid_completed" else status,
                "error_code": "limit_turns" if status == "hybrid_completed" else error_code,
                "credits": len(model),
                "poses": len(model),
            },
            "optimiser": {
                "status": optimiser_status,
                "budget": 24 - len(model),
                "start": None,
                "stop_reason": "budget",
                "poses_measured": len(optimiser),
            },
            "poses": poses,
        },
        "dry_run": dry_run,
    }


def failed_record(status: str = "provider_error", requests: int = 1) -> dict[str, Any]:
    """A record of a run whose model phase failed: no pose, one request."""
    record = h_record(
        model=(),
        optimiser=(),
        status=status,
        error_code=status,
        requests=requests,
        usage=None,
        optimiser_status="no_start_pose",
        with_trace=False,
    )
    record["outcome"] = None
    return record


def runner_error_record() -> dict[str, Any]:
    """What the runner writes when a child left no record."""
    return {
        "label": "RUNNER ERROR: the child process wrote no usable record",
        "status": "runner_error",
        "error_code": "child_exit_1",
        "detail": "no usable record: ",
        "started_at": STARTED,
        "outcome": None,
        "measured": [],
        "usage": None,
        "budget": None,
        "analysis": None,
        "analysis_source": None,
        "parameter_box": None,
    }
