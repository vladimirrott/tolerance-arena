// @vitest-environment node
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { parseManifest } from "../src/manifest/parseManifest";

const POSE_DIR = path.resolve(__dirname, "../public/data/pose");

describe("committed sample pose", () => {
  const raw = JSON.parse(readFileSync(path.join(POSE_DIR, "manifest.json"), "utf8"));
  const manifest = parseManifest(raw);

  it("is the nominal pose of the registered fixture", () => {
    expect(manifest.pose).toEqual({
      fixture: "rotating_pin_v1",
      angleDeg: 0,
      offsetMm: 0,
    });
  });

  it("contains the pin and the obstacle", () => {
    expect(manifest.pieces.map((item) => item.name).sort()).toEqual(["obstacle", "pin"]);
  });

  it.each(["pin", "obstacle"])("matches the committed SHA-256 of %s.glb", (name) => {
    const entry = manifest.pieces.find((item) => item.name === name);
    expect(entry).toBeDefined();
    const bytes = readFileSync(path.join(POSE_DIR, entry!.fileName));
    const digest = createHash("sha256").update(bytes).digest("hex");
    expect(digest).toBe(entry!.sha256);
  });
});