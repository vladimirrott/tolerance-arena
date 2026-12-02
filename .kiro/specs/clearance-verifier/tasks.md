# Implementation Plan

Checkpoint B0. A task turns `[x]` only with an `Evidence:` line. Tool that does each task is logged in `docs/development-log.md`. Each evidence line keeps the result from c2dcb01 (the B0 checkpoint, 2026-11-28) and adds the refreshed state from 2026-11-30, when the three gates passed with 624, 160 and 309 tests (1093 in all, see `docs/progress.md`). Test counts per file below are collected tests; the gates ran them all.

- [x] 1. CV-T01 Independent oracle
  - Implement `oracle.reference_clearance_mm` from spec section 2.3 with strict input checks. Tests first: 2.0 mm and 0.8 mm, bounds, booleans, strings, NaN.
  - _Requirements: CV-03, CV-05_
  Evidence: At c2dcb01: `.venv/bin/python -m pytest -q tests/test_oracle.py`: 25 passed (2.0 mm and 0.8 mm, bounds, booleans, strings, NaN, infinity). Mutants O01, O02, O03 killed by `scripts/mutation_check.py`. Tool: Claude Code. On 2026-11-30: `tests/test_oracle.py` holds 25 tests, passed in `bash scripts/check-fast.sh`; the harness still holds O01 to O03 and its latest run is in `docs/progress.md`.

- [x] 2. CV-T02 Fixture geometry
  - Build pin and obstacle with build123d. Check validity, volume, bounding box and centre against first-principles values with `fixture.check_cylinder`.
  - _Requirements: CV-01_
  Evidence: At c2dcb01: `.venv/bin/python -m pytest -q tests/test_native.py`: 73 passed, including pin and obstacle size, place and tampered-solid rejection. Mutants F01, F02, F03 killed. Tool: Claude Code. On 2026-11-30: `tests/test_native.py` holds 125 tests, passed in `bash scripts/check-geometry.sh` (160 native tests in all); the harness still holds F01 to F03.

- [x] 3. CV-T03 Native distance adapter
  - Direct `BRepExtrema_DistShapeShape` query with emptiness, validity, completion and plausibility checks and witness points.
  - _Requirements: CV-02, CV-06_
  Evidence: At c2dcb01: `.venv/bin/python -m pytest -q tests/test_native.py`: 73 passed, including six injected kernel failures and a positive control. Mutants N01 to N07 killed. Tool: Claude Code. On 2026-11-30: `tests/test_native.py` (125 tests) and `tests/test_relations.py` (5 tests) passed in the geometry gate; the harness now holds N01 to N09, which add the invalid-shape check.

- [x] 4. CV-T04 Verdict rules and fail-closed behaviour
  - `Scenario`, `Settings`, `ClearanceResult`, `classify_clearance`, `evaluate`. Injected failing query, mismatch, ambiguity band at delta = -0.5 mm.
  - _Requirements: CV-03, CV-04, CV-05, CV-06_
  Evidence: At c2dcb01: `.venv/bin/python -m pytest -q tests/test_verify.py`: 64 passed (classification table, injected failing query, mismatch, ambiguity band at delta = -0.5 mm). Mutants V01 to V15 killed. Tool: Claude Code. On 2026-11-30: `tests/test_verify.py` holds 64 tests and `tests/test_verify_invariants.py` 89 more, all passed in the 2026-11-30 gate runs; `arena verify --angle-deg 45 --offset-mm=-0.5` printed `indeterminate` (`within_ambiguity_band`) and exited 2. The harness now holds V01 to V10 and V12 to V17.

- [x] 5. CV-T05 Native agreement and rigid-transform tests
  - Native versus oracle over several poses and offsets, plus common rigid transforms, plus a bounded Hypothesis property.
  - _Requirements: CV-02, CV-03, CV-07_
  Evidence: At c2dcb01: `bash scripts/check-geometry.sh`: 83 native tests passed; `scripts/kernel_error_survey.py`: 925 queries, largest kernel/oracle difference 8.882e-15 mm. Tool: Claude Code. On 2026-11-30: `bash scripts/check-geometry.sh` exit 0, 160 native tests passed (56.23 s, one run); the survey again printed 925 queries and 8.882e-15 mm (8.12 s, one run).

- [x] 6. CV-T06 Finite sweep
  - Grid evaluation, aggregation rules, sampled-scope statement, coarse-grid miss at 45 degrees.
  - _Requirements: CV-08_
  Evidence: At c2dcb01: `.venv/bin/python -m pytest -q tests/test_verify.py`: 64 passed, including the coarse grid (no failure, smallest gap about 8.05 mm) and the grid with 45 degrees (failure, 0.8 mm). Mutants V16, V17 killed. Tool: Claude Code. On 2026-11-30: `arena sweep --angles-deg 0,30,60,90 --offsets-mm=-1.2` printed `no_failure_found` with smallest gap 8.04831268601 mm and exited 0; with 45 added it printed `failure_found`, smallest gap 0.8 mm, and exited 1. The harness holds V16 and V17.

- [x] 7. CV-T07 CLI
  - `verify` and `sweep`, text and JSON, exit codes 0, 1, 2, fresh-process test. (`--in-process` and `doctor` came after B0; see the note at the end.)
  - _Requirements: CV-09_
  Evidence: At c2dcb01: `.venv/bin/python -m pytest -q tests/test_cli.py`: 49 passed, including 6 real-process tests (exit 0, 1, 2 and a fresh-process repeat). Mutants C01 to C08 killed. Tool: Claude Code. On 2026-11-30: `tests/test_cli.py` holds 54 tests and `tests/test_cli_worker.py` 14, passed in the 2026-11-30 gate runs; the harness now holds C01 to C12.

- [x] 8. CV-T08 Checks and handoff
  - `scripts/check-fast.sh`, `scripts/check-geometry.sh`, mutation check, `docs/progress.md`, `docs/development-log.md`, `docs/KIRO_USAGE.md`.
  - _Requirements: CV-10_
  Evidence: At c2dcb01: `bash scripts/check-fast.sh` exit 0 (143 passed, 83 deselected); `bash scripts/check-geometry.sh` exit 0 (83 passed); `scripts/mutation_check.py`: 38 of 38 mutants killed, controls 226 passed. `docs/progress.md`, `docs/development-log.md`, `docs/KIRO_USAGE.md` written. Tool: Claude Code. On 2026-11-30: `bash scripts/check-fast.sh` exit 0 (ruff and format clean, `mypy --strict` clean on 18 source files, 624 passed, 175 deselected); `bash scripts/check-geometry.sh` exit 0 (160 passed); `bash scripts/check-agents.sh` exit 0 (309 passed, all 1093 collected tests belong to a gate). The harness holds 273 mutants and its latest result is in `docs/progress.md`.

- [x] 9. CV-T09 Kiro IDE: native spec review and Correctness run (owner: Kiro IDE, issue 2)
  - Open this spec in Kiro, confirm steering recognition, review the six properties in design.md, add properties 7 and 8, run the linked property tests. Log in `docs/KIRO_USAGE.md`.
  - _Requirements: CV-10_
  Evidence: 2026-12-02, Kiro IDE 1.5.49 (issue 2): the seven steering files, this spec and `AGENTS.md` were opened and listed; the Correctness review kept properties 1 to 6 and added 7 and 8; `tests/test_oracle.py`, `tests/test_native.py` and `tests/test_verify.py` carry the linked property tests. Command and observed output are quoted in `docs/KIRO_USAGE.md` rows K01, K02, K03 and K06. Gates: `bash scripts/check-fast.sh` printed `OK check-fast: 659 tests passed, no native query issued`; `bash scripts/check-geometry.sh` printed `OK check-geometry: 162 native tests passed`.

- [ ] 10. CV-T10 Kiro: register and trigger hooks (owner: Kiro IDE or CLI, pending)
  - Create `.kiro/hooks/*.json` for `scripts/check-fast.sh` and `scripts/check-geometry.sh` in a real session, trigger on a real event, log the run. The git pre-push hook (`.githooks/pre-push`) runs three gates: those two and `scripts/check-agents.sh`.
  - _Requirements: CV-10_

- [x] 11. CV-T11 Kiro IDE: typed verifier and evidence contract (owner: Kiro IDE, issue 7)
  - New `.kiro/specs/typed-verifier/`, `units.py`, `hashing.py`, `models.py`, `arena fixture`, `arena validate-spec`, and `arena verify --spec/--scenario`. The B0 verdict rule stays in `verify.classify_clearance`.
  - _Requirements: CV-10_
  Evidence: 2026-12-02, Kiro IDE 1.5.49, model amazon-ergo (issue 7): the linked property run printed `9 passed in 1.48s`; `bash scripts/check-fast.sh` printed `OK check-fast: 888 tests passed, no native query issued`; `bash scripts/check-geometry.sh` printed `OK check-geometry: 165 native tests passed`; `bash scripts/check-agents.sh` printed `OK check-agents: 332 tests passed; all 1385 collected tests belong to a gate`. `scripts/mutation_check.py --only 'TV[0-9]+'`: `mutants: 97  KILLED=97  SURVIVED=0  CAPPED=0  INVALID=0  BROKEN=0`, controls clean. Details in `.kiro/specs/typed-verifier/tasks.md` and `docs/KIRO_USAGE.md` row K14.

- [x] 12. CV-T12 Supervised worker properties (owner: Kiro IDE, issue 27)
  - Add properties 9 and 10 and their tests in `tests/test_worker.py`: a supervisor failure never gives `satisfied` or `violated`, and the next query after a supervisor failure starts a fresh process. No feature code change.
  - _Requirements: CV-11_
  Evidence: 2026-12-02, Kiro IDE 1.5.49: `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_worker.py -k "property_a_supervisor or property_after"` printed `20 passed, 73 deselected in 9.55s`. Mutants SP01 and SP02 are killed by those tests; the run is quoted in `docs/KIRO_USAGE.md` row K15. Tool: Kiro IDE.

- [x] 13. CV-T13 Doctor property (owner: Kiro IDE, issue 27)
  - Add property 11 and its test in `tests/test_doctor.py`: a report is `ok` only when at least one capability was checked and every check returned `Outcome(ok=True)`; a check that raises or returns another type is `missing`. No feature code change.
  - _Requirements: CV-12_
  Evidence: 2026-12-02, Kiro IDE 1.5.49: `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_doctor.py -k property_a_doctor` printed `1 passed, 46 deselected in 3.43s`. Mutants SP03 and SP04 are killed; quoted in row K15. Tool: Kiro IDE.

- [x] 14. CV-T14 Analyst properties (owner: Kiro IDE, issue 27)
  - Add properties 12 to 14 and their tests: a failed query is stored but not citable (`tests/test_agent_gateway.py`), budget counts are monotone and a refusal charges nothing (`tests/test_agent_budget.py`), and a record holds no credential and no non-finite number (`tests/agents/test_record.py`). No feature code change.
  - _Requirements: CV-13_
  Evidence: 2026-12-02, Kiro IDE 1.5.49: `tests/test_agent_gateway.py -k property_a_failed_query` printed `1 passed, 95 deselected in 2.39s`; `tests/test_agent_budget.py -k property_budget` printed `1 passed, 29 deselected in 0.30s`; `tests/agents/test_record.py -k property_a_recorded` printed `1 passed, 37 deselected in 3.17s`. Mutants SP05 to SP11 are killed; quoted in row K15. Tool: Kiro IDE.

- [x] 15. CV-T15 Kiro IDE: extend the spec to the worker, doctor and analyst (owner: Kiro IDE, issue 27)
  - Write CV-11 to CV-13, design properties 9 to 14, and tasks CV-T12 to CV-T15 through the spec workflow; review the properties in Correctness; run the three gates and the `SP` mutants; log row K15.
  - _Requirements: CV-11, CV-12, CV-13_
  Evidence: 2026-12-02, Kiro IDE 1.5.49: the Correctness review kept candidate 1 and 5, rewrote 2, 3 and 4, dropped none, and added property 11; the literal failing probes are quoted in row K15. Gates: `bash scripts/check-fast.sh` printed `OK check-fast: 711 tests passed, no native query issued`; `bash scripts/check-geometry.sh` printed `OK check-geometry: 162 native tests passed`; `bash scripts/check-agents.sh` printed `OK check-agents: 333 tests passed; all 1211 collected tests belong to a gate`. The `SP` mutant run is quoted in row K15.

## Worker, doctor and analyst

Issue #27 brought the supervised CAD worker, `arena doctor` and the failure analyst into this plan as CV-T12 to CV-T15 and requirements CV-11 to CV-13. The implementation did not change.
