import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { afterEach, describe, expect, it } from "vitest";
import { GapMap } from "../src/map/GapMap";
import { parseLattice } from "../src/map/parseLattice";
import { PiecePanel } from "../src/panels/PiecePanel";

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
        reason_codes: [],
        result_id: "r1",
        witness_points_view_m: null,
        pin_transform: null,
      },
      {
        angle_deg: 45,
        offset_mm: -1.2,
        requirement_verdict: "indeterminate",
        minimum_distance_mm: null,
        reason_codes: [],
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

function PanelHarness() {
  const [visibility, setVisibility] = useState<Record<string, boolean>>({ pin: true });
  const [isolated, setIsolated] = useState<string | null>(null);
  return (
    <PiecePanel
      pieces={[{ name: "pin" }]}
      visibility={visibility}
      isolated={isolated}
      onVisibilityChange={(name, next) => setVisibility((prev) => ({ ...prev, [name]: next }))}
      onIsolateChange={setIsolated}
    />
  );
}

afterEach(() => cleanup());

function assertEveryNumericTextCarriesAUnit() {
  const nodes = screen.queryAllByText(/\d/);
  for (const node of nodes) {
    const text = node.textContent ?? "";
    if (/Result ID/.test(text)) continue;
    expect(text).toMatch(/\b(mm|deg)\b|none/);
  }
}

describe("every value carries a unit or reads none", () => {
  it("holds for the gap map scope text and the focus readout", () => {
    render(<GapMap lattice={lattice()} />);
    fireEvent.focus(screen.getByLabelText(/0 deg, 1.2 mm/));
    assertEveryNumericTextCarriesAUnit();
    fireEvent.focus(screen.getByLabelText(/45 deg, -1.2 mm/));
    assertEveryNumericTextCarriesAUnit();
  });

  it("holds for the piece panel rows", () => {
    render(<PanelHarness />);
    assertEveryNumericTextCarriesAUnit();
  });
});
