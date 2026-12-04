import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Limits, Mechanism } from "../src/api/analyze";
import { NewAnalysis } from "../src/analyze/NewAnalysis";
import { DeterminismProvider } from "../src/guide/DeterminismProvider";
import { GuideProvider } from "../src/guide/GuideProvider";

const FLAP = {
  id: "hinged-flap-post",
  kind: "family",
  title: "Hinged flap post",
  summary: "A flap swings toward a post.",
  checked_pair: ["flap", "post"],
  requirement: { id: "gap", type: "minimum_clearance", parts: ["flap", "post"], minimum_mm: 1.5, text: "flap-post gap >= 1.5 mm" },
  joint: { id: "hinge", kind: "revolute", unit: "deg", range: [0, 90] },
  deviation: { id: "post_shift", range_mm: [-1.2, 1.2] },
  length_unit: "mm",
  analyses: ["verify", "sweep", "search"],
  parameters: [],
} as unknown as Mechanism;

const LIMITS = {
  q_count: [2, 9],
  delta_count: [1, 5],
  max_grid_points: 40,
  budget: [1, 500],
  seed: [0, 4294967295],
  strategies: ["seeded", "sobol", "differential-evolution"],
  defaults: { budget: 100, seed: 42, strategy: "seeded", q_count: 4, delta_count: 3 },
} as unknown as Limits;

function form(onStart = vi.fn()) {
  render(
    <GuideProvider>
      <DeterminismProvider>
        <NewAnalysis mechanisms={[FLAP]} limits={LIMITS} busy={false} refusal={null} onStart={onStart} />
      </DeterminismProvider>
    </GuideProvider>,
  );
  return onStart;
}

const start = () => fireEvent.click(screen.getByRole("button", { name: "Start" }));
const problem = () => document.querySelector("[data-problem]");

describe("the message of a refused form", () => {
  beforeEach(() => {
    window.localStorage.clear();
    vi.stubGlobal("fetch", vi.fn(() => new Promise(() => {})));
  });
  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  function refuseSweep() {
    fireEvent.click(screen.getByRole("button", { name: "Sweep" }));
    const joints = screen.getByRole("textbox", { name: /^Joint values/ });
    fireEvent.change(joints, { target: { value: "abc" } });
    start();
    expect(problem()?.textContent).toBe("Joint values must be a whole number from 2 to 9.");
    expect(joints.getAttribute("aria-invalid")).toBe("true");
    return joints;
  }

  it("goes when the reader edits the field it is about", () => {
    form();
    const joints = refuseSweep();
    fireEvent.change(joints, { target: { value: "4" } });
    expect(problem()).toBeNull();
    expect(joints.getAttribute("aria-invalid")).toBe("false");
  });

  it("goes when the reader chooses another analysis", () => {
    form();
    refuseSweep();
    fireEvent.click(screen.getByRole("button", { name: "Single pose" }));
    expect(problem()).toBeNull();
  });

  it("stays while nothing changed, and a second Start restates it", () => {
    const onStart = form();
    refuseSweep();
    start();
    expect(problem()?.textContent).toBe("Joint values must be a whole number from 2 to 9.");
    expect(onStart).not.toHaveBeenCalled();
  });
});
