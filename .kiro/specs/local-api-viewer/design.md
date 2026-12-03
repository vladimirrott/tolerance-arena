# Design Document

## Overview

`src/tolerance_arena/api.py` holds a small router, the framework-free handlers, the run registry
and a `ThreadingHTTPServer` bound to `127.0.0.1`. The handlers return the same `ApiResponse`
shape as `omissions_api.py` (decoded JSON in, status and JSON body out), and the router mounts the
two omission routes. The server serves the built web app from the same origin. Evidence files
under the run directory are the only store.

The web app in `web/` keeps the issue 49 scaffold: Vite, React, TypeScript, Three.js, Cloudscape,
the tokens file, the typed manifest parser and matrix-only placement. It gains API controls and
panels. It never computes a verdict.

## Architecture

```mermaid
flowchart LR
    CLI["arena serve"] --> SRV["ThreadingHTTPServer 127.0.0.1"]
    SRV --> ROUTER["api.dispatch: method and path"]
    ROUTER --> RUNS["POST /api/v1/runs"]
    ROUTER --> STATUS["GET run status"]
    ROUTER --> FINDINGS["GET findings"]
    ROUTER --> REPLAY["POST replay"]
    ROUTER --> CANCEL["POST cancel"]
    ROUTER --> ART["GET artifact"]
    ROUTER --> EVAL["POST evaluate"]
    ROUTER --> OMIT["omissions_api.dispatch"]
    RUNS --> REG[("run directory: run.json, result.json, ledger.json, bundle, meshes")]
    RUNS --> VERIFY["verify.evaluate"]
    RUNS --> SEARCH["search.run_search"]
    SEARCH --> EVIDENCE["evidence.write_bundle"]
    FINDINGS --> REG
    REPLAY --> REPLAYMOD["replay.replay_bundle and the replay comparison"]
    EVAL --> VERIFY
    EVAL --> TYPED["evidence.typed_verification"]
    SRV --> WEB["web/dist static files"]
```

Covers LAV-01 to LAV-13.

## Components and interfaces

- `api.ApiApp`: owns the run registry, the measure function, the evaluate rate limiter and the
  in-flight set. `dispatch(method, path, payload, *, client, headers)` returns an `ApiResponse` or
  a `FileResponse`. It is the only entry the HTTP handler calls.
- `api.RunRegistry`: creates a run directory, writes `run.json` atomically, lists runs and loads
  them again at start. A run record names its kind, request, status, fixture units and bounds, and
  artifact map. Covers LAV-02, LAV-03 and LAV-07.
- `api.run_fixture(run, measure)`: validates the pose, calls `verify.evaluate`, builds the typed
  result with `evidence.typed_verification`, writes `result.json`, exports the measured pose with
  `meshes.export_meshes` into `meshes/`, and updates the record. Covers LAV-02 and LAV-11.
- `api.run_search(run, measure)`: builds `SearchSpace`, `SearchBudget` and `SearchLedger` as the
  CLI does, calls `search.run_search(..., should_stop=cancel_event.is_set)`, writes the bundle
  through `evidence.write_bundle` when a violation is confirmed, and exports the finding pose.
  Covers LAV-02 and LAV-05.
- `api.findings(run)`: reads `result.json` or `ledger.json` and returns only stored values.
  Covers LAV-03.
- `api.replay(run, measure)`: calls `replay.replay_bundle` for a search bundle and the replay
  comparison for a stored verification. Covers LAV-04.
- `api.artifact(run, name)`: checks a plain listed name, rejects links and resolves the file
  inside the run directory. Covers LAV-06.
- `api.evaluate(payload, client)`: validates the pose before any query, applies the token bucket
  and the one-in-flight rule, calls `verify.evaluate` and returns
  `evidence.typed_verification`. Covers LAV-09.
- `api.make_server(app, port)`: the `ThreadingHTTPServer`, the Host and Origin checks, the body cap
  and the static web handler. Covers LAV-01 and LAV-08.
- `api.fixture_document()`: the fixture name, pair, angle and offset bounds, requirement and
  numerical settings from `verify` and `oracle`. The web units panel renders it.
- `cli.py`: the `serve` command. The host is fixed to `127.0.0.1`; the port and run directory are
  arguments.
- `web/src/api/client.ts`: same-origin `api/v1` URLs through the existing `assetUrl` check, JSON
  parsing and named errors. Covers LAV-12.
- `web/src/App.tsx`: the run, replay and export controls, polling, the units and bounds panel, the
  findings and the witness points. It renders only API values. Covers LAV-11.
- `web/src/scene/createScene.ts`: a `setWitnessPoints` method transforms each witness point by
  the manifest matrix and adds a marker. Covers LAV-11 and LAV-12.
- `scripts/evaluate_latency.py`: the 200 request measurement. Covers LAV-10.

## Data models

A run record is JSON:

```json
{
  "schema_version": "1",
  "run_id": "run-<12 hex>",
  "kind": "verify or search",
  "status": "running, completed, cancelled, failed or interrupted",
  "request": {"angle_deg": 45.0, "offset_mm": -1.2},
  "fixture": {"name": "rotating_pin_v1", "angle_bounds_deg": [0, 90],
               "offset_bounds_mm": [-1.2, 1.2], "minimum_clearance_mm": 1.5,
               "oracle_tolerance_mm": 0.00001, "ambiguity_band_mm": 0.00001,
               "checked_pair": ["pin", "obstacle"]},
  "artifacts": {"result.json": "result.json", "mesh-manifest.json": "meshes/manifest.json",
                 "pin.glb": "meshes/pin.glb", "obstacle.glb": "meshes/obstacle.glb"},
  "result_id": "<sha256> or null",
  "search_status": "completed, exhausted, cancelled or null",
  "error": null
}
```

`result.json` for a verification is a typed `VerificationResult`, so it carries `result_id`,
`policy_hash`, `design_hash`, `scenario`, `execution`, `query`, `constraints`, `scope` and
`verifier`. A search run keeps `bundle/` with the evidence files and `ledger.json`.

`ApiResponse` is `omissions_api.ApiResponse`. `FileResponse` carries status, bytes and content
type. Errors are `{"error": {"code": ..., "message": ...}}`.

The evaluate response is `{"result": <VerificationResult>}`. A rejected pose is 422
`invalid_pose`. A rate or in-flight refusal is 429 `rate_limited` or `query_in_flight`.

## Correctness properties

Written for the Kiro IDE Correctness workflow. Each property has a linked ordinary pytest or
Vitest test.

**Property 1: An artifact name cannot leave the run.** For any artifact name with a path
separator, a `..`, a symlink target, an unlisted name or a missing file, the handler refuses it,
and every served path resolves inside the run directory. **Validates: Requirements LAV-06**

**Property 2: A restarted registry is the run directory.** For any run directory with a valid
`run.json`, a new registry lists the same run; a stored `running` state becomes `interrupted`, and
a stored terminal result is restored. **Validates: Requirements LAV-07**

**Property 3: A cross-origin caller gets nothing.** For any Host other than the server origin, or
any Origin other than the server origin, the server refuses the request and no response carries
`Access-Control-Allow-Origin`. **Validates: Requirements LAV-08**

**Property 4: Evaluate returns only the engine result.** For any finite in-bounds pose, the
response equals the typed verification of `verify.evaluate` for that pose; for an out-of-bounds,
non-finite, boolean or string pose, no measure call occurs and the response names the reason. A
failed query returns `indeterminate` with no distance. **Validates: Requirements LAV-09**

**Property 5: One client cannot overlap or flood evaluate.** For any client at the rate limit, a
further request is refused, and while one query is in flight a second request from that client is
refused; the slot is released after the query. **Validates: Requirements LAV-09**

**Property 6: Replay uses the stored evidence.** For any run with a bundle or a stored
verification, the replay route calls the replay module and returns its comparison; a run without
evidence is an error. **Validates: Requirements LAV-04**

**Property 7: The viewer draws API values and computes no verdict.** For any API response, the
page renders the returned verdict and numbers with units, and no code path compares a gap with the
threshold to derive a verdict. **Validates: Requirements LAV-11**

**Property 8: Witness placement is the manifest matrix only.** For any witness point, the scene
marker position equals the manifest matrix applied to the point, with no second conversion.
**Validates: Requirements LAV-12**

## Error handling

- Invalid run or evaluate input: 422 with a reason, before a kernel query.
- Unknown run: 404. Terminal cancel: 409. Unknown path: 404. Wrong method: 405.
- Invalid JSON: 400. Body over the cap: 413. Bad Host or Origin: 403. Missing Host: 400.
- Rate or in-flight refusal: 429. A failed engine query: a 200 result that is `indeterminate`.
- A run thread exception: the run status becomes `failed` with a reason code and no result is
  invented.

## Testing strategy

Tests are written before the implementation and watched failing. `tests/test_api.py` uses a fake
measure function and a temporary run directory. It needs no kernel and no network. One HTTP test
uses `@pytest.mark.allow_network` on loopback to check the real server, Host, Origin, the body cap
and the absence of the CORS header. A native test in `tests/test_api_native.py` runs the real
fixture through the handlers.

- Run and status: fixture verification writes a typed result and artifacts; an invalid pose
  starts no measure call; a missing run is 404.
- Search and cancel: a fake measure finds a violation, the bundle is written, `should_stop` ends
  the run `cancelled`, and the ledger is the source after a restart.
- Findings: values equal the stored result; no finding is synthesized; a tampered result is an
  error.
- Replay: a bundle replay calls the replay module and a stored verification replays through the
  comparison rule.
- Artifact scoping: path separators, `..`, a symlink, an unlisted name and a missing file are
  refused; a listed file is served.
- Restart: a new registry lists an old run, a stale `running` becomes `interrupted`, and a
  completed result is restored.
- Cross-origin and limits: Host and Origin refusals, no CORS header, the body cap and 405.
- Evaluate: the response equals `evidence.typed_verification` for the pose, invalid input makes
  no measure call, the rate limiter and the in-flight slot are tested with an injected clock, and
  a failed query stays `indeterminate`.
- Web: run, replay and export controls, units on every value, a response whose verdict and gap
  disagree is rendered as returned, API URLs stay same-origin, and witness points use the
  manifest matrix.

`tests/test_repo_contract.py` registers `local-api-viewer`. `scripts/mutation_check.py` gains the
`AP` mutants with `tests/test_api.py` as their scope. `scripts/check-web.sh` keeps its typecheck,
build and test gate and its count rises above 45.

## Decisions

- The decided reading of "FastAPI routes" is a standard library server and framework-free
  handlers. It adds no dependency and keeps the engine offline.
- A run directory is the database. `run.json` is the API index, `result.json` is the typed
  verification, and `ledger.json` plus `bundle/` hold a search.
- A verification replay re-measures the stored scenario through `verify.evaluate` and uses the
  replay comparison rule, because a single verification has no counterexample bundle. The replay
  logic stays in `replay.py`.
- The evaluate route returns the typed verification, so every value carries a result ID. It never
  substitutes the oracle when the kernel fails.
- Client identity for the rate limit and the in-flight slot is the loopback peer address. The
  server binds loopback only.
- The web app is served at `/` and the API at `/api/v1` from the same origin. `assetUrl` resolves
  the relative API path and refuses another origin.
- Witness markers use the manifest matrix. There is no second CAD-to-view conversion.