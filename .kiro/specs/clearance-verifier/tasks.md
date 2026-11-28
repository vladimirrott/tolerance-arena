# Implementation Plan

Checkpoint B0. A task turns `[x]` only with an `Evidence:` line. Tool that does each task is logged in `docs/development-log.md`.

- [x] 1. CV-T01 Independent oracle
  - Implement `oracle.reference_clearance_mm` from spec section 2.3 with strict input checks. Tests first: 2.0 mm and 0.8 mm, bounds, booleans, strings, NaN.
  - _Requirements: CV-03, CV-05_
  Evidence: `.venv/bin/python -m pytest -q tests/test_oracle.py`: 25 passed (2.0 mm and 0.8 mm, bounds, booleans, strings, NaN, infinity). Mutants O01, O02, O03 killed by `scripts/mutation_check.py`. Tool: Claude Code.

- [x] 2. CV-T02 Fixture geometry
  - Build pin and obstacle with build123d. Check validity, volume, bounding box and centre against first-principles values.
  - _Requirements: CV-01_
  Evidence: `.venv/bin/python -m pytest -q tests/test_native.py`: 73 passed, including pin and obstacle size, place and tampered-solid rejection. Mutants F01, F02, F03 killed. Tool: Claude Code.

- [x] 3. CV-T03 Native distance adapter
  - Direct `BRepExtrema_DistShapeShape` query with completion and plausibility checks and witness points.
  - _Requirements: CV-02, CV-06_
  Evidence: `.venv/bin/python -m pytest -q tests/test_native.py`: 73 passed, including six injected kernel failures and a positive control. Mutants N01 to N07 killed. Tool: Claude Code.

- [x] 4. CV-T04 Verdict rules and fail-closed behaviour
  - `Scenario`, `ClearanceResult`, `classify`, `evaluate`. Injected failing query, mismatch, ambiguity band at delta = -0.5 mm.
  - _Requirements: CV-03, CV-04, CV-05, CV-06_
  Evidence: `.venv/bin/python -m pytest -q tests/test_verify.py`: 64 passed (classification table, injected failing query, mismatch, ambiguity band at delta = -0.5 mm). Mutants V01 to V15 killed. Tool: Claude Code.

- [x] 5. CV-T05 Native agreement and rigid-transform tests
  - Native versus oracle over several poses and offsets, plus common rigid transforms, plus a bounded Hypothesis property.
  - _Requirements: CV-02, CV-03, CV-07_
  Evidence: `bash scripts/check-geometry.sh`: 83 native tests passed; `scripts/kernel_error_survey.py`: 925 queries, largest kernel/oracle difference 8.882e-15 mm. Tool: Claude Code.

- [x] 6. CV-T06 Finite sweep
  - Grid evaluation, aggregation rules, sampled-scope statement, coarse-grid miss at 45 degrees.
  - _Requirements: CV-08_
  Evidence: `.venv/bin/python -m pytest -q tests/test_verify.py`: 64 passed, including the coarse grid (no failure, smallest gap about 8.05 mm) and the grid with 45 degrees (failure, 0.8 mm). Mutants V16, V17 killed. Tool: Claude Code.

- [x] 7. CV-T07 CLI
  - `verify` and `sweep`, text and JSON, exit codes 0, 1, 2, fresh-process test.
  - _Requirements: CV-09_
  Evidence: `.venv/bin/python -m pytest -q tests/test_cli.py`: 49 passed, including 6 real-process tests (exit 0, 1, 2 and a fresh-process repeat). Mutants C01 to C08 killed. Tool: Claude Code.

- [x] 8. CV-T08 Checks and handoff
  - `scripts/check-fast.sh`, `scripts/check-geometry.sh`, mutation check, `docs/progress.md`, `docs/development-log.md`, `docs/KIRO_USAGE.md`.
  - _Requirements: CV-10_
  Evidence: `bash scripts/check-fast.sh` exit 0 (143 passed, 83 deselected); `bash scripts/check-geometry.sh` exit 0 (83 passed); `scripts/mutation_check.py`: 38 of 38 mutants killed, controls 226 passed. `docs/progress.md`, `docs/development-log.md`, `docs/KIRO_USAGE.md` written. Tool: Claude Code.

- [ ] 9. CV-T09 Kiro IDE: native spec review and Correctness run (owner: Kiro IDE, pending)
  - Open this spec in Kiro, confirm steering recognition, review the six properties in design.md, run the linked property tests. Log in `docs/KIRO_USAGE.md`.
  - _Requirements: CV-10_

- [ ] 10. CV-T10 Kiro: register and trigger hooks (owner: Kiro IDE or CLI, pending)
  - Create `.kiro/hooks/*.json` for `scripts/check-fast.sh` and `scripts/check-geometry.sh` in a real session, trigger on a real event, log the run.
  - _Requirements: CV-10_
