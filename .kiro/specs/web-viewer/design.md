# Design Document

## Overview

`web/` is a Vite 8, React 19 and TypeScript 5.9 static app. It has no server code. A typed
manifest module reads `data/pose/manifest.json`, a Three.js scene module loads the two glTF pieces
and applies the manifest matrix, and a Cloudscape shell supplies the header and controls. The
viewer draws the manifest and the meshes. It computes no clearance, verdict or repair.

## Architecture

```mermaid
flowchart LR
    IDX["index.html, base ./"] --> APP["App.tsx"]
    APP --> URL["assetUrl: relative same-origin"]
    URL --> MAN["manifest.json"]
    MAN --> PARSE["parseManifest: one typed function"]
    PARSE -->|ManifestError code| ERR["Visible named error, no scene"]
    PARSE --> SCENE["SceneCanvas: Three.js"]
    URL --> GLB["pin.glb, obstacle.glb"]
    GLB --> SCENE
    SCENE --> PLACE["placePiece: manifest matrix only"]
    THEME["useTheme: dark default, matchMedia light"] --> SHELL["Cloudscape shell"]
    THEME --> SCENE
    TOKENS["tokens.css: only colour literals"] --> SHELL
    TOKENS --> SCENE
```

Covers WV-01 to WV-09.

## Components and interfaces

- `lib/assetUrl.ts`: `assetUrl(path)` resolves a relative path against `document.baseURI` and
  refuses an origin that differs from `window.location.origin`. Covers WV-01 and WV-05.
- `manifest/parseManifest.ts`: `parseManifest(value: unknown): Manifest` and `ManifestError` with a
  `code`. It validates the top-level unit `mm`, the view frame `m`, the 4 by 4 finite
  `cad_to_view` matrix, the required pieces `pin` and `obstacle`, each piece file name, each
  SHA-256 of 64 hexadecimal characters, each piece unit `mm`, and each piece matrix. It has no
  React, Three.js or DOM import. Covers WV-02.
- `scene/placePiece.ts`: `toMatrix4(matrix)` and `placePiece(object, matrix)`. The only transform
  applied to a loaded piece is the manifest matrix. Covers WV-03.
- `scene/SceneCanvas.tsx`: renderer, camera, lights, `OrbitControls`, resize handling and a
  `resetCamera` handle. It loads each piece with `GLTFLoader`, places it, fits the camera to the
  resulting bounds and reports a piece load failure by name. The canvas has `tabIndex=0` and an
  `aria-label`. Covers WV-03 and WV-07.
- `theme/useTheme.ts`: `dark` unless `matchMedia("(prefers-color-scheme: light)")` matches; a
  change listener follows the system until the user toggles, and the toggle sets
  `document.documentElement.dataset.theme`. It calls `applyMode` and `applyDensity` from
  `@cloudscape-design/global-styles` and `applyTheme` from
  `@cloudscape-design/components/theming` for the Plex font tokens. Covers WV-04.
- `theme/tokens.css`: the only file under `web/src` with a hex or `rgb(` literal. It defines the
  dark palette on `:root`, the light palette on `:root[data-theme="light"]`, the scene colours,
  the focus ring, the Plex font stacks and the motion tokens. Covers WV-04.
- `App.tsx`: fetches the manifest, shows a loading line, a named error `Alert` with no canvas, or
  the scene. The header holds the theme switch and the camera reset button. Covers WV-01, WV-02
  and WV-07.
- `styles/app.css`: the responsive shell, `overflow-x: hidden`, `minmax(0, 1fr)` tracks,
  `max-width: 100%` on the canvas and the `:focus-visible` ring. Covers WV-06 and WV-07.

## Data models

`Manifest` holds `schemaVersion`, `unit: "mm"`, `viewFrame: { unit: "m", upAxis: "+Y",
handedness: "right" }`, `cadToView: Mat4`, `pieces: Piece[]`, optional `tessellation` and optional
`pose`. Fixture manifests may carry `obstacle_radius_mm`, the radius of the exported obstacle cylinder in millimetres. `Piece` holds `name`, `fileName`, `sha256`, `unit: "mm"` and `cadToView: Mat4`. `Mat4` is a
tuple of four tuples of four finite numbers. `Pose` holds `fixture`, `angleDeg` and `offsetMm`.

`ManifestError.code` is one of `invalid_manifest`, `unknown_unit`, `invalid_matrix`,
`invalid_sha256`, `missing_piece`, `duplicate_piece`, `invalid_piece`. `App` maps a fetch failure to
`manifest_unavailable`, a JSON failure to `manifest_invalid_json`, and a piece load failure to
`piece_load_failed`. Every error is rendered with its code and no canvas is mounted.

## Correctness properties

Written for the Kiro IDE Correctness workflow. Each property has a linked ordinary Vitest test in
`web/tests/`.

**Property 1: A refused manifest never becomes a scene.** For any manifest with a missing
required piece, a SHA-256 of the wrong length, a non-finite matrix entry or an unknown unit,
`parseManifest` throws the matching `ManifestError` code, and the app renders that code with no
canvas. **Validates: Requirements WV-02**

**Property 2: Placement is the manifest matrix and nothing else.** For any loaded piece, the
scene bounding box equals the loaded mesh bounding box transformed by the manifest matrix within
1e-6, with no other scale, axis swap or translation, and the child's local transform is unchanged.
**Validates: Requirements WV-03**

**Property 3: The build is relative and same-origin.** For a build with `base: "./"`, the emitted
HTML and assets reference no absolute path, the source holds no absolute `http` URL, and every
request URL resolves to the document origin. **Validates: Requirements WV-01, WV-05**

**Property 4: Colour has one source and the theme follows the system.** For any file under
`web/src` other than `theme/tokens.css`, no hex or `rgb(` literal occurs; with no stored choice the
mode is dark, and a `prefers-color-scheme: light` match selects light. **Validates:
Requirements WV-04**

**Property 5: The workbench fits and is keyboard reachable.** For a 390 px viewport the CSS
constrains every track to the viewport and hides horizontal overflow, and the canvas, reset button
and theme switch are focusable with a `:focus-visible` ring. **Validates: Requirements WV-06,
WV-07**

**Property 6: The committed pose is the exporter's pose.** For each committed piece, the SHA-256
of the file equals the manifest entry, and the manifest pose is angle 0 degrees and offset 0 mm.
**Validates: Requirements WV-08**

## Testing strategy

Tests are written before the implementation and watched failing. They live in `web/tests/` so the
source scans cover `web/src` only.

- `manifest.test.ts`: a valid manifest, a missing piece, a short and a non-hex SHA-256, a NaN,
  an Infinity and a string matrix entry, an unknown top-level and piece unit, and the named code
  of each refusal.
- `App.test.tsx`: a mocked fetch returns each refused manifest; the error code is visible and no
  canvas exists. A valid manifest renders the scene stub, the reset button and the theme switch.
  The scene module is mocked, so jsdom needs no WebGL.
- `placement.test.ts`: reads the committed GLB files, takes the `POSITION` accessor bounds from
  the glTF JSON chunk, transforms their eight corners by the manifest matrix, and compares the
  result with `THREE.Box3().setFromObject(placePiece(...))` within 1e-6. No renderer is created.
- `relative-base.test.ts`: builds with `base: "./"` into a temporary directory, checks the HTML
  and every emitted asset for absolute paths, scans `web/src` for `http://`, `https://` and a
  cross-origin `fetch`, and checks `assetUrl` against a different origin.
- `tokens.test.ts`: scans every `web/src` file except `theme/tokens.css` for hex and `rgb(`
  literals, checks the dark default and the `prefers-color-scheme` listener with a mocked
  `matchMedia`, and checks the Plex `@fontsource` imports.
- `layout.test.ts`: reads `styles/app.css`, checks `overflow-x: hidden`, `minmax(0, 1fr)`,
  `max-width: 100%`, the `:focus-visible` rule and the motion tokens, and renders the controls to
  check `tabIndex` and accessible names.
- `sample-pose.test.ts`: hashes the committed GLB files with Node crypto and compares them with
  the manifest, and checks the nominal pose.

`scripts/check-web.sh` runs `npm run typecheck`, `npm run build`, then `npm test`, parses the
Vitest count and fails when it is zero.

## Decisions

- The app applies the manifest matrix to the loaded piece and performs no other conversion. The
  acceptance criterion defines the expected scene bounds as the loaded mesh bounds transformed by
  that matrix, and the test uses that definition.
- `tokens.css` is the only colour file. Three.js reads the scene colours from the CSS custom
  properties at run time, so no numeric colour literal appears in TypeScript.
- The manifest parser is pure TypeScript with no DOM import, so its refusals are testable without
  a browser. `App` owns the fetch and the visible error.
- The two required piece names are `pin` and `obstacle`, the pair of the `rotating_pin_v1`
  fixture. An extra piece is loaded and shown; a missing required piece is refused.
- The theme starts dark. JavaScript reads `prefers-color-scheme` before the first render and
  follows later changes until the user chooses a mode, which satisfies the light-theme rule
  without a second copy of the palette.
- Tests live outside `src`, so the colour and URL scans never match their own fixtures.