#!/usr/bin/env python3
# SPDX-License-Identifier: EUPL-1.2
"""Measure 200 live-scrub updates over real loopback HTTP (issue 26).

The browser keeps at most one evaluate query in flight and coalesces a drag to the latest pose.
This script measures the same one-at-a-time path: a warm-up request starts the CAD worker, then
at least 200 sequential ``POST /api/v1/evaluate`` updates alternate the nominal pose (45 deg, 0 mm)
and the near-failure pose (45 deg, -1.2 mm). The report uses nearest-rank percentiles.

    .venv/bin/python scripts/scrub_latency.py --requests 200 --output runs/scrub-latency.json
"""

import argparse
import http.client
import json
import math
import threading
import time
from collections.abc import Callable, Sequence
from pathlib import Path

from tolerance_arena import api
from tolerance_arena.worker import CadWorker

POSES = ((45.0, 0.0), (45.0, -1.2))


def percentile(sorted_values: Sequence[float], fraction: float) -> float:
    """Nearest rank: the value at ceil(fraction * n) in the sorted sample."""
    if not sorted_values:
        raise ValueError("no latency sample")
    rank = max(1, math.ceil(fraction * len(sorted_values)))
    return sorted_values[rank - 1]


class OneInFlight:
    """The browser rule, in one place: a second query cannot start while one runs."""

    def __init__(self) -> None:
        self.active = False

    def run(self, operation: Callable[[], float]) -> float:
        if self.active:
            raise RuntimeError("one evaluate query is already in flight")
        self.active = True
        try:
            return operation()
        finally:
            self.active = False


def run_updates(
    request: Callable[[float, float], float],
    poses: Sequence[tuple[float, float]],
    count: int,
) -> list[float]:
    """Run ``count`` updates, one at a time, and return their durations in milliseconds."""
    if count < 200:
        raise ValueError("scrub latency needs at least 200 updates")
    if not poses:
        raise ValueError("no scrub poses")
    guard = OneInFlight()
    samples: list[float] = []
    for index in range(count):
        angle, offset = poses[index % len(poses)]
        samples.append(guard.run(lambda angle=angle, offset=offset: request(angle, offset)))
    return samples


def parse_result(payload: bytes, angle: float, offset: float) -> None:
    """The response must be the engine result for the requested pose with a measured gap."""
    document = json.loads(payload)
    result = document["result"]
    scenario = result["scenario"]
    if scenario["angle_deg"] != angle or scenario["offset_mm"] != offset:
        raise RuntimeError("the result is for another pose")
    if result["query"]["minimum_distance_mm"] is None:
        raise RuntimeError("the engine returned no measured distance")


def _request(connection: http.client.HTTPConnection, angle: float, offset: float) -> float:
    body = json.dumps({"angle_deg": angle, "offset_mm": offset})
    started = time.perf_counter()
    connection.request(
        "POST",
        "/api/v1/evaluate",
        body=body,
        headers={"Content-Type": "application/json"},
    )
    response = connection.getresponse()
    payload = response.read()
    elapsed_ms = (time.perf_counter() - started) * 1000.0
    if response.status != 200:
        raise RuntimeError(f"evaluate returned {response.status}: {payload[:300]!r}")
    parse_result(payload, angle, offset)
    return elapsed_ms


def build_report(
    samples: Sequence[float],
    *,
    requests: int,
    client: str,
    poses: Sequence[tuple[float, float]],
    warm_up_ms: float,
) -> dict[str, object]:
    ordered = sorted(samples)
    return {
        "route": "POST /api/v1/evaluate",
        "requests": requests,
        "client": client,
        "one_in_flight": True,
        "poses": [{"angle_deg": angle, "offset_mm": offset} for angle, offset in poses],
        "warm_up_ms": round(warm_up_ms, 3),
        "p50_ms": round(percentile(ordered, 0.50), 3),
        "p95_ms": round(percentile(ordered, 0.95), 3),
        "max_ms": round(max(ordered), 3),
        "min_ms": round(min(ordered), 3),
        "mean_ms": round(sum(ordered) / len(ordered), 3),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--requests", type=int, default=200, help="measured updates")
    parser.add_argument("--run-dir", type=Path, default=Path("runs/scrub-latency"))
    parser.add_argument("--output", type=Path, default=Path("runs/scrub-latency.json"))
    args = parser.parse_args()
    if args.requests < 200:
        parser.error("--requests must be at least 200")

    with CadWorker() as worker:
        app = api.ApiApp(args.run_dir, measure=worker.measure)
        server = api.make_server(app, port=0)
        thread = threading.Thread(
            target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True
        )
        thread.start()
        try:
            port = int(server.server_address[1])
            connection = http.client.HTTPConnection(api.HOST, port, timeout=30)
            warm_up_ms = _request(connection, *POSES[0])
            samples = run_updates(
                lambda angle, offset: _request(connection, angle, offset),
                POSES,
                args.requests,
            )
            connection.close()
        finally:
            server.shutdown()
            server.server_close()
            thread.join(5)
            app.close()

    report = build_report(
        samples,
        requests=len(samples),
        client="one loopback HTTP/1.1 connection",
        poses=POSES,
        warm_up_ms=warm_up_ms,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
