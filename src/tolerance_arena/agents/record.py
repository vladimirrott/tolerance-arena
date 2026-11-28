# SPDX-License-Identifier: EUPL-1.2
"""The live-run record: what one recorded analyst run did, with its numerical baseline.

A record is plain JSON. It names the provider, model, library versions, admitted tools, measured
result ids, usage and stop reason, and it carries a sanitised trace. Every credential is scrubbed.
The comparison with the baseline states counts and gaps and claims nothing about speed or
success rates: one run on one fixture supports neither. Needs the optional agent runtime.
"""

from __future__ import annotations

import platform
import time
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from importlib import metadata
from typing import Any

import httpx2

from tolerance_arena import verify as v
from tolerance_arena.agents.analyst import AnalysisRun, analyse_with_groq
from tolerance_arena.agents.budget import Budget
from tolerance_arena.agents.gateway import Gateway
from tolerance_arena.agents.provider import GROQ_BASE_URL, MissingCredentials, read_groq_settings

BASELINE_ANGLES_DEG = (0, 15, 30, 45, 60, 75, 90)
BASELINE_OFFSETS_MM = (-1.2, 0.0, 1.2)
REDACTED = "[redacted]"
LABEL = (
    "RECORDED LIVE RUN: measured on the date below with the provider and model named here. "
    "It is a recording, not a replay."
)
COMPARISON_NOTE = (
    "One run on one fixture. This makes no claim that the model finds failures faster or more "
    "often than numerical search, and it measures no rate."
)
_DISTRIBUTIONS = (
    "strands-agents",
    "strands-harness",
    "openai",
    "httpx2",
    "pydantic",
    "build123d",
    "cadquery-ocp-novtk",
    "tolerance-arena",
)


def library_versions() -> dict[str, str]:
    versions = {"python": platform.python_version()}
    for name in _DISTRIBUTIONS:
        try:
            versions[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            versions[name] = "not installed"
    return versions


def numerical_baseline(
    measure: v.MeasureFn,
    angles_deg: Sequence[float] = BASELINE_ANGLES_DEG,
    offsets_mm: Sequence[float] = BASELINE_OFFSETS_MM,
) -> dict[str, Any]:
    """The declared baseline: a fixed grid sweep through the same verifier."""
    sweep = v.sweep(angles_deg, offsets_mm, measure)
    return {
        "method": "grid sweep",
        "angles_deg": list(sweep.angles_deg),
        "offsets_mm": list(sweep.offsets_mm),
        "evaluations": sweep.points_evaluated,
        "smallest_gap_mm": sweep.minimum_measured_distance_mm,
        "conclusion": sweep.campaign_conclusion,
        "violated": sweep.violated,
    }


def scrub(value: Any, secrets: Sequence[str]) -> Any:
    """Replace every non-empty secret in any string, key or value, at any depth."""
    live = [s for s in secrets if s]
    if isinstance(value, str):
        for secret in live:
            value = value.replace(secret, REDACTED)
        return value
    if isinstance(value, Mapping):
        return {scrub(k, live): scrub(item, live) for k, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [scrub(item, live) for item in value]
    return value


def _comparison(
    run: AnalysisRun, measured: Sequence[Mapping[str, Any]], baseline: Mapping[str, Any]
):
    gaps = [m["gap_mm"] for m in measured if m["gap_mm"] is not None]
    return {
        "agent_evaluations_requested": run.counters["requested_evaluations"],
        "agent_native_cad_calls": run.counters["native_cad_calls"],
        "agent_smallest_gap_mm": min(gaps) if gaps else None,
        "agent_found_violation": run.outcome == "failure_found",
        "baseline_evaluations": baseline["evaluations"],
        "baseline_smallest_gap_mm": baseline["smallest_gap_mm"],
        "baseline_found_violation": baseline["conclusion"] == "failure_found",
        "note": COMPARISON_NOTE,
    }


def run_record(
    run: AnalysisRun,
    *,
    model_id: str | None,
    measured: Sequence[Mapping[str, Any]],
    baseline: Mapping[str, Any],
    started_at: str,
    elapsed_s: float,
    secrets: Sequence[str] = (),
) -> dict[str, Any]:
    record = {
        "label": LABEL,
        "provider": "groq",
        "base_url": GROQ_BASE_URL,
        "model_id": model_id,
        "started_at": started_at,
        "elapsed_s": round(elapsed_s, 3),
        "versions": library_versions(),
        "admitted_tools": list(run.admitted_tools),
        "status": run.status,
        "stop_reason": run.stop_reason,
        "error_code": run.error_code,
        "outcome": run.outcome,
        "analysis": run.analysis.model_dump() if run.analysis else None,
        "measured": [dict(m) for m in measured],
        "usage": dict(run.usage) if run.usage else None,
        "usage_known": bool(run.usage),
        "budget": run.budget,
        "counters": run.counters,
        "baseline": dict(baseline),
        "comparison": _comparison(run, measured, baseline),
        "trace": list(run.trace),
    }
    return scrub(record, secrets)


async def execute(
    *,
    env: Mapping[str, str],
    measure: v.MeasureFn,
    transport: httpx2.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    """One recorded run: the analyst on Groq, then the baseline, then the record."""
    started_at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    clock = time.monotonic()
    budget = Budget()
    gateway = Gateway(budget=budget, measure=measure)
    run = await analyse_with_groq(env=env, gateway=gateway, budget=budget, transport=transport)
    try:
        settings = read_groq_settings(env)
        model_id: str | None = settings.model_id
        secrets = [settings.api_key]
    except MissingCredentials:
        model_id, secrets = None, []
    return run_record(
        run,
        model_id=model_id,
        measured=gateway.measured(),
        baseline=numerical_baseline(measure),
        started_at=started_at,
        elapsed_s=time.monotonic() - clock,
        secrets=secrets,
    )
