# Requirements Document

## Introduction

M3 extends the stored counterexample of issue 9 with counterexample reduction (issue 13, community
spec section 6.4). Given a valid bundle, the reducer holds the failing joint angle fixed and finds
the smallest offset magnitude on a declared step grid that still violates the requirement. Every
step is measured with the same verifier and the real CAD kernel as search, and every measurement is
charged to the credit ledger before it runs. There is no model in this step. The result is a reduced
case that re-measures as violated and a next smaller step that does not, within the ambiguity band.
An already minimal counterexample is reported as such. A reduction that cannot run fails closed and
says why.

The reduction is one parameter at one declared angle. Multi-parameter reduction, interval
narrowing and simplification of the checked pair are out of scope. A step grid gives a reproducible
smaller failure, not a proof of global minimality. The original scenario stays in the bundle.

## Requirements

### Requirement CRD-01: Smallest failing offset on a declared step grid

**User Story:** As an engineer, I want the stored failure reduced to the smallest failing offset at the same angle, so that the counterexample is easier to inspect.

#### Acceptance Criteria

1. WHEN a valid counterexample bundle, a positive finite step and a positive integer step budget are given THE SYSTEM SHALL hold the stored joint angle fixed, measure offset magnitudes from zero toward the stored offset on that step grid, and stop at the first magnitude whose verdict is `violated`.
2. WHEN the first violating magnitude is smaller than the stored magnitude THE SYSTEM SHALL report the reduced offset with the same sign as the stored offset, a measured distance below the requirement minus the ambiguity band, and the next smaller measured step whose verdict is not `violated`.
3. WHEN a reduction runs twice with the same bundle, step and budget THE SYSTEM SHALL produce the same step inputs, measured distances and verdicts in the same order.

### Requirement CRD-02: Step budget and credit accounting

**User Story:** As a reviewer, I want every reduction measurement charged before it runs, so that a reduction cannot hide a kernel query or exceed its declared budget.

#### Acceptance Criteria

1. WHEN a reduction step is requested THE SYSTEM SHALL reserve one evaluation credit in a ledger whose budget is the step budget before any native query, and SHALL make exactly one native query for that step.
2. WHEN the step budget is exhausted before a violating magnitude is found THE SYSTEM SHALL stop with a budget failure, keep the recorded steps and SHALL NOT write a reduced case.
3. WHEN the step budget is zero, negative, boolean, non-integer or non-finite, or the step is not positive and finite THE SYSTEM SHALL reject the call before any ledger entry or kernel query.

### Requirement CRD-03: Already minimal counterexample

**User Story:** As an engineer, I want an already minimal counterexample named as such, so that no reduction is invented.

#### Acceptance Criteria

1. WHEN no smaller measured step violates and the stored magnitude is the first violating magnitude THE SYSTEM SHALL report `already_minimal` and SHALL keep the stored scenario as the reduced scenario.
2. WHEN the stored offset is zero and re-measures as violated THE SYSTEM SHALL report `already_minimal` with no next smaller step.

### Requirement CRD-04: Fail-closed reduction

**User Story:** As a reviewer, I want a reduction that cannot run to say why, so that a partial or unmeasured result never reads as a reduced counterexample.

#### Acceptance Criteria

1. WHEN any step returns a failed kernel query THE SYSTEM SHALL stop, report the kernel failure and SHALL NOT write a reduced case.
2. WHEN the stored offset does not re-measure as `violated` at its own magnitude THE SYSTEM SHALL report that the counterexample does not reproduce and SHALL NOT write a reduced case.
3. WHEN the bundle is missing, malformed, stale or tampered THE SYSTEM SHALL reject it before any kernel query.

### Requirement CRD-05: Reduction record and replay compatibility

**User Story:** As a reviewer, I want the reduced bundle to replay offline, so that the stored reduced verdict is checked rather than trusted.

#### Acceptance Criteria

1. WHEN a reduction succeeds THE SYSTEM SHALL keep the original scenario in a reduction record, write the reduced scenario, typed result, counterexample and manifest, and include the reduction record and its ledger in the manifest hashes.
2. WHEN `arena replay` reads a reduced bundle THE SYSTEM SHALL validate the reduction files and hashes before any kernel query, re-measure the reduced scenario, and report a match under the unchanged 1e-5 mm replay tolerance.
3. WHEN `arena replay` reads a bundle written before this feature THE SYSTEM SHALL accept the unchanged eight-file manifest and replay it exactly as before.
4. WHEN a reduction record or its ledger is edited after the manifest is sealed THE SYSTEM SHALL reject the bundle before any kernel query.

### Requirement CRD-06: Offline and mutation-tested implementation

**User Story:** As a reviewer, I want the reduction path to stay offline and every guard exercised, so that a removed guard fails a test.

#### Acceptance Criteria

1. WHEN the reduction tests run THE SYSTEM SHALL use no network socket, provider credential, model or web server.
2. WHEN a task is marked complete THE SYSTEM SHALL carry an `Evidence:` line with the command and the observed result.
3. WHEN a guard is added THE SYSTEM SHALL carry a mutation-check mutant with a `CR` id and a run that kills it.

## Proof

The Correctness review in `design.md`, the ordinary Hypothesis tests in `tests/test_reduce.py`,
`tests/test_reduce_native.py` and the replay compatibility tests, a fresh-process `arena reduce`
and `arena replay` on the planted fixture, the three gates, the `CR` mutants, and
`docs/KIRO_USAGE.md` row K37.