// @vitest-environment node
import { describe, expect, it } from "vitest";
import { formatGap, formatNumber } from "../src/lib/formatNumber";

describe("formatNumber", () => {
  it("shows ten significant digits and drops trailing zeros", () => {
    expect(formatNumber(0.9063058585123456)).toBe("0.9063058585");
    expect(formatNumber(45)).toBe("45");
    expect(formatNumber(-1.2)).toBe("-1.2");
    expect(formatNumber(1.5)).toBe("1.5");
  });

  it("does not show a rounding artefact", () => {
    expect(formatNumber(0.1 + 0.2)).toBe("0.3");
    expect(formatNumber(29.999999999999993)).toBe("30");
  });

  it("shows zero without a sign", () => {
    expect(formatNumber(0)).toBe("0");
    expect(formatNumber(-0)).toBe("0");
  });

  it("keeps a large and a small magnitude readable", () => {
    expect(formatNumber(123456.789)).toBe("123456.789");
    expect(formatNumber(1.5e-7)).toBe("1.5e-7");
  });
});

describe("formatGap", () => {
  it("keeps four decimals and drops trailing zeros", () => {
    expect(formatGap(7.807107763)).toBe("7.8071");
    expect(formatGap(0.7999999999999959)).toBe("0.8");
    expect(formatGap(29)).toBe("29");
    expect(formatGap(9.373523285)).toBe("9.3735");
  });
});
