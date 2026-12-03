# Requirements Document

## Introduction

Issue 11 adds the local API and the evidence viewer. A standard library HTTP server on
`127.0.0.1` exposes run, status, findings, replay, cancel, artifact and evaluate routes under
`/api/v1`, and the React viewer gains run, replay, export, units and bounds controls. Evidence
files stay the source of truth. The viewer shows only validated evidence and computes no verdict.

The issue says "FastAPI routes". The repository has no FastAPI in `uv.lock` and the engine must
install and run offline, so the decided reading is a standard library
`http.server.ThreadingHTTPServer` that calls framework-free handlers, the shape
`src/tolerance_arena/omissions_api.py` already uses. No dependency is added. The route list, the
evaluate route and the acceptance criteria stay as the issue writes them.

The evaluate route supports the motion layer of issue 26. The latency is measured over real HTTP
before any text claims live scrubbing.

## Requirements

### Requirement LAV-01: Local standard library server and CLI

**User Story:** As an engineer, I want one local command that serves the API and the built viewer,
so that I can inspect a run without a cloud service or a new dependency.

#### Acceptance Criteria

1. WHEN `arena serve` starts THE SYSTEM SHALL bind `127.0.0.1` only, take a port and a run
   directory, and serve the built web app and the `/api/v1` routes from the same origin.
2. WHEN the server handles a request THE SYSTEM SHALL call framework-free handlers that take
   decoded JSON and return a status and a JSON body, and SHALL add no dependency to
   `pyproject.toml`, `uv.lock`, `web/package.json` or `web/package-lock.json`.
3. THE SYSTEM SHALL use polling only and SHALL open no websocket.

### Requirement LAV-02: Run creation and status

**User Story:** As an engineer, I want to start the fixture verification or a bounded search for a
specification, so that the same verifier the CLI uses produces the run.

#### Acceptance Criteria

1. WHEN a client sends `POST /api/v1/runs` with a fixture pose THE SYSTEM SHALL run
   `verify.evaluate` for that pose and record the run.
2. WHEN a client sends `POST /api/v1/runs` with a specification document THE SYSTEM SHALL run
   `search.run_search` with the specification bounds, seed and budget as the CLI does, and write
   the counterexample bundle through `evidence.write_bundle` when a violation is confirmed.
3. WHEN a client sends `GET /api/v1/runs/<id>/status` THE SYSTEM SHALL return the run state,
   the request, the fixture units and bounds, and the artifact names, and SHALL return 404 for an
   unknown run.
4. IF the run input is invalid THE SYSTEM SHALL reject it with a reason and SHALL start no kernel
   query.

### Requirement LAV-03: Findings come from stored evidence

**User Story:** As an engineer, I want the findings of a run read back from its evidence files,
so that the API never invents a result.

#### Acceptance Criteria

1. WHEN a client sends `GET /api/v1/runs/<id>/findings` THE SYSTEM SHALL read the stored result or
   ledger and return the findings with scenario, verdict, measured distance, threshold, witness
   points, reason codes and result ID.
2. WHEN a run has no confirmed violation THE SYSTEM SHALL return an empty findings list and the
   run conclusion, and SHALL NOT report `no_failure_found` as a safety claim.
3. IF the stored evidence is missing or invalid THE SYSTEM SHALL return an error and SHALL NOT
   synthesize a finding.

### Requirement LAV-04: Replay through the evidence contract

**User Story:** As an engineer, I want to replay a run offline, so that a second measurement
confirms the stored result.

#### Acceptance Criteria

1. WHEN a client sends `POST /api/v1/runs/<id>/replay` for a search run THE SYSTEM SHALL call
   `replay.replay_bundle` on the stored counterexample and return the comparison.
2. WHEN a client sends `POST /api/v1/runs/<id>/replay` for a fixture verification THE SYSTEM SHALL
   re-measure the stored scenario with `verify.evaluate` and compare the verdict and distance
   through the replay comparison rule.
3. IF a run has no replayable evidence THE SYSTEM SHALL return an error with a reason.

### Requirement LAV-05: Cancellation

**User Story:** As an engineer, I want to cancel a running search, so that a long run stops
without spending the remaining budget.

#### Acceptance Criteria

1. WHEN a client sends `POST /api/v1/runs/<id>/cancel` for a running search THE SYSTEM SHALL set
   the `should_stop` signal of `search.run_search` and the run SHALL end `cancelled`.
2. IF the run is unknown THE SYSTEM SHALL return 404, and IF the run is already terminal THE
   SYSTEM SHALL return 409 with its state.

### Requirement LAV-06: Artifact scoping

**User Story:** As an engineer, I want to download only the files a run lists, so that the API
cannot read another file.

#### Acceptance Criteria

1. WHEN a client sends `GET /api/v1/runs/<id>/artifacts/<name>` THE SYSTEM SHALL serve only a name
   listed in that run's artifact map.
2. IF the name holds a path separator, `..`, a symlink, an unlisted name or a missing file THE
   SYSTEM SHALL refuse it, and the resolved path SHALL stay inside the run directory.

### Requirement LAV-07: Restart recovery

**User Story:** As an engineer, I want a restarted server to list the earlier runs, so that the
evidence directory is the only database.

#### Acceptance Criteria

1. WHEN the server starts THE SYSTEM SHALL rebuild the run registry from the run directory.
2. WHEN a stored run was `running` when the server stopped THE SYSTEM SHALL mark it
   `interrupted`, and WHEN stored evidence shows a terminal result THE SYSTEM SHALL restore that
   state.

### Requirement LAV-08: Cross-origin and request limits

**User Story:** As an engineer, I want the local server to refuse a cross-origin caller and an
oversized body, so that a web page cannot drive the verifier.

#### Acceptance Criteria

1. THE SYSTEM SHALL send no `Access-Control-Allow-Origin` header.
2. WHEN the `Host` header is not the server origin THE SYSTEM SHALL refuse the request, and WHEN
   an `Origin` header is present and is not the server origin THE SYSTEM SHALL refuse the request.
3. IF the request body is larger than the configured cap THE SYSTEM SHALL reject it with 413, and
   IF the JSON is invalid THE SYSTEM SHALL reject it with 400.
4. WHEN a known path receives another method THE SYSTEM SHALL return 405.

### Requirement LAV-09: Evaluate one pose

**User Story:** As an engineer, I want one measured result for one pose, so that the motion layer
can draw a real gap.

#### Acceptance Criteria

1. WHEN a client sends `POST /api/v1/evaluate` with a finite pose inside the fixture bounds THE
   SYSTEM SHALL return the result record that `verify.evaluate` and
   `evidence.typed_verification` produced for that pose, including its result ID.
2. IF the pose is out of bounds, non-finite, a boolean or a string THE SYSTEM SHALL reject it with
   a reason and SHALL run no kernel query.
3. IF a client exceeds the rate limit or already has one query in flight THE SYSTEM SHALL reject
   the request with 429 and a reason.
4. THE SYSTEM SHALL return no distance, witness point or verdict that the engine did not compute.
5. IF the engine query fails THE SYSTEM SHALL return the `indeterminate` result the verifier
   produced, not a value from the oracle.

### Requirement LAV-10: Evaluate latency is measured before a live claim

**User Story:** As a maintainer, I want measured HTTP latency for the evaluate route, so that no
text claims live scrubbing before the evidence exists.

#### Acceptance Criteria

1. WHEN the latency script runs against a real server THE SYSTEM SHALL send at least 200 requests
   from one client with nominal and near-failure poses and report p50, p95 and max in
   milliseconds.
2. WHEN the numbers are recorded THE SYSTEM SHALL name the script, the command and the values in
   `docs/progress.md`.
3. THE repository text SHALL NOT claim live scrubbing before that record exists.

### Requirement LAV-11: Workbench run, replay and export controls

**User Story:** As an engineer, I want to run, inspect, replay and export from the web page, so
that I can review a measured failure without a terminal.

#### Acceptance Criteria

1. WHEN the web app runs THE SYSTEM SHALL show a units and bounds panel, a run control, a replay
   control and an export control.
2. WHEN a run completes THE SYSTEM SHALL show the stored verdict, gap, threshold, witness points,
   reason codes and result ID from the API, with a unit on every number.
3. THE SYSTEM SHALL compute no verdict and SHALL show no number the API did not return; a missing
   value reads `none`.
4. WHEN a run has meshes THE SYSTEM SHALL load them through the artifact routes and place them
   with the manifest matrix only.

### Requirement LAV-12: Witness alignment, same-origin and offline web

**User Story:** As an engineer, I want the witness points to sit on the meshes, so that the 3D
view shows the measured contact.

#### Acceptance Criteria

1. WHEN witness points are drawn THE SYSTEM SHALL transform them by the manifest CAD-to-view
   matrix and by no other conversion.
2. WHEN the web source is scanned THE SYSTEM SHALL contain no absolute `http` URL and no
   cross-origin fetch, and every API and artifact URL SHALL resolve to the document origin.
3. WHEN `scripts/check-web.sh` runs THE SYSTEM SHALL typecheck, build and test, fail on zero
   tests, and raise the test count above the issue 49 baseline of 45.

### Requirement LAV-13: Gates, mutants and evidence

**User Story:** As a maintainer, I want every guard killed by a mutant and the gates green, so
that the new surface is tested.

#### Acceptance Criteria

1. WHEN the Python gates run THE SYSTEM SHALL keep `check-fast.sh`, `check-geometry.sh`,
   `check-agents.sh` and `check-web.sh` green without lowering a `MIN_TESTS` floor.
2. WHEN `scripts/mutation_check.py` runs with the `AP` prefix THE SYSTEM SHALL kill every mutant
   with a named test.
3. WHEN the work lands THE SYSTEM SHALL record a real HTTP run, the replay output, the latency
   numbers and row K41 in `docs/KIRO_USAGE.md`, and SHALL state when the image tool cannot render
   a screenshot.

## Proof

The `local-api-viewer` spec with its Correctness review, the Python and web tests, the `AP`
mutants, a real run through `arena serve` with quoted status, findings, replay, artifact and
evaluate output, the headless Chrome CDP layout measurement when Chrome is available, the latency
record in `docs/progress.md`, and row K41 in `docs/KIRO_USAGE.md`.