# Implementation Plan

Issue 49, the static web viewer. A task turns `[x]` only with an `Evidence:` line holding the
command and the observed result. Tool: Kiro IDE 1.5.49, model amazon-ergo, 2026-12-02, offline
except `gh issue view 49`.

- [x] 1. WV-T01 Spec, sample pose and web scaffold
  - Write this spec, generate the nominal pose with `arena export-meshes` into
    `web/public/data/pose/`, add `web/node_modules/` and `web/dist/` to `.gitignore`, and add the
    Vite, TypeScript and Vitest configuration. Register `web-viewer` in the repository contract.
  - _Requirements: WV-01, WV-08_
  Evidence: `.venv/bin/arena export-meshes --angle-deg 0 --offset-mm 0 --output web/public/data/pose`
  printed `pose: angle_deg=0 offset_mm=0`, `pin.glb` SHA-256
  `24564279927fa5e8dcf1fc311f107b5fe033f234eb9215d4013e6d52012629e6` and `obstacle.glb`
  SHA-256 `cf56c42d5bfacdd08d454b683b0118c027f8222618f75eb19f69d5c937e53acb`. The three files are
  committed. `npm run typecheck` exited 0. `tests/test_repo_contract.py` lists `web-viewer`, and
  `bash scripts/check-fast.sh` printed `OK check-fast: 1436 tests passed, no native query issued`.

- [x] 2. WV-T02 Typed manifest parse and named refusals
  - Test first: a valid manifest, a missing piece, a wrong SHA-256 length, non-finite matrix
    entries and an unknown unit. Implement `parseManifest` and `ManifestError`.
  - _Requirements: WV-02_
  Evidence: before the implementation, `npm test` failed with
  `Failed to resolve import "../src/manifest/parseManifest"`. After it,
  `npx --no-install vitest run tests/manifest.test.ts tests/sample-pose.test.ts` printed
  `Tests  20 passed (20)`. The parser refuses `missing_piece`, `invalid_sha256`,
  `invalid_matrix`, `unknown_unit`, `invalid_piece`, `duplicate_piece` and `invalid_manifest`.
  The committed GLB hashes match the manifest.

- [x] 3. WV-T03 Scene placement by the manifest matrix
  - Test first: the committed GLB bounds transformed by the manifest matrix equal the scene
    bounds within 1e-6 with no WebGL. Implement `placePiece`, `toMatrix4`, the GLB bounds reader
    and the Three.js scene with orbit controls and camera reset.
  - _Requirements: WV-03, WV-07_
  Evidence: before the implementation, `npm test` failed with
  `Failed to resolve import "../src/scene/placePiece"`. After it,
  `npx --no-install vitest run tests/placement.test.ts` printed `Tests  4 passed (4)` in the Node
  environment: the loaded mesh bounds transformed by `cad_to_view` equal
  `Box3.setFromObject(placePiece(...))` within `1e-6`, and the child local transform is
  unchanged. No renderer or WebGL context is created.

- [x] 4. WV-T04 Tokens, theme and responsive shell
  - Test first: no colour literal outside `tokens.css`, dark default, `prefers-color-scheme`
    light, no horizontal overflow at 390 px, visible focus. Implement the Cloudscape shell, the
    Plex fonts, the theme switch and the CSS.
  - _Requirements: WV-04, WV-06, WV-07_
  Evidence: `npx --no-install vitest run tests/App.test.tsx tests/theme.test.tsx` printed
  `Tests  8 passed (8)`; `npx --no-install vitest run tests/tokens.test.ts
tests/layout.test.ts tests/asset-url.test.ts` printed `Tests  11 passed (11)`. The scans find no
  hex or `rgb(` literal outside `src/theme/tokens.css`, no CDN font, `overflow-x: hidden`,
  `minmax(0, 1fr)`, `max-width: 100%`, a 2 px `:focus-visible` ring and reduced-motion CSS.

- [x] 5. WV-T05 Relative base, offline scans and the running app
  - Test first: a `base: "./"` build has no absolute path, no absolute `http` URL and no
    cross-origin fetch in `web/src`. Implement `assetUrl` and the manifest loading states. Serve
    the built app and inspect the canvas and layout at 1440 by 900 and 390 by 844, dark and light.
  - _Requirements: WV-01, WV-02, WV-05, WV-06_
  Evidence: `npx --no-install vitest run tests/relative-base.test.ts` printed `Tests  2 passed (2)`;
  the build emitted `./assets/index-*.js` and no absolute path. `assetUrl` resolves against
  `document.baseURI` and throws `cross_origin_refused` for another origin. A headless Chrome run
  against `npm run preview` measured, at 1440 by 900 and 390 by 844 in both modes:
  `scrollWidth` 1425 at `innerWidth` 1440 and 390 at 390, a focusable canvas with a 2 px solid
  focus outline, both controls enabled, `data-ready="true"` and a non-blank canvas. Screenshots
  are under `runs/wv-screens/` and were removed after the record; the image tool could not render
  them, so the evidence is the CSS/DOM tests and the measured pixels (no pure white or black).

- [x] 6. WV-T06 Web gate, Python gates and evidence
  - Add `scripts/check-web.sh` with typecheck, build, tests, a zero-test failure and an echoed
    count. Run it and the three Python gates, review the properties in Correctness, and log row
    K34 in `docs/KIRO_USAGE.md`.
  - _Requirements: WV-08, WV-09_
  Evidence: after `npm ci --ignore-scripts --offline` (143 packages), `bash scripts/check-web.sh`
  printed `OK check-web: 45 tests passed, typecheck and build clean`. The Python gates printed
  `OK check-fast: 1436 tests passed, no native query issued`,
  `OK check-geometry: 190 native tests passed` and
  `OK check-agents: 411 tests passed; all 2037 collected tests belong to a gate`. The floors are
  unchanged at 1436, 190 and 411. The Correctness review kept properties 1, 3, 4, 5 and 6,
  rewrote 2 to name the loaded bounds and the unchanged child transform, and dropped none. Row
  K34 records the session.