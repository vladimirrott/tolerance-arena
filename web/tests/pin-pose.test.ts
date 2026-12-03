import { describe, expect, it } from "vitest";
import { Box3, Vector3 } from "three";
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

import { sweepBounds } from "../src/scene/pinPose";

describe("bounds of the pin over the recorded sweep", () => {
  const pin = new Box3(new Vector3(1, 0, 0), new Vector3(2, 1, 1));

  it("covers the pin box at the exported pose and at every recorded angle", () => {
    const swept = sweepBounds(pin, [0, 45, 90], 45);
    const centre = pin.getCenter(new Vector3());
    for (const angle of [0, 45, 90]) {
      const moved = centre.clone().applyMatrix4(pinPlacement(angle, 45));
      expect(swept.containsBox(pin.clone().translate(moved.sub(centre)))).toBe(true);
    }
    expect(swept.containsBox(pin)).toBe(true);
    expect(swept.min.z).toBeLessThan(pin.min.z);
  });

  it("returns the exported box for an empty list", () => {
    expect(sweepBounds(pin, [], 45).equals(pin)).toBe(true);
  });

  it("stays tighter than the box of the rotated box", () => {
    const loose = pin.clone().applyMatrix4(pinPlacement(0, 45)).union(pin);
    const swept = sweepBounds(pin, [0], 45);
    expect(swept.getSize(new Vector3()).length()).toBeLessThanOrEqual(loose.getSize(new Vector3()).length());
  });
});
