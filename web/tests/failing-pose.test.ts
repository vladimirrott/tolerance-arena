// @vitest-environment node
import { describe, expect, it } from "vitest";
import { parseLattice } from "../src/map/parseLattice";
import { findFailingCell } from "../src/map/failingPose";

function lattice(verdicts: readonly string[]) {
  return parseLattice({
    schema_version: "1",
    fixture: "rotating_pin_v1",
    checked_pair: ["pin", "obstacle"],
    scope_statement: "Measured on this grid only. Nothing between the grid points was checked.",
    axes: {
      angle_deg: { bounds: [0, 45], step: 45, count: 2, values: [0, 45] },
      offset_mm: { bounds: [0, 0], step: 1, count: 1, values: [0] },
    },
    requirement: { minimum_clearance_mm: 1.5, text: "pin-obstacle gap >= 1.5 mm" },
    cells: verdicts.map((verdict, index) => ({
      angle_deg: index === 0 ? 0 : 45,
      offset_mm: 0,
      requirement_verdict: verdict,
      minimum_distance_mm: verdict === "violated" ? 0.8 : 9,
      reason_codes: [],
      result_id: `r${index}`,
      witness_points_view_m: null,
      pin_transform: null,
    })),
  });
}

describe("findFailingCell", () => {
  it("returns null when no cell is violated", () => {
    expect(findFailingCell(lattice(["satisfied", "indeterminate"]))).toBeNull();
  });

  it("returns the first violated cell in document order", () => {
    const found = findFailingCell(lattice(["satisfied", "violated"]));
    expect(found?.angleDeg).toBe(45);
    expect(found?.verdict).toBe("violated");
  });
});
