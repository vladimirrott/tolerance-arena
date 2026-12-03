import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import path from "node:path";
import {
  Box3,
  type CylinderGeometry,
  Group,
  Material,
  MeshBasicMaterial,
  Mesh,
  type Object3D,
  Vector3,
} from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { describe, expect, it } from "vitest";
import { parseManifest, type Manifest, type Piece } from "../src/manifest/parseManifest";
import { assemblePose } from "../src/scene/assemblePose";
import { PART_TOKENS, partToken } from "../src/scene/partTokens";
import { placeExportedPiece } from "../src/scene/placePiece";

const DATA_DIR = path.resolve(__dirname, "../public/data");
const GLB_TOLERANCE_M = 2e-5; // 0.01 mm tessellation tolerance, plus float32 rounding

async function loadGlb(dir: string, fileName: string): Promise<Group> {
  const bytes = readFileSync(path.join(DATA_DIR, dir, fileName));
  const buffer = new ArrayBuffer(bytes.byteLength);
  new Uint8Array(buffer).set(bytes);
  const gltf = await new GLTFLoader().parseAsync(buffer, "");
  return gltf.scene;
}

async function loadPose(dir: string, edit?: (raw: Record<string, unknown>) => void) {
  const raw = JSON.parse(readFileSync(path.join(DATA_DIR, dir, "manifest.json"), "utf8"));
  edit?.(raw);
  const manifest = parseManifest(raw);
  const objects = new Map<string, Object3D>();
  for (const entry of manifest.pieces) {
    const bytes = readFileSync(path.join(DATA_DIR, dir, entry.fileName));
    expect(createHash("sha256").update(bytes).digest("hex")).toBe(entry.sha256);
    objects.set(entry.name, await loadGlb(dir, entry.fileName));
  }
  return { manifest, objects };
}

const options = {
  material: () => new MeshBasicMaterial(),
  gapMaterial: new MeshBasicMaterial(),
};

/** One CAD point in millimetres as the view point the manifest matrix gives, written out here. */
function view(x: number, y: number, z: number): Vector3 {
  return new Vector3(0.001 * x, 0.001 * z, -0.001 * y);
}

/** The view box of a CAD box: the conversion flips y, so the corners are re-sorted. */
function expectBox(
  actual: Box3,
  cadMin: [number, number, number],
  cadMax: [number, number, number],
  tolerance: number,
) {
  const expected = new Box3().setFromPoints([view(...cadMin), view(...cadMax)]);
  expect(actual.min.distanceTo(expected.min)).toBeLessThanOrEqual(tolerance);
  expect(actual.max.distanceTo(expected.max)).toBeLessThanOrEqual(tolerance);
}

describe("assemblePose places pieces in the view frame exactly once", () => {
  it("puts the post of the family pose where its CAD box converts", async () => {
    const { manifest, objects } = await loadPose("family-hinged-flap-post");
    const scene = assemblePose(manifest, objects, options);
    scene.root.updateMatrixWorld(true);
    const post = new Box3().setFromObject(scene.pieces.get("post")!);
    // The post stands at (32 - 1.2, 32) mm with radius 2 mm and height 10 mm.
    expectBox(post, [28.8, 30, 0], [32.8, 34, 10], GLB_TOLERANCE_M);
    const size = post.getSize(new Vector3());
    expect(size.y).toBeCloseTo(0.01, 6);
  });

  it("puts the flap of the family pose where a hand computation turns its corners", async () => {
    const { manifest, objects } = await loadPose("family-hinged-flap-post");
    const scene = assemblePose(manifest, objects, options);
    scene.root.updateMatrixWorld(true);
    const flap = new Box3().setFromObject(scene.pieces.get("flap")!);
    const angle = Math.PI / 4;
    const corners = [0, 41.5].flatMap((x) =>
      [-1, 1].map((y) => [x * Math.cos(angle) - y * Math.sin(angle), x * Math.sin(angle) + y * Math.cos(angle)]),
    );
    const xs = corners.map((c) => c[0]);
    const ys = corners.map((c) => c[1]);
    expectBox(
      flap,
      [Math.min(...xs), Math.min(...ys), 0],
      [Math.max(...xs), Math.max(...ys), 10],
      GLB_TOLERANCE_M,
    );
  });

  it("puts the pin of the pin pose where its CAD box converts", async () => {
    const { manifest, objects } = await loadPose("pose");
    const scene = assemblePose(manifest, objects, options);
    scene.root.updateMatrixWorld(true);
    // build_pin(0) spans x 38 to 42, y -2 to 2 and z 0 to 8 mm.
    expectBox(
      new Box3().setFromObject(scene.pieces.get("pin")!),
      [38, -2, 0],
      [42, 2, 8],
      GLB_TOLERANCE_M,
    );
  });

  it("uses the one placement that adds no matrix of its own", async () => {
    const { manifest, objects } = await loadPose("pose");
    const object = objects.get("pin")!;
    const before = new Box3().setFromObject(object);
    const placed = placeExportedPiece(object);
    placed.updateMatrixWorld(true);
    expect(new Box3().setFromObject(placed).equals(before)).toBe(true);
    expect(placed.matrix.equals(new Group().matrix)).toBe(true);
    expect(object.parent).toBe(placed);
    expect(manifest.cadToView[0][0]).toBe(0.001);
  });
});

describe("the gap marker", () => {
  it("runs between the two witness points converted once", async () => {
    const { manifest, objects } = await loadPose("family-hinged-flap-post");
    const scene = assemblePose(manifest, objects, options);
    const witnesses = manifest.assembly!.measurement.witnessPointsMm!;
    expect(scene.gap).not.toBeNull();
    expect(scene.gap!.start.distanceTo(view(...witnesses.first))).toBeLessThan(1e-12);
    expect(scene.gap!.end.distanceTo(view(...witnesses.second))).toBeLessThan(1e-12);
    expect(scene.gap!.start.distanceTo(scene.gap!.end)).toBeCloseTo(
      manifest.assembly!.measurement.distanceMm * 0.001,
      9,
    );
  });

  it.each(["family-hinged-flap-post", "step-hinge"])(
    "has each end on the bounds of its own part in %s",
    async (dir) => {
      const { manifest, objects } = await loadPose(dir);
      const scene = assemblePose(manifest, objects, options);
      scene.root.updateMatrixWorld(true);
      const [first, second] = manifest.assembly!.requirement.parts;
      const firstBox = new Box3().setFromObject(scene.pieces.get(first)!).expandByScalar(GLB_TOLERANCE_M);
      const secondBox = new Box3().setFromObject(scene.pieces.get(second)!).expandByScalar(GLB_TOLERANCE_M);
      expect(firstBox.containsPoint(scene.gap!.start)).toBe(true);
      expect(secondBox.containsPoint(scene.gap!.end)).toBe(true);
      const swapped = new Box3().setFromObject(scene.pieces.get(second)!);
      expect(swapped.containsPoint(scene.gap!.start)).toBe(false);
    },
  );

  it("is a cylinder along the gap with a sphere at each end, inside the root", async () => {
    const { manifest, objects } = await loadPose("family-hinged-flap-post");
    const scene = assemblePose(manifest, objects, options);
    const meshes: Mesh[] = [];
    scene.gap!.object.traverse((child) => {
      if ((child as Mesh).isMesh) meshes.push(child as Mesh);
    });
    expect(meshes.map((mesh) => mesh.geometry.type).sort()).toEqual([
      "CylinderGeometry",
      "SphereGeometry",
      "SphereGeometry",
    ]);
    for (const mesh of meshes) expect(mesh.material).toBe(options.gapMaterial);
    expect(scene.gap!.object.parent).toBe(scene.root);
  });

  it("is absent when the parts overlap", async () => {
    const { manifest, objects } = await loadPose("family-hinged-flap-post", (raw) => {
      const pose = raw.pose as Record<string, unknown>;
      pose.measurement = { distance_mm: 0, overlap: true, witness_points_mm: null };
    });
    expect(assemblePose(manifest, objects, options).gap).toBeNull();
  });

  it("is absent when the parts touch without overlapping, because no line joins one point", async () => {
    const { manifest, objects } = await loadPose("family-hinged-flap-post", (raw) => {
      const pose = raw.pose as Record<string, unknown>;
      pose.measurement = {
        distance_mm: 0,
        overlap: false,
        witness_points_mm: { first: [29, 30, 10], second: [29, 30, 10] },
      };
    });
    expect(assemblePose(manifest, objects, options).gap).toBeNull();
  });

  it("is a thin bar: a small share of the size of the parts, and not nothing", async () => {
    const { manifest, objects } = await loadPose("family-hinged-flap-post");
    const scene = assemblePose(manifest, objects, options);
    const parts = new Box3();
    for (const piece of scene.pieces.values()) parts.union(new Box3().setFromObject(piece));
    const diagonal = parts.getSize(new Vector3()).length();
    const bar = scene.gap!.object.children.find(
      (child) => (child as Mesh).geometry.type === "CylinderGeometry",
    ) as Mesh;
    const radius = (bar.geometry as CylinderGeometry).parameters.radiusTop;
    expect(radius).toBeGreaterThan(0.002 * diagonal);
    expect(radius).toBeLessThan(0.01 * diagonal);
    expect((bar.geometry as CylinderGeometry).parameters.height).toBeCloseTo(
      scene.gap!.start.distanceTo(scene.gap!.end),
      9,
    );
  });

  it("is absent from a pin manifest", async () => {
    const { manifest, objects } = await loadPose("pose");
    expect(assemblePose(manifest, objects, options).gap).toBeNull();
  });
});

describe("part labels", () => {
  it.each([
    ["family-hinged-flap-post", ["flap", "post"]],
    ["step-hinge", ["pin", "block"]],
  ])("name every part of %s by its id, above the part", async (dir, ids) => {
    const { manifest, objects } = await loadPose(dir);
    const scene = assemblePose(manifest, objects, options);
    scene.root.updateMatrixWorld(true);
    expect(scene.labels.map((label) => label.element.textContent)).toEqual(ids);
    for (const label of scene.labels) {
      const name = label.element.dataset.part!;
      const box = new Box3().setFromObject(scene.pieces.get(name)!);
      const centre = box.getCenter(new Vector3());
      expect(label.position.x).toBeCloseTo(centre.x, 9);
      expect(label.position.z).toBeCloseTo(centre.z, 9);
      expect(label.position.y).toBeCloseTo(box.max.y, 9);
      expect(label.element.className).toBe("scene-label");
      expect(label.parent).toBe(scene.root);
    }
  });

  it("are absent from a pin manifest", async () => {
    const { manifest, objects } = await loadPose("pose");
    expect(assemblePose(manifest, objects, options).labels).toEqual([]);
  });
});

describe("materials and objects", () => {
  it("gives each piece the material the callback returns for its index", async () => {
    const { manifest, objects } = await loadPose("step-hinge");
    const seen: [string, number][] = [];
    const made = new Map<string, Material>();
    const scene = assemblePose(manifest, objects, {
      ...options,
      material: (piece: Piece, index: number) => {
        seen.push([piece.name, index]);
        const material = new MeshBasicMaterial();
        made.set(piece.name, material);
        return material;
      },
    });
    expect(seen).toEqual([
      ["pin", 0],
      ["block", 1],
    ]);
    for (const [name, object] of scene.pieces) {
      object.traverse((child) => {
        if ((child as Mesh).isMesh) expect((child as Mesh).material).toBe(made.get(name));
      });
    }
  });

  it("refuses an object map that lacks a piece, naming it", async () => {
    const { manifest, objects } = await loadPose("step-hinge");
    objects.delete("block");
    expect(() => assemblePose(manifest, objects, options)).toThrow(/piece_missing.*block/);
  });
});

describe("part colour tokens", () => {
  it("keeps the pin, obstacle and other tokens for a pin manifest", async () => {
    const { manifest } = await loadPose("pose");
    const tokens = manifest.pieces.map((piece, index) => partToken(manifest, piece, index));
    expect(tokens).toEqual(["--scene-pin", "--scene-obstacle"]);
    const other = { ...manifest.pieces[0], name: "other" };
    expect(partToken(manifest, other, 0)).toBe("--scene-piece-other");
  });

  it("gives an assembly one token per part by position, and wraps around", async () => {
    const { manifest } = await loadPose("step-hinge");
    const tokens = manifest.pieces.map((piece, index) => partToken(manifest, piece, index));
    expect(tokens).toEqual([PART_TOKENS[0], PART_TOKENS[1]]);
    expect(new Set(tokens).size).toBe(2);
    expect(partToken(manifest, manifest.pieces[0], PART_TOKENS.length)).toBe(PART_TOKENS[0]);
    expect(partToken(manifest, manifest.pieces[0], PART_TOKENS.length + 1)).toBe(PART_TOKENS[1]);
  });

  it("names four distinct tokens", () => {
    expect(new Set(PART_TOKENS).size).toBe(4);
  });
});

describe("a manifest type check", () => {
  it("is a Manifest", async () => {
    const { manifest } = await loadPose("step-hinge");
    const typed: Manifest = manifest;
    expect(typed.assembly?.assemblyId).toBe("hinge.assembly");
  });
});
