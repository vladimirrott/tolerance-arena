import { describe, expect, it } from "vitest";
import { chooseQuality } from "../src/scene/quality";
import { cameraAt, framingShift, TOUR_DURATION_MS } from "../src/scene/tour";
import { shellRadius, shellColor } from "../src/scene/shell";

describe("studio scene calculations", () => {
  it("chooses a tier from explicit preference, motion and renderer", () => {
    expect(chooseQuality("high", true, "SwiftShader")).toBe("high");
    expect(chooseQuality("low", false, "GPU")).toBe("low");
    expect(chooseQuality(null, true, "GPU")).toBe("low");
    expect(chooseQuality(null, false, "SwiftShader")).toBe("low");
    expect(chooseQuality(null, false, "GPU")).toBe("high");
  });
  it("uses a deterministic eased orbit and push toward witness points", () => {
    const centre = [0, 0, 0] as const;
    const witness = [1, 2, 3] as const;
    expect(TOUR_DURATION_MS).toBe(12000);
    expect(cameraAt(3000, centre, witness, 10)).toEqual(cameraAt(3000, centre, witness, 10));
    expect(cameraAt(3000, centre, witness, 10)).not.toEqual(cameraAt(9000, centre, witness, 10));
    expect(cameraAt(12000, centre, witness, 10).target).toEqual(witness);
  });
  it("pans the frame so the pieces stay centred while the camera aims at the witness points", () => {
    const centre = [0, 0, 0] as const;
    const witness = [0, 4, 0] as const;
    expect(framingShift(0, centre, witness)).toEqual([0, 0, 0]);
    const end = framingShift(TOUR_DURATION_MS, centre, witness);
    expect(end[0]).toBe(0);
    expect(end[1]).toBeLessThan(0);
    expect(end[1]).toBeGreaterThan(-4.0001);
    expect(framingShift(TOUR_DURATION_MS, centre, centre)).toEqual([0, 0, 0]);
  });
  it("leaves the sweep framing for the failing pose by 5 s, before the push starts", () => {
    const sweep = [0, 0, 0] as const;
    const pose = [4, 0, 0] as const;
    const witness = [4, 1, 0] as const;
    expect(cameraAt(2999, sweep, witness, 10, 2, pose).target).toEqual(sweep);
    expect(cameraAt(5000, sweep, witness, 10, 2, pose).target).toEqual(pose);
    const dist = (ms: number) => { const v = cameraAt(ms, sweep, witness, 10, 2, pose); return Math.hypot(...v.position.map((p, i) => p - v.target[i])); };
    expect(dist(2999)).toBeCloseTo(dist(0), 6);
    expect(dist(5000)).toBeLessThan(dist(3000));
  });
  it("starts the push after the shell turns at 5 s and ends it before the hold", () => {
    const centre = [0, 0, 0] as const;
    const witness = [1, 2, 3] as const;
    expect(cameraAt(5000, centre, witness, 10).target).toEqual(centre);
    expect(cameraAt(10000, centre, witness, 10).target).toEqual(witness);
    const near = (ms: number) => Math.hypot(...cameraAt(ms, centre, witness, 10, 2).position.map((v, i) => v - cameraAt(ms, centre, witness, 10, 2).target[i]));
    expect(near(10000)).toBeLessThan(near(5000));
    expect(near(11999)).toBeCloseTo(near(10000), 6);
  });
  it("uses the requirement and stored verdict for the shell", () => {
    expect(shellRadius(47, 1.5)).toBe(48.5);
    expect(shellRadius(47, 2.5)).toBe(49.5);
    expect(shellColor("violated")).toBe("--color-violation");
    expect(shellColor("satisfied")).toBe("--scene-key");
  });
});

it("builds a translucent shell around the realized obstacle in view units", async () => {
  const { Box3, Vector3 } = await import("three");
  const { createShell } = await import("../src/scene/shell");
  const shell = createShell(new Box3(new Vector3(1, 2, 3), new Vector3(1.094, 2.02, 3.094)), 47, 1.5, "#ff0000");
  expect(shell.geometry.parameters.radiusTop).toBeCloseTo(0.0485);
  expect(shell.position.x).toBeCloseTo(1.047);
  expect(shell.position.y).toBeCloseTo(2.01);
  expect(shell.position.z).toBeCloseTo(3.047);
  expect(shell.material.transparent).toBe(true);
});

it("updates or removes the shell using current stored clearance and verdict", async () => {
  const { Box3, Group, Vector3 } = await import("three");
  const { updateShell } = await import("../src/scene/shell");
  const parent = new Group();
  const bounds = new Box3(new Vector3(0, 0, 0), new Vector3(0.094, 0.02, 0.094));
  updateShell(parent, bounds, 47, 1.5, "violated", "#ff0000", "#ffffff");
  expect(parent.children).toHaveLength(1);
  expect((parent.children[0] as import("three").Mesh<import("three").CylinderGeometry>).geometry.parameters.radiusTop).toBeCloseTo(0.0485);
  expect((parent.children[0] as import("three").Mesh<import("three").CylinderGeometry, import("three").ShaderMaterial>).material.uniforms.shellColor.value.getHexString()).toBe("ff0000");
  updateShell(parent, bounds, 47, 2.5, "satisfied", "#ff0000", "#ffffff");
  expect((parent.children[0] as import("three").Mesh<import("three").CylinderGeometry, import("three").ShaderMaterial>).material.uniforms.shellColor.value.getHexString()).toBe("ffffff");
  updateShell(parent, bounds, 47, null, null, "#ff0000", "#ffffff");
  expect(parent.children).toHaveLength(0);
});

it("makes physical metal materials using the supplied theme colour", async () => {
  const { metalMaterial } = await import("../src/scene/materials");
  const material = metalMaterial("#336699");
  expect(material.isMeshPhysicalMaterial).toBe(true);
  expect(material.color.getHexString()).toBe("336699");
  expect(material.metalness).toBeGreaterThan(0.5);
  expect(material.clearcoat).toBeGreaterThan(0);
  material.dispose();
});

it("seeks a frame deterministically and resolves after drawing", async () => {
  const { makeClip } = await import("../src/scene/clip");
  const frames: number[] = [];
  const clip = makeClip((ms) => { frames.push(ms); });
  await clip.seek(3000);
  await clip.seek(3000);
  expect(clip.durationMs).toBe(12000);
  expect(frames).toEqual([3000, 3000]);
  await clip.seek(20000);
  expect(frames.at(-1)).toBe(12000);
});

it("creates a ground disc and enables shadows only for high quality", async () => {
  const { Vector3 } = await import("three");
  const { createStudioLights } = await import("../src/scene/lighting");
  const high = createStudioLights(new Vector3(0, 1, 0), 2, "high");
  expect(high.ground.receiveShadow).toBe(true);
  expect(high.ground.material.type).toBe("MeshStandardMaterial");
  expect(high.key.castShadow).toBe(true);
  expect(high.ground.position.y).toBeLessThan(1);
  const low = createStudioLights(new Vector3(), 2, "low");
  expect(low.key.castShadow).toBe(false);
  high.dispose();
  low.dispose();
});

it("draws the stored fixture witness interval between its endpoints", async () => {
  const { Vector3, MeshBasicMaterial } = await import("three");
  const scene = await import("../src/scene/assemblePose");
  expect("gapMarker" in scene).toBe(true);
  if (!("gapMarker" in scene)) return;
  const make = scene.gapMarker as (a: import("three").Vector3, b: import("three").Vector3, radius: number, material: import("three").Material) => { start: import("three").Vector3; end: import("three").Vector3; object: import("three").Group } | null;
  const gap = make(new Vector3(1, 2, 3), new Vector3(1, 4, 3), 0.01, new MeshBasicMaterial());
  expect(gap?.start.toArray()).toEqual([1, 2, 3]);
  expect(gap?.end.toArray()).toEqual([1, 4, 3]);
  expect(gap?.object.children).toHaveLength(3);
});

it("aims the studio key light at the placed geometry", async () => {
  const { Vector3 } = await import("three");
  const { createStudioLights } = await import("../src/scene/lighting");
  const centre = new Vector3(3, 4, 5);
  const studio = createStudioLights(centre, 2, "high");
  expect(studio.key.target.position.toArray()).toEqual(centre.toArray());
  studio.dispose();
});
