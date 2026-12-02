# Requirements Document

## Introduction

M2 adds explicit motion and manufacturing variation to the `rotating_pin_v1` fixture. The pin moves
through a revolute joint written as a fixed parent frame, a rotation about a declared axis, and a
fixed child frame. The obstacle mounts through a fixed transform. Both are placed in one kinematic
tree, so a nested world transform moves the whole pair and leaves the gap unchanged. Declared
offset bindings realize the obstacle placement offset and the extra contributors that the omission
analyst proposes. The analytic oracle stays independent of the kernel and takes the same realized
inputs.

A sweep is a finite sample. It states its grid, its sample spacing and that it covers only that
grid. The coarse 0, 30, 60, 90 degree grid misses the known 45 degree violation, and a grid that
contains 45 degrees finds it. Search, CAD import, geometry export and the viewer are out of scope.

## Requirements

### Requirement MV-01: Explicit fixed and revolute transforms

**User Story:** As an engineer, I want joint motion expressed in explicit frames, so that a pose does not depend on an inferred world origin.

#### Acceptance Criteria

1. WHEN a revolute joint is evaluated at angle q THE SYSTEM SHALL compose the fixed parent frame, the rotation about the declared unit axis by q, and the inverse fixed child frame, in that order.
2. WHEN a fixed joint is evaluated THE SYSTEM SHALL place the child occurrence by its declared fixed transform.
3. WHEN the same rigid world transform is applied above every joint, including nested fixed transforms THE SYSTEM SHALL leave the measured gap unchanged within 1e-5 mm.

### Requirement MV-02: Kinematic tree validation

**User Story:** As a reviewer, I want an unsupported mechanism refused before geometry is built, so that a closed chain or a bad unit cannot produce a plausible number.

#### Acceptance Criteria

1. WHEN a joint graph contains a cycle, a child with two parents, an unknown parent, a duplicate joint id, or a self-parent THE SYSTEM SHALL reject it as a closed or invalid chain.
2. WHEN a joint has any type other than `fixed` or `revolute`, a non-unit axis, a non-unit frame quaternion, a non-finite value, or a reversed limit THE SYSTEM SHALL reject it.
3. WHEN a fixed joint is given a motion value, a revolute joint is given no motion value, a motion value is unknown, or a revolute value lies outside its declared limits THE SYSTEM SHALL reject the pose without clamping.
4. WHEN an offset binding names a parameter whose unit dimension is not the dimension of the declared unit THE SYSTEM SHALL reject the binding as inconsistent.

### Requirement MV-03: Closed contributor vocabulary and bounded bindings

**User Story:** As an analyst, I want a closed set of manufacturing contributors with declared caps, so that an extra assumption is explicit and cannot escape its bounds.

#### Acceptance Criteria

1. WHEN a contributor is named THE SYSTEM SHALL accept only `coating_mm` in [0, 0.2] mm, `orbit_growth_mm` in [-0.15, +0.15] mm and `angular_play_deg` in [-0.5, +0.5] degrees.
2. WHEN a contributor value is outside its cap, non-finite, a boolean, a string, or an unknown name THE SYSTEM SHALL reject it and never clamp it.
3. WHEN an offset binding converts a value THE SYSTEM SHALL convert it once to millimetres or degrees and reject a value outside the binding bounds.
4. WHERE a coating of thickness t is applied THE SYSTEM SHALL add t to the radius of both cylinders, and WHERE orbit growth g is applied THE SYSTEM SHALL add g to the pin orbit radius.

### Requirement MV-04: Realized geometry and independent oracle

**User Story:** As a reviewer, I want the offset applied to the real solids and to the independent formula, so that a reported gap describes realized geometry.

#### Acceptance Criteria

1. WHEN a scenario and its contributors are realized THE SYSTEM SHALL build the pin and obstacle with the realized radii, orbit radius and angle, and measure those solids with the kernel.
2. WHEN the same realized inputs are evaluated THE SYSTEM SHALL compute the reference gap with `oracle.py`, which imports only `math` and shares no geometry code with the kernel path.
3. WHEN the realized geometry is measured THE SYSTEM SHALL agree with the oracle within 1e-5 mm for every contributor over a grid of values.
4. WHEN an offset is applied to the obstacle placement THE SYSTEM SHALL change the built centre, not only a reported scalar.

### Requirement MV-05: Sampled sweeps state their sampling

**User Story:** As an engineer, I want the sweep to state its grid and spacing, so that I do not read a sampled result as continuous coverage.

#### Acceptance Criteria

1. WHEN a sweep runs THE SYSTEM SHALL report the angle grid, the offset grid, the adjacent angle spacings, the adjacent offset spacings, the number of evaluated points and the checked pair.
2. WHEN a sweep runs THE SYSTEM SHALL state that it covers only that grid and says nothing about values between grid points, other occurrence pairs or the assembly.
3. WHEN grid points are added THE SYSTEM SHALL NOT change a `failure_found` conclusion into `no_failure_found`.
4. WHEN angular play widens a sampled angle range THE SYSTEM SHALL make the minimum gap over the widened samples non-increasing.

### Requirement MV-06: Contributor effects and bounds

**User Story:** As an engineer, I want the physical effect of each contributor pinned, so that an added assumption cannot hide a violation or invent one.

#### Acceptance Criteria

1. WHEN a coating of thickness t is applied to both cylinders THE SYSTEM SHALL lower the measured gap by exactly 2t within 1e-5 mm.
2. WHEN the coating thickness grows THE SYSTEM SHALL make the gap non-increasing.
3. WHEN the obstacle offset grows within its bounds THE SYSTEM SHALL make the gap non-decreasing.
4. WHEN a contributor value lies outside its cap THE SYSTEM SHALL reject the scenario before any kernel query.

### Requirement MV-07: Native regression cases

**User Story:** As a reviewer, I want the fixture's known poses measured by the real kernel, so that the motion and variation code stays anchored to geometry.

#### Acceptance Criteria

1. WHEN q = 45 degrees is evaluated at offsets 0 and -1.2 mm THE SYSTEM SHALL measure 2.0 mm and 0.8 mm within 1e-5 mm.
2. WHEN both endpoint poses q = 0 and q = 90 degrees are evaluated at nominal and adverse offsets THE SYSTEM SHALL match the oracle within 1e-5 mm.
3. WHEN the coarse grid 0, 30, 60, 90 degrees is swept at offset -1.2 mm THE SYSTEM SHALL report `no_failure_found` with a smallest gap of about 8.05 mm, and WHEN a grid includes 45 degrees THE SYSTEM SHALL report `failure_found` with a smallest gap of 0.8 mm.

### Requirement MV-08: Offline and scoped implementation

**User Story:** As a reviewer, I want the feature to run offline and leave evidence, so that no provider or model can change a result.

#### Acceptance Criteria

1. WHEN the transform, binding, oracle and sweep tests run THE SYSTEM SHALL use no network socket, provider credential, model or web server.
2. WHEN a task is marked complete THE SYSTEM SHALL carry an `Evidence:` line with the command and the observed result.
3. WHEN a guard is added THE SYSTEM SHALL carry a mutation-check mutant with an `MV` id and a run that kills it.

## Proof

The Correctness review in `design.md`, ordinary Hypothesis tests in `tests/test_motion.py`,
`tests/test_bindings.py`, `tests/test_sweep_spacing.py` and `tests/test_variation_native.py`, the
three gates, the `MV` mutants, and `docs/KIRO_USAGE.md` row K19.