# Implementation Plan

Issue 26, one design system, live scrubbing and fluid transitions. A task turns `[x]` only with
an `Evidence:` line holding the command and the observed result. Tool: Kiro IDE 1.5.49, model
amazon-ergo, 2026-12-03, offline except `gh issue view 26` and `gh issue view 47`.

- [x] 1. DSM-T01 Register the spec and the correctness review
  - Write requirements, design and tasks; register `design-system-motion` in alphabetical
    position in `tests/test_repo_contract.py`; review the nine properties before implementation.
  - _Requirements: DSM-01, DSM-02, DSM-03, DSM-04, DSM-05, DSM-06, DSM-07, DSM-08, DSM-09_
  Evidence: `.venv/bin/python -m pytest tests/test_repo_contract.py -q -p no:cacheprovider`
  printed `47 passed`; the nine properties carry the Correctness review dated 2026-12-03 in
  `design.md` before the implementation.

- [x] 2. DSM-T02 Contrast script and tokens
  - Test first: black on white is 21, both modes pass the declared pairs, a weakened pair is
    reported, and the CLI names both modes. Implement the token parser, luminance, thresholds
    and the `DS` mutants for the contrast guards.
  - _Requirements: DSM-01, DSM-02_
  Evidence: `tests/test_contrast_tokens.py` was written before the script and failed at
  `FileNotFoundError`; `.venv/bin/python -m pytest tests/test_contrast_tokens.py -q
  -p no:cacheprovider` then printed `6 passed`. `.venv/bin/python scripts/contrast_tokens.py`
  printed `OK contrast: 30 pairs in dark and light meet the requirement`, with dark body text
  15.31:1 on the background and light body text 14.97:1.

- [x] 3. DSM-T03 Design-rule check
  - Test first: each refused pattern, the 1 px and 12 px limits, a clean tree, and a subprocess
    on a planted copy. Implement `scripts/check_design.py` and `scripts/check-design.sh`, plant
    one violation under `runs/`, quote the non-zero exit and delete the copy.
  - _Requirements: DSM-08_
  Evidence: `tests/test_design_rules.py` failed first with `FileNotFoundError`, then printed
  `5 passed`. `bash scripts/check-design.sh` on the tree prints
  `OK design: no refused pattern in /home/user/Desktop/tolerance-arena/runs/par/ide26/web`.
  In the scratch copy `runs/design-planted`, the same command printed
  `runs/design-planted/web/src/styles/planted.css:2: side-border: border-left: 4px solid
  var(--color-violation);`, then `FAIL design: 1 refused pattern(s)`, and `exit=1`; the copy was
  removed and `test ! -e runs/design-planted` printed `removed`.

- [x] 4. DSM-T04 Pure scrub state and the hook
  - Test first: randomized action sequences prove one in-flight query, latest-pose coalescing,
    last-value retention, no interpolation and error retention. Implement `scrubState.ts`, then
    `useScrubber.ts` against a deferred `evaluatePose`.
  - _Requirements: DSM-04, DSM-07_
  Evidence: `web/tests/scrub-state.test.ts` and `scrub-hook.test.tsx` failed first with
  `Cannot find module '../src/scrub/scrubState'` and `Failed to resolve import
  "../src/scrub/useScrubber"`. After the implementation, `vitest run` on those files printed
  `10 passed`; the randomized 300-run sequence holds at most one in-flight query, coalesces to
  the latest pose and changes `last` only on a resolution.

- [x] 5. DSM-T05 Scrubber component, ribbon and ghost
  - Test first: slider input, returned gap and result ID, ribbon thickness from the returned
    value, `none` for a null gap, a ghost only for `violated`, elapsed loading and the error
    code. Implement `Scrubber.tsx`, `styles/scrub.css` and the token additions.
  - _Requirements: DSM-01, DSM-04, DSM-05, DSM-07_
  Evidence: `web/tests/scrubber.test.tsx` failed first with `Failed to resolve import
  "../src/scrub/Scrubber"` and then printed `5 passed`. The test drags the angle and offset,
  renders `0.8 mm`, `1.5 mm`, `result-1` and the scope, reads `data-gap-mm="0.8"`,
  `data-signal="violation"`, a `scaleY` ribbon, a ghost at `45 deg`, `none` for a null gap and
  `rate_limited` while the last value stays.

- [x] 6. DSM-T06 Motion and reduced motion
  - Test first: constants, View Transition path, crossfade fallback, reduced-motion instant path
    and the CSS media query. Implement `motion.ts`, the shared-element handoff and the
    reduced-motion rules.
  - _Requirements: DSM-03, DSM-06_
  Evidence: `web/tests/motion.test.ts` failed first with `Failed to resolve import
  "../src/scrub/motion"` and then printed `8 passed`. Headless Chrome 158 recorded
  `viewTransitionsSupported: true` and `calls: 1` in `runs/issue26-transition.json` for the
  finding handoff. Under emulated reduced motion, `runs/issue26-reduced-motion.json` records
  `media: true`, `ribbonTransform: "none"`, `ghostTransform: "none"`, `runningAnimations: 0` and
  empty handoff names.

- [x] 7. DSM-T07 Small App wiring and keyboard reach
  - Test first: the scrubber renders in the app, updates the run pose, findings and inspector
    are focusable, and the handoff runs after findings arrive. Make the smallest `App.tsx` edit
    and extend `layout.test.ts` and the token test for fonts and focus.
  - _Requirements: DSM-01, DSM-03, DSM-04, DSM-06_
  Evidence: the App wiring test failed first with `Unable to find a label with the text of:
  Scrub angle (deg)` and the keyboard test failed with `expected null to be '0'`. After the
  wiring, `bash scripts/check-web.sh` printed `OK check-web: 86 tests passed, typecheck and
  build clean`, up from 55. The CDP Tab run recorded `reached: {finding: true, scrubber:
  true, inspector: true, visibleRing: true}` with `solid 2px` on each.

- [x] 8. DSM-T08 Scrub latency script
  - Test first: nearest-rank percentiles, one query at a time, at least 200 updates and refusal
    of a mismatched result. Implement `scripts/scrub_latency.py`, then measure 200 real loopback
    updates and record p50 and p95 in `docs/progress.md`.
  - _Requirements: DSM-04, DSM-09_
  Evidence: `tests/test_scrub_latency.py` failed first with `FileNotFoundError` and then printed
  `6 passed`. `.venv/bin/python scripts/scrub_latency.py --requests 200 --output
  runs/scrub-latency.json` sent 200 sequential updates on one loopback HTTP/1.1 connection and
  printed `warm_up_ms: 4023.503`, `p50_ms: 20.315`, `p95_ms: 32.666`, `max_ms: 225.209`,
  `min_ms: 11.519`, `mean_ms: 22.701`.

- [x] 9. DSM-T09 Browser evidence, gates and row K46
  - Build and serve the app, capture both modes at 1440 by 900 and 390 by 844, capture the
    same-origin network log and a reduced-motion run, run both gates, kill the `DS` mutants,
    and write the progress and K46 records with quoted observed output.
  - _Requirements: DSM-09_
  Evidence: `bash scripts/check-web.sh` printed `OK check-web: 86 tests passed, typecheck and
  build clean`; `bash scripts/check-fast.sh` printed `OK check-fast: 2871 tests passed, no
  native query issued`. The `DS` run printed `mutants: 15  KILLED=15  SURVIVED=0  CAPPED=0
  INVALID=0  BROKEN=0`, `RESULT: every mutant killed, controls clean`, control 17 passed before
  and after. Chrome 158 wrote the four `docs/screenshots/issue26-*.png` captures at 1440 by
  900 and 390 by 844 in both modes, with `scrollWidth` 390 and `innerWidth` 390 and only
  `http://127.0.0.1:8877` plus two inline `data:` font URLs in the network log. The K46 row
  records the session.