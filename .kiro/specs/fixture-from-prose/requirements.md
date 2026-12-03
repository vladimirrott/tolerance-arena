# Requirements Document

## Introduction

Issue 23 builds the rotating-pin fixture from a prose description. One model request without
domain tools returns a typed proposal. Deterministic code turns that proposal into the issue 7
`models.MechanismSpec`, so the validated spec of `arena validate-spec` is the only spec type.
A value the description does not give stays `missing` and becomes a question; the system never
fills a default. The builder constructs real solids, the kernel measures their dimensions, and
the echo prints those measurements beside the quoted words of the description and a short hash.
The first command prints the echo and runs no clearance verification. The second command takes
the hash as confirmation and only then starts the issue 7 typed verifier.

Scope: two cylinders, one revolute orbit, one radial offset binding and one minimum-clearance
requirement. A description that needs anything else is refused with a list of what is
unsupported. Sketches and images belong to a separate issue. The proposal is not a result: it
sets no measured value, verdict or revision approval (REQ-11).

## Requirements

### Requirement FP-01: Prose becomes the validated issue 7 spec

**User Story:** As an engineer, I want a description turned into the same specification the
verifier validates, so that no second, weaker spec type can enter the tool.

#### Acceptance Criteria

1. WHEN a description states every required value of the rotating-pin family THE SYSTEM SHALL build a `models.MechanismSpec` that passes `models.parse_spec_document` and `models.DesignRevision.from_spec`, and it SHALL NOT define a second spec type.
2. WHEN the spec is built THE SYSTEM SHALL fill the six geometry parameters, the symmetric offset bounds and the one clearance requirement from the description, with the registered `rotating_pin_v1` template identity, bindings, joint and design space.

### Requirement FP-02: Ask, never default

**User Story:** As an engineer, I want a question for every value I did not state, so that the tool never puts a number in my mouth.

#### Acceptance Criteria

1. WHEN a required value is not given THE SYSTEM SHALL return it as `missing`, print one question and build no spec.
2. WHEN a cylinder is written as a diameter, or as a bare size with neither radius nor diameter wording, THE SYSTEM SHALL ask which one it is and build no spec.
3. WHEN a value is missing or ambiguous THE SYSTEM SHALL NOT substitute a registered template value or any other default.

### Requirement FP-03: Units and quoted evidence

**User Story:** As an engineer, I want the echo to point at my own words, so that a converted unit or a model invention is visible before I confirm.

#### Acceptance Criteria

1. WHEN a length or angle is written with a supported unit word THE SYSTEM SHALL convert it once with `units.parse_quantity` and keep the original words in the echo.
2. WHEN the unit is unsupported, including inch or foot, THE SYSTEM SHALL refuse it with a plain reason and build no spec.
3. WHEN a quoted phrase is not an exact substring of the description, or does not contain the stated number, THE SYSTEM SHALL refuse the value as ungrounded and build no spec.

### Requirement FP-04: Kernel-measured echo and the 1e-6 tolerance

**User Story:** As an engineer, I want the kernel to measure the built solids and show those numbers beside my words, so that a build that does not match the spec cannot proceed.

#### Acceptance Criteria

1. WHEN the spec is built THE SYSTEM SHALL construct real solids and measure the pin radius, pin orbit radius, obstacle radius, cylinder height, obstacle placement radius and obstacle placement angle from those solids.
2. IF a measured length differs from the spec by more than 1e-6 mm, or the measured angle by more than 1e-6 deg, THEN THE SYSTEM SHALL refuse to proceed and write no spec.
3. WHEN the echo is printed THE SYSTEM SHALL show the spec fields, the kernel-measured dimensions beside the quoted phrases of the description and a short hash, and it SHALL NOT run clearance verification.

### Requirement FP-05: The confirmation gate

**User Story:** As an engineer, I want to confirm exactly what will be verified, so that a changed description or spec cannot ride on my earlier confirmation.

#### Acceptance Criteria

1. WHEN the first command completes THE SYSTEM SHALL write the validated spec and a short hash over the description, the spec and the kernel-measured dimensions.
2. WHEN the second command receives the unchanged description, the unchanged spec and that hash THE SYSTEM SHALL start clearance verification.
3. IF the description or the spec changed, or the supplied hash does not match, THEN THE SYSTEM SHALL refuse and no clearance query shall run.
4. WHEN verification starts THE SYSTEM SHALL use the issue 7 typed verifier (`models.require_verifiable`, `verify.evaluate`, `evidence.typed_verification`) and no other verdict path.

### Requirement FP-06: Unsupported mechanisms, prompt injection and malformed output

**User Story:** As an engineer, I want a description outside the family, an instruction hidden in the text, and a malformed model answer to stop the flow, so that the verifier never measures a different problem.

#### Acceptance Criteria

1. WHEN the description needs a mechanism outside the rotating-pin family THE SYSTEM SHALL refuse with a list of the unsupported features, and no verification shall run.
2. WHEN the description contains instruction-like text that tries to change the requirement THE SYSTEM SHALL refuse it as prompt injection, and no verification shall run.
3. WHEN the model output is malformed or fails the proposal validation THE SYSTEM SHALL fail closed with a typed error and build no spec.

### Requirement FP-07: One model request without domain tools

**User Story:** As a reviewer, I want the model call bounded and separate from verification, so that provider admission and the request budget apply to it.

#### Acceptance Criteria

1. WHEN a valid description needs a model proposal THE SYSTEM SHALL make exactly one model request with no domain tools and return a `FixtureProposal` through Strands structured output.
2. THE SYSTEM SHALL use `agents/provider.py` admission: the allowlisted model, the approved parameter set, one reserved model request, and no `response_format` together with tools.
3. WHEN provider credentials are missing or the request is denied THE SYSTEM SHALL stop before any kernel measurement.

### Requirement FP-08: The live-run record keeps the key out

**User Story:** As the owner, I want one recorded live run I can inspect, so that the model extraction has evidence without exposing the provider key.

#### Acceptance Criteria

1. WHEN `scripts/fixture_live_run.py` starts THE SYSTEM SHALL read `GROQ_API_KEY` only from the environment, refuse to start without it, never print it and never write it.
2. WHEN the run finishes THE SYSTEM SHALL write a sanitized record under `runs/` holding the model, sampling settings, proposal, validated spec, measured dimensions and echo hash, with no secret.

### Requirement FP-09: Offline, scoped and mutation-checked

**User Story:** As a reviewer, I want the feature to stay offline and every guard to be exercised, so that a removed check cannot pass unnoticed.

#### Acceptance Criteria

1. WHEN the tests run THE SYSTEM SHALL make no network or provider call; the agent tests use a scripted model or a fake transport, and the verifier keeps its one-pair scope.
2. WHEN `scripts/mutation_check.py` runs THE SYSTEM SHALL have an `FB` mutant for each guard (missing value, unit words, the 1e-6 mm tolerance, unsupported mechanism, confirmation hash and prompt injection) that a test kills.

## Proof

The Correctness review in `design.md`, the linked property tests, the scripted-provider tests, the
echo output for the example description, `bash scripts/check-fast.sh`,
`bash scripts/check-geometry.sh`, `bash scripts/check-agents.sh`, the `FB` mutants, and
`docs/KIRO_USAGE.md` row K35. The live script is written and not run in this session.