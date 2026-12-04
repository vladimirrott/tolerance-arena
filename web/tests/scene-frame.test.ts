import { expect, it } from "vitest";
import { fitDistance } from "../src/scene/frame";

const SIZE = 2;
const FOV = 45;

/** The visible extent across the shorter frame side at a distance, for a vertical field of view. */
function visibleHeight(distance: number): number {
  return 2 * distance * Math.tan((FOV * Math.PI) / 360);
}

it("fits the diagonal to the frame height in a landscape frame", () => {
  for (const aspect of [1, 1.6, 16 / 9, 3]) {
    expect(visibleHeight(fitDistance(SIZE, FOV, aspect, 1))).toBeCloseTo(SIZE, 10);
  }
});

it("fits the diagonal to the frame width in a portrait frame", () => {
  for (const aspect of [0.5, 390 / 844, 0.8]) {
    const distance = fitDistance(SIZE, FOV, aspect, 1);
    expect(visibleHeight(distance) * aspect).toBeCloseTo(SIZE, 10);
  }
});

it("moves the camera back by the margin and never to a nonsense distance for a collapsed frame", () => {
  expect(fitDistance(SIZE, FOV, 1.6, 1.05)).toBeCloseTo(fitDistance(SIZE, FOV, 1.6, 1) * 1.05, 10);
  expect(Number.isFinite(fitDistance(SIZE, FOV, 0, 1.05))).toBe(true);
  expect(fitDistance(SIZE, FOV, 0, 1.05)).toBeGreaterThan(fitDistance(SIZE, FOV, 1, 1.05));
});
