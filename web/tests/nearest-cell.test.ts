// @vitest-environment node
import { describe, expect, it } from "vitest";
import { nearestCellIndex } from "../src/map/nearestCell";

const ANGLES = [0, 15, 30, 45, 60, 75, 90];
const OFFSETS = [-1.2, -0.8, -0.4, 0, 0.4, 0.8, 1.2];

describe("nearestCellIndex", () => {
  it("finds an exact grid point", () => {
    expect(nearestCellIndex(ANGLES, OFFSETS, { angleDeg: 45, offsetMm: -0.4 })).toEqual({
      angleIndex: 3,
      offsetIndex: 2,
    });
  });

  it("finds the nearer grid point between two values", () => {
    expect(nearestCellIndex(ANGLES, OFFSETS, { angleDeg: 50, offsetMm: -0.3 })).toEqual({
      angleIndex: 3,
      offsetIndex: 2,
    });
    expect(nearestCellIndex(ANGLES, OFFSETS, { angleDeg: 58, offsetMm: 0.3 })).toEqual({
      angleIndex: 4,
      offsetIndex: 4,
    });
  });

  it("clamps a pose outside the bounds to the nearest edge cell", () => {
    expect(nearestCellIndex(ANGLES, OFFSETS, { angleDeg: -10, offsetMm: -5 })).toEqual({
      angleIndex: 0,
      offsetIndex: 0,
    });
    expect(nearestCellIndex(ANGLES, OFFSETS, { angleDeg: 200, offsetMm: 5 })).toEqual({
      angleIndex: 6,
      offsetIndex: 6,
    });
  });
});
