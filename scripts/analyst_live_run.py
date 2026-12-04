# SPDX-License-Identifier: EUPL-1.2
"""Record one live failure-analyst run on Groq against the real CAD worker (issue 4, Proof).

    GROQ_API_KEY=... .venv/bin/python scripts/analyst_live_run.py --out runs/analyst-live.json

The only model is qwen/qwen3.8-27b, a Groq preview model, and it is the default.
TOLERANCE_ARENA_REASONING_EFFORT may be none, default, low, medium or high (default low, an
untested starting choice). Any other value of either variable stops the script before it spends
anything.

Needs the agents dependency group (`uv sync --group agents`). The key is read from the process
environment only, never printed, never written. The script removes it from its own environment
before the CAD worker starts, so the worker process never inherits it. Groq answers some VPN exit
addresses with HTTP 403 that looks like a bad key: disconnect the VPN for the run if that happens.

--ablation none|omit_coverage|withhold_results (default none) is the switch of rung v6. With
omit_coverage the evaluate_scenarios results carry no coverage block. With withhold_results they
carry the result id and the status only, and say that the experiment withholds the rest. The poses
are still measured and stored, and the record names the ablation. Any other value stops the script
before it spends anything.

--hybrid is the switch of rung v7 (arm H). The model makes one request that carries one call of up
to 8 poses, the agent loop ends there, and a bounded Nelder-Mead search measures the remaining
poses of a 24-pose budget through the same gateway and worker. The record keeps the schema of every
other run and adds the keys ``hybrid`` and ``dry_run``. It runs with the ablation ``none`` only.
--stub-model (with --hybrid) replaces the model by a deterministic stub on an in-process wire that
returns 8 fixed poses of the declared box: it needs no key, opens no socket and marks the record
``dry_run``. A dry run is evidence that the pipeline works and nothing else.

--angle-range LOW HIGH and --offset-range LOW HIGH declare a narrower box the analyst may search.
The box must lie inside the fixture bounds; the gateway refuses scenarios outside it, and the
baseline grid in the record is seven angles by three offsets of that box. A box that is empty,
non-finite or outside the bounds stops the script before anything starts (exit 2).

The run spends real provider quota: one agent invocation, at most four model requests. The file it
writes is a recording, labelled as one, with the library versions, admitted tools, measured result
ids, usage, stop reason, a comparison with the declared grid baseline and a sanitised trace. The
last line printed states the sampled scope of the outcome.

The output file is created exclusively, and its folder is created and written to, before the paid
call: a path that cannot be written stops the script with nothing spent.

Exit status:
  0  the run completed and the agent requested at least one evaluation
  1  the run ended in any other typed status, or completed without requesting an evaluation
  2  nothing was started: missing or unusable credentials, missing runtime, an unusable box, or
     an output path that exists or cannot be written
  3  an unexpected exception after the start (only its class name is printed)
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_KEY_VARIABLE = "GROQ_API_KEY"


def _reserve_output(path: Path) -> Any:
    """Create ``path`` exclusively and prove it is writable. Raises OSError when it is not."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = path.open("x", encoding="utf-8")  # fails if the file exists: no check-then-write race
    try:
        handle.write("{}\n")
        handle.flush()
    except BaseException:
        handle.close()
        path.unlink(missing_ok=True)
        raise
    return handle


def _write_record(handle: Any, record: Mapping[str, Any]) -> None:
    text = json.dumps(record, indent=2, allow_nan=False) + "\n"
    handle.seek(0)
    handle.truncate()
    handle.write(text)
    handle.flush()


def main(
    argv: list[str] | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    worker_factory: Any = None,
    transport: Any = None,
) -> int:
    """Run once. ``environ``, ``worker_factory`` and ``transport`` exist for tests."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    parser.add_argument("--out", type=Path, default=Path(f"runs/analyst-{stamp}.json"))
    parser.add_argument(
        "--angle-range",
        nargs=2,
        type=float,
        metavar=("LOW", "HIGH"),
        help="angle range in degrees the analyst may search (default: the fixture bounds)",
    )
    parser.add_argument(
        "--offset-range",
        nargs=2,
        type=float,
        metavar=("LOW", "HIGH"),
        help="offset range in millimetres the analyst may search (default: the fixture bounds)",
    )
    parser.add_argument(
        "--ablation",
        choices=("none", "omit_coverage", "withhold_results"),
        default="none",
        help="what the tool results withhold from the analyst (rung v6; default none)",
    )
    parser.add_argument(
        "--hybrid",
        action="store_true",
        help="rung v7: one model call, then a Nelder-Mead search on the remaining poses",
    )
    parser.add_argument(
        "--stub-model",
        action="store_true",
        help="with --hybrid: a deterministic stub model, no key and no network (a dry run)",
    )
    args = parser.parse_args(argv)
    if args.stub_model and not args.hybrid:
        parser.error("--stub-model needs --hybrid")
    if args.hybrid and args.ablation != "none":
        parser.error("--hybrid runs with the ablation none")

    try:
        from tolerance_arena.agents.gateway import InvalidBox, ParameterBox
        from tolerance_arena.agents.provider import MissingCredentials, read_groq_settings
        from tolerance_arena.agents.record import execute
        from tolerance_arena.worker import CadWorker

        if args.hybrid:
            from tolerance_arena.agents.hybrid import (
                DRY_RUN_ENV,
                dry_run_transport,
                execute_hybrid,
            )
    except ImportError as exc:
        print(f"!! the agent runtime is not installed: run 'uv sync --group agents' ({exc})")
        return 2
    try:
        box = ParameterBox(
            **{
                name: tuple(value)
                for name, value in (
                    ("angle_deg", args.angle_range),
                    ("offset_mm", args.offset_range),
                )
                if value is not None
            }
        )
    except InvalidBox as exc:
        print(f"!! unusable box: {exc}")
        return 2
    env = dict(os.environ if environ is None else environ)
    if args.stub_model:
        effort = env.get("TOLERANCE_ARENA_REASONING_EFFORT")
        env = {**DRY_RUN_ENV, **({"TOLERANCE_ARENA_REASONING_EFFORT": effort} if effort else {})}
        transport = dry_run_transport()
    try:
        read_groq_settings(env)
    except MissingCredentials as exc:
        print(f"!! {exc}")
        return 2

    try:
        handle = _reserve_output(args.out)
    except FileExistsError:
        print(f"!! {args.out} exists: refusing to overwrite a recording")
        return 2
    except OSError as exc:
        print(f"!! cannot write {args.out}: {type(exc).__name__}")
        return 2

    # The settings were read from the copy above. Nothing the worker starts may inherit the key.
    os.environ.pop(_KEY_VARIABLE, None)
    try:
        with (worker_factory or CadWorker)() as worker:
            if args.hybrid:
                record = asyncio.run(
                    execute_hybrid(
                        env=env,
                        measure=worker.measure,
                        transport=transport,
                        box=box,
                        dry_run=args.stub_model,
                    )
                )
            else:
                record = asyncio.run(
                    execute(
                        env=env,
                        measure=worker.measure,
                        transport=transport,
                        box=box,
                        ablation=args.ablation,
                    )
                )
        _write_record(handle, record)
    except Exception as exc:
        handle.close()
        args.out.unlink(missing_ok=True)
        print(f"!! the run failed with {type(exc).__name__}; nothing was recorded")
        return 3
    handle.close()

    comparison = record["comparison"]
    print(
        f"status={record['status']} stop_reason={record['stop_reason']} "
        f"outcome={record['outcome']} "
        f"model_requests={record['budget']['model_requests']['used']} "
        f"agent_evaluations={comparison['agent_evaluations_requested']} "
        f"baseline_evaluations={comparison['baseline_evaluations']} wrote={args.out}"
    )
    evaluations = comparison["agent_evaluations_requested"]
    if args.hybrid:
        poses = len(record["hybrid"]["poses"])
        if record["status"] == "hybrid_completed" and poses < 1:
            print("!! the model's call measured no pose: the search did not start")
        print(record["outcome_scope"])
        return 0 if record["status"] == "hybrid_completed" and poses >= 1 else 1
    if record["status"] == "completed" and evaluations < 1:
        print("!! the run completed but requested no evaluation: it measured nothing")
    print(record["outcome_scope"])
    return 0 if record["status"] == "completed" and evaluations >= 1 else 1


if __name__ == "__main__":
    sys.exit(main())
