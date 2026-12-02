// @vitest-environment node
import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";

const CSS = readFileSync(path.resolve(__dirname, "../src/styles/app.css"), "utf8");

describe("responsive and accessible layout rules", () => {
  it("prevents horizontal overflow and shrinks grid tracks", () => {
    expect(CSS).toMatch(/overflow-x:\s*hidden/);
    expect(CSS).toMatch(/minmax\(0,\s*1fr\)/);
  });

  it("keeps the canvas inside its container", () => {
    expect(CSS).toMatch(/max-width:\s*100%/);
    expect(CSS).toMatch(/canvas/);
  });

  it("gives every focusable control a visible ring", () => {
    expect(CSS).toMatch(/:focus-visible/);
    expect(CSS).toMatch(/outline:\s*2px solid var\(--focus-ring\)/);
  });

  it("uses the 150 to 300 ms ease-out motion token and honours reduced motion", () => {
    expect(CSS).toMatch(/var\(--motion-duration/);
    expect(CSS).toMatch(/var\(--motion-ease/);
    expect(CSS).toMatch(/cubic-bezier\(0\.23,\s*1,\s*0\.32,\s*1\)/);
    expect(CSS).toMatch(/@media\s*\(prefers-reduced-motion:\s*reduce\)/);
  });

  it("has a narrow-screen rule at 480 px", () => {
    expect(CSS).toMatch(/@media\s*\(max-width:\s*480px\)/);
  });
});