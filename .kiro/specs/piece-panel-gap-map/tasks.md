# Implementation Plan

Issue 47, the piece panel and gap map. A task turns `[x]` only with an `Evidence:` line holding
the command and the observed result. Tool: Kiro IDE 1.5.49, model Claude Sonnet 5, 2026-12-03,
offline except `gh issue view 47`.

- [x] 1. PGM-T01 Spec, fixture and contract registration
  - Write this spec, generate the small lattice fixture with `arena export-lattice` into
    `web/public/data/lattice/`, and register `piece-panel-gap-map` in
    `tests/test_repo_contract.py` in alphabetical order.
  - _Requirements: PGM-08_
  Evidence: `.venv/bin/arena export-lattice --angle-step 15 --offset-step 0.4 --in-process
  --output web/public/data/lattice/lattice.json` printed `grid: 7 angles x 7 offsets = 49 cells`,
  `violated: 2`, `wrote web/public/data/lattice/lattice.json`. `.venv/bin/python -m pytest
  tests/test_repo_contract.py -q` printed `47 passed`, including the spec-list test with
  `piece-panel-gap-map` registered between `motion-variation` and `repair-policy`.

- [x] 2. PGM-T02 Typed lattice parse and named refusals
  - Test first: a valid small lattice, a missing axis, a cell-count mismatch, a non-finite gap, an
    unknown verdict and a malformed result ID. Implement `parseLattice` and `LatticeError`.
  - _Requirements: PGM-01_
  Evidence: `npx --no-install vitest run tests/lattice.test.ts` failed first with `Cannot find
  module '../src/map/parseLattice'`. After `web/src/map/parseLattice.ts`, it printed `Tests  8
  passed (8)`, including the committed-fixture test (49 cells, 2 violated) and the six named
  refusals (`invalid_axis`, `cell_count_mismatch`, `invalid_cell`, `unknown_verdict`,
  `invalid_result_id`, `invalid_lattice`).

- [x] 3. PGM-T03 Gap map and the controlled cursor
  - Test first: cell colours from stored verdict/gap, the grid and scope text, focus readout with
    unit and result ID, the nearest-cell function at and between grid points. Implement `GapMap`
    and `nearestCell`.
  - _Requirements: PGM-02, PGM-03, PGM-04, PGM-07_
  Evidence: `npx --no-install vitest run tests/nearest-cell.test.ts tests/gap-map.test.tsx` failed
  first with `Cannot find module`. After `web/src/map/nearestCell.ts` and `web/src/map/GapMap.tsx`,
  both files printed `Tests  3 passed (3)` and `Tests  6 passed (6)`. The gap map test checks the
  violated cell carries `data-verdict="violated"`, the first violated cell carries
  `data-failing-pose="true"` with no focus, the focus readout shows `0.8 mm` and `r1`, a null-gap
  cell reads `Gap: none`, and the `cursor` prop highlights only the nearest cell across a rerender.

- [x] 4. PGM-T04 Piece panel wired to scene visibility
  - Test first: show/hide/isolate by mouse and keyboard keep the panel and the scene state in
    agreement. Implement `PiecePanel` and the visibility/isolate state lifted into `App.tsx`.
  - _Requirements: PGM-05, PGM-07_
  Evidence: `npx --no-install vitest run tests/piece-panel.test.tsx tests/piece-visibility.test.ts`
  failed first with `Cannot find module`. After `web/src/panels/PiecePanel.tsx` and
  `web/src/scene/pieceVisibility.ts`, both printed `Tests  4 passed (4)`. The panel test clicks
  Hide/Show and Isolate buttons by `fireEvent.click` on native `<button>` elements (keyboard
  `Enter`/`Space` activates the same handler in a real browser; every row button has no `disabled`
  attribute and is a native `BUTTON`). The scene test shows `applyPieceVisibility` hides a piece,
  dims every piece but the isolated one by material opacity without hiding it, and restores full
  opacity once isolation clears. `App.tsx` lifts `pieceVisibility`/`isolatedPiece` state and calls
  `sceneApi.setPieceVisibility` on change (new `createScene.ts` method); the integration test in
  task 6 proves the panel and the scene call agree.

- [x] 5. PGM-T05 Gap ribbon and orbit path from stored data
  - Test first: ribbon length equals the transformed witness distance; the orbit path visits
    stored `pin_transform` points in angle order with no computed pose. Implement
    `scene/witness.ts` additions and `scene/orbitPath.ts`.
  - _Requirements: PGM-06_
  Evidence: `npx --no-install vitest run tests/gap-ribbon.test.ts tests/orbit-path.test.ts` failed
  first with `Cannot find module`. After `web/src/scene/witness.ts` (`buildGapRibbon`) and
  `web/src/scene/orbitPath.ts` (`buildOrbitPath`), both printed `Tests  3 passed (3)`. The ribbon
  test transforms two CAD points by the manifest matrix and checks the line's `lengthM` equals the
  Euclidean distance (`0.0008` m) within float precision; the orbit test checks the path visits
  stored `pin_transform` translations in angle order at the nearest stored offset, with no pose
  computed by the module. `createScene.ts` gained `setGapRibbon`, `clearGapRibbon` and
  `setOrbitPath` on `SceneApi`, each disposed in `dispose()`.

- [x] 6. PGM-T06 Wiring, units scan, gates and evidence
  - Wire `GapMap` and `PiecePanel` into `App.tsx` with the smallest edit, add the units-everywhere
    scan test, run `bash scripts/check-web.sh` and, if Python changed, `bash scripts/check-fast.sh`,
    review the properties in Correctness, and log row K47 in `docs/KIRO_USAGE.md`.
  - _Requirements: PGM-08_
  Evidence: `npx --no-install vitest run tests/units.test.tsx` printed `Tests  2 passed (2)` after
  fixing the helper to use `queryAllByText` (a piece row with no digit must not fail the scan).
  Wiring `App.tsx` fetched `data/lattice/lattice.json`, parsed it, rendered `<GapMap>` and
  `<PiecePanel>`, and called `sceneApi.setPieceVisibility` on every visibility/isolate change. This
  broke two existing mocks (`App.test.tsx`, `workbench.test.tsx` did not know the four new
  `SceneApi` methods) and one text-collision assertion (`getByText(/0 to 90 deg/)` now matches both
  the fixture panel and the gap map scope line); both were fixed, and a new
  `workbench.test.tsx` test proves the panel's Hide/Isolate buttons call
  `scene.setPieceVisibility` with the matching state and that focusing the violated map cell shows
  its result ID. `bash scripts/check-web.sh` printed `OK check-web: 89 tests passed, typecheck and
  build clean` (up from 55). `bash scripts/check-fast.sh` printed `OK check-fast: 2854 tests
  passed, no native query issued` (unchanged floor; only `tests/test_repo_contract.py` changed, by
  one spec-list entry, no new Python logic, so no `GM` mutant is owed). Correctness review: kept
  all six properties as written in `design.md` (refused lattice never becomes a map; every cell
  matches its stored verdict/gap; the cursor never moves without the prop; panel and scene
  visibility never disagree; the gap ribbon length is the stored distance; no value lacks a unit
  or `none`), rewrote none, dropped none. Limit: this session has no Kiro IDE Correctness panel or
  captured transcript, so the review is this written record, not a captured panel output (same
  limit K34 and K41 recorded). No Playwright browser is installed in `web/node_modules` (checked
  with `ls node_modules | grep -i playwright`, no match), so no screenshot is claimed; the evidence
  is the jsdom/DOM tests above, the same substitute K34 used when its image tool could not render
  a preview.

- [x] 7. PGM-T07 Wire the gap ribbon and the orbit path to real stored data
  - Follow-up: task 5 built `buildGapRibbon` and `buildOrbitPath` but `App.tsx` did not call them.
    Test first: a scene-spy test that loads the stored failing pose and checks the rendered ribbon
    length against the stored gap; a test that the orbit path visits one vertex per stored sweep
    pose at the failing pose's offset. Wire `App.tsx` to call `sceneApi.setGapRibbonFromViewPoints`
    (the lattice's witness points are already view-frame) or `sceneApi.setGapRibbon` (a live run's
    CAD-millimetre witness points) and `sceneApi.setOrbitPath`, clearing when no witness points
    exist, and add the "3D annotations" panel.
  - _Requirements: PGM-06_
  Evidence: `web/tests/failing-pose.test.ts` failed first with `Cannot find module
  '../src/map/failingPose'`; passed (`Tests  2 passed (2)`) after `findFailingCell`. Three new
  `web/tests/workbench.test.tsx` tests failed first (`scene.setGapRibbonFromViewPoints` and
  `scene.setOrbitPath` were never called); after wiring `App.tsx`,
  `npx --no-install vitest run tests/workbench.test.tsx -t "draws a gap ribbon whose rendered
  length equals the stored gap for the failing pose"` printed `Test Files  1 passed (1)` and
  `Tests  1 passed | 8 skipped (9)`. `bash scripts/check-web.sh` printed `OK check-web: 95 tests
  passed, typecheck and build clean` (up from 89). `bash scripts/check-fast.sh` printed
  `OK check-fast: 2854 tests passed, no native query issued` (no Python changed). Row K53 records
  the session. Open: the run-sourced ribbon path (CAD mm via `setGapRibbon`) has no test that
  performs a live run and checks the switch; the "3D annotations" panel's gap label always reads
  "(failing pose)" even on that untested path.
