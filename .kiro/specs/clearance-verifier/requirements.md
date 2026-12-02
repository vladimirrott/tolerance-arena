# Requirements Document

## Introduction

The clearance verifier is checkpoint B0 of ToleranceArena. It measures the surface-to-surface gap between two cylinders of the `rotating_pin_v1` fixture with a real OCCT B-rep query, checks the number against an independent analytic oracle, and turns it into a verdict against a 1.5 mm requirement. It checks one pair, `pin` and `obstacle`, and makes no claim about anything else.

Fixture, from `docs/community-spec.md` section 2.3: pin radius 2 mm, height 8 mm over z = 0 to 8 mm, orbit radius 40 mm about +Z, angle q from 0 to 90 degrees. Obstacle radius 2 mm over the same z interval, centre at polar radius 46 mm + δ and 45 degrees, with radial offset δ from -1.2 mm to +1.2 mm. Known values: gap 2.0 mm at q = 45, δ = 0, and 0.8 mm at q = 45, δ = -1.2.

Non-goals of the B0 checkpoint: generic assembly import, STEP or GLB export, general collision or containment, joint graphs, optimization, evidence bundles, replay files, API, frontend, database, repair, Docker. The supervised worker, `arena doctor` and the failure analyst were built after B0; the last section of this file says where they stand.

## Requirements

### Requirement CV-01: Fixture geometry

**User Story:** As a mechanical engineer, I want the pin and obstacle built as real solids with the stated dimensions, so that every measurement refers to the fixture I read about.

#### Acceptance Criteria

1. WHEN a scenario with angle q and offset δ is evaluated THE SYSTEM SHALL build the pin as a solid cylinder of radius 2 mm and height 8 mm over z = 0 to 8 mm, centred 40 mm from the origin and rotated by q about the +Z axis through the origin.
2. WHEN the same scenario is evaluated THE SYSTEM SHALL build the obstacle as a solid cylinder of radius 2 mm over the same z interval, centred at polar radius 46 mm + δ and 45 degrees.
3. WHEN a solid is built THE SYSTEM SHALL confirm that it is valid and that its volume, axial interval, width and centre match the fixture definition before any distance is measured.

### Requirement CV-02: Native distance measurement

**User Story:** As a mechanical engineer, I want the gap measured by the CAD kernel, so that the verdict rests on B-rep geometry and not on a formula.

#### Acceptance Criteria

1. WHEN both solids exist THE SYSTEM SHALL run an OCCT B-rep minimum-distance query between them and record the distance and the witness points of the completed query.
2. IF a shape is empty or invalid, or the query is not done, raises an error, reports no solution, or returns a non-finite or negative distance THEN THE SYSTEM SHALL report the measurement as failed and give a machine-readable reason code.

### Requirement CV-03: Independent analytic oracle

**User Story:** As a reviewer, I want an independent formula to check the kernel, so that a wrong construction or a kernel fault shows up.

#### Acceptance Criteria

1. WHEN a scenario is evaluated THE SYSTEM SHALL compute the analytic reference gap with code that imports no geometry or CAD module.
2. WHEN the native distance and the reference gap differ by more than 1e-5 mm THE SYSTEM SHALL return an indeterminate verdict with reason code `native_reference_mismatch`.
3. WHEN a native query fails THE SYSTEM SHALL NOT replace the measurement with the reference value.

### Requirement CV-04: Verdict classification

**User Story:** As an engineer, I want a clear verdict against the 1.5 mm requirement, so that I know when a pose violates it and when the numbers are too close to call.

#### Acceptance Criteria

1. WHEN the native distance d is below 1.5 mm minus the ambiguity band of 1e-5 mm THE SYSTEM SHALL return `violated` with reason code `clearance_below_minimum`, and with reason code `relation_unclassified` as well when the relation is `unknown`.
2. WHEN d is above 1.5 mm plus the band, the kernel and the oracle agree, and the relation is `separated` THE SYSTEM SHALL return `satisfied`.
3. WHEN d lies in the closed interval from 1.5 mm minus the band to 1.5 mm plus the band THE SYSTEM SHALL return `indeterminate` with reason code `within_ambiguity_band`.
4. WHEN d exceeds the comparison tolerance of 1e-5 mm and the kernel reports no inclusion of one solid in the other THE SYSTEM SHALL report relation `separated`, and otherwise relation `unknown`.
5. WHEN d is above 1.5 mm plus the band but the relation is not `separated` THE SYSTEM SHALL return `indeterminate` with reason code `relation_unclassified`.

### Requirement CV-05: Input validation

**User Story:** As a user, I want bad input refused with an error, so that a typo never produces a passing result.

#### Acceptance Criteria

1. WHEN an angle lies outside 0 to 90 degrees or an offset lies outside -1.2 to +1.2 mm THE SYSTEM SHALL reject the scenario before any CAD work and report invalid input.
2. WHEN an input is NaN, infinite, a boolean or a string THE SYSTEM SHALL reject it without coercion.
3. WHEN a scenario is rejected THE SYSTEM SHALL NOT report a satisfied verdict for it.

### Requirement CV-06: Failed queries fail closed

**User Story:** As a reviewer, I want every kernel failure to stay visible, so that a broken measurement cannot pass as a safe one.

#### Acceptance Criteria

1. WHEN the native query fails, including a failure that the worker supervisor detects, THE SYSTEM SHALL return an indeterminate verdict with reason code `kernel_query_failed`, no measured distance and the specific failure code in `native_error`.
2. WHEN a verdict is not `satisfied` THE SYSTEM SHALL NOT report the run as passing at any level, including the CLI exit status.
3. WHEN a measurement cannot be judged THE SYSTEM SHALL return an indeterminate verdict with the reason code for its kind: `kernel_query_failed` for a kernel or worker failure, `fixture_check_failed` for a built solid that does not match the fixture, and `implausible_distance` for a distance that is not a finite number.

### Requirement CV-07: Rigid-transform invariance

**User Story:** As a reviewer, I want the measurement to ignore where the pair sits in space, so that I trust the adapter and the frame handling.

#### Acceptance Criteria

1. WHEN the same rigid transform is applied to both solids THE SYSTEM SHALL measure the same distance within 1e-5 mm.

### Requirement CV-08: Finite sampled sweep

**User Story:** As an engineer, I want to sweep a grid of poses and offsets, so that I see where the requirement fails and what the grid left unchecked.

#### Acceptance Criteria

1. WHEN a finite grid of angles and offsets is given THE SYSTEM SHALL evaluate every grid point and report the grid, the number evaluated, the smallest measured distance and each verdict.
2. WHEN any grid point is violated THE SYSTEM SHALL report campaign conclusion `failure_found` even if other points are indeterminate, and list both.
3. WHEN every grid point is satisfied THE SYSTEM SHALL report `no_failure_found` together with a statement that the conclusion covers the sampled grid only.
4. WHEN no grid point is violated and at least one is indeterminate THE SYSTEM SHALL report `inconclusive`.
5. WHEN the grid is empty or holds an out-of-domain value THE SYSTEM SHALL reject the whole sweep as invalid input.
6. WHEN the angles 0, 30, 60 and 90 degrees are swept with offset -1.2 mm THE SYSTEM SHALL find no violation, and WHEN the grid includes 45 degrees THE SYSTEM SHALL find the violation.

### Requirement CV-09: Command-line contract

**User Story:** As a user, I want one small command that prints what was checked and what was found, so that I can run it in a script and read the result.

#### Acceptance Criteria

1. WHEN `verify` runs THE SYSTEM SHALL print angle, offset, native gap, reference gap, absolute difference, threshold, tolerance, ambiguity band, relation, verdict, reason codes, native error and detail, checked pair and scope, as text or as JSON. The JSON also carries the fixture, the requirement text, the witness points, the settings, the environment versions and the scope statement.
2. WHEN a run ends with `satisfied` or `no_failure_found` THE SYSTEM SHALL exit with status 0, WHEN it ends with `violated` or `failure_found` status 1, and WHEN it ends with invalid input, a failed query, `indeterminate`, `inconclusive` or an unexpected error status 2.
3. WHEN the same command runs in a fresh process THE SYSTEM SHALL print the same verdict and distances within 1e-5 mm.
4. WHEN any output reports a result THE SYSTEM SHALL name the single checked pair and state that nothing else was checked.

### Requirement CV-10: Handoff record

**User Story:** As the next developer, I want an honest record of what passed, so that Kiro can continue from a known state.

#### Acceptance Criteria

1. WHEN a checkpoint is saved THE SYSTEM SHALL record the commit, the commands, the observed results, the dependency versions, the known limits and the next Kiro-owned task in `docs/progress.md`.
2. WHEN a task is marked complete THE SYSTEM SHALL carry an `Evidence:` line with the command and the observed result.
3. WHEN a Kiro-native activity has not run THE SYSTEM SHALL list it as pending in `docs/KIRO_USAGE.md`.

### Requirement CV-11: Supervised CAD worker

**User Story:** As a reviewer, I want each kernel query to run in a supervised process, so that a crash, a hang or a malformed reply cannot become a passing result and cannot poison the next query.

#### Acceptance Criteria

1. WHEN `verify` or `sweep` measures a scenario through the worker THE SYSTEM SHALL start the child with the `spawn` start method, exchange one JSON request and one JSON reply over a pipe, and enforce a start-up timeout and a per-query deadline.
2. IF the worker crashes, hangs, fails to start, sends only part of a reply, or sends a reply that is oversized, not JSON, not an object, or has a wrong id or field type THEN THE SYSTEM SHALL raise `NativeQueryError` with a `worker_*` reason code, and the verifier SHALL return `indeterminate` with reason code `kernel_query_failed` and no measured distance.
3. WHEN the supervisor detects a failure THE SYSTEM SHALL terminate, kill and reap the old process and start the next query in a fresh process.
4. WHEN the worker returns an honest error reply THE SYSTEM SHALL keep that worker for the next query.
5. WHEN the child is started THE SYSTEM SHALL remove provider credentials from its environment for the start call and restore them afterwards.
6. WHEN a reply carries a non-finite or negative distance, a non-finite point, or a missing or wrongly typed field THE SYSTEM SHALL treat it as a protocol error and discard the worker.

### Requirement CV-12: Capability doctor

**User Story:** As a user, I want `arena doctor` to check each advertised capability by doing it, so that a missing capability cannot read as a working build.

#### Acceptance Criteria

1. WHEN `doctor` runs THE SYSTEM SHALL perform each advertised capability once and report `ok` only when the capability list is non-empty and every check returns `Outcome(ok=True)`.
2. IF a check raises, returns a value that is not an `Outcome`, or returns a measurement that is not a finite number THEN THE SYSTEM SHALL report that capability as `missing`.
3. WHEN every capability is `ok` THE SYSTEM SHALL exit with status 0, and WHEN the report is not `ok` THE SYSTEM SHALL exit with status 2.
4. WHEN the worker recovery check runs THE SYSTEM SHALL kill the current worker, require a fresh process and generation, and require the new answer to agree with the oracle within 1e-5 mm.
5. WHEN the report is printed as text or JSON THE SYSTEM SHALL name the environment, each capability, the finite measurements, the relation policy, the capabilities not advertised, and the worker start method and limits.

### Requirement CV-13: Failure analyst

**User Story:** As a reviewer, I want the analyst to reach the verifier only through a typed, budgeted gateway and to cite only completed measurements, so that model text never becomes a result.

#### Acceptance Criteria

1. WHEN the model calls a domain tool THE SYSTEM SHALL validate the raw JSON, charge the budget before any work, and return only values measured by `verify.evaluate`.
2. WHEN a kernel query fails THE SYSTEM SHALL store the result as `indeterminate` with no measured gap, exclude its result id from `evidence_ids()`, and reject an analysis that cites it.
3. WHEN a budget operation would exceed a limit or the phase deadline THE SYSTEM SHALL raise `BudgetExhausted` and leave every used counter unchanged.
4. WHILE a phase runs THE SYSTEM SHALL keep every used count non-decreasing.
5. WHEN a run record is written THE SYSTEM SHALL replace every configured credential at any depth and convert every non-finite float to a string, so that the record serializes with `allow_nan=False` and contains no credential.
6. WHEN an analysis is accepted THE SYSTEM SHALL require every cited id to be a completed verifier result and the summary to pass the claim screen, and the campaign outcome SHALL come from stored verdicts and not from model text.

## Worker, doctor and analyst in this spec

The supervised CAD worker, `arena doctor` and the failure analyst were built after checkpoint B0. Issue #27 brought them into this spec as CV-11 to CV-13, with design properties 9 to 14 and tasks CV-T13 to CV-T15. The implementation did not change. `docs/progress.md` records their behaviour and measurements.
