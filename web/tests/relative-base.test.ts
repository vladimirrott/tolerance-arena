// @vitest-environment node
import { mkdtempSync, readFileSync, readdirSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { build } from "vite";
import { describe, expect, it } from "vitest";

const WEB_ROOT = path.resolve(__dirname, "..");
const SRC = path.join(WEB_ROOT, "src");

function filesUnder(directory: string): string[] {
  return readdirSync(directory, { recursive: true })
    .map((entry) => String(entry))
    .filter((entry) => /\.(ts|tsx|css|html|js)$/.test(entry));
}

function textFilesUnder(directory: string): string[] {
  return readdirSync(directory, { recursive: true })
    .map((entry) => path.join(directory, String(entry)))
    .filter((entry) => /\.(html|js|css)$/.test(entry));
}

describe("relative base and offline source", () => {
  it("contains no absolute http URL and no cross-origin fetch in web/src", () => {
    const offenders: string[] = [];
    for (const relative of filesUnder(SRC)) {
      const text = readFileSync(path.join(SRC, relative), "utf8");
      if (relative === path.join("demo", "links.ts")) {
        const urls = text.match(/https?:\/\/[^\s"'`]+/g) ?? [];
        expect(urls).toEqual(["https://github.com/vladimirrott/tolerance-arena"]);
        continue;
      }
      if (/https?:\/\//.test(text)) offenders.push(`${relative}: absolute URL`);
      if (/fetch\s*\(\s*["'`]\s*\/\//.test(text)) offenders.push(`${relative}: protocol-relative fetch`);
      if (/fetch\s*\(\s*["'`]\s*https?:/.test(text)) offenders.push(`${relative}: absolute fetch`);
    }
    expect(offenders).toEqual([]);
  });

  it("builds with base ./ and emits no absolute path", async () => {
    const outDir = mkdtempSync(path.join(tmpdir(), "web-viewer-dist-"));
    try {
      await build({
        root: WEB_ROOT,
        configFile: path.join(WEB_ROOT, "vite.config.ts"),
        base: "./",
        logLevel: "silent",
        build: { outDir, emptyOutDir: true },
      });
      const html = readFileSync(path.join(outDir, "index.html"), "utf8");
      expect(html).not.toMatch(/(?:src|href)=["']\/(?!\/)/);
      expect(html).toContain("./assets/");

      const offenders: string[] = [];
      for (const file of textFilesUnder(outDir)) {
        const text = readFileSync(file, "utf8");
        if (/(?:src|href)=["']\/(?!\/)/.test(text)) offenders.push(`${file}: absolute attribute`);
        if (/["'(]\/assets\//.test(text)) offenders.push(`${file}: absolute asset path`);
      }
      expect(offenders).toEqual([]);
    } finally {
      rmSync(outDir, { recursive: true, force: true });
    }
  }, 120_000);
});