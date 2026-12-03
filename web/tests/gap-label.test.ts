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
