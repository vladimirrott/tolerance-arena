# Design Document

## Overview

`scripts/make_coverage_plot.py` is a pure-Python figure generator in the style of
`scripts/make_gap_plot.py`. It imports `math`, `json`, `re` and `tolerance_arena.oracle`. It imports
no CAD library, no agent runtime and no network client. It reads one record, validates it, and
returns the SVG text for one theme. `main()` reads every `assets/recorded/analyst-*.json` and writes
`assets/coverage-<record slug>-<theme>.svg` for both themes.

The figure is the declared box: 0 to 90 degrees on x and -1.2 to 1.2 mm on y. The shaded region is
the set where `reference_clearance_mm(angle, offset)` is below `MINIMUM_CLEARANCE_MM` (1.5 mm). The
measured rows of the record are points numbered from 1 in request order. The baseline grid of the
record is a set of small crosses. The two themes share the signal colours and differ in the tinted
neutrals, as the design steering asks.

Covers CM-01 to CM-05.

## Architecture

```mermaid
flowchart LR
    R["assets/recorded/analyst-*.json"] --> L["load_record: credential scan, bounds"]
    L --> O["oracle: violation outline"]
    L --> P["measured rows and baseline grid"]
    O --> S["render(theme): SVG"]
    P --> S
    S --> A["assets/coverage-*-light.svg and -dark.svg"]
    A --> T["tests/test_coverage_plot.py"]
    A --> README["README.md and assets/README.md"]
```

`load_record` scans the raw text before `json.loads`. It refuses a key pattern, a credentialed URL,
a boolean, a non-finite number, a non-numeric coordinate, and a coordinate outside the oracle's
`ANGLE_RANGE_DEG` or `OFFSET_RANGE_MM`. The same scan is used by the test that guards the committed
records, so a record cannot be committed and then drawn by different rules.

## Components and interfaces

- `load_record(path) -> dict`: read, scan and validate one record. Raises `RecordError` on a
  credential, a credentialed URL, a malformed row, a non-finite value or an out-of-bounds coordinate.
  Covers CM-01.
- `credential_found(text) -> bool` and `credentialed_url_found(text) -> bool`: the two scans. The
  first matches Groq-style `gsk_` keys, OpenAI-style `sk-` keys, a `GROQ_API_KEY` assignment, an
  `api_key` field and a `Bearer` token. The second matches a URL with `user:password@` userinfo.
  Covers CM-01.
- `slug(path) -> str` and `output_name(path, theme) -> str`: `analyst-` is removed from the record
  stem, so the four records map to eight stable file names. Covers CM-04.
- `gap(angle_deg, offset_mm) -> float`: one call to the oracle. Covers CM-03.
- `violation_outline(angle_step_deg=0.5) -> list[tuple[float, float]]`: the upper boundary of the
  region. Bisection finds the two angles where the oracle gap at the lowest offset equals the
  requirement, then the offset where the gap equals the requirement at each sampled angle. The
  polygon closes along the bottom of the box. Every vertex is a contour point of the oracle.
  Covers CM-03.
- `point_in_polygon(outline, angle_deg, offset_mm) -> bool`: ray casting in data coordinates.
  Covers CM-03.
- `region_minimum() -> tuple[float, float, float]`: the smallest oracle gap in the box and its pose,
  from a scan that includes 45 degrees and -1.2 mm. Covers CM-03 and CM-05.
- `baseline_points(record) -> list[tuple[float, float]]`: the product of the record's baseline
  angles and offsets. Covers CM-02.
- `caption(record) -> str`: the description used by the SVG and quoted by the README. It names one
  recorded run, the box, the measured count, the baseline count, the region minimum and the run's
  smallest measured gap, and it states that no rate and no speed comparison is claimed. Covers
  CM-05.
- `render(record, theme) -> str`: the whole SVG. It places measured labels with a deterministic
  greedy search over eight neighbouring positions, rejects a position that intersects a placed
  label or leaves the plot, and draws a leader line when the label is not centred on the point.
  Covers CM-02 and CM-04.
- `main(recorded_dir, out_dir)`: write all eight files. Covers CM-04.

## Data model

The script reads these fields and ignores the rest:

- `started_at`, `provider`, `model_id`: the caption's date, provider and model.
- `measured[]`: `angle_deg`, `offset_mm`, `verdict`, `gap_mm`, in request order. The list order is
  the request order, and the label is `index + 1`.
- `baseline.angles_deg[]`, `baseline.offsets_mm[]`: the grid. The record holds 7 angles by 3
  offsets, 21 points, for all four runs.

The output uses data attributes so a test can parse the SVG without re-implementing the layout:
`class="measured"` with `data-index`, `data-angle`, `data-offset`, `data-verdict`, `data-gap`;
`class="baseline"` with `data-angle`, `data-offset`; `class="violation-region"` on the polygon and
`class="violation-outline"` on its upper boundary.

## Numerical method

The region is `{(a, d) : oracle(a, d) < 1.5}`. The oracle gap grows with the offset over the whole
box because the obstacle centre radius `46 + d` stays above the 40 mm pin orbit. One offset root
exists at each angle where the lowest offset violates. Bisection uses 80 iterations, so the root is
exact to double precision. The two end angles are found the same way on the bottom edge.

The outline samples the root curve every 0.5 degrees and includes both end angles. The test scans
the box at 0.25 degrees by 0.02 mm, compares `point_in_polygon` with `oracle < 1.5`, and requires
every disagreement to lie within one scan step of the outline. A Hypothesis property checks points
farther than 0.05 mm of gap from the boundary, where the classification must be exact.

Label placement uses a 12 px IBM Plex Mono label, eight candidate offsets at 16 px, and axis-aligned
intersection. It is deterministic in request order, so the committed file is stable.

## Correctness properties

Written for the Kiro IDE Correctness workflow and reviewed in this session. Each property has an
ordinary test outside Kiro. The property tests use Hypothesis where the input is a generated point
or a generated secret.

**Property 1: The committed records are sanitised.** For every file in `assets/recorded/`, the
credential scan and the credentialed-URL scan find nothing, and for any generated Groq-style key or
credentialed URL planted in a record text, the scan finds it. **Validates: Requirement CM-01**

**Property 2: The drawn points are the record's measured rows in request order.** For any committed
record and either theme, the parsed measured elements equal the `measured` rows one for one: index
`i + 1`, the row's angle, offset, verdict and gap, and a point at that data coordinate.
**Validates: Requirements CM-02, CM-04**

**Property 3: The shaded region is the oracle's sub-requirement region.** For any point in the box
whose oracle gap is farther than 0.05 mm from 1.5 mm, `point_in_polygon` equals `gap < 1.5`; for the
dense scan, every disagreement lies within one sampling step of the outline.
**Validates: Requirement CM-03**

**Property 4: The baseline crosses are the record's grid.** For any committed record and either
theme, the parsed baseline elements equal the product of `baseline.angles_deg` and
`baseline.offsets_mm`, 21 points for each of the four runs. **Validates: Requirement CM-02**

**Property 5: A committed figure equals a fresh render, and the two themes differ only in the
neutrals.** For any committed record and theme, the asset file equals `render(record, theme)`; the
light and dark files both carry the measured count, the baseline count, the requirement label, a
title and a description. **Validates: Requirements CM-04, CM-05**