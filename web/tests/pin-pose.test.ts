import { describe, expect, it } from "vitest";
import { Vector3 } from "three";
import { pinPlacement } from "../src/scene/pinPose";

describe("pin placement for a recorded angle", () => {
  it("is the identity at the exported angle", () => {
    expect(pinPlacement(45, 45).equals(pinPlacement(0, 0))).toBe(true);
    const p = new Vector3(1, 2, 3).applyMatrix4(pinPlacement(45, 45));
    expect(p.toArray()).toEqual([1, 2, 3]);
  });

  it("turns about the view up axis by the angle difference, counter-clockwise seen from above", () => {
    // CAD +Z is view +Y. A CAD angle step of +90 deg moves view +X to view -Z (right-handed about +Y).
    const p = new Vector3(1, 0, 0).applyMatrix4(pinPlacement(135, 45));
    expect(p.x).toBeCloseTo(0, 12);
    expect(p.y).toBeCloseTo(0, 12);
    expect(p.z).toBeCloseTo(-1, 12);
  });

  it("keeps points on the axis in place", () => {
    const p = new Vector3(0, 5, 0).applyMatrix4(pinPlacement(0, 45));
    expect(p.toArray()).toEqual([0, 5, 0]);
  });

  it("refuses a non-finite angle", () => {
    expect(() => pinPlacement(Number.NaN, 45)).toThrow(RangeError);
  });
});

import { Box3 } from "three";
import { sweepBounds } from "../src/scene/pinPose";

describe("bounds of the pin over the recorded sweep", () => {
  it("covers the exported pose and every recorded angle", () => {
    const pin = new Box3(new Vector3(1, 0, 0), new Vector3(2, 1, 1));
    const swept = sweepBounds(pin, [0, 45, 90], 45);
    for (const angle of [0, 45, 90]) {
      for (const corner of [new Vector3(1, 0, 0), new Vector3(2, 1, 1), new Vector3(1, 1, 1), new Vector3(2, 0, 0)]) {
        const turned = corner.clone().applyMatrix4(pinPlacement(angle, 45));
        expect(swept.distanceToPoint(turned)).toBeLessThan(1e-9);
      }
    }
    expect(swept.min.z).toBeLessThan(-1);
  });

  it("returns the exported box for an empty list", () => {
    const pin = new Box3(new Vector3(1, 0, 0), new Vector3(2, 1, 1));
    expect(sweepBounds(pin, [], 45).equals(pin)).toBe(true);
  });
});
