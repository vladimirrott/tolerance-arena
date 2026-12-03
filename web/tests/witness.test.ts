// @vitest-environment node
import { readFileSync } from "node:fs";
import path from "node:path";
import { Vector3 } from "three";
import { describe, expect, it } from "vitest";
import { parseManifest } from "../src/manifest/parseManifest";
import { toMatrix4, transformPoint } from "../src/scene/placePiece";

const manifest = parseManifest(
  JSON.parse(
    readFileSync(path.resolve(__dirname, "../public/data/pose/manifest.json"), "utf8"),
  ),
);

describe("witness point placement", () => {
  it("applies the manifest matrix and no other conversion", () => {
    const point = [1000, 2000, 3000] as const;
    const expected = new Vector3(1000, 2000, 3000).applyMatrix4(
      toMatrix4(manifest.cadToView),
    );
    const actual = transformPoint(point, manifest.cadToView);
    expect(actual[0]).toBeCloseTo(expected.x, 12);
    expect(actual[1]).toBeCloseTo(expected.y, 12);
    expect(actual[2]).toBeCloseTo(expected.z, 12);
    expect(actual[0]).toBeCloseTo(1, 12);
    expect(actual[1]).toBeCloseTo(3, 12);
    expect(actual[2]).toBeCloseTo(-2, 12);
  });

  it("keeps the origin fixed", () => {
    expect(transformPoint([0, 0, 0], manifest.cadToView)).toEqual([0, 0, 0]);
  });
});