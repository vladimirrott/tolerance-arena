# Requirements Document

## Introduction

M6 begins with the immutable repair policy and design revision contract from community spec
section 6.5 and the 2026-11-28 amendment. The only design freedom is a declared allowed binding,
by default the nominal obstacle placement radius in [46.0, 47.0] mm. The requirement, motion and
uncertainty bounds, frozen validation cases and the design note are fixed before any proposal and
are covered by the policy hash. The design-revision hash covers the geometry edit only. This issue
implements no AI proposal, comparison run, CLI command or API route.

## Requirements

### Requirement RPL-01: Allowed bindings and ranges

**User Story:** As an engineer, I want the editable design freedom declared and bounded, so that a repair cannot change anything else.

#### Acceptance Criteria

1. WHEN a repair policy is created without an explicit binding set THE SYSTEM SHALL declare exactly one allowed binding, `obstacle_placement_radius` resolving to `obstacle_placement_radius_mm`, with inclusive range [46.0, 47.0] mm.
2. WHEN a policy declares allowed bindings THE SYSTEM SHALL accept at most three, each with a unique binding id and its own inclusive finite range, and SHALL reject a fourth binding, a duplicate id, a non-finite bound or a range whose lower bound exceeds its upper bound.
3. WHEN a candidate edits a binding the policy did not declare THE SYSTEM SHALL reject it as unsupported.

### Requirement RPL-02: Frozen validation cases and the proposal boundary

**User Story:** As a reviewer, I want the validation cases frozen and hidden before a proposal, so that a proposal cannot be selected against them.

#### Acceptance Criteria

1. WHEN a repair policy is created THE SYSTEM SHALL require a non-empty frozen validation case set and store its canonical SHA-256 with the cases before any proposal scope exists.
2. WHEN a proposal scope is built THE SYSTEM SHALL expose only the declared allowed bindings and their ranges, and SHALL NOT expose the frozen validation cases, the design note, the requirement or the motion and uncertainty bounds.
3. WHEN the frozen cases or their stored hash are altered THE SYSTEM SHALL change the policy hash and reject the altered set.

### Requirement RPL-03: Policy hash content

**User Story:** As a reviewer, I want one hash to prove the fixed engineering policy did not change, so that a candidate cannot smuggle in a new requirement or bound.

#### Acceptance Criteria

1. WHEN the requirement, a motion or uncertainty bound, the allowed bindings, the frozen validation cases or the design note changes THE SYSTEM SHALL change the policy hash.
2. WHEN only the nominal design values change THE SYSTEM SHALL leave the policy hash unchanged.

### Requirement RPL-04: Design revision and independent hash

**User Story:** As an engineer, I want each design revision to have its own identity, so that cached results cannot cross designs.

#### Acceptance Criteria

1. WHEN a design revision is created THE SYSTEM SHALL compute the design-revision hash from the trusted template id and version, the nominal parameter values and the regeneration identifier only.
2. WHEN a policy is edited without a design edit THE SYSTEM SHALL leave the design-revision hash unchanged.
3. WHEN a nominal parameter value changes THE SYSTEM SHALL change the design-revision hash and the revision id.

### Requirement RPL-05: Candidate validation

**User Story:** As a reviewer, I want a candidate checked against the frozen policy and the original revision, so that stale, tampered, unsupported and out-of-range proposals cannot reach geometry.

#### Acceptance Criteria

1. WHEN a candidate is validated THE SYSTEM SHALL require its policy hash to equal the current policy hash and its base design revision id to equal the original revision id, and SHALL reject a stale or mismatched identity.
2. WHEN a candidate changes a declared binding to a finite value inside its range and different from the original THE SYSTEM SHALL produce a candidate revision whose parameters differ from the original only at the changed bindings.
3. WHEN a candidate changes two bindings THE SYSTEM SHALL accept it only when both are declared and inside their ranges.
4. WHEN a candidate value is outside its range, non-finite, a boolean, a string, or equal to the original value THE SYSTEM SHALL reject it without clipping.
5. WHEN no binding changes THE SYSTEM SHALL reject the candidate as no design change.

### Requirement RPL-06: Apply and undo

**User Story:** As an engineer, I want to apply a reviewed candidate and restore the original, so that the original design and its evidence survive the repair.

#### Acceptance Criteria

1. WHEN a validated candidate is applied THE SYSTEM SHALL set it as the active revision and retain the original revision, the original file digests and the evidence.
2. WHEN the ledger is undone THE SYSTEM SHALL restore the original revision as active and leave the original revision, the original file digests and the evidence byte-identical.

### Requirement RPL-07: Offline and scoped

**User Story:** As a reviewer, I want this contract to run offline and stay inside its scope, so that no model, network or later milestone can change a result.

#### Acceptance Criteria

1. WHEN the module and its tests run THE SYSTEM SHALL use no model, network socket, web server, provider credential, comparison run or API route.
2. WHEN the change is complete THE SYSTEM SHALL keep the three Python gates green and SHALL NOT lower any MIN_TESTS floor.

### Requirement RPL-08: Correctness properties and evidence

**User Story:** As the next developer, I want the properties reviewed and their runs recorded, so that the repair contract has the same evidence as the other Kiro specs.

#### Acceptance Criteria

1. WHEN the spec is reviewed in Kiro Correctness THE SYSTEM SHALL record which properties were kept, rewritten, dropped or added in design.md.
2. WHEN the properties run as ordinary Hypothesis tests THE SYSTEM SHALL log the observed pytest output and the IDE Correctness output, or state that the panel exposed no transcript.

## Proof

The Correctness review record, `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_repair_policy.py`,
`bash scripts/check-fast.sh`, `bash scripts/check-geometry.sh`, `bash scripts/check-agents.sh`, the
`PI` mutants through `scripts/mutation_check.py`, and `docs/KIRO_USAGE.md` row K36.