import { Group, Matrix4, type Object3D } from "three";
import type { Mat4 } from "../manifest/parseManifest";

/** The manifest matrix in Three.js order. Three stores a matrix column-major. */
export function toMatrix4(matrix: Mat4): Matrix4 {
  const [r0, r1, r2, r3] = matrix;
  return new Matrix4().set(
    r0[0], r0[1], r0[2], r0[3],
    r1[0], r1[1], r1[2], r1[3],
    r2[0], r2[1], r2[2], r2[3],
    r3[0], r3[1], r3[2], r3[3],
  );
}

/**
 * Put a loaded piece under one group that carries the manifest matrix.
 *
 * This is the only transform the viewer applies. The piece keeps its own glTF
 * node transforms as a child, and no scale, axis swap or unit conversion is
 * added here.
 */
export function placePiece(object: Object3D, matrix: Mat4): Group {
  const placed = new Group();
  placed.name = "manifest-placement";
  placed.matrix.copy(toMatrix4(matrix));
  placed.matrixAutoUpdate = false;
  placed.add(object);
  return placed;
}