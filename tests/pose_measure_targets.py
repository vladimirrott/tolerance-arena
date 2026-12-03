# SPDX-License-Identifier: EUPL-1.2
"""Stand-in workers and injected steps for the assembly measurement tests.

Spawned children import this module by name. The stand-ins speak the real protocol through
``worker.serve_loop`` and load no CAD kernel, so the fast gate can run them. The ``step`` functions
are the injected faults for the real worker: ``assembly.measure`` calls one of them in the child
before each kernel query.
"""

from __future__ import annotations

import os
import time
from pathlib import Path

from tolerance_arena import worker


def _echo(request):
    """The distance is the x translation of the first part, the witnesses carry both placements."""
    first, second = request["first"], request["second"]
    return {
        "ok": True,
        "distance_mm": float(first[0]),
        "point_on_first_mm": [float(v) for v in first[3:6]],
        "point_on_second_mm": [float(v) for v in second[:3]],
        "inner_solution": False,
        "solution_count": 1,
    }


def echo(conn) -> None:
    worker.serve_loop(conn, _echo)


def crash_in_query(conn) -> None:
    def handler(_request):
        os._exit(9)  # no cleanup and no reply: what a native crash looks like from outside

    worker.serve_loop(conn, handler)


def kernel_error(conn) -> None:
    def handler(_request):
        return {"ok": False, "kind": "native", "reason_code": "kernel_not_done", "detail": "x"}

    worker.serve_loop(conn, handler)


def step_follows_the_flag_file(flag_path: str) -> None:
    """Hang or fail on demand: the file holds ``hang`` or ``raise``, and no file means no fault."""
    try:
        mode = Path(flag_path).read_text()
    except FileNotFoundError:
        return
    if mode == "hang":
        time.sleep(3600)
    if mode == "raise":
        raise RuntimeError("the injected step failed")
