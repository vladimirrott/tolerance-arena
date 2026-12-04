import { expect, it } from "vitest";
import { Vector3 } from "three";
import { makeGapLabel } from "../src/scene/gapLabel";

it("anchors the stored gap and result identifier at the witness midpoint", () => {
  const points = [new Vector3(1, 2, 3), new Vector3(3, 4, 5)];
  const label = makeGapLabel(points, { distanceMm: 0.8, resultId: "res-123" })!;
  expect(label.position.toArray()).toEqual([2, 3, 4]);
  expect(label.element.textContent).toBe("0.8 mm · res-123");
  expect(makeGapLabel(points, null)).toBeNull();
  expect(makeGapLabel([], { distanceMm: 0.8, resultId: "res-123" })).toBeNull();
  expect(makeGapLabel(points, { distanceMm: 0.8, resultId: null })).toBeNull();
});

it("shows the gap as the large figure with the requirement under it, and no result identifier", () => {
  const points = [new Vector3(1, 2, 3), new Vector3(3, 4, 5)];
  const label = makeGapLabel(points, { distanceMm: 0.8, resultId: "r".repeat(64), requirementMm: 1.5 })!;
  expect(label.element.className).toBe("scene-label scene-label-gap");
  expect(label.element.querySelector(".scene-label-value")!.textContent).toBe("0.8 mm");
  expect(label.element.querySelector(".scene-label-requirement")!.textContent).toBe("requirement 1.5 mm");
  expect(label.element.textContent).toBe("0.8 mm requirement 1.5 mm");
  expect(label.element.textContent).not.toContain("rrrr");
  expect(label.position.toArray()).toEqual([2, 3, 4]);
});

it("draws the large label for a finding that has no result identifier, and none for a missing gap", () => {
  const points = [new Vector3(0, 0, 0), new Vector3(0, 0, 1)];
  expect(makeGapLabel(points, { distanceMm: 0.8, resultId: null, requirementMm: 1.5 })).not.toBeNull();
  expect(makeGapLabel(points, { distanceMm: null, resultId: "x", requirementMm: 1.5 })).toBeNull();
  expect(makeGapLabel(points, { distanceMm: Number.NaN, resultId: "x", requirementMm: 1.5 })).toBeNull();
  expect(makeGapLabel(points, { distanceMm: 0.8, resultId: null, requirementMm: null })).toBeNull();
});
