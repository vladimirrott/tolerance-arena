import { Matrix4, Vector3 } from "three";
import { describe, expect, it } from "vitest";
import { fadeAlpha, mirrorMatrix } from "../src/scene/reflection";

describe("fake floor reflection", () => {
  it("mirrors a point through the ground plane", () => {
    const matrix = mirrorMatrix(2);
    expect(new Vector3(1, 5, 3).applyMatrix4(matrix).toArray()).toEqual([1, -1, 3]);
    expect(new Vector3(1, 2, 3).applyMatrix4(matrix).toArray()).toEqual([1, 2, 3]);
    expect(matrix).toBeInstanceOf(Matrix4);
  });

  it("fades the mirrored image with its depth below the floor", () => {
    expect(fadeAlpha(0, 10, 0.3)).toBeCloseTo(0.3);
    expect(fadeAlpha(5, 10, 0.3)).toBeGreaterThan(0);
    expect(fadeAlpha(5, 10, 0.3)).toBeLessThan(0.3);
    expect(fadeAlpha(10, 10, 0.3)).toBe(0);
    expect(fadeAlpha(25, 10, 0.3)).toBe(0);
    expect(fadeAlpha(-1, 10, 0.3)).toBeCloseTo(0.3);
  });
});
