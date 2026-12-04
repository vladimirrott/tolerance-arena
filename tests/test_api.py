# SPDX-License-Identifier: EUPL-1.2
"""The local API of issue 11, tested without a kernel and without a socket.

The measure is the analytic oracle, which is also what the verifier compares against, so a
completed result is consistent. The mesh exporter is a fake that writes three small files. One
loopback HTTP test uses ``allow_network`` to exercise the real server.
"""

from __future__ import annotations

import http.client
import json
import threading
import time
from pathlib import Path

import pytest

from tolerance_arena import api, evidence, replay, verify
from tolerance_arena import models as m
from tolerance_arena.kernel_types import NativeMeasurement, NativeQueryError
from tolerance_arena.oracle import reference_clearance_mm


class OracleMeasure:
    """The independent analytic gap, with a call log and optional failure."""

    def __init__(self, *, fail: bool = False, delay_s: float = 0.0) -> None:
        self.calls: list[tuple[float, float]] = []
        self.fail = fail
        self.delay_s = delay_s

    def __call__(self, scenario: verify.Scenario) -> NativeMeasurement:
        self.calls.append((scenario.angle_deg, scenario.offset_mm))
        if self.delay_s:
            time.sleep(self.delay_s)
        if self.fail:
            raise NativeQueryError("fake_query_failed", "the fake kernel refused the query")
        gap = reference_clearance_mm(scenario.angle_deg, scenario.offset_mm)
        return NativeMeasurement(
            distance_mm=gap,
            point_on_first_mm=(0.0, 0.0, 8.0),
            point_on_second_mm=(gap, 0.0, 8.0),
            inner_solution=False,
            solution_count=1,
        )


def fake_exporter(directory: Path, angle_deg: float, offset_mm: float) -> dict[str, str]:
    """Write a manifest and two pieces with the same names the real exporter uses."""
    meshes = directory / "meshes"
    meshes.mkdir(parents=True, exist_ok=True)
    manifest = {
        "schema_version": "1",
        "unit": "mm",
        "view_frame": {"unit": "m", "up_axis": "+Y", "handedness": "right"},
        "cad_to_view": [
            [0.001, 0, 0, 0],
            [0, 0, 0.001, 0],
            [0, -0.001, 0, 0],
            [0, 0, 0, 1],
        ],
        "pieces": [],
        "pose": {"fixture": "rotating_pin_v1", "angle_deg": angle_deg, "offset_mm": offset_mm},
    }
    (meshes / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (meshes / "pin.glb").write_bytes(b"glTF-fake-pin")
    (meshes / "obstacle.glb").write_bytes(b"glTF-fake-obstacle")
    return {
        "mesh-manifest.json": "meshes/manifest.json",
        "pin.glb": "meshes/pin.glb",
        "obstacle.glb": "meshes/obstacle.glb",
    }


def make_app(tmp_path: Path, measure: object = None, **kwargs: object) -> api.ApiApp:
    return api.ApiApp(
        tmp_path / "runs",
        measure=measure if measure is not None else OracleMeasure(),
        exporter=fake_exporter,
        **kwargs,
    )


def start_fixture(app: api.ApiApp, angle: float = 45.0, offset: float = -1.2) -> str:
    response = app.dispatch(
        "POST",
        "/api/v1/runs",
        {"kind": "verify", "angle_deg": angle, "offset_mm": offset},
    )
    assert response.status == 202, response
    return str(response.body["run_id"])


def wait(app: api.ApiApp, run_id: str) -> dict[str, object]:
    assert app.wait_for_run(run_id, timeout=10), "the run did not finish"
    response = app.dispatch("GET", f"/api/v1/runs/{run_id}/status", None)
    assert response.status == 200, response
    return dict(response.body)


# --- run creation, status and findings ---------------------------------------------------------


def test_a_fixture_run_writes_a_typed_result_status_and_findings(tmp_path: Path) -> None:
    measure = OracleMeasure()
    app = make_app(tmp_path, measure)
    run_id = start_fixture(app)
    status = wait(app, run_id)
    assert status["status"] == "completed"
    assert status["verdict"] == "violated"
    assert status["fixture"] == {
        "name": "rotating_pin_v1",
        "checked_pair": ["pin", "obstacle"],
        "angle_bounds_deg": [0.0, 90.0],
        "offset_bounds_mm": [-1.2, 1.2],
        "minimum_clearance_mm": 1.5,
        "oracle_tolerance_mm": 1e-5,
        "ambiguity_band_mm": 1e-5,
        "length_unit": "mm",
        "angle_unit": "deg",
    }
    assert set(status["artifacts"]) >= {
        "run.json",
        "result.json",
        "mesh-manifest.json",
        "pin.glb",
        "obstacle.glb",
    }

    findings = app.dispatch("GET", f"/api/v1/runs/{run_id}/findings", None)
    assert findings.status == 200
    assert findings.body["conclusion"] == "failure_found"
    assert len(findings.body["findings"]) == 1
    finding = findings.body["findings"][0]
    assert finding["verdict"] == "violated"
    assert finding["distance_mm"] == pytest.approx(0.8)
    assert finding["threshold_mm"] == 1.5
    assert finding["result_id"] == status["result_id"]
    assert finding["witness_points_mm"][0] == (0.0, 0.0, 8.0)
    assert finding["witness_points_mm"][1] == pytest.approx((0.8, 0.0, 8.0))


def test_invalid_run_input_is_rejected_before_any_query(tmp_path: Path) -> None:
    measure = OracleMeasure()
    app = make_app(tmp_path, measure)
    for payload in (
        {"kind": "verify", "angle_deg": 91.0, "offset_mm": 0.0},
        {"kind": "verify", "angle_deg": 45.0, "offset_mm": -1.3},
        {"kind": "verify", "angle_deg": True, "offset_mm": 0.0},
        {"kind": "verify", "angle_deg": "45", "offset_mm": 0.0},
        {"kind": "verify", "angle_deg": float("nan"), "offset_mm": 0.0},
        {"kind": "verify", "angle_deg": 45.0, "offset_mm": 0.0, "extra": 1},
        {"kind": "verify", "angle_deg": 45.0},
        {"kind": "unknown"},
    ):
        response = app.dispatch("POST", "/api/v1/runs", payload)
        assert response.status == 422, (payload, response)
        assert response.body["error"]["code"] in {"invalid_pose", "invalid_request"}
    assert measure.calls == []
    assert app.registry.runs() == []


def test_status_and_findings_of_a_missing_run_are_404(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    for suffix in ("status", "findings"):
        response = app.dispatch("GET", f"/api/v1/runs/run-000000000000/{suffix}", None)
        assert response.status == 404
        assert response.body["error"]["code"] == "not_found"


def test_a_satisfied_run_has_no_findings_and_states_its_scope(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    run_id = start_fixture(app, 45.0, 0.0)
    status = wait(app, run_id)
    assert status["verdict"] == "satisfied"
    findings = app.dispatch("GET", f"/api/v1/runs/{run_id}/findings", None)
    assert findings.status == 200
    assert findings.body["findings"] == []
    assert findings.body["conclusion"] == "no_failure_found"
    assert "one pose" in findings.body["scope"]


# --- search, findings, cancellation and restart ------------------------------------------------


def search_payload(**overrides: object) -> dict[str, object]:
    spec = m.fixture_spec()
    payload: dict[str, object] = {
        "kind": "search",
        "spec": spec.model_dump(mode="json"),
        "budget": 30,
        "seed": 42,
        "strategy": "seeded",
    }
    payload.update(overrides)
    return payload


def test_a_search_run_needs_exactly_its_declared_keys(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    spec = m.fixture_spec().model_dump(mode="json")
    for payload in (
        {"kind": "search"},
        {"kind": "search", "spec": spec, "extra": 1},
    ):
        response = app.dispatch("POST", "/api/v1/runs", payload)
        assert response.status == 422, (payload, response)
        assert response.body["error"]["code"] == "invalid_request"
    assert app.registry.runs() == []


def test_a_search_writes_a_bundle_findings_and_replays(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    response = app.dispatch("POST", "/api/v1/runs", search_payload())
    assert response.status == 202, response
    run_id = str(response.body["run_id"])
    status = wait(app, run_id)
    assert status["status"] == "completed"
    assert status["search_status"] in {"completed", "exhausted"}

    findings = app.dispatch("GET", f"/api/v1/runs/{run_id}/findings", None)
    assert findings.status == 200
    assert findings.body["conclusion"] == "failure_found"
    assert findings.body["findings"]
    best = findings.body["findings"][0]
    assert best["verdict"] == "violated"
    assert best["distance_mm"] == pytest.approx(0.8)
    assert best["result_id"] == status["result_id"]

    names = set(status["artifacts"])
    assert {"evidence-manifest.json", "counterexample.json", "result.json", "ledger.json"} <= names
    bundle = tmp_path / "runs" / run_id / "bundle"
    assert replay.load_bundle(bundle).result.constraints[0].verdict == "violated"

    answer = app.dispatch("POST", f"/api/v1/runs/{run_id}/replay", {})
    assert answer.status == 200, answer
    assert answer.body["matched"] is True
    assert answer.body["stored_verdict"] == "violated"
    assert answer.body["replayed_verdict"] == "violated"
    assert answer.body["distance_difference_mm"] == 0.0


def test_cancel_stops_a_running_search_and_a_terminal_cancel_is_409(tmp_path: Path) -> None:
    measure = OracleMeasure(delay_s=0.02)
    app = make_app(tmp_path, measure)
    response = app.dispatch("POST", "/api/v1/runs", search_payload(budget=500))
    run_id = str(response.body["run_id"])
    deadline = time.monotonic() + 5
    while not measure.calls and time.monotonic() < deadline:
        time.sleep(0.005)
    assert measure.calls, "the search never reached the kernel"

    cancelled = app.dispatch("POST", f"/api/v1/runs/{run_id}/cancel", {})
    assert cancelled.status == 200, cancelled
    assert cancelled.body["status"] == "cancelling"
    status = wait(app, run_id)
    assert status["status"] == "cancelled"
    assert status["search_status"] == "cancelled"

    again = app.dispatch("POST", f"/api/v1/runs/{run_id}/cancel", {})
    assert again.status == 409
    assert again.body["error"]["code"] == "run_terminal"


def test_a_restarted_registry_rebuilds_runs_and_marks_stale_running_interrupted(
    tmp_path: Path,
) -> None:
    app = make_app(tmp_path)
    run_id = start_fixture(app)
    wait(app, run_id)

    stale = api.RunRegistry(tmp_path / "runs")
    stale_id = stale.create("verify", {"angle_deg": 0.0, "offset_mm": 0.0})
    assert stale.get(stale_id) is not None

    restarted = make_app(tmp_path)
    assert {run.run_id for run in restarted.registry.runs()} == {run_id, stale_id}
    assert wait(restarted, run_id)["status"] == "completed"
    assert wait(restarted, stale_id)["status"] == "interrupted"


# --- replay and artifacts ----------------------------------------------------------------------


def test_a_fixture_run_replays_through_the_replay_comparison(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    run_id = start_fixture(app)
    wait(app, run_id)
    answer = app.dispatch("POST", f"/api/v1/runs/{run_id}/replay", {})
    assert answer.status == 200, answer
    assert answer.body["replay"] == "match"
    assert answer.body["stored_distance_mm"] == pytest.approx(0.8)
    assert answer.body["replayed_distance_mm"] == pytest.approx(0.8)
    assert answer.body["distance_tolerance_mm"] == 1e-5


def test_replay_of_a_run_without_evidence_is_an_error(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    run_id = app.registry.create("verify", {"angle_deg": 0.0, "offset_mm": 0.0})
    answer = app.dispatch("POST", f"/api/v1/runs/{run_id}/replay", {})
    assert answer.status == 409
    assert answer.body["error"]["code"] == "not_replayable"


def test_artifacts_are_listed_plain_files_and_never_leave_the_run(
    tmp_path: Path,
) -> None:
    app = make_app(tmp_path)
    run_id = start_fixture(app)
    status = wait(app, run_id)

    served = app.dispatch("GET", f"/api/v1/runs/{run_id}/artifacts/result.json", None)
    assert served.status == 200
    assert served.content_type == "application/json"
    assert json.loads(served.content)["result_id"] == status["result_id"]

    for name in ("run.json", "mesh-manifest.json", "pin.glb"):
        assert app.dispatch("GET", f"/api/v1/runs/{run_id}/artifacts/{name}", None).status == 200

    for name in ("..", "../run.json", "sub/result.json", "..%2Frun.json", "missing.txt"):
        answer = app.dispatch("GET", f"/api/v1/runs/{run_id}/artifacts/{name}", None)
        assert answer.status in {400, 404}, (name, answer)
        assert answer.body["error"]["code"] in {"invalid_artifact", "not_found"}

    outside = tmp_path / "secret.txt"
    outside.write_text("not evidence", encoding="utf-8")
    run_dir = tmp_path / "runs" / run_id
    (run_dir / "leak.txt").symlink_to(outside)
    run = app.registry.get(run_id)
    assert run is not None
    app.registry.update(run_id, artifacts={**run.record["artifacts"], "leak.txt": "leak.txt"})
    leak = app.dispatch("GET", f"/api/v1/runs/{run_id}/artifacts/leak.txt", None)
    assert leak.status in {400, 403, 404}
    assert leak.body["error"]["code"] in {"invalid_artifact", "not_found"}

    unlisted = app.dispatch("GET", f"/api/v1/runs/{run_id}/artifacts/run.json.tmp", None)
    assert unlisted.status == 404


# --- evaluate ----------------------------------------------------------------------------------


def test_evaluate_returns_the_typed_engine_result(tmp_path: Path) -> None:
    measure = OracleMeasure()
    app = make_app(tmp_path, measure)
    response = app.dispatch("POST", "/api/v1/evaluate", {"angle_deg": 45.0, "offset_mm": -1.2})
    assert response.status == 200, response
    result = response.body["result"]
    assert result["constraints"][0]["verdict"] == "violated"
    assert result["query"]["minimum_distance_mm"] == pytest.approx(0.8)
    assert result["query"]["witness_points_mm"][0] == [0.0, 0.0, 8.0]
    assert result["query"]["witness_points_mm"][1] == pytest.approx([0.8, 0.0, 8.0])
    assert result["scope"]["checked_pair"] == ["pin", "obstacle"]

    spec = m.fixture_spec()
    scenario = m.parse_scenario_document(spec, m.fixture_scenario_document())
    expected = evidence.typed_verification(
        spec, scenario, verify.evaluate(verify.validate_scenario(45.0, -1.2), OracleMeasure())
    )
    assert result["result_id"] == expected.result_id
    assert len(result["result_id"]) == 64


@pytest.mark.parametrize(
    "payload",
    [
        {"angle_deg": 90.1, "offset_mm": 0.0},
        {"angle_deg": -0.1, "offset_mm": 0.0},
        {"angle_deg": 45.0, "offset_mm": 1.3},
        {"angle_deg": 45.0, "offset_mm": -1.3},
        {"angle_deg": float("inf"), "offset_mm": 0.0},
        {"angle_deg": 45.0, "offset_mm": float("nan")},
        {"angle_deg": True, "offset_mm": 0.0},
        {"angle_deg": "45", "offset_mm": 0.0},
        {"angle_deg": 45.0},
        {"angle_deg": 45.0, "offset_mm": 0.0, "extra": 1},
    ],
)
def test_evaluate_rejects_bad_input_without_a_query(
    tmp_path: Path, payload: dict[str, object]
) -> None:
    measure = OracleMeasure()
    app = make_app(tmp_path, measure)
    response = app.dispatch("POST", "/api/v1/evaluate", payload)
    assert response.status == 422
    assert response.body["error"]["code"] == "invalid_pose"
    assert response.body["error"]["message"]
    assert measure.calls == []


def test_a_failed_engine_query_is_indeterminate_and_never_the_oracle(tmp_path: Path) -> None:
    app = make_app(tmp_path, OracleMeasure(fail=True))
    response = app.dispatch("POST", "/api/v1/evaluate", {"angle_deg": 45.0, "offset_mm": -1.2})
    assert response.status == 200, response
    result = response.body["result"]
    assert result["execution"] == "failed"
    assert result["constraints"][0]["verdict"] == "indeterminate"
    assert result["constraints"][0]["reason_codes"] == ["kernel_query_failed"]
    assert result["query"]["minimum_distance_mm"] is None
    assert result["query"]["witness_points_mm"] is None


def test_a_failed_fixture_query_writes_no_mesh(tmp_path: Path) -> None:
    calls: list[tuple[float, float]] = []

    def exporter(directory: Path, angle_deg: float, offset_mm: float) -> dict[str, str]:
        calls.append((angle_deg, offset_mm))
        return {}

    app = api.ApiApp(tmp_path / "runs", measure=OracleMeasure(fail=True), exporter=exporter)
    run_id = start_fixture(app)
    status = wait(app, run_id)
    assert status["status"] == "completed"
    assert status["verdict"] == "indeterminate"
    assert calls == []
    assert "mesh-manifest.json" not in status["artifacts"]


@pytest.mark.parametrize(
    ("rate", "burst"),
    [(0.0, 1.0), (-1.0, 1.0), (float("nan"), 1.0), (1.0, 0.0), (1.0, float("inf"))],
)
def test_the_token_bucket_refuses_a_non_positive_or_non_finite_rate(rate, burst) -> None:
    with pytest.raises(ValueError):
        api._TokenBucket(rate, burst, clock=lambda: 0.0)


def test_evaluate_is_rate_limited_per_client(tmp_path: Path) -> None:
    now = [100.0]
    app = make_app(tmp_path, clock=lambda: now[0], rate_per_second=1.0, burst=1.0)
    first = app.dispatch(
        "POST", "/api/v1/evaluate", {"angle_deg": 45.0, "offset_mm": 0.0}, client="a"
    )
    assert first.status == 200
    limited = app.dispatch(
        "POST", "/api/v1/evaluate", {"angle_deg": 45.0, "offset_mm": 0.0}, client="a"
    )
    assert limited.status == 429
    assert limited.body["error"]["code"] == "rate_limited"
    other = app.dispatch(
        "POST", "/api/v1/evaluate", {"angle_deg": 45.0, "offset_mm": 0.0}, client="b"
    )
    assert other.status == 200
    now[0] += 1.1
    assert (
        app.dispatch(
            "POST", "/api/v1/evaluate", {"angle_deg": 45.0, "offset_mm": 0.0}, client="a"
        ).status
        == 200
    )


def test_evaluate_allows_only_one_query_in_flight_per_client(tmp_path: Path) -> None:
    entered = threading.Event()
    release = threading.Event()

    class BlockingMeasure(OracleMeasure):
        def __call__(self, scenario: verify.Scenario) -> NativeMeasurement:
            if not entered.is_set():
                entered.set()
                assert release.wait(5), "the test never released the query"
            return super().__call__(scenario)

    app = make_app(tmp_path, BlockingMeasure(), rate_per_second=1000.0, burst=1000.0)
    first: list[api.ApiResponse] = []
    thread = threading.Thread(
        target=lambda: first.append(
            app.dispatch(
                "POST",
                "/api/v1/evaluate",
                {"angle_deg": 45.0, "offset_mm": 0.0},
                client="same",
            )
        )
    )
    thread.start()
    assert entered.wait(5)
    second = app.dispatch(
        "POST", "/api/v1/evaluate", {"angle_deg": 45.0, "offset_mm": 0.0}, client="same"
    )
    assert second.status == 429
    assert second.body["error"]["code"] == "query_in_flight"
    other = app.dispatch(
        "POST", "/api/v1/evaluate", {"angle_deg": 45.0, "offset_mm": 0.0}, client="other"
    )
    assert other.status == 200
    release.set()
    thread.join(5)
    assert first and first[0].status == 200


# --- HTTP surface ------------------------------------------------------------------------------


def test_host_and_origin_checks_accept_only_the_server_origin() -> None:
    port = 8765
    assert api.host_allowed(f"127.0.0.1:{port}", port)
    assert not api.host_allowed(f"localhost:{port}", port)
    assert not api.host_allowed("evil.example", port)
    assert not api.host_allowed(None, port)
    assert api.origin_allowed(None, port)
    assert api.origin_allowed(f"http://127.0.0.1:{port}", port)
    assert not api.origin_allowed(f"http://localhost:{port}", port)
    assert not api.origin_allowed("http://evil.example", port)
    assert not api.origin_allowed("null", port)


@pytest.mark.allow_network
def test_the_real_loopback_server_enforces_origin_body_and_method_limits(
    tmp_path: Path,
) -> None:
    app = make_app(tmp_path)
    server = api.make_server(app, port=0)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
    thread.start()
    try:
        port = server.server_address[1]
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)

        connection.request("GET", "/api/v1/runs/run-000000000000/status")
        response = connection.getresponse()
        body = response.read()
        assert response.status == 404
        assert response.getheader("Access-Control-Allow-Origin") is None
        assert json.loads(body)["error"]["code"] == "not_found"

        connection.request(
            "GET",
            "/api/v1/runs/run-000000000000/status",
            headers={"Host": "evil.example"},
        )
        response = connection.getresponse()
        response.read()
        assert response.status == 403
        assert response.getheader("Access-Control-Allow-Origin") is None

        connection.request(
            "GET",
            "/api/v1/runs/run-000000000000/status",
            headers={"Origin": "http://evil.example"},
        )
        response = connection.getresponse()
        response.read()
        assert response.status == 403

        connection.request(
            "POST",
            "/api/v1/evaluate",
            body=b'{"angle_deg": 45, "offset_mm": 0}',
            headers={"Content-Type": "application/json"},
        )
        response = connection.getresponse()
        payload = json.loads(response.read())
        assert response.status == 200, payload
        assert response.getheader("Access-Control-Allow-Origin") is None
        assert payload["result"]["query"]["minimum_distance_mm"] == pytest.approx(2.0)

        connection.request(
            "POST",
            "/api/v1/evaluate",
            body=b"{",
            headers={"Content-Type": "application/json"},
        )
        response = connection.getresponse()
        response.read()
        assert response.status == 400

        connection.request(
            "POST",
            "/api/v1/evaluate",
            body=b"x" * (api.MAX_BODY_BYTES + 1),
            headers={"Content-Type": "application/json"},
        )
        response = connection.getresponse()
        response.read()
        assert response.status == 413

        connection.close()
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        connection.request("PUT", "/api/v1/runs", body=b"{}")
        response = connection.getresponse()
        response.read()
        assert response.status == 405
        connection.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(5)
        app.close()


@pytest.mark.allow_network
def test_the_server_serves_the_built_web_app_from_the_same_origin(tmp_path: Path) -> None:
    web = tmp_path / "dist"
    (web / "assets").mkdir(parents=True)
    (web / "index.html").write_text("<html>viewer</html>", encoding="utf-8")
    (web / "assets" / "app.js").write_text("console.log('viewer')", encoding="utf-8")
    app = api.ApiApp(tmp_path / "runs", measure=OracleMeasure(), exporter=fake_exporter)
    server = api.make_server(app, port=0, web_dir=web)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
    thread.start()
    try:
        port = server.server_address[1]
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        for path, expected in (("/", b"viewer"), ("/assets/app.js", b"viewer")):
            connection.request("GET", path)
            response = connection.getresponse()
            content = response.read()
            assert response.status == 200
            assert expected in content
            assert response.getheader("Access-Control-Allow-Origin") is None
        connection.request("GET", "/../pyproject.toml")
        response = connection.getresponse()
        assert response.status == 404
        connection.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(5)
        app.close()


def test_cli_serve_uses_loopback_a_port_and_a_run_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tolerance_arena import cli

    captured: dict[str, object] = {}

    def fake_serve(
        *,
        host: str,
        port: int,
        run_dir: Path,
        web_dir: Path | None,
        samples_dir: Path | None,
        evidence_root: Path | None,
    ) -> int:
        captured.update(
            host=host,
            port=port,
            run_dir=run_dir,
            web_dir=web_dir,
            samples_dir=samples_dir,
            evidence_root=evidence_root,
        )
        return 0

    monkeypatch.setattr(api, "serve", fake_serve)
    code = cli.main(["serve", "--port", "9001", "--run-dir", str(tmp_path)])
    assert code == 0
    assert captured["host"] == "127.0.0.1"
    assert captured["port"] == 9001
    assert captured["run_dir"] == tmp_path
    samples = captured["samples_dir"]
    assert samples is None or (isinstance(samples, Path) and samples.name == "step-samples")
    root = captured["evidence_root"]
    assert root is None or (isinstance(root, Path) and (root / "assets" / "evaluation").is_dir())


def test_replay_comparison_rule_is_the_shared_one() -> None:
    assert replay.distance_is_close(0.8, 0.8 + 1e-6, 1e-5)
    assert not replay.distance_is_close(0.8, 0.8 + 1e-4, 1e-5)


def test_an_artifact_map_cannot_point_outside_the_run(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    run_id = start_fixture(app)
    wait(app, run_id)
    outside = tmp_path / "runs" / "outside.txt"
    outside.write_text("outside the run", encoding="utf-8")
    run = app.registry.get(run_id)
    assert run is not None
    app.registry.update(run_id, artifacts={**run.record["artifacts"], "leak.txt": "../outside.txt"})
    answer = app.dispatch("GET", f"/api/v1/runs/{run_id}/artifacts/leak.txt", None)
    assert answer.status == 400
    assert answer.body["error"]["code"] == "invalid_artifact"


def test_the_server_refuses_a_non_loopback_bind(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    try:
        with pytest.raises(ValueError, match="127.0.0.1"):
            api.make_server(app, port=0, host="0.0.0.0")
    finally:
        app.close()


def test_artifact_names_are_plain_file_names() -> None:
    assert api.artifact_name_ok("result.json")
    assert api.artifact_name_ok("mesh-manifest.json")
    for name in ("", "..", "../run.json", "a/b", "a\\b", ".hidden", "a..b"):
        assert not api.artifact_name_ok(name), name
