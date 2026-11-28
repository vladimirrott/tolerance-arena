# SPDX-License-Identifier: EUPL-1.2
"""Record one live failure-analyst run on Groq against the real CAD worker (issue 4, Proof).

    GROQ_API_KEY=... TOLERANCE_ARENA_MODEL_ID=... \
        .venv/bin/python scripts/analyst_live_run.py --out runs/analyst-live.json

Needs the agents dependency group (`uv sync --group agents`). The key is read from the process
environment only, never printed, never written. Groq answers some VPN exit addresses with HTTP
403 that looks like a bad key: disconnect the VPN for the run if that happens.

The run spends real provider quota: one agent invocation, at most four model requests. The file it
writes is a recording, labelled as one, with the library versions, admitted tools, measured result
ids, usage, stop reason, a comparison with the declared grid baseline and a sanitised trace.
Exit status: 0 when the run completed, 1 when it ended in any other status, 2 when it could not
start (missing credentials or runtime).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    parser.add_argument("--out", type=Path, default=Path(f"runs/analyst-{stamp}.json"))
    args = parser.parse_args(argv)

    try:
        from tolerance_arena.agents.provider import MissingCredentials, read_groq_settings
        from tolerance_arena.agents.record import execute
        from tolerance_arena.worker import CadWorker
    except ImportError as exc:
        print(f"!! the agent runtime is not installed: run 'uv sync --group agents' ({exc})")
        return 2
    try:
        read_groq_settings(os.environ)
    except MissingCredentials as exc:
        print(f"!! {exc}")
        return 2

    if args.out.exists():
        print(f"!! {args.out} exists: refusing to overwrite a recording")
        return 2
    with CadWorker() as worker:
        record = asyncio.run(execute(env=os.environ, measure=worker.measure))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(record, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    comparison = record["comparison"]
    print(
        f"status={record['status']} stop_reason={record['stop_reason']} "
        f"outcome={record['outcome']} "
        f"model_requests={record['budget']['model_requests']['used']} "
        f"agent_evaluations={comparison['agent_evaluations_requested']} "
        f"baseline_evaluations={comparison['baseline_evaluations']} wrote={args.out}"
    )
    return 0 if record["status"] == "completed" else 1


if __name__ == "__main__":
    sys.exit(main())
