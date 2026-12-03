import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import { readFileSync } from "node:fs";
import { createHash } from "node:crypto";
import path from "node:path";
const resolve = path.resolve;
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const scene = vi.hoisted(() => ({ createScene: vi.fn(), setClearance: vi.fn(), setStoredGap: vi.fn() }));
vi.mock("../src/scene/createScene", () => ({ createScene: scene.createScene }));
vi.mock("@cloudscape-design/components/theming", () => ({
  applyTheme: vi.fn(() => ({ reset: vi.fn() })),
}));

import { DemoApp } from "../src/demo/DemoApp";
import { DEMO_FILES } from "../src/demo/recorded";

const ROOT = resolve(__dirname, "../public-demo");

function respond(url: string) {
  const prefix = "http://localhost:3000/";
  const path = url.startsWith(prefix) ? url.slice(prefix.length) : url;
  const file = resolve(ROOT, path);
  const body = readFileSync(file, "utf-8");
  return { ok: true, status: 200, json: async () => JSON.parse(body) } as Response;
}

function stubFetch() {
  const calls: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL) => {
      calls.push(String(input));
      return respond(String(input));
    }),
  );
  return calls;
}

/** Under reduced motion the page opens on the final frame, which carries the recorded verdict and gap. */
const ORIGINAL_MATCH_MEDIA = window.matchMedia;
function reduceMotion() {
  window.matchMedia = vi.fn().mockImplementation((query: string) => ({
    matches: query.includes("prefers-reduced-motion"),
    media: query,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  })) as unknown as typeof window.matchMedia;
}

describe("DemoApp", () => {
  beforeEach(() => {
    scene.createScene.mockReset();
    scene.createScene.mockResolvedValue({
      resetCamera: vi.fn(),
      setTheme: vi.fn(),
      setWitnessPoints: vi.fn(),
      setClearance: scene.setClearance,
      setStoredGap: scene.setStoredGap,
      dispose: vi.fn(),
    });
  });
  afterEach(() => {
    window.matchMedia = ORIGINAL_MATCH_MEDIA;
    cleanup();
    vi.unstubAllGlobals();
  });

  it("states on load that it replays recorded kernel output and where to re-run it", async () => {
    stubFetch();
    render(<DemoApp />);
    const banner = await screen.findByRole("note", { name: /recorded/i });
    expect(banner.textContent).toMatch(/Recorded kernel output/);
    expect(banner.textContent).toMatch(/does not run a live verify/);
    expect(banner.textContent).toMatch(/arena verify/);
    const link = within(banner).getByRole("link", { name: /install/i });
    expect(link.getAttribute("href")).toBe(
      "https://github.com/vladimirrott/tolerance-arena/blob/main/docs/install.md",
    );
  });

  it("shows the 0.8 mm violation first, with the requirement and the witness", async () => {
    stubFetch();
    render(<DemoApp />);
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toMatch(/violated/i);
    expect(alert.textContent).toMatch(/0\.8 mm/);
    expect(alert.textContent).toMatch(/1\.5 mm/);
    expect(alert.textContent).toMatch(/45 deg/);
    expect(alert.textContent).toMatch(/-1\.2 mm/);
    await waitFor(() => expect(scene.createScene).toHaveBeenCalled());
  });

  it("passes the recorded requirement and verdict to the scene", async () => {
    reduceMotion();
    stubFetch();
    render(<DemoApp />);
    await screen.findByRole("alert");
    await waitFor(() => expect(scene.setClearance).toHaveBeenCalledWith(1.5, "violated"));
  });

  it("passes the stored gap and its record identifier to the scene", async () => {
    reduceMotion();
    stubFetch();
    render(<DemoApp />);
    await screen.findByRole("alert");
    await waitFor(() => expect(scene.setStoredGap).toHaveBeenCalledWith({
      distanceMm: 0.7999999999999959,
      resultId: "recorded/verify-45-m1.2.json",
    }));
  });

  it("lists the five recorded sweep poses with one violation", async () => {
    stubFetch();
    render(<DemoApp />);
    const table = await screen.findByRole("table", { name: /recorded sweep/i });
    const rows = within(table).getAllByRole("row");
    expect(rows).toHaveLength(6);
    expect(within(table).getAllByText("violated")).toHaveLength(1);
    expect(within(table).getAllByText("satisfied")).toHaveLength(4);
  });

  it("shows the recorded analyst run as a recording with its scope", async () => {
    stubFetch();
    render(<DemoApp />);
    const section = await screen.findByRole("region", { name: /recorded analyst run/i });
    expect(section.textContent).toMatch(/failure_found/);
    expect(section.textContent).toMatch(/14 poses measured/);
    expect(section.textContent).toMatch(/qwen\/qwen3\.8-27b/);
  });

  it("fetches only its own listed files, relative to the page, and takes no input", async () => {
    const calls = stubFetch();
    const { container } = render(<DemoApp />);
    await screen.findByRole("alert");
    expect(calls.length).toBeGreaterThan(0);
    for (const call of calls) {
      expect(call.startsWith("http://localhost:3000/recorded/")).toBe(true);
      expect(DEMO_FILES).toContain(call.slice("http://localhost:3000/".length));
    }
    // The only control that reads a value is the pose scrubber over the recorded sweep.
    expect(container.querySelectorAll("textarea, select, form, [type=file], input:not([type=range])")).toHaveLength(0);
    expect(container.querySelectorAll("input[type=range]")).toHaveLength(1);
  });

  it("says plainly when a recorded file is missing", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => ({ ok: false, status: 404 }) as Response));
    render(<DemoApp />);
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toMatch(/recorded file/i);
    expect(alert.textContent).toMatch(/404/);
  });

  it("keeps the analyst recording byte-identical to the committed run", () => {
    const here = readFileSync(resolve(ROOT, "recorded/analyst-none-failure-found-14-poses.json"));
    const source = readFileSync(
      resolve(
        __dirname,
        "../../assets/recorded/analyst-2026-12-02-none-failure-found-14-poses.json",
      ),
    );
    const sha = (bytes: Uint8Array) => createHash("sha256").update(bytes).digest("hex");
    expect(sha(here)).toBe(sha(source));
  });
});
