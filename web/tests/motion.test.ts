import { afterEach, describe, expect, it, vi } from "vitest";
import {
  MOTION_DURATION_MS,
  MOTION_EASE,
  MOTION_MAX_MS,
  MOTION_MIN_MS,
  MOTION_START_SCALE,
  handoffFindingToScene,
  noteInputModality,
  runSharedTransition,
} from "../src/scrub/motion";

function installMatchMedia(reduced: boolean) {
  window.matchMedia = vi.fn().mockReturnValue({
    matches: reduced,
    media: "(prefers-reduced-motion: reduce)",
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
    addListener: vi.fn(),
    removeListener: vi.fn(),
    dispatchEvent: vi.fn(),
  });
}

function viewDocument(): {
  startViewTransition?: (callback: () => void) => { finished: Promise<void> };
} {
  return document as unknown as {
    startViewTransition?: (callback: () => void) => { finished: Promise<void> };
  };
}

describe("motion", () => {
  afterEach(() => {
    document.body.innerHTML = "";
    delete viewDocument().startViewTransition;
    vi.restoreAllMocks();
  });

  it("keeps the duration and easing inside the design envelope", () => {
    expect(MOTION_MIN_MS).toBe(150);
    expect(MOTION_MAX_MS).toBe(300);
    expect(MOTION_DURATION_MS).toBeGreaterThanOrEqual(MOTION_MIN_MS);
    expect(MOTION_DURATION_MS).toBeLessThanOrEqual(MOTION_MAX_MS);
    expect(MOTION_EASE).toBe("cubic-bezier(0.23, 1, 0.32, 1)");
    expect(MOTION_START_SCALE).toBe(0.95);
  });

  it("uses the View Transition API when it exists", () => {
    installMatchMedia(false);
    const update = vi.fn();
    const start = vi.fn((callback: () => void) => {
      callback();
      return { finished: Promise.resolve() };
    });
    viewDocument().startViewTransition = start;
    expect(runSharedTransition(update)).toBe("shared");
    expect(start).toHaveBeenCalledTimes(1);
    expect(update).toHaveBeenCalledTimes(1);
  });

  it("falls back to a crossfade and still applies the update", () => {
    installMatchMedia(false);
    const update = vi.fn();
    expect(runSharedTransition(update)).toBe("crossfade");
    expect(update).toHaveBeenCalledTimes(1);
  });

  it("reduces to an instant update with no movement", () => {
    installMatchMedia(true);
    const update = vi.fn();
    const start = vi.fn();
    viewDocument().startViewTransition = start;
    expect(runSharedTransition(update)).toBe("instant");
    expect(start).not.toHaveBeenCalled();
    expect(update).toHaveBeenCalledTimes(1);
  });

  it("hands the finding to the scene frame with one shared name", async () => {
    installMatchMedia(false);
    document.body.innerHTML = '<div class="finding">finding</div><div class="scene-frame"></div>';
    const source = document.querySelector<HTMLElement>(".finding") as HTMLElement;
    const target = document.querySelector<HTMLElement>(".scene-frame") as HTMLElement;
    let during = { source: "", target: "" };
    viewDocument().startViewTransition = vi.fn(
      (callback: () => void) => {
        callback();
        during = {
          source: source.style.viewTransitionName,
          target: target.style.viewTransitionName,
        };
        return { finished: Promise.resolve() };
      },
    );
    expect(handoffFindingToScene()).toBe("shared");
    await Promise.resolve();
    expect(during).toEqual({ source: "none", target: "dsm-finding-handoff" });
    expect(source.style.viewTransitionName).toBe("");
    expect(target.style.viewTransitionName).toBe("");
  });

  it("crossfades the scene frame when the API is missing", () => {
    installMatchMedia(false);
    document.body.innerHTML = '<div class="finding">finding</div><div class="scene-frame"></div>';
    const target = document.querySelector<HTMLElement>(".scene-frame") as HTMLElement;
    const animate = vi.fn();
    target.animate = animate;
    expect(handoffFindingToScene()).toBe("crossfade");
    expect(animate).toHaveBeenCalledTimes(1);
    const frames = animate.mock.calls[0][0] as Keyframe[];
    expect(frames.every((frame) => !("transform" in frame))).toBe(true);
    expect(animate.mock.calls[0][1]).toMatchObject({ duration: MOTION_DURATION_MS });
  });

  it("does not move under reduced motion", () => {
    installMatchMedia(true);
    document.body.innerHTML = '<div class="finding">finding</div><div class="scene-frame"></div>';
    const target = document.querySelector<HTMLElement>(".scene-frame") as HTMLElement;
    const animate = vi.fn();
    target.animate = animate;
    expect(handoffFindingToScene()).toBe("instant");
    expect(animate).not.toHaveBeenCalled();
  });

  it("does not animate a keyboard-initiated handoff", () => {
    installMatchMedia(false);
    document.body.innerHTML = '<div class="finding">finding</div><div class="scene-frame"></div>';
    const target = document.querySelector<HTMLElement>(".scene-frame") as HTMLElement;
    const animate = vi.fn();
    target.animate = animate;
    const stop = noteInputModality();
    document.dispatchEvent(new KeyboardEvent("keydown", { key: "Tab" }));
    expect(handoffFindingToScene()).toBe("instant");
    expect(animate).not.toHaveBeenCalled();
    stop();
  });
});