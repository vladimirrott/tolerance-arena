import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { GapMap } from "../src/map/GapMap";
import { parseLattice } from "../src/map/parseLattice";

function lattice() {
  return parseLattice({
    schema_version: "1",
    fixture: "rotating_pin_v1",
    checked_pair: ["pin", "obstacle"],
    scope_statement: "Measured on this grid only. Nothing between the grid points was checked.",
    axes: {
      angle_deg: { bounds: [0, 90], step: 45, count: 2, values: [0, 45] },
      offset_mm: { bounds: [-1.2, 1.2], step: 2.4, count: 2, values: [-1.2, 1.2] },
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
        witness_points_view_m: null,
        pin_transform: null,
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
  });
}

afterEach(() => cleanup());

describe("GapMap", () => {
  it("shows the grid bounds, step and the scope sentence", () => {
    render(<GapMap lattice={lattice()} />);
    expect(screen.getByText(/0 to 90 deg/)).toBeTruthy();
    expect(screen.getByText(/45 deg step/)).toBeTruthy();
    expect(screen.getByText(/-1.2 to 1.2 mm/)).toBeTruthy();
    expect(screen.getByText(/Measured on this grid only/)).toBeTruthy();
  });

  it("marks the violated cell with the violation verdict and the satisfied cell neutrally", () => {
    render(<GapMap lattice={lattice()} />);
    const violated = screen.getByLabelText(/0 deg, 1.2 mm/);
    const satisfied = screen.getByLabelText(/0 deg, -1.2 mm/);
    expect(violated.getAttribute("data-verdict")).toBe("violated");
    expect(satisfied.getAttribute("data-verdict")).toBe("satisfied");
  });

  it("marks the first violated cell as the failing pose, with no focus needed", () => {
    render(<GapMap lattice={lattice()} />);
    const failing = screen.getByLabelText(/0 deg, 1.2 mm/);
    expect(failing.getAttribute("data-failing-pose")).toBe("true");
    const other = screen.getByLabelText(/0 deg, -1.2 mm/);
    expect(other.getAttribute("data-failing-pose")).toBe("false");
  });

  it("shows gap, unit and result ID on focus", () => {
    render(<GapMap lattice={lattice()} />);
    fireEvent.focus(screen.getByLabelText(/0 deg, 1.2 mm/));
    expect(screen.getByText(/0.8 mm/)).toBeTruthy();
    expect(screen.getByText(/r1/)).toBeTruthy();
  });

  it("reads none for a cell with no stored gap", () => {
    render(<GapMap lattice={lattice()} />);
    fireEvent.focus(screen.getByLabelText(/45 deg, -1.2 mm/));
    expect(screen.getByText(/Gap: none/)).toBeTruthy();
  });

  it("ramps the opacity of a measured neutral cell by its gap, and leaves the violation flat", () => {
    render(<GapMap lattice={lattice()} />);
    const violated = screen.getByLabelText(/0 deg, 1.2 mm/) as HTMLElement;
    const nearRequirement = screen.getByLabelText(/45 deg, 1.2 mm/) as HTMLElement; // gap 3.1 mm
    const faraway = screen.getByLabelText(/0 deg, -1.2 mm/) as HTMLElement; // gap 9.9 mm
    expect(violated.style.opacity).toBe("");
    const near = Number(nearRequirement.style.opacity);
    const far = Number(faraway.style.opacity);
    expect(far).toBeGreaterThan(0);
    // The cell closer to the requirement is the stronger one.
    expect(near).toBeGreaterThan(far);
    expect(near).toBeLessThanOrEqual(1);
  });

  it("labels the rows with the angles and the columns with the offsets, from the lattice axes", () => {
    const { container } = render(<GapMap lattice={lattice()} />);
    const columns = [...container.querySelectorAll("[data-axis-offset]")].map((node) => node.textContent);
    const rows = [...container.querySelectorAll("[data-axis-angle]")].map((node) => node.textContent);
    expect(columns).toEqual(["-1.2 mm", "1.2 mm"]);
    expect(rows).toEqual(["0 deg", "45 deg"]);
    for (const node of container.querySelectorAll("[data-axis-offset], [data-axis-angle]")) {
      expect(node.getAttribute("aria-hidden")).toBe("true");
    }
    expect(container.textContent).toContain("Rows: angle in deg. Columns: offset in mm.");
  });

  it("explains the three kinds of cell, with the requirement and the far end of the ramp from the lattice", () => {
    const { container } = render(<GapMap lattice={lattice()} />);
    const legend = container.querySelector("[data-gap-legend]") as HTMLElement;
    expect(legend).not.toBeNull();
    const text = legend.textContent ?? "";
    expect(text).toContain("Violated: below the requirement of 1.5 mm");
    expect(text).toContain("Near the limit: just above 1.5 mm");
    expect(text).toContain("Clear: 6 mm or more");
    const swatches = [...legend.querySelectorAll("[data-swatch]")] as HTMLElement[];
    expect(swatches.map((swatch) => swatch.getAttribute("data-swatch"))).toEqual(["violated", "near", "clear"]);
    expect(Number(swatches[1].style.opacity)).toBeGreaterThan(Number(swatches[2].style.opacity));
    expect(swatches[0].style.opacity).toBe("");
  });

  it("reports the clicked cell's pose through onCellSelect, for jumping the viewer to it", () => {
    const onCellSelect = vi.fn();
    render(<GapMap lattice={lattice()} onCellSelect={onCellSelect} />);
    fireEvent.click(screen.getByLabelText(/45 deg, 1.2 mm/));
    expect(onCellSelect).toHaveBeenCalledTimes(1);
    expect(onCellSelect).toHaveBeenCalledWith({ angleDeg: 45, offsetMm: 1.2 });
  });

  it("does nothing on click when no onCellSelect is given", () => {
    render(<GapMap lattice={lattice()} />);
    expect(() => fireEvent.click(screen.getByLabelText(/45 deg, 1.2 mm/))).not.toThrow();
  });

  it("highlights the nearest cell to the cursor prop and nothing else moves it", () => {
    const { rerender } = render(<GapMap lattice={lattice()} cursor={{ angleDeg: 2, offsetMm: 1 }} />);
    const near = screen.getByLabelText(/0 deg, 1.2 mm/);
    expect(near.getAttribute("data-cursor")).toBe("true");
    const far = screen.getByLabelText(/45 deg, -1.2 mm/);
    expect(far.getAttribute("data-cursor")).toBe("false");
    rerender(<GapMap lattice={lattice()} cursor={{ angleDeg: 2, offsetMm: 1 }} />);
    expect(screen.getByLabelText(/0 deg, 1.2 mm/).getAttribute("data-cursor")).toBe("true");
  });
});
