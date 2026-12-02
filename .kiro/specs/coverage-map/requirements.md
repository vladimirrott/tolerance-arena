# Requirements Document

## Introduction

Issue 37 draws where the analyst looked. `scripts/make_coverage_plot.py` reads a recorded analyst
run from `assets/recorded/` and writes a light and a dark SVG of the angle-by-offset box. The
figure shades the region where the analytic gap is below the frozen 1.5 mm requirement, numbers the
poses the analyst measured in request order, and marks the baseline grid points of the record.

Four recorded runs of 2026-12-02 are the inputs: the 19-pose run named by the issue, the 11-pose run
that stopped at the token cap, the 14-pose run whose model-written analysis found the violation, and
the 6-pose run whose model-written analysis found none. The README shows the 19-pose run and the
failure-found run side by side. Each figure shows one recorded run and the box. It claims no rate
and no speed comparison with numerical search.

The verifier does not change. No requirement, bound or tolerance changes to make a property pass.
Every number in a caption comes from a record or from `tolerance_arena.oracle`. The records are
sanitised before commit, and a test searches them for a key and for a credentialed URL.

Non-goals: a new verifier rule, a live provider call, a rate or success claim, an accuracy claim,
an interactive viewer, and a figure for a fixture other than `rotating_pin_v1`.

## Requirements

### Requirement CM-01: Sanitised recorded inputs

**User Story:** As a reviewer, I want the four recorded runs committed as sanitised JSON, so that the
figures reproduce offline and no credential enters Git history.

#### Acceptance Criteria

1. WHEN a record is committed THE SYSTEM SHALL store it under `assets/recorded/` with its provider,
   model, date, measured rows and baseline grid, and with no key and no credentialed URL.
2. IF a record text holds a key or a credentialed URL THEN THE SYSTEM SHALL refuse to draw it.
3. IF a measured row or baseline value is boolean, non-numeric, non-finite or outside the fixture
   bounds THEN THE SYSTEM SHALL refuse the record.
4. WHEN the committed records are scanned THE SYSTEM SHALL find all four runs of 2026-12-02 and no
   other file.

### Requirement CM-02: Coverage map content

**User Story:** As an engineer, I want to see where the analyst measured against where the failure
sits, so that a sampled miss is readable as a coverage gap and not as safety.

#### Acceptance Criteria

1. WHEN a run is drawn THE SYSTEM SHALL draw the box of 0 to 90 degrees by -1.2 to 1.2 mm, the
   oracle region below the requirement, every measured row in request order, and every baseline
   grid point of the record.
2. WHEN a measured row is drawn THE SYSTEM SHALL place its point at the row's angle and offset and
   label it with its 1-based request index.
3. WHEN the SVG is parsed THE SYSTEM SHALL expose one measured element per row with the row's angle,
   offset, verdict, gap and request index.
4. WHEN points are labelled THE SYSTEM SHALL keep each number inside the figure, clear of the axis
   labels and clear of the other numbers.

### Requirement CM-03: The shaded region comes from the oracle

**User Story:** As a reviewer, I want the shaded region computed by the independent formula, so that
the picture cannot drift from the clearance the verifier checks.

#### Acceptance Criteria

1. WHEN the region is computed THE SYSTEM SHALL use `tolerance_arena.oracle` and the frozen
   1.5 mm requirement, with no value copied from the native path.
2. WHEN a point lies farther than one sampling step from the outline THE SYSTEM SHALL classify it
   inside the region exactly when the oracle gap is below 1.5 mm.
3. WHEN the outline is compared with a dense oracle scan THE SYSTEM SHALL agree within one sampling
   step.
4. WHEN the region is drawn THE SYSTEM SHALL mark the gap below the requirement with the violation
   signal colour and keep the region inside the declared box.

### Requirement CM-04: Two themes, byte-identical regeneration

**User Story:** As a maintainer, I want the committed figures to equal what the script draws, so
that a stale picture fails a test.

#### Acceptance Criteria

1. WHEN the script runs THE SYSTEM SHALL write one light and one dark SVG for each committed record.
2. WHEN a committed SVG is compared with a fresh render of the same record and theme THE SYSTEM
   SHALL produce byte-identical output.
3. WHEN either theme is checked THE SYSTEM SHALL carry a title, a description, the measured count,
   the baseline count and the requirement label, as `tests/test_gap_plot.py` checks the gap figure.
4. WHEN the light and dark files are compared THE SYSTEM SHALL use the tinted neutral text and grid
   colours of the design steering and the same signal colours in both.

### Requirement CM-05: README and asset documentation

**User Story:** As a reader, I want the two runs beside each other with an honest caption, so that I
see one run's coverage gap and one run's find without a general claim.

#### Acceptance Criteria

1. WHEN the README shows the figures THE SYSTEM SHALL place the 19-pose run and the failure-found run
   side by side.
2. WHEN the caption is written THE SYSTEM SHALL say "one recorded run" and name the box, and claim
   no rate and no speed comparison with numerical search.
3. WHEN a number appears in a caption THE SYSTEM SHALL take it from a record or from
   `tolerance_arena.oracle`.
4. WHEN `assets/README.md` is read THE SYSTEM SHALL document the command that regenerates the maps
   and the recorded inputs it reads.