// @vitest-environment node
import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { parseLattice, LatticeError } from "../src/map/parseLattice";

const FIXTURE_PATH = path.resolve(__dirname, "../public/data/lattice/lattice.json");

function base() {
  return {
    schema_version: "1",
    fixture: "rotating_pin_v1",
    checked_pair: ["pin", "obstacle"],
    scope_statement: "Measured on this grid only. Nothing between the grid points was checked.",
    axes: {
      angle_deg: { bounds: [0, 90], step: 45, count: 2, values: [0, 45] },
      offset_mm: { bounds: [-1.2, 1.2], step: 1.2, count: 2, values: [-1.2, 1.2] },
    },
    requirement: { minimum_clearance_mm: 1.5, text: "pin-obstacle gap >= 1.5 mm" },
    cells: [
      {
        angle_deg: 0,
        offset_mm: -1.2,
        requirement_verdict: "satisfied",
        minimum_distance_mm: 9.9,
        reason_codes: [],
        result_id: "r0",
        witness_points_view_m: null,
        pin_transform: null,
      },
      {
        angle_deg: 0,
        offset_mm: 1.2,
        requirement_verdict: "violated",
        minimum_distance_mm: 0.8,
        reason_codes: ["clearance_below_minimum"],
        result_id: "r1",
        witness_points_view_m: [
          [0, 0, 0.008],
          [0.0008, 0, 0.008],
        ],
        pin_transform: [
          [1, 0, 0, 0],
          [0, 1, 0, 0],
          [0, 0, 1, 0],
          [0, 0, 0, 1],
        ],
      },
      {
        angle_deg: 45,
        offset_mm: -1.2,
        requirement_verdict: "indeterminate",
        minimum_distance_mm: null,
        reason_codes: ["within_ambiguity_band"],
        result_id: "r2",
        witness_points_view_m: null,
        pin_transform: null,
      },
      {
        angle_deg: 45,
        offset_mm: 1.2,
        requirement_verdict: "satisfied",
        minimum_distance_mm: 3.1,
        reason_codes: [],
        result_id: "r3",
        witness_points_view_m: null,
        pin_transform: null,
      },
    ],
  };
}

function expectCode(value: unknown, code: string) {
  try {
    parseLattice(value);
  } catch (error) {
    expect(error).toBeInstanceOf(LatticeError);
    expect((error as LatticeError).code).toBe(code);
    return;
  }
  throw new Error("expected parseLattice to throw");
}

describe("parseLattice", () => {
  it("parses a valid small lattice", () => {
    const lattice = parseLattice(base());
    expect(lattice.axes.angleDeg.values).toEqual([0, 45]);
    expect(lattice.axes.offsetMm.values).toEqual([-1.2, 1.2]);
    expect(lattice.requirement.minimumClearanceMm).toBe(1.5);
    expect(lattice.scopeStatement).toContain("Measured on this grid only");
    expect(lattice.cells).toHaveLength(4);
    expect(lattice.cells[1].verdict).toBe("violated");
    expect(lattice.cells[1].gapMm).toBe(0.8);
    expect(lattice.cells[2].gapMm).toBeNull();
  });

  it("refuses a missing axis", () => {
    const bad = base() as Record<string, unknown>;
    delete (bad.axes as Record<string, unknown>).offset_mm;
    expectCode(bad, "invalid_axis");
  });

  it("refuses a cell count that disagrees with the declared axes", () => {
    const bad = base();
    bad.cells.pop();
    expectCode(bad, "cell_count_mismatch");
  });

  it("refuses a non-finite minimum_distance_mm", () => {
    const bad = base();
    (bad.cells[0] as Record<string, unknown>).minimum_distance_mm = Number.NaN;
    expectCode(bad, "invalid_cell");
  });

  it("refuses an unknown verdict string", () => {
    const bad = base();
    (bad.cells[0] as Record<string, unknown>).requirement_verdict = "maybe";
    expectCode(bad, "unknown_verdict");
  });

  it("refuses a malformed result_id", () => {
    const bad = base();
    (bad.cells[0] as Record<string, unknown>).result_id = "";
    expectCode(bad, "invalid_result_id");
  });

  it("refuses a non-object document", () => {
    expectCode(null, "invalid_lattice");
    expectCode("not an object", "invalid_lattice");
  });

  it("parses the committed fixture", () => {
    const raw = JSON.parse(readFileSync(FIXTURE_PATH, "utf8"));
    const lattice = parseLattice(raw);
    expect(lattice.fixture).toBe("rotating_pin_v1");
    expect(lattice.axes.angleDeg.values).toHaveLength(7);
    expect(lattice.axes.offsetMm.values).toHaveLength(7);
    expect(lattice.cells).toHaveLength(49);
    const violated = lattice.cells.filter((cell) => cell.verdict === "violated");
    expect(violated).toHaveLength(2);
  });
});
