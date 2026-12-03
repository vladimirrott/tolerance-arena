# SPDX-License-Identifier: EUPL-1.2
"""Record one live prose-to-fixture extraction on Groq (issue 23, Proof).

    GROQ_API_KEY=... .venv/bin/python scripts/fixture_live_run.py \
        --description runs/description.txt --out runs/fixture-live.json

The key is read from the process environment only, never printed and never written. The script
refuses to start without it, removes it from its own environment before any CAD work, and writes
an exclusive sanitized record under ``runs/``. It makes one model request and runs no clearance
verification. The owner runs this after the issue 23 session; it is not run by the test suite.

Exit status: 0 when the echo was built, 1 when the proposal, spec or measurement was refused,
2 when nothing started (missing key, unreadable description, existing or unwritable output),
3 for an unexpected failure after the start (only its class name is printed).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from tolerance_arena import prose_fixture

_KEY_VARIABLE = "GROQ_API_KEY"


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


def main(
    argv: list[str] | None = None,
    *,
    environ: dict[str, str] | None = None,
    transport: Any = None,
    builder: prose_fixture.BuildFn | None = None,
) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    parser.add_argument("--description", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=Path(f"runs/fixture-{stamp}.json"))
    args = parser.parse_args(argv)

    try:
        from tolerance_arena.agents.fixture_builder import (
            FixtureBuildError,
            run_fixture_proposal,
        )
        from tolerance_arena.agents.provider import (
            MissingCredentials,
            read_groq_settings,
            sampling_for,
        )
    except ImportError as exc:
        print(
            f"!! the agent runtime is not installed: run 'uv sync --group agents' ({exc})",
            file=sys.stderr,
        )
        return 2

    env = dict(os.environ if environ is None else environ)
    try:
        settings = read_groq_settings(env)
    except MissingCredentials as exc:
        print(f"!! {exc}", file=sys.stderr)
        return 2
    try:
        if args.description.stat().st_size > prose_fixture.MAX_DESCRIPTION_BYTES:
            raise OSError(f"{args.description} is over {prose_fixture.MAX_DESCRIPTION_BYTES} bytes")
        description = args.description.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        print(f"!! cannot read description: {type(exc).__name__}", file=sys.stderr)
        return 2
    try:
        handle = _reserve_output(args.out)
    except FileExistsError:
        print(f"!! {args.out} exists: refusing to overwrite a recording", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"!! cannot write {args.out}: {type(exc).__name__}", file=sys.stderr)
        return 2

    # The settings hold the key. Nothing the CAD build starts may inherit it.
    os.environ.pop(_KEY_VARIABLE, None)
    record: dict[str, object] = {
        "schema_version": "1.0",
        "kind": "fixture_live_run",
        "started_at": stamp,
        "provider": "groq",
        "model": settings.model_id,
        "reasoning_effort": settings.reasoning_effort,
        "sampling": sampling_for(settings),
        "description": description,
        "clearance_verification": "not_run",
    }
    try:
        run = run_fixture_proposal(description, settings=settings, transport=transport)
    except FixtureBuildError as exc:
        record.update({"status": exc.code, "detail": type(exc.__cause__).__name__})
        _write_record(handle, record)
        handle.close()
        print(f"status={exc.code} wrote={args.out}")
        return 1
    except Exception as exc:
        handle.close()
        args.out.unlink(missing_ok=True)
        print(f"!! the run failed with {type(exc).__name__}; nothing was recorded", file=sys.stderr)
        return 3

    record.update(
        {
            "stop_reason": run.stop_reason,
            "usage": run.usage,
            "budget": run.budget,
            "proposal": run.proposal.model_dump(mode="json"),
        }
    )
    built = prose_fixture.build_spec(run.proposal, description)
    if isinstance(built, prose_fixture.BuiltSpec):
        try:
            measured = prose_fixture.measure_spec(built.spec, builder=builder)
            echo = prose_fixture.build_echo(description, built.spec, built.quotes, measured)
        except prose_fixture.ProseBuildError as exc:
            echo = prose_fixture.Refusal("build_failed", (str(exc),))
            measured = None
        record["spec"] = built.spec.model_dump(mode="json")
        if measured is not None:
            record["measured"] = measured.document()
        if isinstance(echo, prose_fixture.Echo):
            record.update({"status": "completed", "echo_sha256": echo.hash})
            _write_record(handle, record)
            handle.close()
            print(f"status=completed confirmation_sha256={echo.hash} wrote={args.out}")
            return 0
        record.update(
            {
                "status": echo.code,
                "reasons": list(echo.reasons),
            }
        )
    elif isinstance(built, prose_fixture.Questions):
        record.update(
            {
                "status": "questions",
                "questions": [
                    {"field": question.field, "question": question.text}
                    for question in built.questions
                ],
            }
        )
    else:
        record.update({"status": built.code, "reasons": list(built.reasons)})
    _write_record(handle, record)
    handle.close()
    print(f"status={record['status']} wrote={args.out}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
