import {
  Box3,
  CylinderGeometry,
  Group,
  Mesh,
  SphereGeometry,
  Vector3,
  type Material,
  type Object3D,
} from "three";
import { CSS2DObject } from "three/addons/renderers/CSS2DRenderer.js";
import type { Manifest, Mat4, Piece, Vec3 } from "../manifest/parseManifest";
import { placeExportedPiece, toMatrix4 } from "./placePiece";
import { SceneError } from "./sceneError";

/** The line from one witness point to the other, in the view frame, and the objects that draw it. */
export interface GapMarker {
  start: Vector3;
  end: Vector3;
  object: Group;
}

export interface PoseScene {
  root: Group;
  /** The loaded object of each piece, by part id. */
  pieces: Map<string, Object3D>;
  /** One label per part of an assembly pose, anchored above the part; none for a pin pose. */
  labels: CSS2DObject[];
  /** The measured gap, drawn only when the manifest holds witness points. */
  gap: GapMarker | null;
}

export interface AssembleOptions {
  material: (piece: Piece, index: number) => Material;
  gapMaterial: Material;
}

/** The marker radius as a share of the diagonal of the placed pieces. */
const MARKER_RADIUS_SHARE = 0.005;
const MARKER_END_RADIUS_FACTOR = 1.6;
const UP = new Vector3(0, 1, 0);

/** A CAD point in millimetres as a view point, by the manifest matrix. */
function toViewPoint(matrix: Mat4, point: Vec3): Vector3 {
  return new Vector3(point[0], point[1], point[2]).applyMatrix4(toMatrix4(matrix));
}

function paint(object: Object3D, material: Material) {
  object.traverse((child) => {
    if ((child as Mesh).isMesh) (child as Mesh).material = material;
  });
}

function labelFor(name: string, box: Box3): CSS2DObject {
  const element = document.createElement("div");
  element.className = "scene-label";
  element.dataset.part = name;
  element.textContent = name;
  const label = new CSS2DObject(element);
  const centre = box.getCenter(new Vector3());
  label.position.set(centre.x, box.max.y, centre.z);
  label.name = `label-${name}`;
  return label;
}

export function gapMarker(
  start: Vector3,
  end: Vector3,
  radius: number,
  material: Material,
): GapMarker | null {
  const axis = end.clone().sub(start);
  const length = axis.length();
  if (!(length > 0)) return null;
  const object = new Group();
  object.name = "gap-marker";
  const bar = new Mesh(new CylinderGeometry(radius, radius, length, 12), material);
  bar.position.copy(start).addScaledVector(axis, 0.5);
  bar.quaternion.setFromUnitVectors(UP, axis.normalize());
  object.add(bar);
  for (const point of [start, end]) {
    const ball = new Mesh(
      new SphereGeometry(radius * MARKER_END_RADIUS_FACTOR, 16, 12),
      material,
    );
    ball.position.copy(point);
    object.add(ball);
  }
  return { start, end, object };
}

/**
 * Build the scene graph of one exported pose from the loaded piece objects.
 *
 * Pieces are placed once, by `placeExportedPiece`. An assembly pose also gets one label per part id
 * and, when the manifest holds witness points, a marker between them converted by the manifest
 * matrix. The function needs no renderer, so a test can build it from the committed files.
 */
export function assemblePose(
  manifest: Manifest,
  objects: ReadonlyMap<string, Object3D>,
  options: AssembleOptions,
): PoseScene {
  const root = new Group();
  root.name = "exported-pose";
  const pieces = new Map<string, Object3D>();
  manifest.pieces.forEach((piece, index) => {
    const object = objects.get(piece.name);
    if (!object) throw new SceneError("piece_missing", piece.name);
    paint(object, options.material(piece, index));
    pieces.set(piece.name, object);
    root.add(placeExportedPiece(object));
  });
  root.updateMatrixWorld(true);

  const labels: CSS2DObject[] = [];
  let gap: GapMarker | null = null;
  const assembly = manifest.assembly;
  if (assembly) {
    for (const [name, object] of pieces) {
      const label = labelFor(name, new Box3().setFromObject(object));
      labels.push(label);
      root.add(label);
    }
    const witnesses = assembly.measurement.witnessPointsMm;
    if (witnesses) {
      const diagonal = new Box3().setFromObject(root).getSize(new Vector3()).length();
      gap = gapMarker(
        toViewPoint(manifest.cadToView, witnesses.first),
        toViewPoint(manifest.cadToView, witnesses.second),
        diagonal * MARKER_RADIUS_SHARE,
        options.gapMaterial,
      );
      if (gap) root.add(gap.object);
    }
  }
  return { root, pieces, labels, gap };
}
