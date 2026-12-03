# Implementation Plan

Issue 11, the local API and the evidence viewer. A task turns `[x]` only with an `Evidence:` line
holding the command and the observed result. Tool: Kiro IDE 1.5.49, model amazon-ergo, 2026-12-03,
offline except `gh issue view 11`.

- [x] 1. LAV-T01 Register the spec and the server decision
  - Write this spec, register `local-api-viewer` in `tests/test_repo_contract.py`, and record the
    decided reading of "FastAPI routes" as a standard library server with framework-free
    handlers.
  - _Requirements: LAV-01_
  Evidence: `bash scripts/check-fast.sh` ran `tests/test_repo_contract.py` with the new
  `local-api-viewer` entry and printed `OK check-fast: 1772 tests passed, no native query issued`.
  The requirements, design and tasks files exist under `.kiro/specs/local-api-viewer/`.

- [x] 2. LAV-T02 Run registry, fixture verification and status
  - Test first: fixture run writes a typed result and artifacts, invalid input starts no query,
    status and missing run. Implement the registry, `POST /runs`, status and restart recovery.
  - _Requirements: LAV-02, LAV-03, LAV-07_
  Evidence: `tests/test_api.py` failed at collection with
  `ImportError: cannot import name 'api'`. After the implementation,
  `.venv/bin/python -m pytest tests/test_api.py -q -p no:cacheprovider` printed
  `32 passed`, including `test_a_fixture_run_writes_a_typed_result_status_and_findings`,
  `test_invalid_run_input_is_rejected_before_any_query`,
  `test_status_and_findings_of_a_missing_run_are_404` and
  `test_a_restarted_registry_rebuilds_runs_and_marks_stale_running_interrupted`.

- [x] 3. LAV-T03 Search runs, findings and cancellation
  - Test first: a fake-measure search writes a bundle and findings, cancel sets `should_stop`,
    a terminal cancel is 409. Implement the search run path and findings from the ledger.
  - _Requirements: LAV-02, LAV-03, LAV-05_
  Evidence: `test_a_search_writes_a_bundle_findings_and_replays` checks `bundle/`, the ledger
  findings and `replay_bundle`; `test_cancel_stops_a_running_search_and_a_terminal_cancel_is_409`
  checks `cancelled`, `search_status: cancelled` and the 409. Both pass in the 32.

- [x] 4. LAV-T04 Replay and artifact scoping
  - Test first: bundle replay, verification replay, traversal, symlink, unlisted and missing
    artifacts. Implement replay and artifact handlers.
  - _Requirements: LAV-04, LAV-06_
  Evidence: `test_a_fixture_run_replays_through_the_replay_comparison`,
  `test_artifacts_are_listed_plain_files_and_never_leave_the_run`,
  `test_an_artifact_map_cannot_point_outside_the_run` and
  `test_replay_of_a_run_without_evidence_is_an_error` pass. `VW01` and `VW02` are killed by the
  artifact tests.

- [x] 5. LAV-T05 Evaluate route and its limits
  - Test first: engine-only result, invalid pose makes no query, failed query stays
    `indeterminate`, rate limit and one in-flight query. Implement the route.
  - _Requirements: LAV-09_
  Evidence: `test_evaluate_returns_the_typed_engine_result`, the ten invalid payloads of
  `test_evaluate_rejects_bad_input_without_a_query`,
  `test_a_failed_engine_query_is_indeterminate_and_never_the_oracle`,
  `test_evaluate_is_rate_limited_per_client` and
  `test_evaluate_allows_only_one_query_in_flight_per_client` pass. `VW07`, `VW08`, `VW13`,
  `VW15`, `VW16` and `VW19` are killed.

- [x] 6. LAV-T06 HTTP server, cross-origin limits and the CLI
  - Test first: Host and Origin refusals, no CORS header, body cap, 405, the real loopback server.
    Implement `make_server`, static serving and `arena serve`.
  - _Requirements: LAV-01, LAV-08_
  Evidence: `test_the_real_loopback_server_enforces_origin_body_and_method_limits` and
  `test_the_server_serves_the_built_web_app_from_the_same_origin` pass on loopback, and
  `test_cli_serve_uses_loopback_a_port_and_a_run_directory` passes. `VW03`, `VW04`, `VW05`,
  `VW06`, `VW14`, `VW21` and `VW22` are killed. `arena serve --port 0 --run-dir runs/proof11`
  printed `ToleranceArena local API on http://127.0.0.1:41009 (run directory runs/proof11)`.

- [x] 7. LAV-T07 Web controls, units and bounds, witness alignment
  - Test first: run, replay and export controls, units, a response rendered as returned, API URL
    origin and the witness matrix. Implement the web panels and scene markers.
  - _Requirements: LAV-11, LAV-12_
  Evidence: `bash scripts/check-web.sh` printed
  `OK check-web: 55 tests passed, typecheck and build clean`, up from 45.
  `web/tests/workbench.test.tsx` runs a pose, renders `0.8 mm`, `1.5 mm`, `45 deg`, `-1.2 mm`,
  the result id and the witness points, renders a `violated` verdict beside a `9.9 mm` gap as
  returned, replays and lists the export links. `web/tests/witness.test.ts` checks
  `transformPoint([1000,2000,3000])` equals the manifest matrix applied to the point, `(1,3,-2)`.
  Headless Chrome 158 measured `scrollWidth/innerWidth` 1425/1440 and 390/390 in both themes.

- [x] 8. LAV-T08 Latency, real HTTP proof and logs
  - Measure at least 200 evaluate requests, record p50, p95 and max, run the fixture through
    `arena serve`, load the built app in headless Chrome when available, add the `AP` mutants,
    run the four gates, and write row K41.
  - _Requirements: LAV-10, LAV-13_
  Evidence: `scripts/evaluate_latency.py` sent 200 requests per run on one loopback client. Two
  final runs gave p50 20.888 ms and 19.323 ms, p95 31.416 ms and 24.591 ms, max 254.055 ms and
  229.584 ms. The real run `run-61a9cefc0b3c` returned `violated` at 0.7999999999999959 mm,
  replay `match` with difference 0.0, the `result.json` artifact and the same evaluate result id.
  The mutation run printed `mutants: 22  KILLED=22  SURVIVED=0  CAPPED=0  INVALID=0  BROKEN=0`,
  controls clean. Gates: 1772 fast, 203 geometry, 422 agents, 55 web. Row K41 records the
  session.