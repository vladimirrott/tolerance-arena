// @vitest-environment node
import { readFileSync, readdirSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";

const SRC = path.resolve(__dirname, "../src");
const TOKEN_FILE = path.join("theme", "tokens.css");

function sourceFiles(): string[] {
  return readdirSync(SRC, { recursive: true })
    .map((entry) => String(entry))
    .filter((entry) => /\.(ts|tsx|css)$/.test(entry));
}

describe("design tokens", () => {
  it("keeps every colour literal in the one tokens file", () => {
    const offenders: string[] = [];
    for (const relative of sourceFiles()) {
      if (relative === TOKEN_FILE) continue;
      const text = readFileSync(path.join(SRC, relative), "utf8");
      if (/#[0-9a-fA-F]{3,8}\b/.test(text) || /\brgb\s*\(/.test(text)) {
        offenders.push(relative);
      }
    }
    expect(offenders).toEqual([]);
  });

  it("defines dark on the root and light under the theme attribute", () => {
    const tokens = readFileSync(path.join(SRC, TOKEN_FILE), "utf8");
    expect(tokens).toMatch(/:root\s*\{/);
    expect(tokens).toMatch(/:root\[data-theme=["']light["']\]/);
    expect(tokens).toMatch(/--color-background/);
    expect(tokens).toMatch(/--scene-pin/);
    expect(tokens).toMatch(/--focus-ring/);
  });

  it("self-hosts IBM Plex and uses no CDN font", () => {
    const main = readFileSync(path.join(SRC, "main.tsx"), "utf8");
    expect(main).toContain("@fontsource/ibm-plex-sans");
    expect(main).toContain("@fontsource/ibm-plex-mono");
    expect(main).not.toMatch(/https?:\/\//);
  });

  it("reads the system colour scheme", () => {
    const theme = readFileSync(path.join(SRC, "theme", "useTheme.ts"), "utf8");
    expect(theme).toContain("prefers-color-scheme");
  });
});