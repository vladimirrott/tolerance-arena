// @vitest-environment node
import { describe, expect, it } from "vitest";
import { gapOpacity } from "../src/map/gapIntensity";

describe("gapOpacity", () => {
  it("is faint at zero gap and full strength at four times the requirement", () => {
    expect(gapOpacity(0, 1.5)).toBeCloseTo(0.25, 6);
    expect(gapOpacity(6, 1.5)).toBeCloseTo(1, 6);
  });

  it("is halfway at half the ramp span", () => {
    expect(gapOpacity(3, 1.5)).toBeCloseTo(0.625, 6);
  });

  it("clamps above the ramp span instead of exceeding full strength", () => {
    expect(gapOpacity(100, 1.5)).toBeCloseTo(1, 6);
  });

  it("falls back to full strength for a non-positive requirement, never a negative opacity", () => {
    expect(gapOpacity(5, 0)).toBe(1);
    expect(gapOpacity(5, -1)).toBe(1);
  });
});
