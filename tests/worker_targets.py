# SPDX-License-Identifier: EUPL-1.2
"""Worker entry points for the supervisor tests. Spawned children import this module by name.

Each target speaks the real protocol through ``worker.serve_loop`` (or the raw loop below) and
misbehaves in exactly one way. No CAD kernel is involved: the supervisor is tested on its own.
"""

from __future__ import annotations

import os
import signal
import time

from tolerance_arena import worker

MARKER = "fresh"  # a test sets it to "parent" in the parent only; a spawned child never sees that


def _gap(_request) -> dict:
    return {
        "ok": True,
        "distance_mm": 2.0,
        "point_on_first_mm": [0.0, 0.0, 0.0],
        "point_on_second_mm": [2.0, 0.0, 0.0],
        "inner_solution": False,
        "solution_count": 1,
    }


def good(conn) -> None:
    worker.serve_loop(conn, _gap)


def reports_marker(conn) -> None:
    def handler(_request):
        return {"ok": False, "kind": "native", "reason_code": f"marker_{MARKER}", "detail": ""}

    worker.serve_loop(conn, handler)


def native_error(conn) -> None:
    def handler(_request):
        return {
            "ok": False,
            "kind": "native",
            "reason_code": "kernel_not_done",
            "detail": "IsDone() is false",
        }

    worker.serve_loop(conn, handler)


def fixture_error(conn) -> None:
    def handler(_request):
        return {"ok": False, "kind": "fixture", "detail": "pin does not match the fixture"}

    worker.serve_loop(conn, handler)


def echo_slow(conn) -> None:
    """Answer with the requested angle as the distance, after a pause that invites interleaving."""

    def handler(request):
        time.sleep(0.05)
        return {**_gap(request), "distance_mm": float(request["angle_deg"])}

    worker.serve_loop(conn, handler)


def crash_on_second(conn) -> None:
    count = 0

    def handler(request):
        nonlocal count
        count += 1
        if count == 2:
            os._exit(7)  # no cleanup, no reply: what a native crash looks like from outside
        return _gap(request)

    worker.serve_loop(conn, handler)


def hang_on_second(conn) -> None:
    count = 0

    def handler(request):
        nonlocal count
        count += 1
        if count == 2:
            time.sleep(3600)
        return _gap(request)

    worker.serve_loop(conn, handler)


def hang_ignoring_sigterm(conn) -> None:
    signal.signal(signal.SIGTERM, signal.SIG_IGN)  # only SIGKILL can stop this one
    # A supervisor that never sends SIGKILL (a mutant) would leave this child alive and make the
    # interpreter wait for it at exit. SIGALRM's default action ends the child on its own.
    signal.alarm(30)

    def handler(_request):
        time.sleep(3600)

    worker.serve_loop(conn, handler)


def _raw_loop(conn, make_bytes) -> None:
    """The ready handshake, then arbitrary bytes for every request."""
    conn.send_bytes(worker.ready_message())
    while True:
        try:
            raw = conn.recv_bytes()
        except (EOFError, OSError):
            return
        request = worker.decode_message(raw, max_bytes=4096)
        if request.get("type") == "shutdown":
            return
        conn.send_bytes(make_bytes(request))


def garbage_reply(conn) -> None:
    _raw_loop(conn, lambda _request: b"this is not json")


def wrong_id(conn) -> None:
    def make(request):
        return worker.encode_message({**_gap(request), "id": request["id"] + 100})

    _raw_loop(conn, make)


def oversized(conn) -> None:
    _raw_loop(conn, lambda _request: b'{"pad": "' + b"x" * 200_000 + b'"}')


def not_ready_first(conn) -> None:
    conn.send_bytes(worker.encode_message({"type": "hello"}))
    time.sleep(3600)


def raises_in_handler(conn) -> None:
    def handler(_request):
        raise RuntimeError("handler blew up")

    worker.serve_loop(conn, handler)


def nan_reply(conn) -> None:
    def handler(request):
        return {**_gap(request), "distance_mm": float("nan")}

    worker.serve_loop(conn, handler)


def never_ready(conn) -> None:
    time.sleep(3600)


def exit_before_ready(conn) -> None:
    os._exit(3)
