# SPDX-License-Identifier: EUPL-1.2
"""The analyze routes of the local API: the mechanism catalog, assembly runs and the run list.

The kernel is replaced by the stand-in measurer of ``pipeline_helpers`` and the STEP reader by a
fake, as in the command tests. Every refusal has a test: an unknown mechanism, a path in place of
an id, a pose outside the declared range, a grid or a budget outside its limits, a body over the
cap and a second analysis while one runs.
"""

from __future__ import annotations

import http.client
import json
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from assembly_world import FakeReader, named_solids, write_world
from pipeline_helpers import StubFactory, measurement

from tolerance_arena import api, omissions_api
from tolerance_arena.assembly import families

REPO = Path(__file__).resolve().parents[2]
SAMPLES = REPO / "assets" / "step-samples"


def fake_assembly_exporter(handle, q: float, delta: float, directory: Path) -> dict[str, str]:
    meshes = directory / "meshes"
    meshes.mkdir(parents=True, exist_ok=True)
    manifest = {"pose": {"kind": "assembly", "joint": {"q": q}, "deviation": {"delta_mm": delta}}}
    (meshes / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (meshes / "part-a.glb").write_bytes(b"glTF-fake-a")
    return {"mesh-manifest.json": "meshes/manifest.json", "part-a.glb": "meshes/part-a.glb"}


def make_app(tmp_path: Path, factory: Any = None, samples: Path | None = None, **kw):
    return api.ApiApp(
        tmp_path / "runs",
        exporter=lambda *_: {},
        samples_dir=samples,
        assembly_reader=FakeReader(named_solids()),
        measurer_factory=factory if factory is not None else StubFactory(use_reference=True),
        assembly_exporter=fake_assembly_exporter,
        **kw,
    )


def call(
    app: api.ApiApp, method: str, path: str, payload: object = None
) -> omissions_api.ApiResponse:
    """One JSON request through the dispatcher; a file answer would be a test failure here."""
    response = app.dispatch(method, path, payload)
    assert isinstance(response, omissions_api.ApiResponse), type(response)
    return response


def post(app: api.ApiApp, body: object):
    return call(app, "POST", "/api/v1/runs", body)


def start(app: api.ApiApp, **body: object) -> str:
    response = post(app, {"kind": "assembly", **body})
    assert response.status == 202, response.body
    return str(response.body["run_id"])


def finish(app: api.ApiApp, run_id: str) -> dict[str, Any]:
    assert app.wait_for_run(run_id, timeout=30), "the run did not finish"
    response = call(app, "GET", f"/api/v1/runs/{run_id}/status", None)
    assert response.status == 200, response.body
    return dict(response.body)


def refused(app: api.ApiApp, body: object, status: int, code: str) -> None:
    response = post(app, body)
    assert (response.status, response.body["error"]["code"]) == (status, code), response.body


# --- the catalog -------------------------------------------------------------------------------


def test_the_catalog_lists_the_pin_the_three_families_and_the_step_samples(tmp_path: Path) -> None:
    app = make_app(tmp_path, samples=SAMPLES)
    response = call(app, "GET", "/api/v1/mechanisms", None)
    assert response.status == 200
    listed = {item["id"]: item for item in response.body["mechanisms"]}
    assert list(listed) == [
        "rotating-pin",
        "hinged-flap-post",
        "sliding-block-post",
        "lever-stop",
        "drawer-carriage",
        "latch-hook",
    ]
    pin = listed["rotating-pin"]
    assert pin["kind"] == "fixture"
    assert pin["checked_pair"] == ["pin", "obstacle"]
    assert pin["requirement"]["minimum_mm"] == 1.5
    assert pin["joint"] == {"id": "arm_hinge", "kind": "revolute", "unit": "deg", "range": [0, 90]}
    assert pin["deviation"]["range_mm"] == [-1.2, 1.2]
    assert pin["analyses"] == ["verify", "search"]


def test_a_family_entry_carries_its_planted_parameters_read_only(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    listed = {
        item["id"]: item for item in call(app, "GET", "/api/v1/mechanisms", None).body["mechanisms"]
    }
    flap = listed["hinged-flap-post"]
    planted = families.planted("hinged-flap-post")
    assert flap["kind"] == "family"
    assert flap["analyses"] == ["verify", "sweep", "search"]
    assert flap["requirement"]["minimum_mm"] == planted.minimum_mm
    assert flap["joint"]["range"] == [0.0, planted.params["swing_deg"]]
    assert flap["joint"]["unit"] == "deg"
    assert listed["sliding-block-post"]["joint"]["unit"] == "mm"
    by_name = {item["name"]: item for item in flap["parameters"]}
    assert by_name["flap_length_mm"]["value"] == planted.params["flap_length_mm"]
    assert (by_name["flap_length_mm"]["low"], by_name["flap_length_mm"]["high"]) == (5.0, 100.0)
    assert by_name["flap_length_mm"]["unit"] == "mm"
    assert len(flap["parameters"]) == len(planted.params)
    assert len(flap["checked_pair"]) == 2


def test_a_sample_entry_reads_the_sidecar_and_names_no_directory(tmp_path: Path) -> None:
    app = make_app(tmp_path, samples=SAMPLES)
    listed = {
        item["id"]: item for item in call(app, "GET", "/api/v1/mechanisms", None).body["mechanisms"]
    }
    hook = listed["latch-hook"]
    assert hook["kind"] == "step-sample"
    assert hook["checked_pair"] == ["arm", "striker"]
    assert hook["joint"] == {"id": "pivot", "kind": "revolute", "unit": "deg", "range": [0, 30]}
    assert hook["deviation"]["range_mm"] == [-0.6, 0.6]
    assert hook["requirement"]["minimum_mm"] == 1.5
    assert hook["step_files"] == ["latch-hook.step"]
    assert str(SAMPLES) not in json.dumps(listed)
    assert listed["drawer-carriage"]["joint"]["unit"] == "mm"


def test_the_catalog_without_a_sample_folder_lists_no_sample(tmp_path: Path) -> None:
    app = make_app(tmp_path, samples=None)
    kinds = {
        item["kind"] for item in call(app, "GET", "/api/v1/mechanisms", None).body["mechanisms"]
    }
    assert kinds == {"fixture", "family"}


def test_the_catalog_states_the_limits_the_refusals_enforce(tmp_path: Path) -> None:
    from tolerance_arena.assembly import commands, pipeline

    limits = call(make_app(tmp_path), "GET", "/api/v1/mechanisms", None).body["limits"]
    assert limits["q_count"] == [2, 9]
    assert limits["delta_count"] == [1, 5]
    assert limits["max_grid_points"] == 40
    assert limits["budget"] == [1, 500]
    assert limits["seed"] == [0, 2**32 - 1]
    assert limits["strategies"] == list(commands.STRATEGIES)
    assert limits["defaults"] == {
        "budget": pipeline.DEFAULT_BUDGET,
        "seed": commands.DEFAULT_SEED,
        "strategy": "seeded",
        "q_count": 4,
        "delta_count": 3,
    }


def test_the_catalog_route_allows_get_only(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    assert call(app, "POST", "/api/v1/mechanisms", {}).status == 405


# --- refusals before any run exists ------------------------------------------------------------


@pytest.mark.parametrize(
    "mechanism",
    [
        "no-such-mechanism",
        "../../etc/passwd",
        "..",
        "/etc/passwd",
        "assets/step-samples/latch-hook",
        "latch-hook.assembly.yaml",
        "LATCH-HOOK",
        "",
        None,
        7,
        ["latch-hook"],
    ],
)
def test_an_unknown_or_path_like_mechanism_is_refused_and_creates_no_run(
    tmp_path: Path, mechanism: object
) -> None:
    app = make_app(tmp_path, samples=SAMPLES)
    refused(
        app,
        {"kind": "assembly", "mechanism": mechanism, "analysis": "verify", "q": 1, "delta_mm": 0},
        422,
        "unknown_mechanism",
    )
    assert list((tmp_path / "runs").iterdir()) == []


def test_a_sidecar_path_in_the_body_is_refused(tmp_path: Path) -> None:
    app = make_app(tmp_path, samples=SAMPLES)
    refused(
        app,
        {
            "kind": "assembly",
            "mechanism": "latch-hook",
            "analysis": "verify",
            "q": 1,
            "delta_mm": 0,
            "sidecar": "/etc/passwd",
        },
        422,
        "invalid_request",
    )
    assert list((tmp_path / "runs").iterdir()) == []


def test_an_unknown_analysis_and_a_wrong_field_set_are_refused(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    base = {"kind": "assembly", "mechanism": "hinged-flap-post"}
    refused(app, {**base, "analysis": "optimise"}, 422, "invalid_request")
    refused(app, {**base, "analysis": "verify", "q": 1}, 422, "invalid_request")
    refused(app, {**base, "analysis": "sweep", "q_count": 4}, 422, "invalid_request")
    refused(
        app,
        {**base, "analysis": "search", "budget": 5, "seed": 1, "strategy": "seeded", "q": 1},
        422,
        "invalid_request",
    )
    refused(app, [1, 2], 422, "invalid_request")


def test_the_pin_has_no_sweep_here(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    refused(
        app,
        {
            "kind": "assembly",
            "mechanism": "rotating-pin",
            "analysis": "sweep",
            "q_count": 4,
            "delta_count": 3,
        },
        422,
        "unsupported_analysis",
    )


@pytest.mark.parametrize(
    "q,delta",
    [(-0.1, 0), (90.1, 0), (45, -1.3), (45, 1.3), ("45", 0), (True, 0), (45, None), (45, [0])],
)
def test_a_pose_outside_the_declared_range_or_not_a_number_is_refused(
    tmp_path: Path, q: object, delta: object
) -> None:
    app = make_app(tmp_path)
    refused(
        app,
        {
            "kind": "assembly",
            "mechanism": "hinged-flap-post",
            "analysis": "verify",
            "q": q,
            "delta_mm": delta,
        },
        422,
        "invalid_pose",
    )
    assert list((tmp_path / "runs").iterdir()) == []


@pytest.mark.parametrize(
    "q_count,delta_count",
    [(1, 3), (10, 3), (4, 0), (4, 6), (True, 3), (4.0, 3), ("4", 3), (9, 5)],
)
def test_a_grid_outside_its_limits_is_refused(
    tmp_path: Path, q_count: object, delta_count: object
) -> None:
    app = make_app(tmp_path)
    refused(
        app,
        {
            "kind": "assembly",
            "mechanism": "hinged-flap-post",
            "analysis": "sweep",
            "q_count": q_count,
            "delta_count": delta_count,
        },
        422,
        "invalid_grid",
    )


@pytest.mark.parametrize(
    "budget,seed,strategy,code",
    [
        (0, 1, "seeded", "invalid_budget"),
        (-5, 1, "seeded", "invalid_budget"),
        (501, 1, "seeded", "invalid_budget"),
        (True, 1, "seeded", "invalid_budget"),
        (10.5, 1, "seeded", "invalid_budget"),
        ("10", 1, "seeded", "invalid_budget"),
        (10, -1, "seeded", "invalid_seed"),
        (10, 2**32, "seeded", "invalid_seed"),
        (10, False, "seeded", "invalid_seed"),
        (10, 1, "gradient", "invalid_strategy"),
        (10, 1, None, "invalid_strategy"),
    ],
)
def test_a_search_budget_seed_or_strategy_outside_its_limits_is_refused(
    tmp_path: Path, budget: object, seed: object, strategy: object, code: str
) -> None:
    app = make_app(tmp_path)
    refused(
        app,
        {
            "kind": "assembly",
            "mechanism": "hinged-flap-post",
            "analysis": "search",
            "budget": budget,
            "seed": seed,
            "strategy": strategy,
        },
        422,
        code,
    )
    assert list((tmp_path / "runs").iterdir()) == []


def test_a_second_analysis_while_one_runs_is_refused_with_a_busy_error(tmp_path: Path) -> None:
    gate = threading.Event()
    entered = threading.Event()

    def slow(scenario):
        entered.set()
        gate.wait(10)
        return measurement(4.0)

    app = make_app(tmp_path, StubFactory(gap=None))
    app.analyze.measurer_factory = lambda handle: _Holder(handle, slow)
    first = start(app, mechanism="hinged-flap-post", analysis="verify", q=45, delta_mm=0.0)
    assert entered.wait(10)
    refused(
        app,
        {
            "kind": "assembly",
            "mechanism": "hinged-flap-post",
            "analysis": "verify",
            "q": 10,
            "delta_mm": 0.0,
        },
        409,
        "busy",
    )
    gate.set()
    assert finish(app, first)["status"] == "completed"
    start(app, mechanism="hinged-flap-post", analysis="verify", q=10, delta_mm=0.0)
    app.close()


class _Holder:
    """A measurer whose measure function is ``call``."""

    def __init__(self, handle, call) -> None:
        self.context = handle.context
        self._call = call

    def __call__(self, scenario):
        return self._call(scenario)

    def close(self) -> None:
        return None


# --- single pose ---------------------------------------------------------------------------------


def test_a_family_pose_run_records_the_result_progress_and_scope(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    run_id = start(app, mechanism="hinged-flap-post", analysis="verify", q=45, delta_mm=-1.2)
    status = finish(app, run_id)
    assert status["status"] == "completed"
    assert status["kind"] == "assembly"
    assert status["mechanism"] == "hinged-flap-post"
    assert status["analysis"] == "verify"
    assert status["verdict"] == "violated"
    assert status["conclusion"] == "failure_found"
    assert status["scope"].startswith("Checked the pair flap/post at this one pose only.")
    assert "Nothing else was checked" in status["scope"]
    assert status["progress"] == {"measured": 1, "planned": 1, "budget": None}
    assert status["summary"]["poses"] == 1
    assert status["summary"]["measured"] == 1
    assert status["summary"]["kernel_failures"] == 0
    assert status["summary"]["violated"] == 1
    assert status["summary"]["minimum_gap_mm"] == pytest.approx(
        families.reference_distance(
            "hinged-flap-post", dict(families.planted("hinged-flap-post").params), 45.0, -1.2
        )
    )
    assert status["summary"]["threshold_mm"] == 1.5
    assert set(status["artifacts"]) >= {
        "run.json",
        "result.json",
        "mesh-manifest.json",
        "part-a.glb",
    }
    assert status["request"] == {
        "mechanism": "hinged-flap-post",
        "analysis": "verify",
        "q": 45.0,
        "delta_mm": -1.2,
    }

    findings = call(app, "GET", f"/api/v1/runs/{run_id}/findings", None)
    assert findings.status == 200
    assert findings.body["conclusion"] == "failure_found"
    assert findings.body["scope"] == status["scope"]
    assert len(findings.body["findings"]) == 1
    finding = findings.body["findings"][0]
    assert finding["scenario"] == {"q": 45.0, "delta_mm": -1.2, "joint_unit": "deg"}
    assert finding["verdict"] == "violated"
    assert finding["distance_mm"] == status["summary"]["minimum_gap_mm"]
    assert finding["threshold_mm"] == 1.5
    assert len(finding["witness_points_mm"]) == 2
    assert finding["result_id"] == status["result_id"]
    assert findings.body["focus"] == finding


def test_a_satisfied_pose_has_no_finding_but_a_stated_scope_and_gap(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    run_id = start(app, mechanism="hinged-flap-post", analysis="verify", q=0, delta_mm=0.0)
    status = finish(app, run_id)
    assert status["verdict"] == "satisfied"
    assert status["conclusion"] == "no_failure_found"
    findings = call(app, "GET", f"/api/v1/runs/{run_id}/findings", None).body
    assert findings["findings"] == []
    assert findings["scope"] == status["scope"]
    assert findings["focus"]["verdict"] == "satisfied"
    assert findings["focus"]["witness_points_mm"] is not None
    assert findings["focus"]["distance_mm"] == status["summary"]["minimum_gap_mm"]


def test_a_sample_pose_run_opens_the_sidecar_with_the_reader_and_remeasures(tmp_path: Path) -> None:
    samples = tmp_path / "samples"
    world = write_world(samples)
    assert world.name == "hinge.assembly.yaml"
    factory = StubFactory()
    app = make_app(tmp_path, factory, samples=samples)
    run_id = start(app, mechanism="hinge", analysis="verify", q=45, delta_mm=-0.5)
    status = finish(app, run_id)
    assert status["status"] == "completed"
    assert status["verdict"] == "violated"
    assert factory.made == 1
    assert status["scope"].startswith("Checked the pair pin/block at this one pose only.")


def test_a_failed_measurement_shows_an_error_and_no_verdict(tmp_path: Path) -> None:
    from tolerance_arena.kernel_types import NativeQueryError

    def broken(scenario):
        raise NativeQueryError("worker_timeout", "no reply within 10.0 s; worker stopped (-15)")

    app = make_app(tmp_path)
    app.analyze.measurer_factory = lambda handle: _Holder(handle, broken)
    run_id = start(app, mechanism="hinged-flap-post", analysis="verify", q=45, delta_mm=-1.2)
    status = finish(app, run_id)
    assert status["status"] == "completed"
    assert status["verdict"] == "indeterminate"
    assert status["conclusion"] == "inconclusive"
    # The credit was spent, the kernel measured no gap: the two counts say so separately.
    assert status["summary"]["poses"] == 1
    assert status["summary"]["measured"] == 0
    assert status["summary"]["kernel_failures"] == 1
    findings = call(app, "GET", f"/api/v1/runs/{run_id}/findings", None).body
    assert findings["findings"] == []


# --- sweep ---------------------------------------------------------------------------------------


def test_a_family_sweep_runs_the_grid_and_reports_every_cell(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    run_id = start(app, mechanism="hinged-flap-post", analysis="sweep", q_count=4, delta_count=3)
    status = finish(app, run_id)
    assert status["status"] == "completed"
    assert status["progress"] == {"measured": 12, "planned": 12, "budget": None}
    assert status["request"]["q_values"] == [0.0, 30.0, 60.0, 90.0]
    assert status["request"]["delta_values_mm"] == [-1.2, 0.0, 1.2]
    assert status["summary"]["poses"] == 12
    assert status["summary"]["measured"] == 12
    assert status["summary"]["kernel_failures"] == 0
    assert status["summary"]["violated"] + status["summary"]["satisfied"] == 12
    assert "12 points" in status["scope"]
    findings = call(app, "GET", f"/api/v1/runs/{run_id}/findings", None).body
    assert len(findings["grid"]["cells"]) == 12
    assert findings["grid"]["q_values"] == [0.0, 30.0, 60.0, 90.0]
    assert findings["grid"]["joint_unit"] == "deg"
    cell = findings["grid"]["cells"][0]
    assert set(cell) == {"q", "delta_mm", "verdict", "distance_mm"}
    assert len(findings["findings"]) == status["summary"]["violated"]


def test_a_sweep_that_reaches_the_planted_dip_reports_the_closest_pose(tmp_path: Path) -> None:
    samples = tmp_path / "samples"
    write_world(samples)
    app = make_app(tmp_path, StubFactory(), samples=samples)
    run_id = start(app, mechanism="hinge", analysis="sweep", q_count=3, delta_count=3)
    status = finish(app, run_id)
    # q grid 0, 45, 90 and delta -0.5, 0, 0.5: the stand-in gap dips only at q 45, delta -0.5.
    assert status["summary"]["violated"] == 1
    assert status["conclusion"] == "failure_found"
    assert status["summary"]["minimum_gap_mm"] == 1.0
    findings = call(app, "GET", f"/api/v1/runs/{run_id}/findings", None).body
    assert findings["findings"][0]["scenario"] == {"q": 45.0, "delta_mm": -0.5, "joint_unit": "deg"}
    assert findings["focus"] == findings["findings"][0]


def test_cancelling_a_sweep_stops_it_between_poses(tmp_path: Path) -> None:
    release = threading.Event()
    seen: list[int] = []

    def slow(scenario):
        seen.append(1)
        if len(seen) == 2:
            release.set()
            time.sleep(0.3)
        return measurement(4.0)

    app = make_app(tmp_path)
    app.analyze.measurer_factory = lambda handle: _Holder(handle, slow)
    run_id = start(app, mechanism="hinged-flap-post", analysis="sweep", q_count=8, delta_count=5)
    assert release.wait(10)
    cancelled = call(app, "POST", f"/api/v1/runs/{run_id}/cancel", {})
    assert cancelled.status == 200
    status = finish(app, run_id)
    assert status["status"] == "cancelled"
    assert 2 <= status["progress"]["measured"] < 40
    assert status["progress"]["planned"] == 40
    assert status["verdict"] is None
    assert status["conclusion"] is None


# --- search --------------------------------------------------------------------------------------


def test_a_search_over_a_sample_finds_the_planted_dip_and_writes_a_bundle(tmp_path: Path) -> None:
    samples = tmp_path / "samples"
    write_world(samples)
    app = make_app(tmp_path, StubFactory(), samples=samples)
    run_id = start(app, mechanism="hinge", analysis="search", budget=60, seed=1, strategy="seeded")
    status = finish(app, run_id)
    assert status["status"] == "completed"
    assert status["conclusion"] == "failure_found"
    assert status["search_status"] not in {"running", "cancelled"}
    assert status["progress"]["budget"] == 60
    assert status["progress"]["measured"] >= 1
    assert status["scope"].startswith("Bounded search only:")
    assert "says nothing about" in status["scope"]
    assert set(status["artifacts"]) >= {
        "ledger.json",
        "counterexample.json",
        "evidence-manifest.json",
        "report.md",
        "mesh-manifest.json",
    }
    findings = call(app, "GET", f"/api/v1/runs/{run_id}/findings", None).body
    assert findings["findings"], "the planted dip must be found"
    assert findings["findings"][0]["verdict"] == "violated"
    assert findings["findings"][0]["scenario"]["joint_unit"] == "deg"
    assert findings["scope"] == status["scope"]
    replay = call(app, "POST", f"/api/v1/runs/{run_id}/replay", {})
    assert replay.status == 200, replay.body
    assert replay.body["replay"] == "match"
    assert replay.body["stored_verdict"] == replay.body["replayed_verdict"] == "violated"
    assert replay.body["result_id"] == status["result_id"]


def test_a_search_counts_measured_poses_and_failed_kernel_queries_apart(tmp_path: Path) -> None:
    """Every credit is one request: a failed query, a retry and a confirmation each spend one."""
    from tolerance_arena.kernel_types import NativeQueryError

    samples = tmp_path / "samples"
    write_world(samples)
    calls: list[int] = []

    def flaky(scenario):
        calls.append(len(calls) + 1)
        if len(calls) in {2, 5}:
            raise NativeQueryError("worker_timeout", "no reply within 10.0 s; worker stopped (-15)")
        return measurement(4.0)

    app = make_app(tmp_path, samples=samples)
    app.analyze.measurer_factory = lambda handle: _Holder(handle, flaky)
    run_id = start(app, mechanism="hinge", analysis="search", budget=12, seed=3, strategy="sobol")
    status = finish(app, run_id)
    summary = status["summary"]
    ledger = json.loads((tmp_path / "runs" / run_id / "ledger.json").read_text(encoding="utf-8"))
    entries = [entry for entry in ledger["entries"] if entry["kind"] == "evaluation"]
    failed = [entry for entry in entries if entry["result"]["native_error"] is not None]
    assert summary["poses"] == 12 == sum(entry["credits"] for entry in entries)
    assert summary["kernel_failures"] == len(failed) == 2
    # The two failed queries were tried again: the poses they stood for are measured by the retry.
    assert summary["measured"] == 10
    assert summary["measured"] + summary["kernel_failures"] == summary["poses"]


def test_a_search_that_confirms_a_violation_does_not_count_the_confirmation_as_a_pose(
    tmp_path: Path,
) -> None:
    samples = tmp_path / "samples"
    write_world(samples)
    app = make_app(tmp_path, StubFactory(), samples=samples)
    run_id = start(app, mechanism="hinge", analysis="search", budget=60, seed=1, strategy="seeded")
    summary = finish(app, run_id)["summary"]
    assert summary["violated"] >= 1
    assert summary["kernel_failures"] == 0
    # One credit per confirmed violation went to its confirmation, not to a new pose.
    assert summary["measured"] == summary["poses"] - summary["violated"]


def test_a_search_over_a_clean_pair_has_no_bundle_and_cannot_replay(tmp_path: Path) -> None:
    samples = tmp_path / "samples"
    write_world(samples)
    clean = StubFactory(gap=lambda q, d: 4.0)
    app = make_app(tmp_path, clean, samples=samples)
    run_id = start(app, mechanism="hinge", analysis="search", budget=12, seed=3, strategy="sobol")
    status = finish(app, run_id)
    assert status["conclusion"] == "no_failure_found"
    assert "counterexample.json" not in status["artifacts"]
    assert call(app, "POST", f"/api/v1/runs/{run_id}/replay", {}).status == 409


def test_cancelling_a_search_keeps_the_ledger_and_reports_cancelled(tmp_path: Path) -> None:
    samples = tmp_path / "samples"
    write_world(samples)
    started = threading.Event()

    def slow(scenario):
        started.set()
        time.sleep(0.05)
        return measurement(4.0)

    app = make_app(tmp_path, samples=samples)
    app.analyze.measurer_factory = lambda handle: _Holder(handle, slow)
    run_id = start(app, mechanism="hinge", analysis="search", budget=400, seed=1, strategy="seeded")
    assert started.wait(10)
    assert call(app, "POST", f"/api/v1/runs/{run_id}/cancel", {}).status == 200
    status = finish(app, run_id)
    assert status["status"] == "cancelled"
    assert status["search_status"] == "cancelled"
    assert status["progress"]["measured"] < 400
    assert "ledger.json" in status["artifacts"]


def test_the_pin_search_and_pose_run_through_the_assembly_route(tmp_path: Path) -> None:
    from tolerance_arena.kernel_types import NativeMeasurement
    from tolerance_arena.oracle import reference_clearance_mm

    def oracle(scenario):
        gap = reference_clearance_mm(scenario.angle_deg, scenario.offset_mm)
        return NativeMeasurement(
            distance_mm=gap,
            point_on_first_mm=(0.0, 0.0, 8.0),
            point_on_second_mm=(gap, 0.0, 8.0),
            inner_solution=False,
            solution_count=1,
        )

    app = api.ApiApp(tmp_path / "runs", measure=oracle, exporter=lambda *_: {})
    found = start(
        app, mechanism="rotating-pin", analysis="search", budget=40, seed=1, strategy="seeded"
    )
    status = finish(app, found)
    assert status["status"] == "completed"
    assert status["kind"] == "search"
    assert status["progress"]["budget"] == 40
    assert status["progress"]["measured"] >= 1
    assert status["request"]["budget"] == 40
    assert status["summary"]["poses"] >= 1
    assert status["summary"]["threshold_mm"] == 1.5
    pose = start(app, mechanism="rotating-pin", analysis="verify", q=45, delta_mm=-1.2)
    pose_status = finish(app, pose)
    assert pose_status["verdict"] == "violated"
    assert pose_status["summary"]["poses"] == 1
    assert pose_status["summary"]["violated"] == 1
    assert pose_status["summary"]["minimum_gap_mm"] == pytest.approx(0.8)
    assert pose_status["summary"]["threshold_mm"] == 1.5
    refused(
        app,
        {
            "kind": "assembly",
            "mechanism": "rotating-pin",
            "analysis": "search",
            "budget": 501,
            "seed": 1,
            "strategy": "seeded",
        },
        422,
        "invalid_budget",
    )
    refused(
        app,
        {
            "kind": "assembly",
            "mechanism": "rotating-pin",
            "analysis": "verify",
            "q": 91,
            "delta_mm": 0,
        },
        422,
        "invalid_pose",
    )


# --- replay of a pose run ------------------------------------------------------------------------


def test_replaying_a_pose_run_remeasures_the_stored_pose(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    run_id = start(app, mechanism="hinged-flap-post", analysis="verify", q=45, delta_mm=-1.2)
    status = finish(app, run_id)
    response = call(app, "POST", f"/api/v1/runs/{run_id}/replay", {})
    assert response.status == 200, response.body
    assert response.body["replay"] == "match"
    assert response.body["matched"] is True
    assert response.body["stored_verdict"] == response.body["replayed_verdict"] == "violated"
    assert response.body["distance_difference_mm"] == 0.0
    assert response.body["result_id"] == status["result_id"]
    assert response.body["distance_tolerance_mm"] > 0


# --- the run list --------------------------------------------------------------------------------


def test_the_run_list_names_every_run_newest_first_and_survives_a_restart(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    first = start(app, mechanism="hinged-flap-post", analysis="verify", q=0, delta_mm=0.0)
    finish(app, first)
    second = start(app, mechanism="lever-stop", analysis="verify", q=10, delta_mm=0.0)
    finish(app, second)
    listing = call(app, "GET", "/api/v1/runs", None)
    assert listing.status == 200
    rows = listing.body["runs"]
    assert [row["run_id"] for row in rows] == [second, first]
    assert rows[0]["mechanism"] == "lever-stop"
    assert rows[0]["analysis"] == "verify"
    assert rows[0]["status"] == "completed"
    assert {"created_at", "verdict", "conclusion", "kind"} <= set(rows[0])
    again = make_app(tmp_path)
    assert [row["run_id"] for row in call(again, "GET", "/api/v1/runs", None).body["runs"]] == [
        second,
        first,
    ]
    assert call(again, "GET", f"/api/v1/runs/{second}/status", None).body["status"] == "completed"


def test_a_pin_run_appears_in_the_list_as_the_rotating_pin(tmp_path: Path) -> None:
    from tolerance_arena.kernel_types import NativeMeasurement

    def flat(scenario):
        return NativeMeasurement(
            distance_mm=4.0,
            point_on_first_mm=(0.0, 0.0, 8.0),
            point_on_second_mm=(4.0, 0.0, 8.0),
            inner_solution=False,
            solution_count=1,
        )

    app = api.ApiApp(tmp_path / "runs", measure=flat, exporter=lambda *_: {})
    response = post(app, {"kind": "verify", "angle_deg": 10, "offset_mm": 0})
    run_id = str(response.body["run_id"])
    status = finish(app, run_id)
    assert status["progress"] == {"measured": 1, "planned": 1, "budget": None}
    row = call(app, "GET", "/api/v1/runs", None).body["runs"][0]
    assert (row["run_id"], row["mechanism"], row["analysis"]) == (run_id, "rotating-pin", "verify")


def test_an_unfinished_assembly_run_is_interrupted_after_a_restart(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    run_id = app.registry.create(
        "assembly",
        {"mechanism": "hinged-flap-post", "analysis": "verify", "q": 1.0, "delta_mm": 0.0},
    )
    again = make_app(tmp_path)
    status = call(again, "GET", f"/api/v1/runs/{run_id}/status", None).body
    assert status["status"] == "interrupted"
    assert status["error"]["code"] == "server_restarted"


# --- the HTTP layer ------------------------------------------------------------------------------


def _http(app: api.ApiApp, method: str, path: str, body: bytes | None, headers=None):
    server = api.make_server(app, 0)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05})
    thread.start()
    try:
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        connection.request(
            method, path, body=body, headers={"Host": f"127.0.0.1:{port}", **(headers or {})}
        )
        response = connection.getresponse()
        return response.status, response.read()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(5)


@pytest.mark.allow_network
def test_a_body_over_the_cap_is_refused_before_a_run_exists(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    big = json.dumps(
        {"kind": "assembly", "mechanism": "hinged-flap-post", "pad": "x" * api.MAX_BODY_BYTES}
    ).encode()
    status, raw = _http(app, "POST", "/api/v1/runs", big, {"Content-Type": "application/json"})
    assert status == 413
    assert json.loads(raw)["error"]["code"] == "body_too_large"
    assert list((tmp_path / "runs").iterdir()) == []


@pytest.mark.allow_network
def test_the_catalog_and_run_list_reach_a_browser_over_the_loopback_server(tmp_path: Path) -> None:
    app = make_app(tmp_path, samples=SAMPLES)
    status, raw = _http(app, "GET", "/api/v1/mechanisms", None)
    assert status == 200
    assert len(json.loads(raw)["mechanisms"]) == 6
    status, raw = _http(app, "GET", "/api/v1/runs", None)
    assert (status, json.loads(raw)) == (200, {"runs": []})
