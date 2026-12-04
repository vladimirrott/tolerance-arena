import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import { readFileSync } from "node:fs";
import path from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const scene = vi.hoisted(() => ({
  createScene: vi.fn(),
  resetCamera: vi.fn(),
  setTheme: vi.fn(),
  setWitnessPoints: vi.fn(),
  setClearance: vi.fn(),
  setPieceVisibility: vi.fn(),
  setGapRibbon: vi.fn(),
  setGapRibbonFromViewPoints: vi.fn(),
  clearGapRibbon: vi.fn(),
  setOrbitPath: vi.fn(),
  dispose: vi.fn(),
}));

vi.mock("../src/scene/createScene", () => ({
  createScene: scene.createScene,
}));
vi.mock("@cloudscape-design/components/theming", () => ({
  applyTheme: vi.fn(() => ({ reset: vi.fn() })),
}));

import { App } from "../src/App";

const DATA_DIR = path.resolve(__dirname, "../public/data");

function sample(dir: string): Record<string, unknown> {
  return JSON.parse(readFileSync(path.join(DATA_DIR, dir, "manifest.json"), "utf8"));
}

function respond(value: unknown) {
  return { ok: true, status: 200, json: async () => value } as Response;
}

function serve(documents: Record<string, unknown>) {
  const fetchMock = vi.fn(async (url: string) => {
    const hit = Object.entries(documents).find(([suffix]) => String(url).endsWith(suffix));
    return hit ? respond(hit[1]) : ({ ok: false, status: 404 } as Response);
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

function open(search: string) {
  // The stored-pose view holds the exported pose viewer; the address keeps pointing at it.
  window.history.replaceState(null, "", `/${search}#evidence`);
}

async function facts(title: RegExp): Promise<HTMLElement> {
  const heading = await screen.findByRole("heading", { name: title });
  const container = heading.closest("[data-panel]") as HTMLElement | null;
  expect(container, `the panel of ${title}`).not.toBeNull();
  return container!;
}

describe("the viewer shows an exported assembly pose", () => {
  beforeEach(() => {
    // The stored-pose view holds what these tests exercise.
    window.location.hash = "#evidence";
    scene.createScene.mockReset();
    scene.createScene.mockResolvedValue({
      resetCamera: scene.resetCamera,
      setTheme: scene.setTheme,
      setWitnessPoints: scene.setWitnessPoints,
      setClearance: scene.setClearance,
      setPieceVisibility: scene.setPieceVisibility,
      setGapRibbon: scene.setGapRibbon,
      setGapRibbonFromViewPoints: scene.setGapRibbonFromViewPoints,
      clearGapRibbon: scene.clearGapRibbon,
      setOrbitPath: scene.setOrbitPath,
      dispose: scene.dispose,
    });
    document.documentElement.dataset.theme = "dark";
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
    open("");
  });

  it("loads the manifest and the piece files from the directory named in the address", async () => {
    const fetchMock = serve({ "data/family-hinged-flap-post/manifest.json": sample("family-hinged-flap-post") });
    open("?pose=family-hinged-flap-post");
    render(<App />);
    await waitFor(() => expect(scene.createScene).toHaveBeenCalled());
    expect(String(fetchMock.mock.calls[0][0])).toMatch(/\/data\/family-hinged-flap-post\/manifest\.json$/);
    const options = scene.createScene.mock.calls[0][0];
    expect(options.manifest.pieces.map((piece: { name: string }) => piece.name)).toEqual(["flap", "post"]);
    expect(options.pieceUrl("flap.glb")).toMatch(/\/data\/family-hinged-flap-post\/flap\.glb$/);
    expect(options.pieceUrl("post.glb")).toMatch(/\/data\/family-hinged-flap-post\/post\.glb$/);
  });

  it("labels the parts of the family pose by their ids and says what each one is", async () => {
    serve({ "data/family-hinged-flap-post/manifest.json": sample("family-hinged-flap-post") });
    open("?pose=family-hinged-flap-post");
    render(<App />);
    const parts = await facts(/^parts$/i);
    const items = within(parts).getAllByRole("listitem");
    expect(items.map((item) => item.textContent)).toEqual([
      expect.stringMatching(/^flap\b.*moving part of joint hinge.*requirement part 1/s),
      expect.stringMatching(/^post\b.*fixed part of joint hinge.*moves with deviation post_shift_x.*requirement part 2/s),
    ]);
  });

  it("shows the joint coordinate with its unit and range", async () => {
    serve({ "data/family-hinged-flap-post/manifest.json": sample("family-hinged-flap-post") });
    open("?pose=family-hinged-flap-post");
    render(<App />);
    const joint = await facts(/joint coordinate/i);
    expect(joint.textContent).toContain("hinge");
    expect(joint.textContent).toContain("revolute");
    expect(joint.textContent).toMatch(/q\s*45 deg/);
    expect(joint.textContent).toMatch(/range\s*0 to 90 deg/);
    expect(joint.textContent).toMatch(/axis\s*\(0, 0, 1\)/);
    expect(joint.textContent).toMatch(/deviation post_shift_x.*-1\.2 mm/s);
  });

  it("shows the measured gap with the requirement and the scope of the number", async () => {
    const raw = sample("family-hinged-flap-post");
    serve({ "data/family-hinged-flap-post/manifest.json": raw });
    open("?pose=family-hinged-flap-post");
    render(<App />);
    const gap = await facts(/measured gap/i);
    const distance = (raw.pose as { measurement: { distance_mm: number } }).measurement.distance_mm;
    expect(gap.textContent).toContain(`${Number(distance.toPrecision(10))} mm`);
    expect(gap.textContent).toMatch(/between flap and post/);
    expect(gap.textContent).toMatch(/requirement minimum_gap.*minimum_clearance.*1\.5 mm/s);
    expect(gap.textContent).toMatch(/no verdict/i);
    expect(gap.textContent).not.toMatch(/violat|satisf|pass|fail/i);
    expect(gap.textContent).toMatch(/witness on flap\s*\(/);
    expect(gap.textContent).toMatch(/witness on post\s*\(/);
  });

  it("states the pose in the line under the header", async () => {
    serve({ "data/step-hinge/manifest.json": sample("step-hinge") });
    open("?pose=step-hinge");
    render(<App />);
    expect(await screen.findByText(/Assembly: hinge\.assembly/)).toBeTruthy();
    expect(screen.getByText(/Pose: q = 85 deg, delta = -0\.5 mm/)).toBeTruthy();
    expect(screen.getByText(/View unit: m/)).toBeTruthy();
  });

  it("shows the STEP sidecar pose with its source and its two parts", async () => {
    const raw = sample("step-hinge");
    serve({ "data/step-hinge/manifest.json": raw });
    open("?pose=step-hinge");
    render(<App />);
    const parts = await facts(/^parts$/i);
    expect(within(parts).getAllByRole("listitem").map((item) => item.textContent?.split(/\s/)[0])).toEqual([
      "pin",
      "block",
    ]);
    expect(document.body.textContent).toContain(
      (raw.pose as { source: string }).source,
    );
  });

  it("gives each part a colour swatch from its token and no colour literal", async () => {
    serve({ "data/step-hinge/manifest.json": sample("step-hinge") });
    open("?pose=step-hinge");
    render(<App />);
    const parts = await facts(/^parts$/i);
    const swatches = Array.from(parts.querySelectorAll<HTMLElement>("[data-swatch]"));
    expect(swatches.map((swatch) => swatch.dataset.swatch)).toEqual(["--scene-pin", "--scene-obstacle"]);
    for (const swatch of swatches) {
      expect(swatch.style.background).toBe(`var(${swatch.dataset.swatch})`);
    }
  });

  it("says that the parts overlap, shows no witness points and draws no number as a gap", async () => {
    const raw = sample("family-hinged-flap-post");
    (raw.pose as Record<string, unknown>).measurement = {
      distance_mm: 0,
      overlap: true,
      witness_points_mm: null,
    };
    serve({ "data/family-hinged-flap-post/manifest.json": raw });
    open("?pose=family-hinged-flap-post");
    render(<App />);
    const gap = await facts(/measured gap/i);
    expect(gap.textContent).toMatch(/touch or overlap/i);
    expect(gap.textContent).toMatch(/0 mm/);
    expect(gap.textContent).toMatch(/witness points\s*none/i);
  });

  it("keeps the pin display and shows no assembly panel for a pin manifest", async () => {
    serve({ "data/pose/manifest.json": sample("pose") });
    open("");
    render(<App />);
    expect(await screen.findByText(/Fixture: rotating_pin_v1/)).toBeTruthy();
    expect(screen.queryByRole("heading", { name: /^parts$/i })).toBeNull();
    expect(screen.queryByRole("heading", { name: /measured gap/i })).toBeNull();
  });

  it("shows a named error and no scene for a refused assembly pose", async () => {
    const raw = sample("step-hinge");
    ((raw.pose as { joint: Record<string, unknown> }).joint).q = 400;
    serve({ "data/step-hinge/manifest.json": raw });
    open("?pose=step-hinge");
    render(<App />);
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("invalid_assembly_pose");
    expect(alert.textContent).toContain("joint.q");
    expect(screen.queryByTestId("scene-canvas")).toBeNull();
    expect(scene.createScene).not.toHaveBeenCalled();
  });

  it("shows a named error for a pose name that leaves the data folder, and fetches nothing", async () => {
    const fetchMock = serve({});
    open("?pose=..%2Fsecret");
    render(<App />);
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("invalid_pose_name");
    const dataFetches = fetchMock.mock.calls.filter(([url]) => String(url).includes("/data/"));
    expect(dataFetches).toEqual([]);
  });

  it("names the parts in the label of the 3D view", async () => {
    serve({ "data/step-hinge/manifest.json": sample("step-hinge") });
    open("?pose=step-hinge");
    render(<App />);
    const canvas = await screen.findByTestId("scene-canvas");
    expect(canvas.getAttribute("aria-label")).toMatch(/3D view of the exported parts: pin, block\./);
  });
});
