// @vitest-environment node
import { existsSync, readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";

const WEB = path.resolve(__dirname, "..");
const FILES = path.join(WEB, "node_modules", "@fontsource");

describe("self-hosted Plex fonts", () => {
  it("uses the locked font files that are already installed", () => {
    const required = [
      "ibm-plex-sans/files/ibm-plex-sans-latin-400-normal.woff2",
      "ibm-plex-sans/files/ibm-plex-sans-latin-500-normal.woff2",
      "ibm-plex-sans/files/ibm-plex-sans-latin-600-normal.woff2",
      "ibm-plex-mono/files/ibm-plex-mono-latin-400-normal.woff2",
    ];
    for (const relative of required) {
      expect(existsSync(path.join(FILES, relative)), relative).toBe(true);
    }
  });

  it("references only relative font URLs in the locked CSS", () => {
    for (const family of ["ibm-plex-sans", "ibm-plex-mono"]) {
      for (const weight of family === "ibm-plex-sans" ? [400, 500, 600] : [400]) {
        const css = readFileSync(path.join(FILES, family, `${weight}.css`), "utf8");
        expect(css).toContain(".woff2");
        expect(css).not.toMatch(/https?:\/\//);
        expect(css).not.toMatch(/url\(\s*["']?\//);
      }
    }
  });

  it("loads the Plex families and no other font origin in main", () => {
    const main = readFileSync(path.join(WEB, "src", "main.tsx"), "utf8");
    expect(main).toContain("@fontsource/ibm-plex-sans/400.css");
    expect(main).toContain("@fontsource/ibm-plex-mono/400.css");
    expect(main).not.toMatch(/https?:\/\//);
    expect(main).not.toMatch(/fontsource\/inter/);
  });
});