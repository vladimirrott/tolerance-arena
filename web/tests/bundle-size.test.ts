import { describe, expect, it } from "vitest";
import { compareSizes } from "../scripts/bundle-compare";

describe("viewer bundle size", () => {
  it("accepts a growth of at most 150 kB and rejects larger growth", () => {
    expect(compareSizes(487880, 637880)).toBe(true);
    expect(compareSizes(487880, 637881)).toBe(false);
  });
});
