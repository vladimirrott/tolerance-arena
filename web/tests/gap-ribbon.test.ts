// @vitest-environment node
import { describe, expect, it } from "vitest";
import type { Mat4 } from "../src/manifest/parseManifest";
import { buildGapRibbon, IDENTITY_MATRIX } from "../src/scene/witness";

const MATRIX: Mat4 = [
  [0.001, 0, 0, 0],
  [0, 0, 0.001, 0],
  [0, -0.001, 0, 0],
  [0, 0, 0, 1],
];

describe("buildGapRibbon", () => {
  it("has a length equal to the transformed witness distance", () => {
    const a: readonly [number, number, number] = [0, 0, 8];
    const b: readonly [number, number, number] = [0.8, 0, 8];
    const ribbon = buildGapRibbon(a, b, MATRIX, "#ff7a70");
    // Transformed: a -> (0, 0.008, 0), b -> (0.0008, 0.008, 0). Distance = 0.0008 m.
    expect(ribbon.lengthM).toBeCloseTo(0.0008, 9);
  });

  it("returns a disposable Three.js object", () => {
    const ribbon = buildGapRibbon([0, 0, 0], [1, 0, 0], MATRIX, "#4cc2ff");
    expect(typeof ribbon.object.name).toBe("string");
    expect(ribbon.lengthM).toBeGreaterThan(0);
  });

  it("is zero length when the two witness points coincide", () => {
    const ribbon = buildGapRibbon([1, 2, 3], [1, 2, 3], MATRIX, "#4cc2ff");
    expect(ribbon.lengthM).toBeCloseTo(0, 9);
  });

  it("equals the raw Euclidean distance for an already-view-space point, with IDENTITY_MATRIX", () => {
    // These are already in the view frame (metres), like a stored lattice cell's
    // witness_points_view_m: no CAD-to-view conversion applies to them a second time.
    const a: readonly [number, number, number] = [0, 0, 0];
    const b: readonly [number, number, number] = [0.0008, 0, 0];
    const ribbon = buildGapRibbon(a, b, IDENTITY_MATRIX, "currentColor");
    expect(ribbon.lengthM).toBeCloseTo(0.0008, 12);
  });
});
