# SPDX-License-Identifier: EUPL-1.2
"""Record one live omission-analyst run on Groq against the real CAD worker (issue 4).

    GROQ_API_KEY=... .venv/bin/python scripts/omission_live_run.py \
        --bundle runs/search-bundle --out runs/omission-live.json

``--bundle`` is a stored ``arena search --output`` directory. Its ``specification.json`` declares
the joint limits and uncertainty bounds the omission search uses, so the run analyses the same
box the search did. The key is read from the process environment only, never printed and never
written. The script refuses to start without it, removes it from its own environment before any
CAD work, and writes an exclusive sanitized record under ``runs/``. The record holds the provider,
model, library versions, reasoning effort, admitted tools, tool-call outcomes, whether every
structured reply passed its schema, the usage the provider reported, the stop reason and the
result id of every measured proposal.

The owner runs this after the issue 4 session; it is not run by the test suite. No Groq call is
made here.

Exit status:
  0  the run completed, every tool call succeeded and the structured reply passed its schema
  1  the run ended in any other typed status, a tool call failed, or the reply was schema-invalid
  2  nothing started: missing or unusable credentials, missing runtime, an unreadable search
     bundle, or an output path that exists or cannot be written
  3  an unexpected failure after the start (only its class name is printed)
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from tolerance_arena import models as m
from tolerance_arena import omissions
from tolerance_arena import search as search_mod

_KEY_VARIABLE = "GROQ_API_KEY"
_SUBMISSION_TOOL = "OmissionSubmission"


def _reserve_output(path: Path) -> Any:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = path.open("x", encoding="utf-8")
    try:
        handle.write("{}\n")
        handle.flush()
    except BaseException:
        handle.close()
        path.unlink(missing_ok=True)
        raise
    return handle


def _write_record(handle: Any, record: dict[str, object]) -> None:
    handle.seek(0)
    handle.truncate()
    handle.write(json.dumps(record, indent=2, allow_nan=False) + "\n")
    handle.flush()


def load_search_box(bundle: Path) -> tuple[omissions.SearchBox, dict[str, str]]:
    """Read the stored search specification and return its box and identity.

    A search bundle holds ``specification.json`` when the search wrote an evidence bundle. A
    directory without one is not a stored search bundle, and the run does not start.
    """
    spec_path = bundle / "specification.json"
    if not bundle.is_dir() or not spec_path.is_file():
        raise OSError(f"{bundle} has no specification.json: not a stored search bundle")
    spec = m.load_spec(spec_path)
    space = search_mod.SearchSpace.from_spec(spec)
    box = omissions.SearchBox(
        angle_deg=(space.angle_min_deg, space.angle_max_deg),
        offset_mm=(space.offset_min_mm, space.offset_max_mm),
    )
    identity = {
        "path": str(bundle),
        "specification_sha256": hashlib.sha256(spec_path.read_bytes()).hexdigest(),
        "policy_hash": spec.policy_hash(),
    }
    return box, identity


def tool_calls(trace: Any) -> list[dict[str, object]]:
    """Pair each tool use with its result in order. The provider runs one tool at a time."""
    pending: list[str | None] = []
    calls: list[dict[str, object]] = []
    for message in trace:
        for block in message.get("content", ()):
            kind = block.get("kind")
            if kind == "tool_use":
                pending.append(block.get("name"))
            elif kind == "tool_result":
                name = pending.pop(0) if pending else None
                calls.append({"name": name, "status": block.get("status")})
    return calls


def schema_valid(calls: list[dict[str, object]]) -> bool | None:
    """Whether every structured-output reply passed its schema; None when there was none."""
    submissions = [call for call in calls if call["name"] == _SUBMISSION_TOOL]
    if not submissions:
        return None
    return all(call["status"] == "success" for call in submissions)


def measured_result_ids(record: dict[str, Any]) -> list[str]:
    """The stored result id of the baseline and of every measured proposal, sorted."""
    report = record.get("report")
    if not isinstance(report, dict):
        return []
    ids: set[str] = set()
    baseline = report.get("baseline")
    if isinstance(baseline, dict) and isinstance(baseline.get("result_id"), str):
        ids.add(baseline["result_id"])
    for entry in report.get("entries", ()):
        if not isinstance(entry, dict):
            continue
        for key in ("baseline_result_id", "augmented_result_id"):
            value = entry.get(key)
            if isinstance(value, str):
                ids.add(value)
    return sorted(ids)


def main(
    argv: list[str] | None = None,
    *,
    environ: dict[str, str] | None = None,
    transport: Any = None,
    measure: Any = None,
    worker_factory: Any = None,
) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    parser.add_argument(
        "--bundle",
        type=Path,
        required=True,
        help="stored arena search output directory holding specification.json",
    )
    parser.add_argument("--out", type=Path, default=Path(f"runs/omission-{stamp}.json"))
    args = parser.parse_args(argv)

    try:
        from tolerance_arena.agents.omission import analyse_omissions_with_groq
        from tolerance_arena.agents.provider import (
            InvalidCredentials,
            MissingCredentials,
            read_groq_settings,
        )
        from tolerance_arena.agents.record import scrub
    except ImportError as exc:
        print(
            f"!! the agent runtime is not installed: run 'uv sync --group agents' ({exc})",
            file=sys.stderr,
        )
        return 2

    env = dict(os.environ if environ is None else environ)
    try:
        settings = read_groq_settings(env)
    except (MissingCredentials, InvalidCredentials) as exc:
        print(f"!! {exc}", file=sys.stderr)
        return 2
    try:
        box, bundle_identity = load_search_box(args.bundle)
    except (OSError, ValueError) as exc:
        print(f"!! cannot read search bundle: {exc}", file=sys.stderr)
        return 2
    try:
        handle = _reserve_output(args.out)
    except FileExistsError:
        print(f"!! {args.out} exists: refusing to overwrite a recording", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"!! cannot write {args.out}: {type(exc).__name__}", file=sys.stderr)
        return 2

    # The settings hold the key. Nothing the CAD worker starts may inherit it.
    os.environ.pop(_KEY_VARIABLE, None)
    started = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        if measure is not None:
            run = asyncio.run(
                analyse_omissions_with_groq(env=env, measure=measure, box=box, transport=transport)
            )
        else:
            from tolerance_arena.worker import CadWorker

            with (worker_factory or CadWorker)() as worker:
                run = asyncio.run(
                    analyse_omissions_with_groq(
                        env=env, measure=worker.measure, box=box, transport=transport
                    )
                )
    except Exception as exc:
        handle.close()
        args.out.unlink(missing_ok=True)
        print(
            f"!! the run failed with {type(exc).__name__}; nothing was recorded",
            file=sys.stderr,
        )
        return 3

    calls = tool_calls(run.record.get("trace", ()))
    valid = schema_valid(calls)
    calls_ok = all(call["status"] == "success" for call in calls)
    record = dict(run.record)
    record.update(
        {
            "live_run": "omission_live_run",
            "started_at": started,
            "model": settings.model_id,
            "search_bundle": bundle_identity,
            "tool_calls": calls,
            "tool_calls_ok": calls_ok,
            "schema_valid": valid,
            "measured_result_ids": measured_result_ids(record),
        }
    )
    record = scrub(record, [settings.api_key])
    _write_record(handle, record)
    handle.close()

    completed = run.status == "completed" and calls_ok and valid is True
    print(
        f"status={run.status} stop_reason={run.record.get('stop_reason')} "
        f"tool_calls_ok={calls_ok} schema_valid={valid} "
        f"measured_results={len(record['measured_result_ids'])} wrote={args.out}"
    )
    return 0 if completed else 1


if __name__ == "__main__":
    raise SystemExit(main())
