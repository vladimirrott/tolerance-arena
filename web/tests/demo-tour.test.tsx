import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { readFileSync } from "node:fs";
import path from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const hoisted = vi.hoisted(() => ({ api: {} as Record<string, ReturnType<typeof vi.fn>> }));
vi.mock("../src/scene/SceneCanvas", async () => {
  const { useEffect } = await import("react");
  return {
    SceneCanvas: ({ onReady }: { onReady: (api: unknown) => void }) => {
      useEffect(() => {
        onReady(hoisted.api);
        return () => onReady(null);
      }, [onReady]);
      return <canvas data-testid="scene-canvas" />;
    },
  };
});

import { DemoTour } from "../src/demo/DemoTour";
import { SWEEP_FILE, VERIFY_FILE, type SweepRecord, type VerifyRecord } from "../src/demo/recorded";
import { captionNumber } from "../src/demo/tourScript";
import { parseManifest } from "../src/manifest/parseManifest";

declare const setImmediate: (callback: () => void) => unknown;
const ROOT = path.resolve(__dirname, "../public-demo/recorded");
const read = (name: string) => JSON.parse(readFileSync(path.join(ROOT, name), "utf8"));
const verify = read("verify-45-m1.2.json") as VerifyRecord;
const sweep = read("sweep-5-angles-offset-m1.2.json") as SweepRecord;
const manifest = parseManifest(read("pose-45-m1.2/manifest.json"));

function setReducedMotion(reduced: boolean) {
  window.matchMedia = vi.fn().mockImplementation((query: string) => ({
    matches: reduced && query.includes("prefers-reduced-motion"),
    media: query,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  })) as unknown as typeof window.matchMedia;
}

const advance = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });

async function mount() {
  render(<DemoTour data={{ manifest, verify, sweep }} theme="dark" onReady={() => {}} onSceneError={() => {}} />);
  // The scene chunk is a real dynamic import: yield real macrotasks until it has mounted.
  for (let i = 0; i < 50 && !screen.queryByTestId("scene-canvas"); i++) {
    await act(async () => {
      await new Promise<void>((resolve) => setImmediate(resolve));
    });
  }
  await advance(50);
}
const caption = () => screen.getByRole("status", { name: /tour caption/i });
const scrubber = () => screen.getByRole("slider", { name: /recorded pose/i }) as HTMLInputElement;

describe("DemoTour", () => {
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "setInterval", "clearInterval", "requestAnimationFrame", "cancelAnimationFrame", "performance", "Date"] });
    setReducedMotion(false);
    hoisted.api = Object.fromEntries(
      ["resetCamera", "setTheme", "setWitnessPoints", "setClearance", "setStoredGap", "setPinAngle", "setSweepAngles", "setPulse", "setGapGrow", "seek", "dispose"].map((n) => [n, vi.fn()]),
    );
  });
  afterEach(() => {
    cleanup();
    vi.useRealTimers();
  });

  it("starts by itself, reads the sweep caption and keeps the scrubber off", async () => {
    await mount();
    expect(caption().textContent).toContain("4 of 5 sampled poses pass");
    expect(caption().textContent).toContain(SWEEP_FILE);
    expect(scrubber().disabled).toBe(true);
    expect(screen.getByRole("button", { name: "Skip tour" })).toBeTruthy();
    expect(hoisted.api.seek).toHaveBeenCalled();
  });

  it("keeps the on-stage readout hidden until 7 s, then reads the recorded gap, requirement and result ID", async () => {
    await mount();
    expect(screen.getByTestId("tour-readout").getAttribute("data-visible")).toBe("false");
    await advance(8000);
    const readout = screen.getByTestId("tour-readout");
    expect(readout.getAttribute("data-visible")).toBe("true");
    expect(readout.textContent).toContain(captionNumber(verify.minimum_distance_mm));
    expect(readout.textContent).toContain(`of ${captionNumber(verify.minimum_clearance_mm)} mm required`);
    expect(readout.textContent).toContain(VERIFY_FILE);
    expect(readout.textContent).not.toContain(verify.scope_statement);
    await advance(3500);
    expect(screen.getByTestId("tour-readout").textContent).toContain(verify.scope_statement);
  });

  it("pulses the shell right after the landing and grows the ribbon once the gap beat starts", async () => {
    await mount();
    await advance(5100);
    expect(Math.max(...hoisted.api.setPulse.mock.calls.map((c) => c[0] as number))).toBeGreaterThan(0.5);
    expect(hoisted.api.setGapGrow.mock.calls.every((c) => c[0] === 0)).toBe(true);
    await advance(3000);
    expect(hoisted.api.setGapGrow.mock.calls.at(-1)?.[0]).toBeGreaterThan(0.99);
  });

  it("keeps the failing verdict out of the scrubber readout until the tour ends", async () => {
    await mount();
    expect(screen.getByTestId("scrub-readout").textContent).not.toMatch(/violated|0\.8 mm/);
    await advance(12100);
    expect(screen.getByTestId("scrub-readout").textContent).toMatch(/violated/);
  });

  it("frames the camera on every recorded angle once the scene is ready", async () => {
    await mount();
    expect(hoisted.api.setSweepAngles).toHaveBeenCalledWith([0, 30, 45, 60, 90], 45, verify.witness_points_mm);
  });

  it("runs to the last frame: stored gap, requirement, result ID, scope, live scrubber", async () => {
    await mount();
    await advance(12100);
    const text = caption().textContent ?? "";
    expect(text).toContain("0.8 mm");
    expect(text).toContain("1.5 mm");
    expect(text).toContain(VERIFY_FILE);
    expect(text).toContain(verify.scope_statement);
    expect(scrubber().disabled).toBe(false);
    expect(hoisted.api.setClearance).toHaveBeenLastCalledWith(1.5, "violated");
    expect(hoisted.api.setStoredGap).toHaveBeenLastCalledWith({ distanceMm: verify.minimum_distance_mm, resultId: VERIFY_FILE });
    expect(hoisted.api.setWitnessPoints).toHaveBeenLastCalledWith(verify.witness_points_mm);
    expect(hoisted.api.setPinAngle).toHaveBeenLastCalledWith(45, 45, false);
    expect(hoisted.api.seek).toHaveBeenLastCalledWith(12000);
    expect(screen.getByRole("button", { name: "Replay tour" })).toBeTruthy();
  });

  it("turns the shell to the violation colour only from the landing", async () => {
    await mount();
    await advance(4000);
    expect(hoisted.api.setClearance).toHaveBeenLastCalledWith(1.5, "neutral");
    await advance(1500);
    expect(hoisted.api.setClearance).toHaveBeenLastCalledWith(1.5, "violated");
  });

  it("skips to the final frame by mouse and enables the scrubber", async () => {
    await mount();
    fireEvent.click(screen.getByRole("button", { name: "Skip tour" }));
    await advance(0);
    expect(caption().textContent).toContain(verify.scope_statement);
    expect(scrubber().disabled).toBe(false);
    expect(hoisted.api.setClearance).toHaveBeenLastCalledWith(1.5, "violated");
  });

  it("skips with the Escape key", async () => {
    await mount();
    fireEvent.keyDown(document, { key: "Escape" });
    await advance(0);
    expect(scrubber().disabled).toBe(false);
  });

  it("replays from the first frame and locks the scrubber again", async () => {
    await mount();
    await advance(12100);
    fireEvent.click(screen.getByRole("button", { name: "Replay tour" }));
    await advance(50);
    expect(caption().textContent).toContain("4 of 5 sampled poses pass");
    expect(scrubber().disabled).toBe(true);
    expect(hoisted.api.setClearance).toHaveBeenLastCalledWith(1.5, "neutral");
    expect(hoisted.api.setWitnessPoints).toHaveBeenLastCalledWith(null);
    await advance(12100);
    expect(scrubber().disabled).toBe(false);
  });

  it("shows the final frame and a Play tour button under reduced motion", async () => {
    setReducedMotion(true);
    await mount();
    expect(caption().textContent).toContain(verify.scope_statement);
    expect(scrubber().disabled).toBe(true);
    expect(hoisted.api.setClearance).toHaveBeenLastCalledWith(1.5, "violated");
    await advance(3000);
    expect(caption().textContent).toContain(verify.scope_statement);
    fireEvent.click(screen.getByRole("button", { name: "Play tour" }));
    await advance(50);
    expect(caption().textContent).toContain("4 of 5 sampled poses pass");
    await advance(12100);
    expect(scrubber().disabled).toBe(false);
    expect(screen.queryByRole("button", { name: "Play tour" })).toBeNull();
  });

  it("gives every control a native button that takes focus", async () => {
    await mount();
    for (const name of ["Skip tour", "Replay tour"]) {
      const button = screen.getByRole("button", { name }) as HTMLButtonElement;
      expect(button.tagName).toBe("BUTTON");
      expect(button.type).toBe("button");
      expect(button.disabled).toBe(false);
      button.focus();
      expect(document.activeElement).toBe(button);
    }
  });

  it("announces each caption once through a polite live region", async () => {
    await mount();
    const region = caption();
    expect(region.getAttribute("aria-live")).toBe("polite");
    expect(region.getAttribute("aria-atomic")).toBe("true");
    const seen: string[] = [];
    const observer = new MutationObserver(() => seen.push(region.textContent ?? ""));
    observer.observe(region, { childList: true, characterData: true, subtree: true });
    for (let i = 0; i < 125; i++) await advance(100);
    await advance(0);
    observer.disconnect();
    expect(new Set(seen).size).toBe(seen.length);
    expect(seen.length).toBe(7);
  });

  it("moves the pin and the gap by the recorded pose when the scrubber moves", async () => {
    await mount();
    await advance(12100);
    expect(scrubber().value).toBe("2");
    fireEvent.change(scrubber(), { target: { value: "0" } });
    await advance(0);
    const readout = screen.getByTestId("scrub-readout").textContent ?? "";
    expect(readout).toContain("0 deg");
    expect(readout).toContain("28.75 mm");
    expect(readout).toContain("1.5 mm");
    expect(readout).toContain("satisfied");
    expect(readout).toContain(SWEEP_FILE);
    expect(hoisted.api.setPinAngle).toHaveBeenLastCalledWith(0, 45);
    expect(hoisted.api.setClearance).toHaveBeenLastCalledWith(1.5, "satisfied");
    expect(hoisted.api.setStoredGap).toHaveBeenLastCalledWith({ distanceMm: sweep.results[0].minimum_distance_mm, resultId: SWEEP_FILE });
    expect(hoisted.api.setWitnessPoints).toHaveBeenLastCalledWith(sweep.results[0].witness_points_mm);
  });

  it("keeps the scope statement beside the scrubbed verdict", async () => {
    await mount();
    await advance(12100);
    expect(screen.getByTestId("scrub-readout").textContent).toContain(sweep.scope_statement);
  });
});
