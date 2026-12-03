# Requirements Document

## Introduction

Issue 26 gives the evidence workbench one design system, live scrubbing and fluid transitions.
It applies `.kiro/steering/design.md` to the style, theme and motion layer under `web/`, to the
visual language of the 3D view and to the local API evaluate route that already exists. It adds no
route, engine change, AI role or dependency. Issue 47 owns the piece panel and the gap map in
`web/src/panels/` and `web/src/map/`; this spec does not touch those folders.

The scrubber sends `POST /api/v1/evaluate` for the pose the user drags to. The route returns the
verifier's typed result. The viewer draws the returned gap and verdict and never computes either.
The issue 11 measurement over real loopback HTTP gave p50 19.323 ms and p95 24.591 ms on the
second run of 200 requests. This spec measures the scrub path again and keeps at most one query in
flight, which also covers a p95 above 50 ms.

## Requirements

### Requirement DSM-01: Same-origin type and two themes

**User Story:** As an engineer, I want the workbench to read as one instrument in either light
condition, so that the type and colour stay calm, dense and readable offline.

#### Acceptance Criteria

1. WHEN the viewer loads THE SYSTEM SHALL load IBM Plex Sans and IBM Plex Mono from the same
   origin as the page, SHALL make no request to another origin, and SHALL use only font files
   already present in the repository or on the machine.
2. WHEN no theme choice is stored THE SYSTEM SHALL start in dark mode and SHALL support light
   mode from the same token file.
3. WHEN text is set in a measurement THE SYSTEM SHALL use IBM Plex Mono with tabular figures and
   a unit on every value.

### Requirement DSM-02: Token contrast is measured in both modes

**User Story:** As an engineer, I want the signal and text colours to stay legible, so that a gap
and a violation read correctly in a lit room and in a dark lab.

#### Acceptance Criteria

1. WHEN the token file is checked THE SYSTEM SHALL compute WCAG contrast ratios from the token
   values for body text, large text and graphical objects in dark and light mode.
2. THE SYSTEM SHALL hold body text at 4.5:1 or more and large text and graphical objects at 3:1
   or more, and SHALL record the tool output.
3. WHEN a colour literal appears under `web/src` outside the token file THE SYSTEM SHALL fail a
   test.

### Requirement DSM-03: Responsive and keyboard reachable workbench

**User Story:** As an engineer, I want to scrub, read a finding and inspect a value with a
keyboard or on a narrow screen, so that the instrument works without a pointer or a wide monitor.

#### Acceptance Criteria

1. WHEN the viewport is 390 px wide THE SYSTEM SHALL stack the panels and SHALL show no
   horizontal scroll.
2. WHEN a keyboard-only user presses Tab THE SYSTEM SHALL reach the findings, the scrubber and
   the inspector, and each SHALL show a visible focus ring.
3. WHEN a control is activated from the keyboard THE SYSTEM SHALL apply no movement transition.

### Requirement DSM-04: Live scrubber uses only the evaluate route

**User Story:** As a tolerance analyst, I want to drag the angle and offset and see the real gap,
so that I can watch the mechanism approach the requirement.

#### Acceptance Criteria

1. WHEN the user changes the angle or offset THE SYSTEM SHALL send
   `POST /api/v1/evaluate` for that pose and SHALL draw the returned result.
2. WHILE one query is in flight THE SYSTEM SHALL keep at most one query in flight, SHALL coalesce
   new positions to the latest one, and SHALL show the last value the engine returned.
3. THE SYSTEM SHALL never interpolate, extrapolate or synthesize a gap, and a value the engine
   did not return SHALL read `none`.
4. WHEN 200 scrub updates are measured over loopback HTTP THE SYSTEM SHALL record p50 and p95 in
   milliseconds in `docs/progress.md`, using a script under `scripts/`.

### Requirement DSM-05: Gap ribbon and the ghost

**User Story:** As an engineer, I want the gap and the failing pose to carry the signal, so that
colour and shape mean measurement and never decoration.

#### Acceptance Criteria

1. WHEN an evaluate result arrives THE SYSTEM SHALL redraw the gap ribbon in thickness and signal
   colour from the returned gap and threshold.
2. WHEN the last returned result is violated THE SYSTEM SHALL show one translucent ghost of the
   pin at the returned pose and SHALL show no other Halloween styling.
3. IF the returned gap is null THE SYSTEM SHALL show `none` and SHALL draw no ribbon length.

### Requirement DSM-06: Motion carries state

**User Story:** As an engineer, I want a finding to move into the 3D view and results to change
without jumps, so that I can follow what changed.

#### Acceptance Criteria

1. WHEN a finding moves into the 3D view THE SYSTEM SHALL use a shared-element View Transition
   and SHALL fall back to a crossfade when the API is unavailable.
2. THE SYSTEM SHALL use durations from 150 ms to 300 ms with the design ease-out curve, SHALL
   animate only `transform` and `opacity`, and SHALL start a scale transition from `0.95`.
3. WHEN `prefers-reduced-motion` is set THE SYSTEM SHALL remove translate and scale movement and
   SHALL keep colour and opacity changes that aid comprehension.

### Requirement DSM-07: Every control has its states

**User Story:** As an engineer, I want each control to say whether it is busy or failed, so that I
never read a stale number as a current one.

#### Acceptance Criteria

1. THE SYSTEM SHALL define default, hover, focus-visible, active, disabled, loading and error
   states for the scrubber and its controls.
2. WHILE an evaluate query is running THE SYSTEM SHALL show elapsed time, and IF the query fails
   THE SYSTEM SHALL show its reason code and SHALL keep the last returned value.

### Requirement DSM-08: The design-rule check bites

**User Story:** As a maintainer, I want the refused visual patterns caught automatically, so that
gradient and template styling cannot return.

#### Acceptance Criteria

1. WHEN `scripts/check-design.sh` runs THE SYSTEM SHALL scan `web/` for gradients,
   `backdrop-filter`, side borders wider than 1 px, panel radius above 12 px and the Inter font,
   and SHALL exit non-zero on a hit.
2. WHEN one violation is planted in a scratch copy under `runs/` THE SYSTEM SHALL record the
   non-zero output and SHALL delete the copy.

### Requirement DSM-09: Evidence, gates and mutants

**User Story:** As a maintainer, I want the new layer guarded by tests and real browser evidence,
so that the design claim is reproducible.

#### Acceptance Criteria

1. WHEN `scripts/check-web.sh` runs THE SYSTEM SHALL pass typecheck, build and more tests than
   the issue 11 baseline of 55, and `scripts/check-fast.sh` SHALL stay green without lowering a
   `MIN_TESTS` floor.
2. WHEN the Python guards are mutated with the `DS` prefix THE SYSTEM SHALL kill every mutant,
   and the web guards SHALL be covered by Vitest tests.
3. WHEN the evidence is recorded THE SYSTEM SHALL include same-origin browser network output,
   contrast and latency tables, dark and light screenshots at 1440 by 900 and 390 by 844, a
   reduced-motion run and row K46 in `docs/KIRO_USAGE.md`.

## Proof

The `design-system-motion` spec with its Correctness review, the failing-first test output, the
Vitest and Python tests, the `DS` mutants, `scripts/check-design.sh` with a planted violation,
the contrast script output, `scripts/scrub_latency.py` with 200 measured updates in
`docs/progress.md`, headless Chrome screenshots and a reduced-motion run, and row K46.