// @vitest-environment node
import { describe, expect, it } from "vitest";
import { gapOpacity, RAMP_SPAN_MULTIPLE } from "../src/map/gapIntensity";

describe("gapOpacity", () => {
  it("is full strength at zero gap and faint at four times the requirement, so a cell near the limit stands out", () => {
    expect(gapOpacity(0, 1.5)).toBeCloseTo(1, 6);
    expect(gapOpacity(6, 1.5)).toBeCloseTo(0.25, 6);
    expect(RAMP_SPAN_MULTIPLE).toBe(4);
  });

  it("is a straight line between the two ends", () => {
    expect(gapOpacity(3, 1.5)).toBeCloseTo(0.625, 6);
    expect(gapOpacity(1.5, 1.5)).toBeCloseTo(0.8125, 6);
  });

  it("falls with the gap and never rises", () => {
    const samples = [0, 0.5, 1.5, 3, 4.5, 6, 9, 100].map((gap) => gapOpacity(gap, 1.5));
    for (let index = 1; index < samples.length; index += 1) {
      expect(samples[index]).toBeLessThanOrEqual(samples[index - 1]);
    }
  });

  it("clamps above the ramp span instead of going below the faintest strength", () => {
    expect(gapOpacity(100, 1.5)).toBeCloseTo(0.25, 6);
  });

  it("falls back to full strength for a non-positive requirement, never a negative opacity", () => {
    expect(gapOpacity(5, 0)).toBe(1);
    expect(gapOpacity(5, -1)).toBe(1);
  });
});
