# Requirements Document

## Introduction

Issue 47 adds two views to the evidence workbench so a judge can see the pieces and where the
design fails: a piece panel with 3D annotations (witness points, a gap ribbon, an orbit path),
and a gap map of the measured angle-by-offset box. Every number comes from an exported mesh
manifest or a stored lattice or sweep result. The viewer computes no verdict and no gap; it draws
what the files already carry.

This spec covers issue 47 only. The style, theme, motion layer, live scrubber (`web/src/scrub/`)
and design-rule check belong to issue 26 and stay out of scope here; this spec reads the existing
tokens but adds none. New API routes beyond issue 11, and the measurement engine, stay out of
scope. The scrubber of issue 26 is not built yet; the gap map cursor is a controlled prop so a
later scrubber can drive it.

## Requirements

### Requirement PGM-01: Typed lattice parse with named refusals

**User Story:** As an engineer, I want a malformed lattice file refused by name, so that a bad
export cannot render a misleading gap map.

#### Acceptance Criteria

1. WHEN the lattice JSON is parsed THE SYSTEM SHALL use one typed function that returns the grid
   axes, the requirement, the scope statement and the cell list.
2. WHEN the lattice is missing an axis, holds a non-finite cell value, an unknown verdict string,
   a cell count that does not match the declared axis lengths, or a malformed `result_id` THE
   SYSTEM SHALL refuse it with a visible error that names the reason and SHALL render no map.

### Requirement PGM-02: Gap map draws only stored cell values

**User Story:** As a tolerance analyst, I want every map cell to show the gap the engine actually
measured, so that the map never invents a number between grid points.

#### Acceptance Criteria

1. WHEN the gap map renders THE SYSTEM SHALL draw one cell per lattice grid point with a colour
   derived only from that cell's stored `minimum_distance_mm` or, when null, the neutral "no
   measurement" treatment.
2. WHEN a cell is below the stored minimum clearance THE SYSTEM SHALL use the violation colour for
   that cell, and WHEN a cell is at or above it THE SYSTEM SHALL use the neutral ramp.
3. WHEN the map renders THE SYSTEM SHALL show the grid axis bounds and step and the sentence that
   the map covers only that grid, both read from the lattice file and not from a formula in the
   viewer.
4. WHEN a lattice cell is the stored failing pose (its verdict is `violated`) THE SYSTEM SHALL
   mark that cell distinctly from the rest.

### Requirement PGM-03: A focused or hovered cell shows its gap, unit and result ID

**User Story:** As an engineer, I want a cell's exact measurement on focus, so that I can trace any
colour on the map back to its source.

#### Acceptance Criteria

1. WHEN a map cell receives pointer hover or keyboard focus THE SYSTEM SHALL show its angle in
   degrees, offset in millimetres, gap in millimetres (or `none` when the stored value is null)
   and its stored result ID.
2. WHEN a value is not returned by the engine THE SYSTEM SHALL render the word `none` and SHALL
   NOT render a placeholder number.

### Requirement PGM-04: A controlled cursor for a later scrubber

**User Story:** As a future integrator, I want the gap map's cursor driven by a prop, so that the
live scrubber of issue 26 can move it without this component changing.

#### Acceptance Criteria

1. WHEN the gap map is given a `cursor` prop naming an angle and an offset THE SYSTEM SHALL
   highlight the nearest grid cell to that pose and SHALL accept no other way to move the
   highlight from outside the component.
2. WHEN no `cursor` prop is given THE SYSTEM SHALL render the map with no highlighted cell other
   than the marked failing pose from Requirement PGM-02.

### Requirement PGM-05: Piece panel rows agree with the 3D scene

**User Story:** As an engineer, I want the piece list and the 3D view to stay in the same state,
so that hiding or isolating a piece in one place is reflected in the other.

#### Acceptance Criteria

1. WHEN the piece panel renders THE SYSTEM SHALL show one row per piece named in the mesh
   manifest, with its dimensions and units read from the manifest, and show, hide and isolate
   controls.
2. WHEN a piece is hidden by mouse or by keyboard THE SYSTEM SHALL remove it from the 3D scene and
   WHEN a piece is isolated THE SYSTEM SHALL dim every other piece in the 3D scene, both reachable
   and reversible through the same row.
3. WHEN a piece row receives hover or keyboard focus THE SYSTEM SHALL highlight the matching piece
   in the 3D scene, and WHEN the 3D scene's matching piece is focused THE SYSTEM SHALL highlight
   its row.

### Requirement PGM-06: Witness points, gap ribbon and orbit path from stored data only

**User Story:** As an engineer, I want the 3D annotations to show measured data, not a computed
guess, so that nothing on screen claims a measurement the engine did not make.

#### Acceptance Criteria

1. WHEN a stored result carries two witness points THE SYSTEM SHALL place both markers at those
   points, transformed by the manifest's CAD-to-view matrix, and SHALL draw no marker when the
   stored witness points are null.
2. WHEN both witness points exist THE SYSTEM SHALL draw one ribbon between them whose rendered
   length equals the stored gap within the display rounding, and SHALL use the violation colour
   when the stored verdict is `violated`.
3. WHEN an orbit path is requested for a stored lattice or sweep THE SYSTEM SHALL draw it from the
   `pin_transform` of each stored cell at one fixed offset, in angle order, and SHALL compute no
   pose itself.

### Requirement PGM-07: Every value carries a unit or reads none

**User Story:** As a judge, I want every number on these two views traceable and unit-carrying, so
that the screen never shows a bare or invented number.

#### Acceptance Criteria

1. WHEN a number is rendered in the piece panel, the gap map or its focus readout THE SYSTEM SHALL
   show its unit (mm or deg) beside it, and WHEN the stored value is null THE SYSTEM SHALL render
   `none`.

### Requirement PGM-08: Committed fixture and web gate

**User Story:** As a maintainer, I want one committed lattice fixture and a rising web gate count,
so that the two new views are tested from a real file, not a mock alone.

#### Acceptance Criteria

1. WHEN the fixture is generated THE SYSTEM SHALL use the existing `arena export-lattice` command
   and commit one small lattice JSON file under `web/public/data/lattice/`.
2. WHEN `bash scripts/check-web.sh` runs after this change THE SYSTEM SHALL pass with a higher
   test count than before the change, and `bash scripts/check-fast.sh` SHALL stay green if any
   Python changed.
