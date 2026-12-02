# Requirements Document

## Introduction

M1 is the typed verifier and evidence contract. It turns the B0 single-fixture measurement into
versioned domain models: safe YAML/JSON parsing, unit normalization, canonical hashes, and separate
geometry relation, clearance verdict, execution state and campaign conclusion. It exposes the
contract through `arena fixture`, `arena validate-spec` and `arena verify --spec`. It implements no
motion transform, search, repair or STEP import. The only geometry source is the registered
`rotating_pin_v1` trusted template at its nominal design value. A verification result is scoped to
the pair `pin`/`obstacle` and never claims a whole-assembly safety result.

## Requirements

### Requirement TV-01: Versioned, immutable domain models

**User Story:** As a reviewer, I want the specification and result formats versioned and immutable, so that a stored result cannot be edited into a different meaning.

#### Acceptance Criteria

1. WHEN a YAML or JSON specification is parsed THE SYSTEM SHALL load it safely into frozen models with `schema_version` `"1.0"`, reject unknown fields, booleans, non-finite numbers and unsupported schema versions, and expose the same model objects to every command.
2. WHEN a model is created THE SYSTEM SHALL prevent assignment to any field, including nested parameters, bindings, requirements and results.

### Requirement TV-02: Unit normalization

**User Story:** As an engineer, I want quantities written in supported units to mean the same physical value, so that a unit spelling cannot change a verdict or a hash.

#### Acceptance Criteria

1. WHEN a length or angle is written as a plain number, a numeric string or a number with a supported unit THE SYSTEM SHALL convert it once to millimetres or degrees and reject unknown units, malformed strings, booleans and non-finite values without coercion.
2. WHEN a value is converted from its unit to the canonical unit and back THE SYSTEM SHALL return the original value within 1e-12 relative error.

### Requirement TV-03: Canonical hashes

**User Story:** As a reviewer, I want canonical hashes over the policy, design and scenario, so that identical inputs identify themselves identically and any engineering change is visible.

#### Acceptance Criteria

1. WHEN two documents differ only in mapping key order or in the spelling of a unit for the same physical quantity THE SYSTEM SHALL produce identical canonical bytes and SHA-256 hashes.
2. WHEN a requirement, uncertainty bound, design bound, immutable parameter or editable design value changes THE SYSTEM SHALL change the policy hash or the design hash, and the evaluation identity SHALL change with either.
3. WHEN canonical bytes are written THE SYSTEM SHALL use UTF-8, sorted keys, no whitespace, plain decimal numbers and `0` for negative zero.

### Requirement TV-04: Separate result levels

**User Story:** As an engineer, I want execution, scenario verdict and campaign conclusion kept apart, so that a failed query cannot read as a pass and one pair cannot speak for an assembly.

#### Acceptance Criteria

1. WHEN the execution state is `failed`, the scenario verdict is `indeterminate`, or the geometry relation is `unknown`, `touching` or `overlapping` THE SYSTEM SHALL NOT report `satisfied` at scenario or campaign level.
2. WHEN a completed query reports inclusion evidence THE SYSTEM SHALL NOT report relation `separated`.
3. WHEN a distance lies in the closed ambiguity band around the requirement THE SYSTEM SHALL return `indeterminate` and no other verdict.
4. WHEN any point of a sampled campaign is violated THE SYSTEM SHALL report `failure_found` even if other points are indeterminate, and the result SHALL name the checked pair and the sampled scope.

### Requirement TV-05: Fixture command

**User Story:** As a user, I want the built-in fixture as a real sidecar, so that the file the CLI validates is the file the verifier runs.

#### Acceptance Criteria

1. WHEN `arena fixture rotating-pin` runs THE SYSTEM SHALL emit the registered `rotating_pin_v1` specification and an example scenario, to standard output or to `mechanism.yaml` and `scenario.json` under `--output`.
2. WHEN an unknown fixture template is named THE SYSTEM SHALL exit with status 2 and write no files.

### Requirement TV-06: Validate-spec command

**User Story:** As an engineer, I want a specification checked before any CAD work, so that a stale binding or unsupported shape cannot reach the kernel.

#### Acceptance Criteria

1. WHEN `arena validate-spec` reads a valid YAML or JSON specification THE SYSTEM SHALL print its schema version, template, policy hash and design hash and exit 0.
2. WHEN the specification has a stale binding, an unresolved target, an unsupported template or source, an empty required scope or invalid numbers THE SYSTEM SHALL report the reason and exit 2 without a kernel query.

### Requirement TV-07: Typed verify command

**User Story:** As an engineer, I want `arena verify --spec ... --scenario ...` to return the typed result, so that the CLI, future API and future viewer share one result definition.

#### Acceptance Criteria

1. WHEN `arena verify --spec ... --scenario ...` runs THE SYSTEM SHALL return a `VerificationResult` carrying the execution state, the query relation and distance, the constraint verdict and reasons, the pair scope, the policy and design hashes, the scenario id, the result id and the verifier versions.
2. WHEN the native query fails THE SYSTEM SHALL return execution `failed`, no measured distance, verdict `indeterminate` and exit status 2.
3. WHEN the scenario is the nominal 45 degree pose with offset 0 THE SYSTEM SHALL return `satisfied`, and WHEN the offset is -1.2 mm THE SYSTEM SHALL return `violated`, with the real kernel and with an injected kernel.
4. WHEN an edited design revision or a multi-requirement specification is given THE SYSTEM SHALL refuse it as unsupported in M1 rather than verify a different problem.

### Requirement TV-08: Offline and scoped

**User Story:** As a reviewer, I want the contract to run offline and stay inside its declared scope, so that no model, server or network can change a result.

#### Acceptance Criteria

1. WHEN the typed commands and their tests run THE SYSTEM SHALL use no model, web server, network socket or provider credential.
2. WHEN any result is printed THE SYSTEM SHALL state that only the declared pair was checked and that nothing else was checked.

## Proof

The Correctness output, `bash scripts/check-fast.sh`, `bash scripts/check-geometry.sh`, the `TV`
mutants run through `scripts/mutation_check.py`, and `docs/KIRO_USAGE.md` row K14.