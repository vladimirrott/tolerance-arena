// @vitest-environment node
import { readFileSync } from "node:fs";
import path from "node:path";
import { Box3, Group, Vector3 } from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { describe, expect, it } from "vitest";
import { parseManifest, type Mat4 } from "../src/manifest/parseManifest";
import { placePiece, toMatrix4 } from "../src/scene/placePiece";

const POSE_DIR = path.resolve(__dirname, "../public/data/pose");
const TOLERANCE = 1e-6;

function corners(box: Box3): Vector3[] {
  const { min, max } = box;
  return [
    new Vector3(min.x, min.y, min.z),
    new Vector3(min.x, min.y, max.z),
    new Vector3(min.x, max.y, min.z),
    new Vector3(min.x, max.y, max.z),
    new Vector3(max.x, min.y, min.z),
    new Vector3(max.x, min.y, max.z),
    new Vector3(max.x, max.y, min.z),
    new Vector3(max.x, max.y, max.z),
  ];
}

function transformedBox(box: Box3, matrix: Mat4): Box3 {
  const transform = toMatrix4(matrix);
  return new Box3().setFromPoints(corners(box).map((point) => point.applyMatrix4(transform)));
}

async function loadGlb(fileName: string): Promise<Group> {
  const bytes = readFileSync(path.join(POSE_DIR, fileName));
  const buffer = new ArrayBuffer(bytes.byteLength);
  new Uint8Array(buffer).set(bytes);
  const gltf = await new GLTFLoader().parseAsync(buffer, "");
  return gltf.scene;
}

function expectBoxClose(actual: Box3, expected: Box3) {
  expect(actual.min.distanceTo(expected.min)).toBeLessThanOrEqual(TOLERANCE);
  expect(actual.max.distanceTo(expected.max)).toBeLessThanOrEqual(TOLERANCE);
}

describe("placePiece", () => {
  const manifest = parseManifest(
    JSON.parse(readFileSync(path.join(POSE_DIR, "manifest.json"), "utf8")),
  );

  it("reads the manifest matrix in row-major order", () => {
    const matrix = toMatrix4(manifest.cadToView);
    expect(matrix.elements).toEqual([
      0.001, 0, 0, 0,
      0, 0, -0.001, 0,
      0, 0.001, 0, 0,
      0, 0, 0, 1,
    ]);
  });

  it.each(manifest.pieces.map((item) => item.name))(
    "places %s at its mesh bounds transformed by the manifest matrix",
    async (name) => {
      const entry = manifest.pieces.find((item) => item.name === name)!;
      const object = await loadGlb(entry.fileName);
      const meshBounds = new Box3().setFromObject(object);
      const expected = transformedBox(meshBounds, manifest.cadToView);

      const placed = placePiece(object, manifest.cadToView);
      placed.updateMatrixWorld(true);
      const actual = new Box3().setFromObject(placed);

      expectBoxClose(actual, expected);
    },
  );

  it("leaves the loaded piece's own transform untouched", async () => {
    const entry = manifest.pieces.find((item) => item.name === "pin")!;
    const object = await loadGlb(entry.fileName);
    const before = object.matrix.clone();
    const placed = placePiece(object, manifest.cadToView);
    expect(object.matrix.equals(before)).toBe(true);
    expect(object.parent).toBe(placed);
    expect(placed.name).toBe("manifest-placement");
  });
});