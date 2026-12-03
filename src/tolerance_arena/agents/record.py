# SPDX-License-Identifier: EUPL-1.2
"""The live-run record: what one recorded analyst run did, with its numerical baseline.

A record is plain JSON. It names the provider, model, library versions, admitted tools, measured
result ids, usage and stop reason, and it carries a sanitised trace. Every credential is scrubbed.
The comparison with the baseline states counts and gaps and claims nothing about speed or
success rates: one run on one fixture supports neither. Needs the optional agent runtime.
"""

from __future__ import annotations

import math
import platform
import time
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

import httpx2

from tolerance_arena import verify as v
from tolerance_arena.agents.analyst import AnalysisRun, analyse_with_groq, terminal_analysis
from tolerance_arena.agents.budget import Budget
from tolerance_arena.agents.gateway import Gateway, ParameterBox, ablation_switches
from tolerance_arena.agents.provider import (
    GROQ_BASE_URL,
    GroqSettings,
    MissingCredentials,
    read_groq_settings,
    sampling_for,
)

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
        versions[name] = v.distribution_version(name)
    return versions


def baseline_grid(box: ParameterBox) -> tuple[tuple[float, ...], tuple[float, ...]]:
    """Seven evenly spaced angles by the minimum, middle and maximum offset of ``box``."""
    low, high = box.angle_deg
    angles = tuple(low + (high - low) * i / 6 for i in range(7))
    low_mm, high_mm = box.offset_mm
    return angles, (low_mm, low_mm + (high_mm - low_mm) / 2, high_mm)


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


def _scrubbed_mapping(value: Mapping[Any, Any], live: Sequence[str]) -> dict[Any, Any]:
    clean: dict[Any, Any] = {}
    for key, item in value.items():
        name = scrub(key, live)
        suffix = 1
        while name in clean:  # two keys that scrub to one name keep both values
            suffix += 1
            name = f"{scrub(key, live)}#{suffix}"
        clean[name] = scrub(item, live)
    return clean


def scrub(value: Any, secrets: Sequence[str]) -> Any:
    """Make ``value`` safe to write as JSON: no secret, no mapping proxy, no NaN.

    Every non-empty secret is replaced in any string, key or value, at any depth. A non-finite
    float becomes its ``repr`` string, because ``json.dumps(allow_nan=False)`` would refuse the
    whole record and a paid recording would be lost.
    """
    live = [s for s in secrets if s]
    if isinstance(value, str):
        for secret in live:
            value = value.replace(secret, REDACTED)
        return value
    if isinstance(value, float) and not math.isfinite(value):
        return repr(value)
    if isinstance(value, Mapping):
        return _scrubbed_mapping(value, live)
    if isinstance(value, (list, tuple)):
        return [scrub(item, live) for item in value]
    return value


def _comparison(
    run: AnalysisRun, measured: Sequence[Mapping[str, Any]], baseline: Mapping[str, Any]
) -> dict[str, Any]:
    gaps = [m["gap_mm"] for m in measured if m["gap_mm"] is not None]
    # A baseline that failed to run has only an "error" key: the comparison then says it is missing.
    ran = "error" not in baseline
    return {
        "agent_evaluations_requested": run.counters["requested_evaluations"],
        "agent_native_cad_calls": run.counters["native_cad_calls"],
        "agent_smallest_gap_mm": min(gaps) if gaps else None,
        "agent_found_violation": run.outcome == "failure_found",
        "baseline_evaluations": baseline["evaluations"] if ran else None,
        "baseline_smallest_gap_mm": baseline["smallest_gap_mm"] if ran else None,
        "baseline_found_violation": baseline["conclusion"] == "failure_found" if ran else None,
        "baseline_error": None if ran else baseline["error"],
        "note": COMPARISON_NOTE,
    }


def outcome_scope(measured: Sequence[Mapping[str, Any]]) -> str:
    """What the outcome rests on: the poses measured in this run and nothing else."""
    completed = sum(1 for m in measured if m["gap_mm"] is not None)
    return (
        f"Sampled: {len(measured)} poses measured in this run ({completed} completed). "
        "Nothing else was checked."
    )


def run_record(
    run: AnalysisRun,
    *,
    settings: GroqSettings | None,
    measured: Sequence[Mapping[str, Any]],
    baseline: Mapping[str, Any],
    box: ParameterBox | None = None,
    ablation: str = "none",
    started_at: str,
    elapsed_s: float,
    secrets: Sequence[str] = (),
) -> dict[str, Any]:
    terminal = terminal_analysis(run, measured, box or ParameterBox())
    record: dict[str, Any] = {
        "label": LABEL,
        "driver": "groq",
        "provider": "groq",
        "base_url": GROQ_BASE_URL,
        "model_id": settings.model_id if settings else None,
        "reasoning_effort": settings.reasoning_effort if settings else None,
        "started_at": started_at,
        "elapsed_s": round(elapsed_s, 3),
        "versions": library_versions(),
        "admitted_tools": list(run.admitted_tools),
        "status": run.status,
        "stop_reason": run.stop_reason,
        "error_code": run.error_code,
        "detail": run.detail,
        "rate_limit": run.rate_limit,
        "outcome": run.outcome,
        "outcome_scope": outcome_scope(measured),
        "analysis": run.analysis.model_dump() if run.analysis else None,
        "analysis_source": terminal.analysis_source,
        "harness_summary": (
            terminal.harness_summary.model_dump(mode="json")
            if terminal.harness_summary is not None
            else None
        ),
        "measured": [dict(m) for m in measured],
        "sampling": sampling_for(settings),
        "usage": run.usage,  # read-only mappings in the run: scrub below turns them into dicts
        "usage_known": run.usage is not None,
        "budget": run.budget,
        "counters": run.counters,
        "parameter_box": (box or ParameterBox()).as_json(),
        "ablation": ablation,
        "baseline": dict(baseline),
        "comparison": _comparison(run, measured, baseline),
        "trace": list(run.trace),
    }
    cleaned: dict[str, Any] = scrub(record, secrets)
    return cleaned


async def execute(
    *,
    env: Mapping[str, str],
    measure: v.MeasureFn,
    transport: httpx2.AsyncBaseTransport | None = None,
    box: ParameterBox | None = None,
    ablation: str = "none",
) -> dict[str, Any]:
    """One recorded run: the analyst on Groq, then the baseline, then the record.

    ``ablation`` names what rung v6 withholds from the tool results (``none``, ``omit_coverage`` or
    ``withhold_results``). An unknown name raises ValueError before anything is measured or sent.
    """
    switches = ablation_switches(ablation)
    box = box or ParameterBox()
    started_at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    clock = time.monotonic()
    budget = Budget()
    gateway = Gateway(budget=budget, measure=measure, box=box, **switches)
    run = await analyse_with_groq(env=env, gateway=gateway, budget=budget, transport=transport)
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
    return run_record(
        run,
        settings=settings,
        measured=gateway.measured(),
        baseline=baseline,
        box=box,
        ablation=ablation,
        started_at=started_at,
        elapsed_s=time.monotonic() - clock,
        secrets=secrets,
    )
