import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { buildOrbitPath } from "../src/scene/orbitPath";
import type { LatticeCell } from "../src/map/parseLattice";

const scene = vi.hoisted(() => ({
  createScene: vi.fn(),
  resetCamera: vi.fn(),
  setTheme: vi.fn(),
  setWitnessPoints: vi.fn(),
  setClearance: vi.fn(),
  dispose: vi.fn(),
  setPieceVisibility: vi.fn(),
  setGapRibbon: vi.fn(),
  setGapRibbonFromViewPoints: vi.fn(),
  clearGapRibbon: vi.fn(),
  setOrbitPath: vi.fn(),
}));

vi.mock("../src/scene/createScene", () => ({
  createScene: scene.createScene,
}));
vi.mock("@cloudscape-design/components/theming", () => ({
  applyTheme: vi.fn(() => ({ reset: vi.fn() })),
}));

import { App } from "../src/App";

const MATRIX = [
  [0.001, 0, 0, 0],
  [0, 0, 0.001, 0],
  [0, -0.001, 0, 0],
  [0, 0, 0, 1],
];

function piece(name: string) {
  return {
    name,
    file_name: `${name}.glb`,
    sha256: "a".repeat(64),
    unit: "mm",
    cad_to_view: MATRIX,
  };
}

function manifest(overrides: Record<string, unknown> = {}) {
  return {
    schema_version: "1",
    unit: "mm",
    view_frame: { unit: "m", up_axis: "+Y", handedness: "right" },
    cad_to_view: MATRIX,
    pieces: [piece("pin"), piece("obstacle")],
    pose: { fixture: "rotating_pin_v1", angle_deg: 0, offset_mm: 0 },
    ...overrides,
  };
}

const FIXTURE = {
  name: "rotating_pin_v1",
  checked_pair: ["pin", "obstacle"],
  angle_bounds_deg: [0, 90],
  offset_bounds_mm: [-1.2, 1.2],
  minimum_clearance_mm: 1.5,
  oracle_tolerance_mm: 0.00001,
  ambiguity_band_mm: 0.00001,
  length_unit: "mm",
  angle_unit: "deg",
};

function status(overrides: Record<string, unknown> = {}) {
  return {
    run_id: "run-abc123",
    kind: "verify",
    status: "completed",
    verdict: "violated",
    result_id: "result-1",
    conclusion: "failure_found",
    scope: "Checked the pair pin/obstacle at this one pose only.",
    search_status: null,
    artifacts: ["run.json", "result.json", "mesh-manifest.json", "pin.glb", "obstacle.glb"],
    fixture: FIXTURE,
    error: null,
    mesh_error: null,
    ...overrides,
  };
}

function findings(overrides: Record<string, unknown> = {}) {
  return {
    run_id: "run-abc123",
    status: "completed",
    conclusion: "failure_found",
    scope: "Checked the pair pin/obstacle at this one pose only.",
    findings: [
      {
        scenario: { angle_deg: 45, offset_mm: -1.2 },
        verdict: "violated",
        distance_mm: 0.8,
        threshold_mm: 1.5,
        witness_points_mm: [
          [0, 0, 8],
          [0.8, 0, 8],
        ],
        reason_codes: ["clearance_below_minimum"],
        result_id: "result-1",
      },
    ],
    ...overrides,
  };
}

const REPLAY = {
  replay: "match",
  matched: true,
  result_id: "result-1",
  stored_verdict: "violated",
  replayed_verdict: "violated",
  stored_distance_mm: 0.8,
  replayed_distance_mm: 0.8,
  distance_difference_mm: 0,
  distance_tolerance_mm: 0.00001,
};

function lattice() {
  return {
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
        result_id: "lr0",
        witness_points_view_m: null,
        pin_transform: null,
      },
      {
        angle_deg: 0,
        offset_mm: 1.2,
        requirement_verdict: "violated",
        minimum_distance_mm: 0.8,
        reason_codes: ["clearance_below_minimum"],
        result_id: "lr1",
        witness_points_view_m: [
          [0, 0, 0],
          [0.0008, 0, 0],
        ],
        pin_transform: [
          [1, 0, 0, 1],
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
        reason_codes: [],
        result_id: "lr2",
        witness_points_view_m: null,
        pin_transform: null,
      },
      {
        angle_deg: 45,
        offset_mm: 1.2,
        requirement_verdict: "satisfied",
        minimum_distance_mm: 3.1,
        reason_codes: [],
        result_id: "lr3",
        witness_points_view_m: null,
        pin_transform: [
          [1, 0, 0, 2],
          [0, 1, 0, 0],
          [0, 0, 1, 0],
          [0, 0, 0, 1],
        ],
      },
    ],
  };
}

function jsonResponse(value: unknown) {
  return { ok: true, status: 200, json: async () => value } as Response;
}

function installApi(options: { status?: unknown; findings?: unknown } = {}) {
  const calls: { url: string; method: string }[] = [];
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const method = init?.method ?? "GET";
    calls.push({ url, method });
    if (url.endsWith("/data/pose/manifest.json")) return jsonResponse(manifest());
    if (url.endsWith("/data/lattice/lattice.json")) return jsonResponse(lattice());
    if (url.endsWith("/api/v1/runs") && method === "POST") {
      return jsonResponse({ run_id: "run-abc123", status: "running" });
    }
    if (url.endsWith("/api/v1/runs/run-abc123/status")) {
      return jsonResponse(options.status ?? status());
    }
    if (url.endsWith("/api/v1/runs/run-abc123/findings")) {
      return jsonResponse(options.findings ?? findings());
    }
    if (url.endsWith("/api/v1/runs/run-abc123/replay")) return jsonResponse(REPLAY);
    if (url.endsWith("/api/v1/evaluate") && method === "POST") {
      const body = JSON.parse(String(init?.body ?? "{}"));
      return jsonResponse({
        result: {
          result_id: `eval-${body.angle_deg}-${body.offset_mm}`,
          execution: "completed",
          scenario: { angle_deg: body.angle_deg, offset_mm: body.offset_mm },
          query: { minimum_distance_mm: 0.8, witness_points_mm: null, relation: "separated" },
          constraints: [
            {
              verdict: "violated",
              measured_distance_mm: 0.8,
              threshold_mm: 1.5,
              reason_codes: ["clearance_below_minimum"],
            },
          ],
          scope: {
            checked_pair: ["pin", "obstacle"],
            statement: "Checked the pair pin/obstacle at this one pose only.",
          },
        },
      });
    }
    if (url.endsWith("/api/v1/runs/run-abc123/artifacts/mesh-manifest.json")) {
      return jsonResponse(
        manifest({
          pose: { fixture: "rotating_pin_v1", angle_deg: 45, offset_mm: -1.2 },
        }),
      );
    }
    throw new Error(`unexpected request: ${method} ${url}`);
  });
  vi.stubGlobal("fetch", fetchMock);
  return calls;
}

async function runPose() {
  fireEvent.click(screen.getByRole("button", { name: /run verification/i }));
  await screen.findByText(/Run run-abc123: completed/);
}

describe("evidence workbench", () => {
  beforeEach(() => {
    // The stored-pose view holds what these tests exercise.
    window.location.hash = "#evidence";
    scene.createScene.mockReset();
    scene.createScene.mockResolvedValue({
      resetCamera: scene.resetCamera,
      setTheme: scene.setTheme,
      setWitnessPoints: scene.setWitnessPoints,
      setClearance: scene.setClearance,
      dispose: scene.dispose,
      setPieceVisibility: scene.setPieceVisibility,
      setGapRibbon: scene.setGapRibbon,
      setGapRibbonFromViewPoints: scene.setGapRibbonFromViewPoints,
      clearGapRibbon: scene.clearGapRibbon,
      setOrbitPath: scene.setOrbitPath,
    });
    document.documentElement.dataset.theme = "dark";
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  it("passes the fixture requirement and selected stored verdict to the scene", async () => {
    installApi();
    render(<App />);
    await screen.findByTestId("scene-canvas");
    await runPose();
    await screen.findByText(/Gap: 0\.8 mm/);
    expect(scene.setClearance).toHaveBeenLastCalledWith(1.5, "violated");
  });

  it("runs a pose and renders the API result, units, bounds and witness points", async () => {
    installApi();
    render(<App />);
    await screen.findByTestId("scene-canvas");
    await runPose();

    const gap = await screen.findByText(/Gap: 0\.8 mm/);
    expect(gap.textContent).toContain("0.8 mm");
    expect(gap.textContent).toContain("1.5 mm");
    expect(screen.getAllByText(/45 deg/).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/-1.2 mm/).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/0 to 90 deg/).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/-1.2 to 1.2 mm/).length).toBeGreaterThan(0);
    expect(screen.getByText(/clearance_below_minimum/)).toBeTruthy();
    expect(screen.getByText(/Result ID: result-1/)).toBeTruthy();
    expect(screen.getByText(/Witness points \(mm\)/)).toBeTruthy();
    expect(screen.getByText(/failure_found/)).toBeTruthy();
  });

  it("renders the API verdict as returned and never derives one from the gap", async () => {
    const custom = findings({
      findings: [
        {
          scenario: { angle_deg: 10, offset_mm: 0 },
          verdict: "violated",
          distance_mm: 9.9,
          threshold_mm: 1.5,
          witness_points_mm: null,
          reason_codes: [],
          result_id: "result-2",
        },
      ],
    });
    installApi({ findings: custom });
    render(<App />);
    await runPose();
    const gap = await screen.findByText(/Gap: 9\.9 mm/);
    expect(gap.textContent).toContain("9.9 mm");
    expect(gap.textContent).toContain("1.5 mm");
    expect(screen.getByText("violated")).toBeTruthy();
  });

  it("replays a run and shows the stored and replayed values", async () => {
    installApi();
    render(<App />);
    await runPose();
    fireEvent.click(screen.getByRole("button", { name: /replay run/i }));
    await screen.findByText(/Replay: match/);
    expect(screen.getByText(/Stored gap:/).textContent).toContain("0.8 mm");
    expect(screen.getByText(/Difference:/).textContent).toContain("0 mm");
    expect(screen.getAllByText(/0.00001 mm/).length).toBeGreaterThan(0);
  });

  it("shows the piece panel and the gap map and keeps the scene in agreement", async () => {
    installApi();
    render(<App />);
    await screen.findByTestId("scene-canvas");

    expect(screen.getByText("pin")).toBeTruthy();
    expect(screen.getByText("obstacle")).toBeTruthy();
    await screen.findByText(/Measured on this grid only/);

    fireEvent.click(screen.getByRole("button", { name: "Hide pin" }));
    expect(scene.setPieceVisibility).toHaveBeenLastCalledWith({ pin: false }, null);

    fireEvent.click(screen.getByRole("button", { name: "Isolate obstacle" }));
    expect(scene.setPieceVisibility).toHaveBeenLastCalledWith({ pin: false }, "obstacle");

    const violatedCell = screen.getByLabelText(/0 deg, 1.2 mm/);
    fireEvent.focus(violatedCell);
    expect(screen.getByText(/lr1/)).toBeTruthy();
  });

  it("clicking a gap map cell jumps the scrubber to that cell's pose", async () => {
    installApi();
    render(<App />);
    await screen.findByTestId("scene-canvas");

    fireEvent.click(screen.getByLabelText(/45 deg, 1.2 mm/));

    await waitFor(() => {
      expect((screen.getByLabelText("Scrub angle (deg)") as HTMLInputElement).value).toBe("45");
      expect((screen.getByLabelText("Scrub offset (mm)") as HTMLInputElement).value).toBe("1.2");
    });
    await screen.findByText(/Last value from the engine/);
    const scrubberPanel = screen.getByTestId("scrubber");
    await within(scrubberPanel).findByText(/0\.8 mm/);
  });

  it("draws a gap ribbon whose rendered length equals the stored gap for the failing pose", async () => {
    installApi();
    render(<App />);
    await screen.findByTestId("scene-canvas");
    await waitFor(() => expect(scene.setGapRibbonFromViewPoints).toHaveBeenCalled());

    const [pointA, pointB, verdict] = scene.setGapRibbonFromViewPoints.mock.calls.at(-1)!;
    expect(verdict).toBe("violated");
    const dx = pointB[0] - pointA[0];
    const dy = pointB[1] - pointA[1];
    const dz = pointB[2] - pointA[2];
    const ribbonLengthMm = Math.sqrt(dx * dx + dy * dy + dz * dz) * 1000;

    const storedGapText = await screen.findByText(/Stored gap \(failing pose\):/);
    expect(storedGapText.textContent).toContain("0.8 mm");
    expect(Math.round(ribbonLengthMm * 10000) / 10000).toBeCloseTo(0.8, 4);

    const readoutText = await screen.findByText(/Gap ribbon length:/);
    expect(readoutText.textContent).toContain("0.8 mm");
  });

  it("draws the orbit path from the stored sweep at the failing pose's offset", async () => {
    installApi();
    render(<App />);
    await screen.findByTestId("scene-canvas");
    await waitFor(() => expect(scene.setOrbitPath).toHaveBeenCalled());

    const [cells, offsetMm] = scene.setOrbitPath.mock.calls.at(-1)! as [LatticeCell[], number];
    expect(offsetMm).toBe(1.2);
    const path = buildOrbitPath(cells, offsetMm);
    expect(path.points).toHaveLength(2);
    expect(path.points.map((point) => point.x)).toEqual([1, 2]);
  });

  it("shows no ribbon and reads none when the failing pose has no stored witness points", async () => {
    installApi();
    const noWitness = lattice();
    (noWitness.cells[1] as Record<string, unknown>).witness_points_view_m = null;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.endsWith("/data/pose/manifest.json")) return jsonResponse(manifest());
        if (url.endsWith("/data/lattice/lattice.json")) return jsonResponse(noWitness);
        throw new Error(`unexpected request: ${url}`);
      }),
    );
    render(<App />);
    await screen.findByTestId("scene-canvas");
    await waitFor(() => expect(scene.clearGapRibbon).toHaveBeenCalled());
    expect(scene.setGapRibbonFromViewPoints).not.toHaveBeenCalled();
    const readoutText = await screen.findByText(/Gap ribbon length:/);
    expect(readoutText.textContent).toContain("none");
  });

  it("offers every listed artifact as a same-origin export", async () => {
    installApi();
    render(<App />);
    await runPose();
    const link = await screen.findByRole("link", { name: "Export result.json" });
    expect(link.getAttribute("download")).toBe("result.json");
    expect(link.getAttribute("href")).toBe(
      `${window.location.origin}/api/v1/runs/run-abc123/artifacts/result.json`,
    );
  });

  it("shows a run error code and no invented result", async () => {
    installApi({
      status: status({
        status: "failed",
        verdict: null,
        result_id: null,
        artifacts: ["run.json"],
        error: { code: "run_failed", message: "the fake run failed" },
      }),
    });
    render(<App />);
    fireEvent.click(screen.getByRole("button", { name: /run verification/i }));
    await screen.findByText(/Run run-abc123: failed/);
    const alert = await screen.findByText(/Request failed: run_failed/);
    expect(alert.textContent).toContain("run_failed");
    expect(screen.getByText("Findings: none")).toBeTruthy();
  });

  it("makes the findings and the inspector reachable by keyboard", async () => {
    installApi();
    render(<App />);
    await runPose();
    const finding = document.querySelector(".finding");
    expect(finding?.getAttribute("tabindex")).toBe("0");
    const inspector = screen.getByRole("region", { name: /units and bounds inspector/i });
    expect(inspector.getAttribute("tabindex")).toBe("0");
    expect(screen.getByLabelText("Scrub angle (deg)")).toBeTruthy();
    expect(screen.getByLabelText("Scrub offset (mm)")).toBeTruthy();
  });
});