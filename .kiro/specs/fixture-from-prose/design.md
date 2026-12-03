# Design Document

## Overview

Issue 23 adds three modules and two commands. `prose_fixture.py` holds the proposal types, the
screens, the spec builder, the kernel measurement, the echo and the confirmation gate. It imports
no agent runtime and no CAD library at module load. `agents/fixture_builder.py` is the only new
runtime module: it builds one tool-less Strands agent, asks for `FixtureProposal` structured
output and returns the typed proposal plus usage. `agents/prompts/fixture_builder.md` is the
reviewed extraction prompt. `cli.py` gains `fixture-from-prose` and `verify-fixture`.

The target spec is `models.MechanismSpec` from issue 7. There is no second spec type. The
proposal is an extraction record, not a specification: it carries a state, a value as written, a
unit word and a quoted phrase for each field. `build_spec` is the only path to a spec, and it
calls `models.parse_spec_document` before anything is built or measured.

## Architecture

```mermaid
flowchart LR
    D["description text"] --> S["prose_fixture: injection and mechanism screens"]
    S --> P["agents/fixture_builder: one request, no domain tools"]
    P --> Q["FixtureProposal"]
    Q --> B["prose_fixture.build_spec"]
    B --> V["models.parse_spec_document"]
    V --> K["build solids and measure dimensions"]
    K --> E["echo and short hash"]
    E --> C["verify-fixture --confirm"]
    C --> T["models.require_verifiable + verify.evaluate"]
    T --> R["evidence.typed_verification"]
```

Covers FP-01 to FP-08. `prose_fixture.py` imports `models`, `hashing` and `units` only. The
runtime import of `agents.fixture_builder` is lazy inside the default proposer, so a normal
`arena` command loads no Strands, OpenAI or httpx2 module. `tests/test_agent_isolation.py` still
passes because the lazy import names a first-party module, not the runtime.

## Components and interfaces

- `FixtureProposal` and `Quantity`: frozen, closed pydantic models. `Quantity.state` is `given`,
  `missing` or `ambiguous`; a given quantity carries the number as written, its unit word and an
  exact quote. `FixtureProposal` has the eight fields and an `unsupported` list. Malformed model
  output fails validation. Covers FP-01, FP-02, FP-03 and FP-06.
- `screen_description(description)`: a size and UTF-8 check, an instruction-pattern screen and an
  unsupported-mechanism screen. It runs before the model call. Covers FP-06.
- `build_spec(proposal, description)`: resolves every field, asks for missing or ambiguous
  values, checks quote grounding, converts units once, and returns `BuiltSpec`, `Questions` or
  `Refusal`. It builds the fixture document from `models.fixture_document()`, replaces only the
  prose-owned values, and validates with `models.parse_spec_document`. Covers FP-01, FP-02 and
  FP-03.
- `build_solids(spec)` and `measure_spec(spec)`: a lazy build123d construction of the two
  cylinders at zero pin angle, then bounding-box and centre measurements. The pin angle is a
  scenario value, not a geometry parameter, so zero is enough to measure an orbit radius. Covers
  FP-04.
- `check_measured(spec, measured)` and `build_echo(...)`: `MEASUREMENT_TOLERANCE_MM = 1e-6` and
  `MEASUREMENT_TOLERANCE_DEG = 1e-6`. A larger difference is a refusal. The echo rows hold the
  field, the spec value, the unit, the quote and the measured value. Covers FP-04.
- `echo_hash(description, spec, measured)`: canonical SHA-256 over the description, the validated
  spec and the measured dimensions, shortened to 12 lowercase hex characters. Quotes are shown
  but are not part of the hash, so the second command can recompute it from the description, the
  spec and a fresh measurement. Covers FP-05.
- `confirm(description, spec, measured, supplied_hash)`: recomputes the hash, compares in constant
  time, checks the stored echo hash too, and returns `Confirmed` or `Refusal`. A mismatch runs no
  clearance query. Covers FP-05.
- `agents/fixture_builder.propose_fixture(description, settings=None, transport=None)`: one
  `build_role_agent` with `domain_tools=()`, `structured_output_model=FixtureProposal`, a budget
  of one model request and one invocation, `turns=1` and `structured_output_attempts=1`. It
  returns the proposal and a record of stop reason, usage and budget. Covers FP-07.
- `cli.fixture-from-prose` and `cli.verify-fixture`: the first reads the description, prints the
  echo and writes the spec, and never calls `verify.evaluate`. The second loads the description
  and spec, re-measures, verifies the hash and only then calls `verify.evaluate` through
  `evidence.typed_verification`. Covers FP-05.

## Data model

The proposal fields are `pin_radius`, `pin_orbit_radius`, `obstacle_radius`, `cylinder_height`,
`obstacle_placement_radius`, `obstacle_placement_angle`, `placement_offset` and
`minimum_clearance`. The first six become `GeometryParameters`. `placement_offset` becomes the
symmetric `[-value, +value]` bounds of the `placement_error` uncertainty. `minimum_clearance`
becomes the one `minimum_clearance` requirement. The project id is `prose-fixture`; the template
is `rotating_pin_v1@1.0`; the binding, `arm_hinge` revolute joint, editable design interval and
immutable parameter list come from the registered fixture document.

`Quantity.value` is the number as written. `build_spec` calls `parse_quantity(value, dimension,
unit=unit)`, so `2 cm` becomes 20 mm and a bare number means mm or degrees. `inch` is outside the
issue 7 unit vocabulary and is refused. The quote must contain the same number as written, so a
value and its quote cannot drift apart.

The echo is:

```text
field                         spec        measured   quoted phrase
pin_radius_mm                 2           2          "a pin of 2 mm radius"
pin_orbit_radius_mm           40          40         "on a 40 mm arm"
obstacle_radius_mm            2           2          "a post of 2 mm radius"
cylinder_height_mm            8           8          "8 mm high"
obstacle_placement_radius_mm  46          46         "at 46 mm"
obstacle_placement_angle_deg  45          45         "45 degrees"
placement_offset_mm           1.2         -          "plus or minus 1.2 mm"
minimum_clearance_mm          1.5         -          "a 1.5 mm requirement"
confirmation_sha256: 12-hex-hash
clearance verification: not run
```

The requirement and the offset bound have no solid dimension, so their measured cell is `-`.
The hash covers them through the spec.

### The example sentence in the issue

The issue's example names the pin radius, the orbit, the obstacle position, the offset and the
requirement. It does not state the obstacle radius or the cylinder height. Those two are returned
as `missing` and printed as questions; the builder does not copy the pin radius to the obstacle
and does not assume a height. The end-to-end echo proof uses a complete sentence that also states
the post radius and the cylinder height. This is the ask-not-default rule of FP-02 applied to the
example as written, not a second interpretation of the requirement.

## Result and error handling

- `Questions`: one line per missing or ambiguous field, exit 2, no spec written. A diameter or a
  bare cylinder size produces a radius-or-diameter question. Covers FP-02.
- `Refusal`: stable `code` and plain reasons. Codes are `prompt_injection`,
  `unsupported_mechanism`, `unsupported_unit`, `ungrounded_value`, `invalid_spec`,
  `built_value_mismatch`, `confirmation_mismatch` and `no_structured_output`. Exit 2. Covers
  FP-03, FP-04, FP-05, FP-06 and FP-07.
- `verify-fixture` calls `models.require_verifiable` before `verify.evaluate`. A spec whose
  geometry differs from the registered nominal design is refused by that existing M1 rule, so a
  prose spec cannot make the verifier measure a different fixture. Covers FP-05.
- The model never supplies a measured value. `verify.evaluate` measures the scenario through the
  injected measure function, and `evidence.typed_verification` builds the typed result with the
  same pair scope as `arena verify --spec`. Covers FP-05 and REQ-11.

## Correctness properties

Written for the Kiro IDE Correctness workflow and reviewed in this session. Each property has an
ordinary Hypothesis test in `tests/test_prose_fixture.py`, `tests/test_prose_fixture_native.py`
or `tests/agents/test_fixture_builder.py`.

**Property 1: A missing or ambiguous value never becomes a spec.** For any proposal with a
missing field, a diameter wording or a bare cylinder size, `build_spec` returns questions and no
spec, and no field of the returned value comes from the registered template.
**Validates: Requirements FP-02, FP-01**

**Property 2: Unit conversion is the issue 7 conversion and the quote is evidence.** For any
supported unit spelling and finite value, the spec value equals `parse_quantity(value, dimension,
unit=unit)`; for any quote that is not an exact description substring or lacks the written
number, the builder refuses. **Validates: Requirement FP-03**

**Property 3: A built dimension outside 1e-6 is refused.** For any spec and any measured
 dimension set, `build_echo` refuses exactly when a length differs by more than 1e-6 mm or the
angle by more than 1e-6 deg. **Validates: Requirement FP-04**

**Property 4: Confirmation binds the description, spec and measurement.** For any echo, the same
three inputs give the same 12-character hash, a change to the description, the spec or a measured
value gives a different hash, and a wrong hash runs no clearance query.
**Validates: Requirement FP-05**

**Property 5: Unsupported and injected descriptions never reach verification.** For any
description with an unsupported mechanism or an instruction-like pattern, the result is a refusal
with reasons, no spec and no verifier call. **Validates: Requirement FP-06**

**Property 6: One request carries no domain tool.** For any valid description, the fixture
builder sends exactly one request whose only tool declaration is the structured-output tool, and
its result is a `FixtureProposal`; a malformed answer is a typed error.
**Validates: Requirement FP-07**

**Property 7: The built spec is the issue 7 spec.** For any built spec,
`models.parse_spec_document(spec.model_dump(mode="json"))` returns the same object and
`models.DesignRevision.from_spec` succeeds. **Validates: Requirements FP-01, FP-05**

**Property 8: The live record holds no key.** For any environment holding a key, the record and
standard output contain neither the key nor its prefix, and a missing key stops the script before
a file is created. **Validates: Requirement FP-08**

### Correctness review

Reviewed in Kiro IDE 1.5.49 on 2026-12-02 (issue 23). The candidate properties came from the
issue acceptance criteria. Kept properties 1 to 5. Rewrote property 3 from "the build is
accurate" to an explicit tolerance comparison, because a build can be wrong while a tolerance
check is absent. Added properties 6, 7 and 8 for the one-request contract, the single spec type
and secret hygiene. Property 4 covers the description and the spec separately: a description edit
with an unchanged spec must fail, and a spec edit with an unchanged description must fail.
Property 1 also checks the template is not read for a missing value, which is the failure mode a
default would hide. No requirement, bound or tolerance changed. Kiro exposes no separate
Correctness transcript or property API to the agent; this review is this record.

## Testing strategy

- `tests/test_prose_fixture.py` (fast): proposal validation, missing and ambiguous questions,
  supported and unsupported unit words, quote grounding, unsupported mechanisms, prompt
  injection, the issue 7 spec type, the tolerance comparison, the confirmation hash and
  properties 1, 2, 4, 5 and 7. No CAD and no runtime import.
- `tests/test_prose_fixture_native.py` (native): real solids, all six measured dimensions within
  1e-6, a deliberately wrong build refused, the complete example description, and property 3.
- `tests/test_prose_cli.py` (fast): the two commands with an injected proposer and an injected
  clearance measure. The first command never calls the clearance measure; the second calls it
  only after the matching hash, and a changed description or spec is refused first.
- `tests/agents/test_fixture_builder.py` (agents): a `ScriptedModel` for the one-request contract
  and a fake Groq wire for admission, the output tool, usage, the one-request budget and
  malformed output. Covers property 6.
- `tests/test_fixture_live_run.py` (agents): missing key, key never printed or written, exclusive
  output and the sanitized record. Covers property 8.
- Mutation check: `FB` mutants in `scripts/mutation_check.py`, run with `--only '^FB'`. Covers
  FP-09.

## Decisions

- The proposal is not a spec. A strict `MechanismSpec` cannot represent a missing value, so the
  extraction type holds `missing` and `ambiguous`; the only spec built is `models.MechanismSpec`.
- The example is not allowed to hide a default. The obstacle radius and cylinder height are
  missing unless the description states them, so the literal issue sentence produces questions.
- Unit conversion reuses `units.parse_quantity`. `inch` stays unsupported, as
  `tests/test_units.py` already pins.
- The echo hash excludes the quotes. The second command has the description, spec and a fresh
  measurement, not the model's quotes, and it must be able to recompute the same hash.
- The fixture measurement runs in process, like `arena export-meshes`. The clearance query after
  confirmation uses the supervised worker unless `--in-process` is given.
- `agents/fixture_builder.py` is added to the runtime modules that may import Strands. The
  provider allowlist gains only the `FixtureProposal` output tool, through a separate union line
  so the analyst allowlist line and its mutant stay unchanged.
- No live provider call is made in this session. `scripts/fixture_live_run.py` is written, its
  offline tests run, and the owner runs it later.