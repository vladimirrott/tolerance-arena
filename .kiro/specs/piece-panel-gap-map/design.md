# Design Document

## Overview

Two new components plus 3D annotations, added to the existing static web viewer of issue 49 and
wired through the local API of issue 11. `web/src/panels/PiecePanel.tsx` lists the pieces from the
mesh manifest with show/hide/isolate controls. `web/src/map/GapMap.tsx` draws a heat map of one
stored lattice file. `web/src/scene/` gains witness point markers (already present from issue 11),
a gap ribbon and an orbit path, all driven by stored data. Neither component measures anything or
infers a verdict; both are pure renderers of typed, parsed JSON.

## Architecture

```mermaid
flowchart LR
    LAT["lattice.json (arena export-lattice)"] --> PARSE["parseLattice: one typed function"]
    PARSE -->|LatticeError code| ERR["Visible named error, no map"]
    PARSE --> MAP["GapMap.tsx"]
    CURSOR["cursor prop (angle, offset)"] --> MAP
    MAN["mesh manifest"] --> PANEL["PiecePanel.tsx"]
    PANEL -->|visibility, isolate| SCENE["SceneCanvas (issue 49/11)"]
    RESULT["stored finding / lattice cell"] --> WITNESS["scene/witness.ts: markers + ribbon"]
    RESULT --> ORBIT["scene/orbitPath.ts: pin_transform per cell"]
    WITNESS --> SCENE
    ORBIT --> SCENE
    TOKENS["theme/tokens.css (read only)"] --> MAP
    TOKENS --> PANEL
```

Covers PGM-01 to PGM-08.

## Components and interfaces

- `map/parseLattice.ts`: `parseLattice(value: unknown): Lattice` and `LatticeError` with a `code`.
  Validates `schema_version`, `axes.angle_deg`/`axes.offset_mm` (bounds, step, values array,
  count matching `values.length`), `requirement.minimum_clearance_mm`, `scope_statement`, and each
  cell's `angle_deg`, `offset_mm`, `requirement_verdict` (one of `satisfied`, `violated`,
  `indeterminate`), `minimum_distance_mm` (finite number or `null`), `result_id` (non-empty
  string) and optional `witness_points_view_m`/`pin_transform`. Refuses a cell count that does not
  equal `angles.length * offsets.length`. Has no React, Three.js or DOM import, mirroring
  `manifest/parseManifest.ts`. Covers PGM-01.
- `map/GapMap.tsx`: renders an SVG grid, one `<rect>` per cell, coloured by
  `requirement_verdict`/`minimum_distance_mm`, with the grid bounds/step and the scope sentence
  printed beside it. Accepts `lattice: Lattice`, `cursor?: { angleDeg: number; offsetMm: number }`
  and reports focus/hover detail through an `onCellFocus` callback the host (`App.tsx`) renders as
  text. The failing cell (first `violated` verdict) is marked with a distinct outline, independent
  of the cursor. Covers PGM-02, PGM-03, PGM-04, PGM-07.
- `map/nearestCell.ts`: pure function, `cursor` pose to the nearest grid cell index pair; used by
  `GapMap` and unit-tested alone. Covers PGM-04.
- `panels/PiecePanel.tsx`: one row per manifest piece with a name, dimensions computed from the
  committed piece's own data (or `none` when a dimension is not carried), and three buttons
  (show/hide, isolate, reset). Props: `pieces: Piece[]`, `visibility: Record<string, boolean>`,
  `isolated: string | null`, and `onVisibilityChange`/`onIsolateChange` callbacks; state lives in
  `App.tsx` so the panel and the scene share one source of truth. Each row is a native `<button>`
  with `aria-pressed` for its toggle state, reachable by Tab, so focus-visible styling comes from
  the existing `:focus-visible` rule in `styles/app.css` (read only, not edited). Covers PGM-05,
  PGM-07.
- `scene/witness.ts`: `buildGapRibbon(pointA, pointB, matrix, verdict)` returns a `THREE.Line` (or
  cylinder) between the two transformed witness points, length-matched to the Euclidean distance
  between them, coloured `--color-violation` or `--color-gap` by verdict. Pure function returning
  a disposable `Object3D`; `createScene.ts` already exposes `setWitnessPoints`, so this module adds
  `setGapRibbon` beside it without changing the existing witness marker code. Covers PGM-06.
- `scene/orbitPath.ts`: `buildOrbitPath(cells: LatticeCell[], offsetMm: number)` filters the
  lattice to the cells at the nearest stored offset to `offsetMm`, sorts by `angle_deg`, and maps
  each cell's `pin_transform` translation column to a `THREE.Line` polyline. No pose is computed;
  every point comes from a stored `pin_transform`. Covers PGM-06.
- `App.tsx`: the smallest edit. It fetches `data/lattice/lattice.json` beside the pose manifest,
  parses it with `parseLattice`, and renders `<GapMap>` and `<PiecePanel>` in the existing
  `SpaceBetween` layout, passing the already-loaded `scene` pieces to `PiecePanel` and the parsed
  lattice to `GapMap`. No new fetch target beyond the one lattice file; no change to the existing
  run/replay/findings panels.

## Data models

`Lattice` holds `schemaVersion`, `fixture`, `checkedPair: string[]`, `scopeStatement`, `axes: {
angleDeg: Axis; offsetMm: Axis }`, `requirement: { minimumClearanceMm: number; text: string }` and
`cells: LatticeCell[]`. `Axis` holds `bounds: [number, number]`, `step: number`, `values:
number[]`. `LatticeCell` holds `angleDeg`, `offsetMm`, `verdict: "satisfied" | "violated" |
"indeterminate"`, `gapMm: number | null`, `resultId: string`, `witnessPointsViewM:
[number,number,number][] | null`, `pinTransform: Mat4 | null`. `LatticeError.code` is one of
`invalid_lattice`, `invalid_axis`, `cell_count_mismatch`, `invalid_cell`, `unknown_verdict`,
`invalid_result_id`. `PieceRow` (panel-local) holds `name`, `dimensionsMm: Record<string, number>
| null`, `visible: boolean`, `isolated: boolean`.

## Correctness properties

Written for the Kiro IDE Correctness workflow. Each property has a linked ordinary Vitest test in
`web/tests/`.

**Property 1: A refused lattice never becomes a map.** For any lattice with a missing axis, a
non-finite cell value, an unknown verdict string, a cell count that disagrees with the declared
axes, or a malformed `result_id`, `parseLattice` throws the matching `LatticeError` code and the
app renders that code with no map. **Validates: Requirement PGM-01**

**Property 2: Every map cell matches its stored cell exactly.** For a parsed lattice, each
rendered cell's colour class is a pure function of that cell's own `requirement_verdict` and
`minimum_distance_mm` against the lattice's own `minimum_clearance_mm`, and no two cells with
identical stored values render different colours. **Validates: Requirement PGM-02**

**Property 3: The cursor never moves without the prop.** For any sequence of re-renders with an
unchanged `cursor` prop, the highlighted cell index does not change; for any `cursor` value, the
highlighted cell is the grid cell whose centre is closest to that pose by Euclidean distance in
(angle, offset) space. **Validates: Requirement PGM-04**

**Property 4: Panel and scene visibility never disagree.** For any sequence of show/hide/isolate
actions on a piece row, the set of pieces rendered in the scene equals the set the panel marks
visible, and isolating one piece dims every other piece and no other state change occurs.
**Validates: Requirement PGM-05**

**Property 5: The gap ribbon length is the stored distance.** For any pair of non-null witness
points and any CAD-to-view matrix, the rendered ribbon's length equals the Euclidean distance
between the two points after each is transformed by the matrix, within 1e-6. **Validates:
Requirement PGM-06**

**Property 6: No value appears without a unit or `none`.** Scanning the rendered text of the piece
panel and the gap map's focus readout, every numeric token is immediately followed by `mm` or
`deg`, or the whole value is the literal `none`. **Validates: Requirement PGM-07**

## Testing strategy

Tests are written before the implementation and watched failing. They live in `web/tests/`.

- `lattice.test.ts`: a valid small lattice, a missing axis, a cell-count mismatch, a non-finite
  `minimum_distance_mm`, an unknown verdict string, and a malformed `result_id`; each refusal's
  code is asserted.
- `gap-map.test.tsx`: renders the committed fixture, asserts the violated cell has the violation
  class, a satisfied cell has the neutral class, the scope sentence and grid bounds text are
  present, and a cell's focus readout shows its gap, unit and result ID; a null-gap cell reads
  `none`.
- `nearest-cell.test.ts`: pure function table test for exact grid points, points between grid
  points, and points outside the bounds (clamped to the nearest edge cell).
- `piece-panel.test.tsx`: renders two piece rows, clicks hide and isolate, asserts the scene prop
  the panel's parent receives changes accordingly; a keyboard `Enter`/`Space` on a row toggles the
  same state as a click.
- `gap-ribbon.test.ts`: pure Three.js-free (Node environment) test of `buildGapRibbon`'s returned
  geometry length against the Euclidean distance of two sample points through a known matrix.
- `orbit-path.test.ts`: builds a path from a small set of fake cells with known `pin_transform`
  translations and asserts the polyline visits them in angle order with no extra or missing
  point.
- `units.test.tsx`: regex-scans the rendered DOM text of the panel and the map's focus readout for
  a bare number not followed by `mm`, `deg` or equal to `none`.

## Fixture

`web/public/data/lattice/lattice.json` is committed, generated with
`arena export-lattice --angle-step 15 --offset-step 0.4 --in-process --output
web/public/data/lattice/lattice.json` (7 by 7 = 49 cells, small enough to commit and inspect, with
two violated cells at 45 degrees so the map has a real failing pose to mark).
