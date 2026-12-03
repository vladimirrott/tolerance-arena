// @vitest-environment node
import { describe, expect, it } from "vitest";
import { buildOrbitPath } from "../src/scene/orbitPath";
import type { LatticeCell } from "../src/map/parseLattice";

function cell(angleDeg: number, offsetMm: number, tx: number): LatticeCell {
  return {
    angleDeg,
    offsetMm,
    verdict: "satisfied",
    gapMm: 9,
    reasonCodes: [],
    resultId: `r-${angleDeg}-${offsetMm}`,
    witnessPointsViewM: null,
    pinTransform: [
      [1, 0, 0, tx],
      [0, 1, 0, 0],
      [0, 0, 1, 0],
      [0, 0, 0, 1],
    ],
  };
}

describe("buildOrbitPath", () => {
  it("visits the stored pin_transform points in angle order at the nearest offset", () => {
    const cells: LatticeCell[] = [
      cell(45, 0, 3),
      cell(0, 0, 1),
      cell(90, 0, 4),
      cell(30, 0, 2),
      cell(0, 1.2, 100),
    ];
    const path = buildOrbitPath(cells, 0);
    expect(path.points.map((point) => point.x)).toEqual([1, 2, 3, 4]);
  });

  it("uses the stored offset nearest to the requested one, not a computed pose", () => {
    const cells: LatticeCell[] = [cell(0, -1.2, 10), cell(0, 1.2, 20)];
    const path = buildOrbitPath(cells, 1.0);
    expect(path.points.map((point) => point.x)).toEqual([20]);
  });

  it("produces no point when there are no cells", () => {
    const path = buildOrbitPath([], 0);
    expect(path.points).toHaveLength(0);
  });
});
