import { act, cleanup, render, screen } from "@testing-library/react";
import { readFileSync } from "node:fs";
import path from "node:path";
import { afterEach, describe, expect, it, vi } from "vitest";

const gate = vi.hoisted(() => {
  let open: () => void = () => {};
  const promise = new Promise<void>((resolve) => { open = resolve; });
  return { promise, open: () => open() };
});
vi.mock("../src/scene/SceneCanvas", async () => {
  await gate.promise; // the three.js chunk arrives only when the test opens the gate
  const { useEffect } = await import("react");
  return {
    SceneCanvas: ({ onReady }: { onReady: (api: unknown) => void }) => {
      useEffect(() => { onReady({ seek: vi.fn(), setPinAngle: vi.fn(), setClearance: vi.fn(), setWitnessPoints: vi.fn(), setStoredGap: vi.fn(), resetCamera: vi.fn() }); }, [onReady]);
      return <canvas data-testid="scene-canvas" />;
    },
  };
});

import { DemoTour } from "../src/demo/DemoTour";
import type { SweepRecord, VerifyRecord } from "../src/demo/recorded";
import { parseManifest } from "../src/manifest/parseManifest";

const ROOT = path.resolve(__dirname, "../public-demo/recorded");
const read = (name: string) => JSON.parse(readFileSync(path.join(ROOT, name), "utf8"));

describe("poster before the scene chunk", () => {
  afterEach(cleanup);

  it("shows the poster while the chunk is pending and hides it once the scene is ready", async () => {
    render(
      <DemoTour
        data={{ manifest: parseManifest(read("pose-45-m1.2/manifest.json")), verify: read("verify-45-m1.2.json") as VerifyRecord, sweep: read("sweep-5-angles-offset-m1.2.json") as SweepRecord }}
        theme="light"
        onReady={() => {}}
        onSceneError={() => {}}
      />,
    );
    const poster = screen.getByTestId("tour-poster") as HTMLImageElement;
    expect(poster.getAttribute("data-hidden")).toBe("false");
    expect(poster.getAttribute("src")).toMatch(/poster-light\.png$/);
    expect(poster.alt).toMatch(/failing pose/i);
    expect(screen.queryByTestId("scene-canvas")).toBeNull();
    gate.open();
    await screen.findByTestId("scene-canvas");
    await act(async () => {});
    expect(screen.getByTestId("tour-poster").getAttribute("data-hidden")).toBe("true");
  });
});
