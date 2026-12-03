# Design Document

## Overview

Issue 26 adds one token-driven motion layer and one live scrubber to the viewer that issues 49
and 11 built. The scrubber is a small pure state machine plus a React component. It sends the
pose to the existing evaluate route and renders only the typed result. The 3D annotations that
belong to issue 47 consume the same tokens; this spec owns the scrubber's own gap ribbon and
ghost indicator and the shared-element handoff that moves a finding toward the 3D view.

No dependency is added. The Plex packages are already locked in `web/package-lock.json`, and
their WOFF2 files exist under `web/node_modules/@fontsource/` after `npm ci`, so the build
self-hosts them. No font is fetched.

## Architecture

```mermaid
flowchart LR
    DRAG["Angle or offset input"] --> STATE["scrubState: pure reducer"]
    STATE -->|one pose| CLIENT["api/client evaluatePose"]
    CLIENT -->|POST /api/v1/evaluate| API["local API, issue 11"]
    API -->|typed VerificationResult| STATE
    STATE -->|last returned sample| VIEW["Scrubber: readout, ribbon, ghost"]
    TOKENS["theme/tokens.css"] --> VIEW
    TOKENS --> SCENE["SceneCanvas and issue 47 annotations"]
    MOTION["scrub/motion: View Transition or crossfade"] --> VIEW
    MOTION --> SCENE
    CHECK["scripts/check_design.py"] --> WEB["web/src"]
    CONTRAST["scripts/contrast_tokens.py"] --> TOKENS
    LATENCY["scripts/scrub_latency.py"] --> API
```

Covers DSM-01 to DSM-09.

## Components and interfaces

- `theme/tokens.css`: the only colour literals. It keeps dark on `:root` and light on
  `:root[data-theme="light"]`, adds the ghost opacity token, and keeps the motion duration and
  ease. Covers DSM-01, DSM-02, DSM-05 and DSM-06.
- `theme/useTheme.ts`: unchanged behaviour, dark first and system light, with the Plex token
  stacks. Covers DSM-01.
- `main.tsx`: imports the locked `@fontsource` CSS. Vite copies the WOFF2 files into the build,
  so the font URLs are relative and same-origin. Covers DSM-01.
- `scrub/scrubState.ts`: pure types and reducer. `ScrubState` holds `target`, `inFlight`,
  `revision`, `inFlightRevision`, `last` and `error`. `reduceScrub` returns the next state and
  the one pose to send. It sends at most one query and coalesces to the latest target. Covers
  DSM-04 and DSM-07.
- `scrub/useScrubber.ts`: React binding. It calls `evaluatePose`, feeds resolutions back to the
  reducer and ignores a late reply from a superseded token. It never writes a gap of its own.
  Covers DSM-04 and DSM-07.
- `scrub/Scrubber.tsx`: angle and offset range inputs with numeric readouts, the last engine
  result, the gap ribbon and the ghost indicator. `GapRibbon` derives only display geometry from
  the returned gap and threshold. `GhostPin` renders only when the returned verdict is
  `violated`. Covers DSM-04, DSM-05 and DSM-07.
- `scrub/motion.ts`: `MOTION_DURATION_MS = 200`, the design easing constant,
  `runSharedTransition(update)` and `handoffFindingToScene()`. The first uses
  `document.startViewTransition` when present and otherwise a crossfade. The second names the
  finding as the old shared element and the scene frame as the new one, then restores the names.
  Covers DSM-03 and DSM-06.
- `styles/app.css` and `styles/scrub.css`: responsive stacking, focus rings, control states, the
  ribbon and ghost, and the reduced-motion rules that remove transform movement while keeping
  opacity and colour. Covers DSM-03, DSM-05, DSM-06 and DSM-07.
- `App.tsx`: the only wiring edit. It renders `Scrubber`, updates the run pose from it, marks the
  finding and inspector focusable, and starts the handoff when findings arrive. Covers DSM-03,
  DSM-04 and DSM-06.
- `scripts/check_design.py` and `scripts/check-design.sh`: a standard-library scan of `web/src`
  and `web/index.html` for the five refused patterns, with a non-zero exit on a hit. Covers
  DSM-08.
- `scripts/contrast_tokens.py`: parses the token file, computes WCAG relative luminance and
  contrast for the declared pairs in both modes, and exits non-zero on a failure. Covers DSM-02.
- `scripts/scrub_latency.py`: starts the real server with a `CadWorker`, sends at least 200
  sequential scrub updates on one loopback connection and reports p50, p95 and max. Covers
  DSM-04.

## Data models

`Pose` is `{ angleDeg: number; offsetMm: number }`. `ScrubSample` is derived from
`VerificationResult`: `pose` from `result.scenario`, `gapMm` from
`result.query.minimum_distance_mm`, `verdict` from `result.constraints[0].verdict`,
`thresholdMm` from that constraint, `resultId` from `result.result_id`, and `scope` from
`result.scope.statement`. A missing constraint yields `none`, never a derived verdict.

`ScrubState` starts with no target, no in-flight query, no sample and no error. A request stores
the target and starts one query. A resolution stores the sample. If a newer revision was
requested while the query ran, the reducer starts exactly one follow-up for the latest target.
A rejection stores the error and leaves `last` untouched.

The declared scrub bounds are angle 0 to 90 degrees and offset -1.2 to 1.2 mm, the same fixture
bounds the API validates. The browser does not validate a verdict; the server refuses an
out-of-bounds pose with `invalid_pose`.

## Correctness properties

Written for the Kiro IDE Correctness workflow. Each property has a linked Vitest or pytest test.

**Property 1: At most one query is in flight.** For any sequence of requests, resolutions and
rejections, the reducer never has more than one in-flight pose, and every follow-up carries the
latest requested pose. **Validates: Requirement DSM-04**

**Property 2: The display is the last returned value.** For any action sequence, `last` changes
only on a resolution, the gap equals the value inside that resolution, and no action produces a
number from interpolation. **Validates: Requirements DSM-04, DSM-05**

**Property 3: A failure keeps the last value.** For any rejection after a resolution, `last` is
unchanged and the error carries its reason code. **Validates: Requirements DSM-04, DSM-07**

**Property 4: Contrast is computed and sufficient.** For the known pair black on white the
function returns 21, and every declared text and graphical pair in both token modes meets its
threshold. **Validates: Requirement DSM-02**

**Property 5: The design scan catches each refused pattern and allows the limit.** For any
scratch file holding one refused pattern the scan reports it and exits non-zero, while 1 px side
borders, a 12 px radius and the Plex font stack pass. **Validates: Requirement DSM-08**

**Property 6: Motion stays inside the design envelope.** Every duration constant is 150 to
300 ms, the easing is the design curve, reduced motion returns no shared movement, and the CSS
media query removes transform translation and scale while keeping opacity. **Validates:
Requirements DSM-03, DSM-06**

**Property 7: The build is same-origin.** For a production build, the emitted CSS references the
local Plex WOFF2 files by relative URL and no emitted file names another origin. **Validates:
Requirement DSM-01**

**Property 8: The latency report is a real sample.** For any sample of at least 200 updates, the
reported p50 and p95 are nearest-rank values of the measured durations, the request count equals
the updates, and a result for a different pose is refused. **Validates: Requirement DSM-04**

**Property 9: The ghost is a signal.** For any sample whose returned verdict is `violated` the
ghost renders, for any other verdict it does not, and no ghost appears when there is no sample.
**Validates: Requirement DSM-05**

### Correctness review, Kiro IDE, 2026-12-03

Reviewed the nine properties against DSM-01 to DSM-09 before implementation. Kept 1 to 9,
rewrote none, dropped none, added none. Property 2 was checked to exclude a client-side
threshold comparison: the ribbon reads the verdict the result carries. Property 3 was checked
against the coalescing path so an error cannot erase the last measured value. Property 7 was
checked against the existing `relative-base` build test, which already refuses an absolute path.
The review is this record; Kiro exposes no property API to the agent.

## Testing strategy

Tests are written before the implementation and watched failing. Python tests live in `tests/`
and use importlib for the scripts. Web tests live in `web/tests/` so the source scans cover
`web/src` only.

- `tests/test_design_rules.py`: clean tree, each refused pattern, the 1 px and 12 px limits, and
  a subprocess run on a planted scratch copy that exits non-zero.
- `tests/test_contrast_tokens.py`: black on white is 21, both modes pass every declared pair, a
  weakened pair is reported, and the CLI output names both modes.
- `tests/test_scrub_latency.py`: nearest-rank percentiles, at least 200 updates, a concurrency
  detector proving one query at a time, and refusal of a result for a different pose.
- `web/tests/scrub-state.test.ts`: randomized action sequences assert properties 1, 2, 3 and 9.
- `web/tests/scrub-hook.test.tsx`: deferred evaluate promises prove coalescing, last-value
  retention, stale-token handling and the error code.
- `web/tests/scrubber.test.tsx`: slider input, the returned gap and result ID, the ribbon
  thickness token, `none` for a null gap, the ghost for `violated`, loading elapsed time and the
  error state.
- `web/tests/motion.test.ts`: the constants, the View Transition path, the crossfade fallback
  and the reduced-motion instant path.
- `web/tests/tokens.test.ts` and `layout.test.ts`: extended for same-origin font files,
  reduced-motion transform removal and the focusable controls.
- `web/tests/App.test.tsx` and `workbench.test.tsx`: keep their current assertions and cover the
  small wiring edit.

`bash scripts/check-web.sh` runs typecheck, build and the Vitest count. The `DS` mutants target
the three Python scripts, and their scope is the three Python test files.