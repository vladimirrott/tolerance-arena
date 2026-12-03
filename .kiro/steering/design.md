---
inclusion: fileMatch
fileMatchPattern: "web/**/*"
---

# Design: the evidence workbench

These rules apply to everything under `web/`. Issue #11 builds the viewer and issue #26 sets its design system.

## What the screen is for

A mechanical engineer or tolerance analyst opens a failing finding, moves the pose, and watches the gap cross 1.5 mm. The screen is an instrument, so it reads as calm and dense. It is not a landing page.

- Layout: a split-panel workbench. Findings on the left, the 3D view in the centre, the inspector on the right with every number and its result ID.
- No hero section, no marketing sections, no card grid.
- Dials from the design-taste skill (Operate surface): variance 4, motion 5, density 6. Motion sits one step above the Operate range because the scrubber and the finding-to-3D transition carry meaning.

## Components and tokens

- Cloudscape (`@cloudscape-design/components`, Apache-2.0) supplies the shell, tables, split panel and flash messages. Set tokens with `applyTheme`, and set mode and density with `applyMode` and `applyDensity` from `@cloudscape-design/global-styles`. Dark is the default and light stays supported.
- No AWS logos, product names or marks anywhere. The look comes from the open design system. The contest rules ban third-party trademarks in the video.
- Fonts: IBM Plex Sans for text and IBM Plex Mono for measurements, self-hosted, set through the `fontFamilyBase` and `fontFamilyMonospace` tokens. Tabular figures for every measurement. No Inter and no CDN fonts, because the viewer works offline after installation.
- Colour: tinted neutrals plus two signal colours. One marks the measured gap and one marks a violation. Colour carries meaning and never decorates. Contrast is at least 4.5:1 for body text and 3:1 for large text and graphical objects, checked in both modes.
- The 3D view is custom Three.js. It follows the same tokens.

## Content

- Every number on screen comes from a stored result and shows its result ID in the inspector and on focus. No placeholder or example numbers. A value the engine did not return reads `none`.
- Every value carries its unit (mm, deg).
- The scope statement of a result stays visible next to it.
- The viewer never computes a verdict. It draws what the API returns.
- A contributor proposed by the AI carries the label `assumption, not validated` wherever it appears.
- Copy never says the AI finds failures faster than numerical search. Button labels are verb plus object.
- No em dashes, no buzzwords, no invented names, logos or metrics.

## Measurement scene

The viewer presents the pin and obstacle as metal under studio lighting, with a soft shadow on a ground disc. A translucent shell shows the declared clearance around the obstacle, and the stored verdict sets its colour. Witness points and the gap ribbon identify the measured interval. Every displayed number keeps its result ID and unit, and the scope statement stays beside the result.

## The demo tour

The public demo opens on a 12 second tour of the recorded 0.8 mm failure: the pin sweeps the recorded passing poses, the search lands on the failing pose, the clearance shell turns to the violation colour, and the gap ribbon appears. The tour script (`web/src/demo/tourScript.ts`) reads only the recorded sweep and verify files, so no caption holds a number of its own. Every caption number carries its unit and the result ID of the file it comes from, and the scope statement of the verdict stays beside the verdict in the last caption and under the scrubber. A poster (a rendered still of the failing pose) paints before the three.js chunk loads. With `prefers-reduced-motion` the page shows the final frame and a Play tour button. Skip tour, Replay tour and Play tour are native buttons, Escape skips, the caption is a polite live region, and the scrubber over the recorded poses stays disabled until the tour ends or is skipped.

## Motion

- A transition must show continuity or a state change. Decoration is dropped.
- Duration 150 to 300 ms. Ease-out only, `cubic-bezier(0.23, 1, 0.32, 1)`. Animate `transform` and `opacity`, and never `width`, `height`, `top` or `left`. Start from `scale(0.95)`, never from 0.
- Signature interaction: scrubbing. While the user drags the angle or the offset, the viewer asks the engine for the real gap and redraws the gap ribbon in thickness and signal colour. B0 measured about 8.8 ms per kernel query; the latency over HTTP is measured in issue #11 and recorded before anything claims it.
- A finding moves into the 3D view as a shared-element transition (View Transitions API, with a crossfade fallback).
- Omission results arrive in a staggered reveal of at most six items at 40 ms steps.
- Keyboard-initiated actions do not animate.
- `prefers-reduced-motion` swaps movement for a crossfade or an instant change and keeps colour and opacity changes that aid comprehension.

## Match and refuse

Purple or blue gradients, gradient text, glassmorphism, neon glow, side-stripe borders wider than 1 px, a centred hero over three equal cards, cards inside cards, an eyebrow label above every section, a border plus a wide shadow on one element, panel radius above 12 px, hand-drawn SVG, fake screenshots built from divs, custom cursors, pure black, pure white, invented metrics.

## The Halloween touch

One touch only: the failing pose appears as a translucent ghost of the pin at the position that violated. No bats, pumpkins, fog or themed fonts.

## States

Every control defines default, hover, focus-visible, active, disabled, loading and error. A loading state shows elapsed time. An error names its reason code.

## Sources

Distilled from `h3nryprod01/design-taste` at commit `3218793173ba67d88840296a45b0aec189d0a224` (MIT AND Apache-2.0) and from the Cloudscape documentation, both read on 2026-11-28. The `frontend-design` skill covers craft inside Claude Code. This file is what Kiro reads.
