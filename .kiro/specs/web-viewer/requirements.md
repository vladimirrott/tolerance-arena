# Requirements Document

## Introduction

The web viewer is a static React, TypeScript and Three.js app under `web/`. It loads the
per-piece binary glTF meshes and the manifest that `arena export-meshes` writes for one pose and
shows the two pieces in a 3D scene with orbit controls, inside a Cloudscape shell. It needs no
server: every request is a same-origin static file under a relative path. The viewer never computes
a verdict and shows no number that the manifest does not carry.

This spec covers issue 49 only. The API routes and replay panel (#11), the design polish,
scrubbing and transitions (#26), and the piece panel and gap map (#47) are out of scope.

## Requirements

### Requirement WV-01: Static app and relative base path

**User Story:** As a reviewer, I want the built app to work from any base path, so that a static
file server can host it without rewriting a URL.

#### Acceptance Criteria

1. WHEN the app is built with `base: "./"` THE SYSTEM SHALL emit HTML and assets that use no
   absolute path.
2. WHEN the app loads THE SYSTEM SHALL request `data/pose/manifest.json` and every piece file by a
   relative same-origin URL.

### Requirement WV-02: One typed manifest parse with named refusals

**User Story:** As an engineer, I want a malformed manifest refused by name, so that a bad export
cannot render a misleading scene.

#### Acceptance Criteria

1. WHEN the manifest is parsed THE SYSTEM SHALL use one typed function that returns the manifest
   and its 4 by 4 CAD-to-view matrix.
2. WHEN the manifest is missing a required piece, holds a SHA-256 that is not 64 hexadecimal
   characters, holds a non-finite matrix entry, or names an unknown unit THE SYSTEM SHALL refuse it
   with a visible error that names the reason and SHALL render no scene.

### Requirement WV-03: Piece placement by the manifest matrix alone

**User Story:** As an engineer, I want the scene to show exactly what the exporter wrote, so that
the viewer adds no conversion of its own.

#### Acceptance Criteria

1. WHEN a piece is added to the scene THE SYSTEM SHALL apply the manifest CAD-to-view matrix and no
   other conversion.
2. WHEN a loaded piece is placed THE SYSTEM SHALL make its scene bounding box equal the mesh
   bounding box transformed by that matrix within 1e-6, checked by a pure TypeScript test that
   uses no WebGL context.

### Requirement WV-04: Tokens and theme

**User Story:** As an engineer, I want one calm instrument panel in either mode, so that colour
carries meaning and the screen stays readable.

#### Acceptance Criteria

1. WHEN a colour is used THE SYSTEM SHALL take it from the single tokens file, and a test SHALL
   fail on a hex or `rgb(` literal in any other file under `web/src`.
2. WHEN the app starts THE SYSTEM SHALL use the dark theme by default and SHALL follow
   `prefers-color-scheme` for the light theme.
3. WHEN the shell renders THE SYSTEM SHALL use Cloudscape components and self-hosted IBM Plex Sans
   and IBM Plex Mono, with no CDN font request.

### Requirement WV-05: Offline and same-origin source

**User Story:** As a reviewer, I want the app to make no outside request, so that the viewer works
offline and sends nothing anywhere.

#### Acceptance Criteria

1. WHEN the source under `web/src` is scanned THE SYSTEM SHALL contain no absolute `http` URL and
   no `fetch` to another origin.

### Requirement WV-06: Responsive layout

**User Story:** As an engineer, I want the workbench to fit a narrow screen, so that I can inspect
a pose on a phone without horizontal scrolling.

#### Acceptance Criteria

1. WHEN the viewport is 390 px wide THE SYSTEM SHALL show no horizontal scroll, checked by a test
   on the CSS rules and by the owner's screenshots at 390 by 844 and 1440 by 900 in both modes.

### Requirement WV-07: Keyboard access and visible focus

**User Story:** As a keyboard user, I want to reach the scene and its controls, so that I can
orbit, reset the camera and change the theme without a pointer.

#### Acceptance Criteria

1. WHEN a keyboard user presses Tab THE SYSTEM SHALL reach the canvas, the camera reset button and
   the theme switch, each with a visible focus ring.

### Requirement WV-08: Sample pose and reproducible build

**User Story:** As a reviewer, I want the committed sample pose and a clean build, so that the app
runs from a fresh checkout without a CAD kernel.

#### Acceptance Criteria

1. WHEN the sample pose is generated THE SYSTEM SHALL use `arena export-meshes` at angle 0 degrees
   and offset 0 mm into `web/public/data/pose/` and commit the manifest and both piece files.
2. WHEN `npm ci --ignore-scripts` has run THE SYSTEM SHALL pass `npm run build` and `npm test`
   with no network access.

### Requirement WV-09: Web gate and evidence

**User Story:** As a maintainer, I want one web gate with a test floor, so that an empty test run
cannot pass as success.

#### Acceptance Criteria

1. WHEN `scripts/check-web.sh` runs THE SYSTEM SHALL run typecheck, build and tests, fail on zero
   tests, echo the test count, and be named in `docs/KIRO_USAGE.md`.
2. WHEN the web change lands THE SYSTEM SHALL keep `check-fast.sh`, `check-geometry.sh` and
   `check-agents.sh` green without lowering a `MIN_TESTS` floor.

## Proof

The committed sample pose and its manifest, `bash scripts/check-web.sh`, the three Python gates,
the Correctness review of the properties in `design.md`, and `docs/KIRO_USAGE.md` row K34.