# Design Document

## Overview

M2 adds two pure-Python modules and extends the fixture, oracle and sweep. `motion.py` holds rigid
transforms and a validated kinematic tree. `bindings.py` holds the closed contributor vocabulary,
the declared offset bindings and the realized fixture values. `fixture.py` builds the realized
solids. `oracle.py` takes the same realized inputs and shares no geometry code with the kernel.
`verify.py` records the contributor values on each result and states the grid spacing in a sweep.

The transform convention is explicit. A point is a column vector. `parent.compose(child)` applies
`child` first and then `parent`. A revolute joint places its child by
`parent_frame * rotation(axis, q) * inverse(child_frame)`. The fixture authors the pin centre at
`(orbit, 0, 4)` in the child frame, so an identity pair of joint frames reproduces the B0 geometry.
The obstacle is a fixed child of the same base. A world transform above the base is therefore a
common rigid transform of the pair.

## Architecture

```mermaid
flowchart LR
    S["scenario: angle, offset"] --> B["bindings.py: validate, realize"]
    V["Variation: coating, growth, play"] --> B
    B --> F["fixture.py: realized solids"]
    B --> O["oracle.py: independent gap"]
    M["motion.py: transforms, tree"] --> F
    F --> N["native.py: OCCT distance"]
    N --> VY["verify.py: result, sweep"]
    O --> VY
```

`motion.py` imports `math` only. `bindings.py` imports `motion.py`, `oracle.py` and `units.py`.
`fixture.py` imports `bindings.py` and build123d. `verify.py` imports all three. No module imports
the agent runtime, a web framework or a network client. Covers MV-01 to MV-08.

## Components and interfaces

- `motion.Transform(translation_mm, rotation_xyzw)`: frozen rigid transform with a unit quaternion.
  `identity()`, `compose(child)`, `inverse()`, `apply_point(point)`, `rotation_matrix()` and
  `as_tuple()`. Rejects booleans, non-finite values and a non-unit quaternion. Covers MV-01.
- `motion.rotation_about_axis(axis, angle_deg)` and `motion.translation(x, y, z)`: transform
  constructors. The axis must be a finite unit vector and the angle finite. Covers MV-01 and MV-02.
- `motion.FixedJoint(id, parent, child, transform)` and
  `motion.RevoluteJoint(id, parent, child, parent_frame, child_frame, axis, limits_deg)`:
  declared joints. `motion.KinematicTree(joints, world=Transform.identity(), root="base")`
  rejects a cycle, a second parent, an unknown parent, a duplicate id, a self-parent, an
  unsupported kind, reversed limits and a unit mismatch in a frame. Covers MV-02.
- `KinematicTree.pose(joint_positions, fixed_transforms=None)`: returns one world transform per
  occurrence. Revolute ids must appear exactly once; fixed ids take no motion. An optional fixed
  transform realizes an offset. Out-of-limit values are rejected, never clamped. Covers MV-01
  and MV-02.
- `bindings.OffsetBinding(id, parameter, unit, bounds)`: a declared offset. The parameter suffix
  sets the dimension (`_mm` length, `_deg` angle), the unit must be supported in that dimension,
  and `value(raw)` converts once and enforces the bounds. Covers MV-02 and MV-03.
- `bindings.Variation`: frozen, closed model with `coating_mm=0`, `orbit_growth_mm=0` and
  `angular_play_deg=0`. `from_mapping` rejects unknown names. Each field is strict and bounded.
  Covers MV-03 and MV-06.
- `bindings.RealizedFixture`: realized angle, offset, radii, orbit radius, placement radius,
  height and the two local transforms. `bindings.realize(angle_deg, offset_mm, variation)` checks
  the fixture domain and the caps before any CAD work. Covers MV-03 and MV-04.
- `bindings.angular_play_samples(angles, angular_play_deg)`: the nominal angles plus a
  fixed-spacing grid (`ANGULAR_SAMPLE_SPACING_DEG = 0.25`) inside the symmetric play interval.
  The grid is anchored at each nominal angle, so a wider play only adds samples. A single scenario
  uses the signed play on its angle; a sampled range uses the absolute play as its half-width.
  Covers MV-05 and MV-06.
- `fixture.build_pin(q_deg, *, orbit_radius_mm=40.0, radius_mm=2.0)` and
  `fixture.build_obstacle(delta_mm, nominal_radius_mm=46.0, *, radius_mm=2.0)`: the B0 signatures
  stay valid. `fixture.build_realized(realized)` builds both solids from the realized values and
  checks each one before measurement. Covers MV-04 and MV-07.
- `oracle.reference_clearance_mm(q_deg, delta_mm, nominal_radius_mm=46.0, *, coating_mm=0.0,
  orbit_growth_mm=0.0, angular_play_deg=0.0)`: planar centre distance minus
  `4 + 2 * coating_mm`, with the pin orbit at `40 + orbit_growth_mm` and the pin angle at
  `q + angular_play_deg`. Imports only `math`. Covers MV-04 and MV-06.
- `verify.evaluate(scenario, measure=None, settings=None, variation=None)`: the default measure
  builds the realized geometry; an injected measure is the test seam. The result stores the
  variation, and its validator recomputes the oracle with those same values. Covers MV-04.
- `verify.sweep(angles_deg, offsets_mm, measure=None, settings=None, variation=None)`: adds
  `angle_spacing_deg`, `offset_spacing_mm` and `variation` to `SweepResult`. The validator checks
  that the spacings are the adjacent differences of the reported grid and that the scope statement
  names the spacing and the grid-only limit. Covers MV-05.

## Data models

`Variation` is a closed pydantic model with strict finite floats and field validators. The caps are
`COATING_RANGE_MM = (0.0, 0.2)`, `ORBIT_GROWTH_RANGE_MM = (-0.15, 0.15)` and
`ANGULAR_PLAY_RANGE_DEG = (-0.5, 0.5)`. A cap is a validation bound, never a clamp.

`RealizedFixture` holds the values used by both the kernel and the oracle:
`angle_deg`, `offset_mm`, `pin_angle_deg`, `pin_orbit_radius_mm`, `pin_radius_mm`,
`obstacle_radius_mm`, `obstacle_placement_radius_mm`, `obstacle_angle_deg`,
`cylinder_height_mm`, `pin_transform` and `obstacle_transform`. The two local transforms include
the orbit translation and the obstacle polar placement, so the fixture does not recompute them.

`ClearanceResult` gains `variation` with a zero default, so existing callers and JSON stay valid.
Its oracle check uses `variation`. `SweepResult` gains `angle_spacing_deg`, `offset_spacing_mm` and
the same variation. `Scope` and the verdict rules are unchanged.

The scope statement of a sweep has the form:
`Sampled grid only: N points (A angles x O offsets), angle spacing <...> deg, offset spacing
<...> mm for the pair pin/obstacle. This says nothing about angles or offsets between grid points,
other occurrence pairs, or any assembly.` A single value on an axis has no adjacent spacing and
says `single angle` or `single offset`.

## Correctness properties

Written for the Kiro IDE Correctness workflow and reviewed in this session. Each property has an
ordinary Hypothesis test outside Kiro.

**Property 1: A common rigid transform leaves the gap unchanged, including nested transforms.**
For any valid scenario, any contributors and any rigid world transform, the native distance of the
transformed pair equals the untransformed distance within 1e-5 mm. **Validates: Requirements
MV-01, MV-04**

**Property 2: A closed or inconsistent mechanism is rejected.** For any joint graph with a cycle,
a second parent, an unknown parent, a duplicate id or a self-parent, and for any non-unit axis or
quaternion, reversed limit or dimensionally inconsistent binding unit, validation raises. No
geometry is built. **Validates: Requirement MV-02**

**Property 3: The gap does not decrease as the obstacle offset grows.** For any angle in the
fixture limits, any contributors and offsets d1 <= d2 in [-1.2, 1.2] mm, the oracle gap at d1 is at
most the gap at d2, up to 1e-12 mm of floating-point roundoff. **Validates: Requirements MV-03,
MV-06**

**Property 4: Adding grid points never removes a failure.** For any non-empty grids G and G' with
G a subset of G', `failure_found` on G implies `failure_found` on G'. **Validates: Requirement
MV-05**

**Property 5: Out-of-bounds offsets, angles and contributors are rejected.** For any angle outside
[0, 90], offset outside [-1.2, 1.2], coating outside [0, 0.2], orbit growth outside [-0.15,
+0.15], angular play outside [-0.5, +0.5], or any boolean, string or non-finite value, validation
raises and no kernel query runs. **Validates: Requirements MV-03, MV-06**

**Property 6: Coating lowers the gap by exactly twice its thickness.** For any valid scenario and
any t1, t2 in [0, 0.2], the gap difference `gap(t1) - gap(t2)` equals `2 * (t2 - t1)` within 1e-12
mm in the oracle, and within 1e-5 mm in the kernel. The gap is non-increasing in t.
**Validates: Requirements MV-03, MV-06**

**Property 7: Angular play widens a sampled range monotonically.** For any base angle q and play
values p1, p2 with `|p1| <= |p2|` whose samples lie inside the fixture limits, the sample set at
p1 is a subset of the sample set at p2, so the minimum oracle gap over the narrower set is at
least the minimum over the wider set. **Validates: Requirements MV-05, MV-06**

**Property 8: Kernel and oracle agree for every contributor.** For any angle, offset, coating,
orbit growth and angular play on the declared grid, the native distance equals the oracle within
1e-5 mm. **Validates: Requirements MV-04, MV-07**

**Property 9: Realized geometry carries the offset.** For any offset in bounds, the built obstacle
centre is at polar radius `46 + offset` and 45 degrees, and the measured gap equals the oracle
within 1e-5 mm. **Validates: Requirements MV-04, MV-07**

**Property 10: Sweep spacing is the grid spacing.** For any non-empty angle and offset lists, the
reported spacing tuples equal the adjacent differences of the reported grid, the scope statement
contains the spacing and the grid-only limit, and the JSON carries both. **Validates: Requirement
MV-05**

### Correctness review

Reviewed in Kiro IDE 1.5.49 on 2026-12-02 (issue 8). The five candidate properties in the issue
map to properties 1, 3, 4 and 5; the coating and angular-play candidates map to 6 and 7. Kept all
of them, with two clarifications. Property 1 now states the transform convention, so a nested fixed
transform is a common transform and not a second interpretation. Property 7 is about the minimum
over a sampled angular interval, not a single pose: at the 45 degree pose a signed play moves the
pin away from the obstacle and raises the gap, while a wider sampled interval can only contain a
lower or equal minimum. Dropped none. Added properties 8, 9 and 10 because the issue's acceptance
criteria also require contributor agreement, realized geometry and explicit spacing. The first
run of property 3 found a real counterexample to a literal reading: offsets 0 and
-6.49e-15 mm at q = 57 degrees gave 6.789663076277927 and 6.789663076277929 mm, so the float
outputs decreased by 2e-15 mm for the larger offset. The physical function is non-decreasing; the
property now allows 1e-12 mm of roundoff, which is not an engineering bound and does not change
the 1e-5 mm kernel tolerance. Property 7 also failed on its first reading, and the sampling design
changed rather than the requirement. The first design sampled q and the two play endpoints, so a
wider play could drop an interior sample: at q = 45.25 degrees and offset -1.2 mm the narrow play
0.25 sampled 45.0 and measured 0.8 mm, while the wider play 0.5 sampled 44.75, 45.25 and 45.75 and
measured a minimum of 0.8036 mm. `angular_play_samples` now uses a fixed 0.25 degree grid anchored
at the nominal angle, so every wider set contains the narrower set and the minimum can only stay
or fall.

## Testing strategy

- `tests/test_motion.py` (fast): transform composition and inverse, unit checks, tree rejection,
  fixed and revolute poses, nested transforms, out-of-limit rejection and the spacing helper's
  input checks.
- `tests/test_bindings.py` (fast): closed vocabulary, caps, unit conversion, realized values,
  oracle independence, coating exactness and monotonicity, angular-play range monotonicity and
  rejection before CAD.
- `tests/test_sweep_spacing.py` (fast): grid and spacing fields, the scope statement, JSON output,
  and the larger-grid property with an injected perfect kernel.
- `tests/test_variation_native.py` (native): q = 45 at nominal and adverse offsets, both endpoint
  poses, coarse and fine grids, realized geometry, common and nested rigid transforms, and the
  kernel/oracle agreement grid over all three contributors.
- `tests/test_repo_contract.py`: the new spec directory is part of the required spec set.
- Mutation check: `MV` mutants in `scripts/mutation_check.py`, run with `--only 'MV[0-9]+'`.

## Decisions

- A signed angular play is the realized pin-angle offset of one scenario. A sampled range uses its
  absolute value as a symmetric half-width. The two readings are stated so the monotonic property
  is about the sampled minimum, which is what a sweep reports.
- The fixture's B0 signatures keep their defaults. New keyword-only values carry the contributors,
  so a caller cannot pass a variation by accident.
- The oracle keeps its own copy of the fixture constants and imports only `math`. The kernel and
  the oracle meet only in `verify.py` through a numerical comparison.
- No requirement, bound or tolerance changes. The 1.5 mm requirement, the 1e-5 mm comparison
  tolerance and the 1e-5 mm ambiguity band keep their values.