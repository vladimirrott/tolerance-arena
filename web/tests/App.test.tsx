import { fireEvent, render, screen, waitFor, cleanup } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const scene = vi.hoisted(() => ({
  createScene: vi.fn(),
  resetCamera: vi.fn(),
  setTheme: vi.fn(),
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

function jsonResponse(value: unknown) {
  return {
    ok: true,
    status: 200,
    json: async () => value,
  } as Response;
}

describe("App", () => {
  beforeEach(() => {
    // The stored-pose view holds what these tests exercise.
    window.location.hash = "#evidence";
    scene.createScene.mockReset();
    scene.createScene.mockResolvedValue({
      resetCamera: scene.resetCamera,
      setTheme: scene.setTheme,
      dispose: scene.dispose,
      setPieceVisibility: scene.setPieceVisibility,
      setGapRibbon: scene.setGapRibbon,
      setGapRibbonFromViewPoints: scene.setGapRibbonFromViewPoints,
      clearGapRibbon: scene.clearGapRibbon,
      setOrbitPath: scene.setOrbitPath,
    });
    scene.resetCamera.mockClear();
    scene.setTheme.mockClear();
    scene.dispose.mockClear();
    document.documentElement.dataset.theme = "dark";
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  it("shows a loading line before the manifest arrives", () => {
    vi.stubGlobal("fetch", vi.fn(() => new Promise(() => {})));
    render(<App />);
    expect(screen.getByText(/loading/i)).toBeTruthy();
    expect(screen.queryByTestId("scene-canvas")).toBeNull();
  });

  it("shows the how-it-works strip on Analyze only, so the other tabs lead with their own result", () => {
    window.localStorage.clear();
    vi.stubGlobal("fetch", vi.fn(() => new Promise(() => {})));
    window.location.hash = "#analyze";
    const analyze = render(<App />);
    expect(screen.queryByRole("region", { name: "How this workbench works" })).not.toBeNull();
    analyze.unmount();
    for (const hash of ["#adversary", "#evidence"]) {
      window.location.hash = hash;
      const other = render(<App />);
      expect(screen.queryByRole("region", { name: "How this workbench works" }), hash).toBeNull();
      other.unmount();
    }
  });

  it("shows a named error and no scene for a refused manifest", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => jsonResponse(manifest({ pieces: [piece("pin")] }))),
    );
    render(<App />);
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("missing_piece");
    expect(screen.queryByTestId("scene-canvas")).toBeNull();
  });

  it("shows the canvas, the pose with units, and the two controls for a valid manifest", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => jsonResponse(manifest())));
    render(<App />);
    const canvas = await screen.findByTestId("scene-canvas");
    expect(canvas.tagName).toBe("CANVAS");
    expect(canvas.getAttribute("tabindex")).toBe("0");
    expect(canvas.getAttribute("aria-label")).toMatch(/3D view/i);
    await waitFor(() => {
      expect(canvas.getAttribute("data-ready")).toBe("true");
    });
    expect(screen.getAllByText(/0 deg/).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/0 mm/).length).toBeGreaterThan(0);

    const reset = screen.getByRole("button", { name: /reset camera/i });
    await waitFor(() => {
      expect((reset as HTMLButtonElement).disabled).toBe(false);
    });
    fireEvent.click(reset);
    expect(scene.resetCamera).toHaveBeenCalledTimes(1);

    const theme = screen.getByRole("button", { name: /use light theme/i });
    fireEvent.click(theme);
    expect(document.documentElement.dataset.theme).toBe("light");
    expect(scene.setTheme).toHaveBeenCalledWith("light");
  });

  it("shows a named error and removes the scene when a piece fails to load", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => jsonResponse(manifest())));
    const failure = new Error("pin.glb could not be loaded") as Error & { code: string };
    failure.code = "piece_load_failed";
    scene.createScene.mockRejectedValue(failure);
    render(<App />);
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("piece_load_failed");
    expect(screen.queryByTestId("scene-canvas")).toBeNull();
  });

  it("wires the live scrubber to the run pose", async () => {
    const evaluateResult = {
      result: {
        result_id: "scrub-result-1",
        execution: "completed",
        scenario: { angle_deg: 20, offset_mm: 0 },
        query: {
          minimum_distance_mm: 2.25,
          witness_points_mm: null,
          relation: "separated",
        },
        constraints: [
          {
            verdict: "satisfied",
            measured_distance_mm: 2.25,
            threshold_mm: 1.5,
            reason_codes: [],
          },
        ],
        scope: {
          checked_pair: ["pin", "obstacle"],
          statement: "Checked the pair pin/obstacle at this one pose only.",
        },
      },
    };
    const calls: { url: string; body: string }[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url.endsWith("/api/v1/evaluate")) {
          calls.push({ url, body: String(init?.body) });
          return jsonResponse(evaluateResult);
        }
        return jsonResponse(manifest());
      }),
    );
    render(<App />);
    await screen.findByTestId("scene-canvas");
    fireEvent.change(screen.getByLabelText("Scrub angle (deg)"), {
      target: { value: "20" },
    });
    await waitFor(() => {
      expect(calls).toHaveLength(1);
      expect(JSON.parse(calls[0].body)).toEqual({ angle_deg: 20, offset_mm: 0 });
      expect((screen.getByRole("textbox", { name: "Angle (deg)" }) as HTMLInputElement).value).toBe("20");
    });
    expect(await screen.findByText(/2\.25 mm/)).toBeTruthy();
  });
});